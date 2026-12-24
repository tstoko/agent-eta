/** Behaviour that must hold for any history, and how invalid input is refused. */

import { describe, expect, test } from "vitest";
import {
  DEFAULT_CONFIG,
  forecast,
  METHOD,
  PREDICTOR_VERSION,
  type Forecast,
  type Observation,
  type PredictorConfig,
  type TaskContext,
} from "../src/index.ts";

const NOW = Date.UTC(2026, 5, 1, 12);
const QUANTILES = [0.1, 0.2, 0.5, 0.8, 0.9];

function row(i: number, seconds: number, extra: Partial<Observation> = {}): Observation {
  return {
    observationId: `o${String(i).padStart(4, "0")}`,
    targetType: "agent_run",
    durationSeconds: seconds,
    outcome: "completed",
    availableAt: NOW - (i + 1) * 60_000,
    stratum: "browser_observed",
    taskCategory: "research",
    provider: "acme",
    modelId: "alpha-1",
    numeric: {},
    categorical: {},
    group: null,
    ...extra,
  };
}

function task(extra: Partial<TaskContext> = {}): TaskContext {
  return {
    targetType: "agent_run",
    asOf: NOW,
    elapsedActiveSeconds: 0,
    stratum: "browser_observed",
    taskCategory: "research",
    provider: "acme",
    modelId: "alpha-1",
    numeric: {},
    categorical: {},
    group: null,
    excludeId: null,
    ...extra,
  };
}

const ramp = (n: number, start = 10, step = 5, extra: Partial<Observation> = {}, first = 0) =>
  Array.from({ length: n }, (_, i) => row(first + i, start + step * i, extra));

/** Small seeded generator, so that every run of the suite sees the same histories. */
function random(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), state | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function varied(seed: number, n: number): Observation[] {
  const next = random(seed);
  const pick = <T>(values: readonly T[]): T => values[Math.floor(next() * values.length)] as T;
  return Array.from({ length: n }, (_, i) =>
    row(i, Math.exp(1 + 4 * next()), {
      outcome: pick(["completed", "completed", "completed", "stopped", "open"] as const),
      availableAt: NOW - Math.floor(next() * 90 * 86_400_000),
      taskCategory: pick([null, "research", "code"]),
      provider: pick([null, "acme", "other"]),
      modelId: pick([null, "alpha-1", "beta", "gamma"]),
      numeric: next() < 0.7 ? { input_tokens: Math.floor(next() * 100_000) } : {},
      categorical: next() < 0.5 ? { harness: pick(["x", "y"]) } : {},
      group: pick([null, "s1", "s2"]),
    }),
  );
}

const values = (f: Forecast) => f.remaining.map((r) => r.seconds);

describe("quantiles", () => {
  const sorted = [0.01, 0.1, 0.25, 0.49, 0.5, 0.51, 0.75, 0.9, 0.99];

  test.each(Array.from({ length: 40 }, (_, seed) => seed))(
    "are ordered and non-negative (history %i)",
    (seed) => {
      const history = varied(seed, 20 + seed * 3);
      for (const elapsedActiveSeconds of [0, 3, 30, 120]) {
        const f = forecast(
          task({
            elapsedActiveSeconds,
            group: "s1",
            numeric: { input_tokens: 5000 },
          }),
          history,
          sorted,
        );
        const known = values(f).filter((v): v is number => v !== null);
        for (const v of known) expect(v).toBeGreaterThanOrEqual(0);
        expect(known).toEqual([...known].sort((a, b) => a - b));
      }
    },
  );

  test("are reported once per request, in the order requested", () => {
    const f = forecast(task(), ramp(12), [0.9, 0.5, 0.5]);
    expect(f.remaining.map((r) => r.q)).toEqual([0.9, 0.5, 0.5]);
    expect(f.remaining[1]).toEqual(f.remaining[2]);
  });

  test("outside (0, 1) have no value", () => {
    const f = forecast(task(), ramp(12), [0, 1, -0.5, 2, Number.NaN]);
    expect(f.reason).toBeNull();
    expect(values(f)).toEqual([null, null, null, null, null]);
  });

  test("reach the ends of the support despite rounding", () => {
    // n equal weights sit at i/(n+1), but in floating point a hair to either side.
    for (let n = 5; n <= 60; n++) {
      const history = ramp(n, 10, 1, { availableAt: NOW - 60_000 });
      const f = forecast(task(), history, [1 / (n + 1), n / (n + 1)]);
      expect(values(f), `n = ${n}`).not.toContain(null);
    }
  });

  test("condition on having outlived the elapsed time", () => {
    const fresh = forecast(task(), ramp(20), [0.5]);
    const late = forecast(task({ elapsedActiveSeconds: 60 }), ramp(20), [0.5]);
    expect(values(late)[0]).toBeGreaterThan(Math.max(0, (values(fresh)[0] as number) - 60));
  });
});

