/** Every case shared with the Python engine (`tests/fixtures/predictor/golden.json`). */

import { readFileSync } from "node:fs";
import { afterAll, describe, expect, test } from "vitest";
import { forecast, METHOD, PREDICTOR_VERSION } from "../src/index.ts";
import {
  config,
  context,
  observation,
  relativeDifference,
  TOLERANCE,
  type WireContext,
  type WireObservation,
} from "./support.ts";

interface Case {
  name: string;
  config: Record<string, number | boolean>;
  context: WireContext;
  quantiles: number[];
  history: WireObservation[];
  expected: {
    reason: string | null;
    detail: string | null;
    cohort_level: string | null;
    effective_sample_size?: number;
    remaining: Record<string, number | null> | null;
  };
}

const golden = JSON.parse(
  readFileSync(new URL("../../../tests/fixtures/predictor/golden.json", import.meta.url), "utf8"),
) as { method: string; predictor_version: string; cases: Case[] };

let compared = 0;
let worst = 0;

function close(got: number | null, want: number | null): void {
  const difference = relativeDifference(got, want);
  worst = Math.max(worst, difference);
  expect(difference, `got ${got}, want ${want}`).toBeLessThanOrEqual(TOLERANCE);
}

test("the fixture was made by the predictor version ported here, and is not empty", () => {
  expect(golden.predictor_version).toBe(PREDICTOR_VERSION);
  expect(golden.method).toBe(METHOD);
  expect(golden.cases.length).toBeGreaterThan(0);
});

describe("golden cases", () => {
  afterAll(() => {
    console.info(`golden: ${compared} cases, largest relative difference ${worst}`);
  });

  test.each(golden.cases)("$name", (c) => {
    const got = forecast(
      context(c.context),
      c.history.map(observation),
      c.quantiles,
      config(c.config),
    );
    const want = c.expected;

    expect(got.reason).toBe(want.reason);
    expect(got.detail).toBe(want.detail);
    expect(got.cohortLevel).toBe(want.cohort_level);
    expect(got.remaining.map((r) => r.q)).toEqual(c.quantiles);
    if (want.remaining === null) {
      expect(got.remaining.every((r) => r.seconds === null)).toBe(true);
    } else {
      close(got.effectiveSampleSize, want.effective_sample_size ?? null);
      const wanted = new Map(Object.entries(want.remaining).map(([q, v]) => [Number(q), v]));
      expect(new Set(got.remaining.map((r) => r.q))).toEqual(new Set(wanted.keys()));
      for (const { q, seconds } of got.remaining) close(seconds, wanted.get(q) ?? null);
    }
    compared += 1;
  });
});
