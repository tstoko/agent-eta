/**
 * Randomised cases recorded from the Python engine, every output field compared. The file and its
 * layout come from `tests/fixtures/predictor/generate_differential.py`, which also documents how
 * to run a larger set through `DIFFERENTIAL_FIXTURE`.
 */

import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import {
  forecast,
  METHOD,
  PREDICTOR_VERSION,
  type Forecast,
  type Observation,
  type TaskContext,
} from "../src/index.ts";
import { config, relativeDifference, TOLERANCE } from "./support.ts";

/** A number, or the name of one JSON cannot carry. */
type Num = number | string;
type Features = Record<string, Num>;

type Row = [
  string,
  string,
  Num,
  number,
  Num,
  string | null,
  string | null,
  string | null,
  string | null,
  Features,
  Record<string, string>,
  string | null,
];

type Context = [
  string | null,
  Num,
  Num | null,
  string | null,
  string | null,
  string | null,
  string | null,
  Features,
  Record<string, string>,
  string | null,
  string | null,
];

type Level = [string, number, number, number, Num, Num];

type Want =
  | { error: string }
  | [
      string | null,
      string | null,
      string | null,
      (Num | null)[],
      Num,
      number,
      number,
      number,
      number,
      string[],
      string[],
      Level[],
    ];

interface Fixture {
  method: string;
  predictor_version: string;
  seed: number;
  now_ms: number;
  histories: (Row[] | { procedural: number })[];
  cases: {
    h: number;
    c: Context;
    cfg: Record<string, number | boolean>;
    q: Num[];
    want: Want;
  }[];
}

const source =
  process.env["DIFFERENTIAL_FIXTURE"] ??
  new URL("../../../tests/fixtures/predictor/differential.json", import.meta.url);
const fixture = JSON.parse(readFileSync(source, "utf8")) as Fixture;

const OUTCOMES = ["completed", "stopped", "open", "not-an-outcome"];

/** What the port throws where Python raises each exception: any other failure is a bug. */
const REFUSALS: Record<string, [ErrorConstructor, RegExp]> = {
  ValueError: [
    Error,
    /elapsedActiveSeconds must be >= 0|observationId must be unique|asOf must be/,
  ],
  TypeError: [TypeError, /must be an integer/],
  ZeroDivisionError: [RangeError, /shrinkageStrength 0/],
};

/** The same formula as `procedural` in the generator. */
function procedural(n: number): Row[] {
  const models = ["alpha", "alpha", "alpha", "beta", "gamma", null];
  return Array.from({ length: n }, (_, i): Row => [
    `p${i}`,
    "agent_run",
    1 + ((i * 7919) % 997) / 8,
    i % 11 === 3 ? 2 : i % 13 === 5 ? 1 : 0,
    -((i * 104_729) % 100_003) * 60_000,
    "browser_observed",
    i % 7 === 6 ? null : i % 2 ? "research" : "code",
    i % 5 ? "acme" : null,
    models[i % 6] ?? null,
    i % 4 ? { input_tokens: (i * 31) % 5003 } : {},
    { harness: i % 3 ? "x" : "y" },
    `g${i % 17}`,
  ]);
}

const numbers = (features: Features): Record<string, number> =>
  Object.fromEntries(Object.entries(features).map(([k, v]) => [k, Number(v)]));

function observation(r: Row): Observation {
  return {
    observationId: r[0],
    targetType: r[1],
    durationSeconds: Number(r[2]),
    outcome: OUTCOMES[r[3]] as Observation["outcome"],
    availableAt: fixture.now_ms + Number(r[4]),
    stratum: r[5],
    taskCategory: r[6],
    provider: r[7],
    modelId: r[8],
    numeric: numbers(r[9]),
    categorical: r[10],
    group: r[11],
  };
}

function context(c: Context): TaskContext {
  return {
    targetType: c[0],
    asOf: fixture.now_ms + Number(c[1]),
    elapsedActiveSeconds: c[2] === null ? null : Number(c[2]),
    stratum: c[3],
    taskCategory: c[4],
    provider: c[5],
    modelId: c[6],
    numeric: numbers(c[7]),
    categorical: c[8],
    group: c[9],
    excludeId: c[10],
  };
}