describe("abstention", () => {
  const cases: [string, Partial<TaskContext>, Observation[], string, string][] = [
    ["no target type", { targetType: null }, ramp(12), "unknown", "target_type_unknown"],
    ["no elapsed time", { elapsedActiveSeconds: null }, ramp(12), "unknown", "elapsed_unknown"],
    ["empty history", {}, [], "insufficient_history", "no_comparable_history"],
    [
      "nothing completed",
      {},
      ramp(12, 10, 5, { outcome: "open" }),
      "insufficient_history",
      "no_completed_history",
    ],
    ["too few", {}, ramp(4), "insufficient_history", "effective_sample_size_below_minimum"],
    [
      "outlived history",
      { elapsedActiveSeconds: 1000 },
      ramp(12),
      "insufficient_history",
      "elapsed_exceeds_supported_history",
    ],
    [
      "mostly unfinished",
      {},
      [...ramp(8), ...ramp(40, 1000, 1, { outcome: "open" }, 20)],
      "insufficient_history",
      "median_beyond_supported_history",
    ],
  ];

  test.each(cases)("%s", (_, context, history, reason, detail) => {
    const f = forecast(task(context), history, QUANTILES);
    expect([f.reason, f.detail, f.cohortLevel]).toEqual([reason, detail, null]);
    expect(values(f)).toEqual([null, null, null, null, null]);
    expect(f.method).toBe(METHOD);
    expect(f.predictorVersion).toBe(PREDICTOR_VERSION);
  });
});

describe("unknown never matches unknown", () => {
  const blank = { taskCategory: null, provider: null, modelId: null, group: null };

  test("a task without model, provider or group gets no cohort built on them", () => {
    const f = forecast(task(blank), ramp(12, 10, 5, blank), QUANTILES);
    expect(f.levels.map((l) => l.level)).toEqual(["target_type"]);
  });

  test("unknown source types are not one source type", () => {
    const f = forecast(task({ stratum: null }), ramp(12, 10, 5, { stratum: null }), QUANTILES);
    expect(f.detail).toBe("no_comparable_history");
    expect(f.notes).toEqual(["source type unknown"]);
  });

  test("an absent key behaves as null", () => {
    const strip = <T extends object>(o: T): T =>
      Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null)) as T;
    const history = ramp(12, 10, 5, blank);
    expect(forecast(strip(task(blank)), history.map(strip), QUANTILES)).toEqual(
      forecast(task(blank), history, QUANTILES),
    );
  });

  test("the empty string is a known value", () => {
    const f = forecast(task({ modelId: "" }), ramp(12, 10, 5, { modelId: "" }), QUANTILES);
    expect(f.cohortLevel).toBe("exact_model");
  });

  test.each(["constructor", "toString", "__proto__"])("the feature name %s is ordinary", (key) => {
    const features = JSON.parse(`{"${key}": "a"}`) as Record<string, string>;
    const history = [...ramp(10, 10, 1, { categorical: features }), ...ramp(10, 500, 1, {}, 10)];
    const plain = history.map((o) => ({
      ...o,
      categorical: Object.keys(o.categorical).length > 0 ? { tool: "a" } : {},
    }));
    const run = (categorical: Record<string, string>, rows: Observation[]) =>
      forecast(task({ categorical }), rows, QUANTILES);
    expect(run(features, history)).toEqual(run({ tool: "a" }, plain));
  });
});

describe("what a forecast may see", () => {
  test("observations that became available later are invisible", () => {
    const past = ramp(12);
    const future = ramp(12, 900, 5, { availableAt: NOW + 1 }, 20);
    expect(forecast(task(), [...past, ...future], QUANTILES)).toEqual(
      forecast(task(), past, QUANTILES),
    );
  });

  test("the task's own observation is ignored", () => {
    const history = ramp(12);
    expect(forecast(task({ excludeId: "o0003" }), history, QUANTILES)).toEqual(
      forecast(
        task(),
        history.filter((o) => o.observationId !== "o0003"),
        QUANTILES,
      ),
    );
  });

  test("durations that are not finite and positive are dropped", () => {
    const bad = [0, -1, Number.NaN, Infinity, -Infinity].map((d, i) => row(100 + i, d));
    expect(forecast(task(), [...ramp(12), ...bad], QUANTILES)).toEqual(
      forecast(task(), ramp(12), QUANTILES),
    );
  });

  test("a missing numeric value is as distant as the metric allows, never a match", () => {
    const history = [
      ...ramp(10, 10, 1, { numeric: { input_tokens: 1000 } }),
      ...ramp(10, 500, 1, {}, 10),
    ];
    const context = task({ numeric: { input_tokens: 1000 } });
    const near = forecast(context, history, [0.5]);
    for (const unusable of [Number.NaN, -5, Infinity]) {
      const same = history.map((o) =>
        "input_tokens" in o.numeric ? o : { ...o, numeric: { input_tokens: unusable } },
      );
      expect(forecast(context, same, [0.5])).toEqual(near);
    }
    expect(values(near)[0]).toBeLessThan(100);
  });
});

describe("purity", () => {
  const history = varied(11, 120);
  const context = task({
    group: "s1",
    numeric: { input_tokens: 5000 },
    categorical: { harness: "x" },
  });

  test("the same input gives the same forecast", () => {
    expect(forecast(context, history, QUANTILES)).toEqual(forecast(context, history, QUANTILES));
  });

  test("the order of the history is irrelevant", () => {
    const next = random(3);
    const shuffled = history
      .map((o) => [next(), o] as const)
      .sort(([a], [b]) => a - b)
      .map(([, o]) => o);
    const expected = forecast(context, history, QUANTILES);
    expect(forecast(context, shuffled, QUANTILES)).toEqual(expected);
    expect(forecast(context, [...history].reverse(), QUANTILES)).toEqual(expected);
  });

  test("ties in time are broken by code point, as Python orders strings", () => {
    // U+1D400 sorts after U+FF21 by code point, but before it by UTF-16 code unit.
    const same = { availableAt: NOW - 1000 };
    const history = [
      ...ramp(6, 10, 0, same).map((o, i) => ({ ...o, observationId: `\u{1d400}${i}` })),
      ...ramp(6, 500, 0, same, 6).map((o, i) => ({ ...o, observationId: `Ａ${i}` })),
    ];
    const f = forecast(task(), history, [0.5], { maxCohortSize: 6 });
    expect(values(f)[0]).toBeCloseTo(10);
  });

  test("any iterable is read once, and nothing given is changed", () => {
    const rows = varied(5, 60).map((o) =>
      Object.freeze({
        ...o,
        numeric: Object.freeze({ ...o.numeric }),
        categorical: Object.freeze({ ...o.categorical }),
      }),
    );
    Object.freeze(rows);
    const quantiles = Object.freeze([0.9, 0.1]);
    const settings = Object.freeze({ temperature: 2 });
    const before = structuredClone(rows);
    function* once() {
      yield* rows;
    }
    expect(forecast(Object.freeze(context), once(), quantiles, settings)).toEqual(
      forecast(context, rows, quantiles, settings),
    );
    expect(rows).toEqual(before);
    expect(Object.isFrozen(DEFAULT_CONFIG)).toBe(true);
  });
});