let worst = { difference: 0, where: "" };

/** Field-by-field differences between a forecast and what Python returned. */
function differences(got: Forecast, want: Exclude<Want, { error: string }>, q: Num[]): string[] {
  const out: string[] = [];
  const exact = (name: string, a: unknown, b: unknown) => {
    if (JSON.stringify(a) !== JSON.stringify(b)) {
      out.push(`${name}: got ${JSON.stringify(a)}, want ${JSON.stringify(b)}`);
    }
  };
  const close = (name: string, a: number | null, b: Num | null) => {
    const expected = b === null ? null : Number(b);
    if (a !== null && expected !== null && Object.is(a, expected)) return;
    const difference = relativeDifference(a, expected);
    if (difference > worst.difference) worst = { difference, where: name };
    if (difference > TOLERANCE) out.push(`${name}: got ${a}, want ${b} (${difference})`);
  };
  const [reason, detail, cohort, seconds, ess, nc, ns, nu, groups, nearest, notes, levels] = want;
  exact("reason", got.reason, reason);
  exact("detail", got.detail, detail);
  exact("cohortLevel", got.cohortLevel, cohort);
  exact(
    "q",
    got.remaining.map((r) => String(r.q)),
    q.map((v) => String(Number(v))),
  );
  got.remaining.forEach((r, i) => close(`remaining[${r.q}]`, r.seconds, seconds[i] ?? null));
  close("effectiveSampleSize", got.effectiveSampleSize, ess);
  exact(
    "counts",
    [got.nCompleted, got.nStopped, got.nUnfinished, got.nGroups],
    [nc, ns, nu, groups],
  );
  exact("nearestModels", got.nearestModels, nearest);
  exact("notes", got.notes, notes);
  exact("method", [got.method, got.predictorVersion], [METHOD, PREDICTOR_VERSION]);
  exact(
    "levels",
    got.levels.map((l) => [l.level, l.nCompleted, l.nStopped, l.nUnfinished]),
    levels.map((l) => l.slice(0, 4)),
  );
  got.levels.forEach((level, i) => {
    close(`${level.level}.effectiveSampleSize`, level.effectiveSampleSize, levels[i]?.[4] ?? null);
    close(`${level.level}.share`, level.share, levels[i]?.[5] ?? null);
  });
  return out;
}

test("the fixture was made by the predictor version ported here, and is not empty", () => {
  expect(fixture.predictor_version).toBe(PREDICTOR_VERSION);
  expect(fixture.method).toBe(METHOD);
  expect(fixture.cases.length).toBeGreaterThan(0);
});

test("every randomised case agrees with the Python engine", { timeout: 600_000 }, () => {
  const histories = fixture.histories.map((h) =>
    (Array.isArray(h) ? h : procedural(h.procedural)).map(observation),
  );
  const mismatches: string[] = [];
  let failed = 0;
  let errors = 0;
  fixture.cases.forEach((c, i) => {
    const run = () => forecast(context(c.c), histories[c.h] ?? [], c.q.map(Number), config(c.cfg));
    let found: string[];
    if (!Array.isArray(c.want)) {
      errors += 1;
      const [type, message] = REFUSALS[c.want.error] ?? [Error, /^$/];
      try {
        run();
        found = [`expected ${c.want.error}, got a forecast`];
      } catch (error) {
        const same = error instanceof type && message.test(error.message);
        found = same ? [] : [`expected ${c.want.error}, threw ${String(error)}`];
      }
    } else {
      try {
        found = differences(run(), c.want, c.q);
      } catch (error) {
        found = [`threw ${String(error)}`];
      }
    }
    if (found.length > 0) {
      failed += 1;
      if (mismatches.length < 10) mismatches.push(`case ${i}: ${found.join("; ")}`);
    }
  });
  console.info(
    `differential: ${fixture.cases.length} cases (${errors} refused with an error), seed ` +
      `${fixture.seed}, ${failed} mismatching, largest relative difference ${worst.difference}` +
      (worst.where ? ` (${worst.where})` : ""),
  );
  expect(mismatches).toEqual([]);
  expect(failed).toBe(0);
});