describe("invalid input", () => {
  const history = ramp(12);
  const run = (
    context: Partial<TaskContext>,
    rows: readonly Observation[] = history,
    settings?: Partial<PredictorConfig>,
  ) => forecast(task(context), rows, QUANTILES, settings);

  test("negative elapsed time", () => {
    expect(() => run({ elapsedActiveSeconds: -1 })).toThrow("elapsedActiveSeconds must be >= 0");
    expect(() => run({ elapsedActiveSeconds: -1, targetType: null })).toThrow(RangeError);
  });

  test("an elapsed time that is not a number has no supporting history", () => {
    for (const elapsedActiveSeconds of [Number.NaN, Infinity]) {
      expect(run({ elapsedActiveSeconds }).detail).toBe("elapsed_exceeds_supported_history");
    }
  });

  test("two usable observations with one id", () => {
    const twice = [...history, history[0] as Observation];
    expect(() => run({}, twice)).toThrow("observationId must be unique: o0000");
    expect(() => run({ targetType: null }, twice)).toThrow("unique");
  });

  test("an unusable row may repeat an id", () => {
    expect(run({}, [...history, row(0, -1)])).toEqual(run({}));
  });

  test("an unusable moment", () => {
    expect(() => run({ asOf: Number.NaN })).toThrow("asOf must be");
    expect(() => run({}, [row(0, 5, { availableAt: Number.NaN })])).toThrow("availableAt must be");
    // As in Python, the moment of the forecast is only read once there is something to compare.
    expect(run({ asOf: Number.NaN, targetType: null }).detail).toBe("target_type_unknown");
  });

  test("values of the wrong type, as corrupted storage would give", () => {
    const corrupt = (extra: object) => [{ ...row(0, 5), ...extra } as Observation];
    expect(() => run({}, corrupt({ durationSeconds: "5" }))).toThrow("durationSeconds must be");
    expect(() => run({}, corrupt({ observationId: 5 }))).toThrow("observationId must be");
  });

  test.each([
    [{ maxCohortSize: 2.5 }, "maxCohortSize must be an integer"],
    [{ maxCohortSize: 0 }, "maxCohortSize must be at least 1"],
    [{ nearestModels: 1.5 }, "nearestModels must be an integer"],
    [{ temperature: null }, "temperature must be a number"],
    [{ temperature: "1" }, "temperature must be a number"],
    [{ poolStrata: 1 }, "poolStrata must be a boolean"],
    [{ halfLife: 1 }, "unknown setting: halfLife"],
  ])("the setting %o", (settings, message) => {
    expect(() => run({}, history, settings as unknown as Partial<PredictorConfig>)).toThrow(
      message,
    );
  });

  test("an unset setting keeps its default", () => {
    const settings = { temperature: undefined } as unknown as Partial<PredictorConfig>;
    expect(run({}, history, settings)).toEqual(run({}));
  });
});

test("the defaults are those of the specification", () => {
  expect(DEFAULT_CONFIG).toEqual({
    temperature: 1,
    recencyHalfLifeDays: 30,
    shrinkageStrength: 10,
    minEffectiveSampleSize: 5,
    maxCohortSize: 5000,
    nearestModels: 3,
    minModelObservations: 5,
    relativeFloor: 0.05,
    smallSampleFloor: 0.25,
    numericWeight: 1,
    categoryWeight: 2,
    modelWeight: 1,
    providerWeight: 0.5,
    categoricalWeight: 0.5,
    maxNumericDistance: 3,
    minNumericScale: 0.25,
    poolStrata: false,
  });
});
