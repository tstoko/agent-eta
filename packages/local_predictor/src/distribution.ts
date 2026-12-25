/** Weighted durations given completion, their mixture and its quantiles (steps 5 to 10). */

import type { Row } from "./history.ts";
import { interpolate, sum } from "./numeric.ts";
import type { PredictorConfig } from "./types.ts";

/** Tolerance when comparing a requested quantile with the supported probability range. */
const EDGE = 1e-9;
/** Scale that makes the logistic quantile function approximate the standard normal one. */
const LOGISTIC = 1.702;

/** `sum(w)^2 / sum(w^2)`; 0 when there is no weight. */
export function effectiveSampleSize(weights: readonly number[]): number {
  const square = sum(weights.map((w) => w * w));
  const total = sum(weights);
  return square > 0 ? (total * total) / square : 0;
}

/** Duration given eventual completion: mass per completion plus the unresolved tail. */
export interface ProductLimit {
  /** Positions in the visible rows, ordered by duration. */
  ids: number[];
  durations: number[];
  mass: number[];
  tailMass: number;
  /** Similarity weight of each completion; the evidence behind the estimate. */
  weights: number[];
}

/**
 * Weighted Aalen-Johansen estimate of completion times, conditional on completing. A stopped
 * execution is a competing end: it uses up survival but adds no duration. An open one leaves the
 * risk set without an event. At equal durations completions come first, then stops. Executions so
 * old or different that their weight is zero are left out.
 */
export function productLimit(
  rows: readonly number[],
  visible: readonly Row[],
  weights: Float64Array,
): ProductLimit {
  const sorted = rows
    .filter((id) => (weights[id] as number) > 0)
    .map((id) => {
      const row = visible[id] as Row;
      const kind = row.completed ? 0 : row.stopped ? 1 : 2;
      return { id, kind, duration: row.duration, weight: weights[id] as number };
    })
    .sort((a, b) => a.duration - b.duration || a.kind - b.kind || a.id - b.id);

  const atRisk = new Float64Array(sorted.length);
  let remaining = 0;
  for (let k = sorted.length - 1; k >= 0; k--) {
    remaining += (sorted[k] as (typeof sorted)[number]).weight;
    atRisk[k] = remaining;
  }

  const out: ProductLimit = { ids: [], durations: [], mass: [], tailMass: 1, weights: [] };
  let survival = 1;
  sorted.forEach(({ id, kind, duration, weight }, k) => {
    const hazard = kind < 2 ? weight / (atRisk[k] as number) : 0;
    if (kind === 0) {
      out.ids.push(id);
      out.durations.push(duration);
      out.mass.push(survival * hazard);
      out.weights.push(weight);
    }
    survival *= 1 - hazard;
  });
  const total = sum(out.mass) + survival;
  // `total <= 0`: every execution was stopped, so nothing is known about completion times.
  if (total <= 0) return out;
  out.mass = out.mass.map((m) => m / total);
  out.tailMass = survival / total;
  return out;
}

/** The estimate for executions that outlasted `elapsed`. */
export function condition(estimate: ProductLimit, elapsed: number): ProductLimit {
  const out: ProductLimit = { ids: [], durations: [], mass: [], tailMass: 0, weights: [] };
  estimate.durations.forEach((duration, k) => {
    if (!(duration > elapsed)) return;
    out.ids.push(estimate.ids[k] as number);
    out.durations.push(duration);
    out.mass.push(estimate.mass[k] as number);
    out.weights.push(estimate.weights[k] as number);
  });
  const total = sum(out.mass) + estimate.tailMass;
  if (total > 0) {
    out.mass = out.mass.map((m) => m / total);
    out.tailMass = estimate.tailMass / total;
  }
  return out;
}

/** Total active duration `T` given `T > elapsed`: one entry per completion, by duration. */
export interface Distribution {
  support: number[];
  /** Plotting positions; equal weights give `i / (n + 1)`. */
  positions: number[];
  elapsed: number;
  effectiveSampleSize: number;
}

/**
 * Pools cohort estimates, all given `T > elapsed`. Observations shared by nested cohorts are
 * merged, so the effective sample size counts each execution once.
 */
export function mix(
  components: readonly { share: number; estimate: ProductLimit }[],
  visible: readonly Row[],
  elapsed: number,
): Distribution {
  const merged = new Float64Array(visible.length);
  const present = new Uint8Array(visible.length);
  for (const { share, estimate } of components) {
    estimate.ids.forEach((id, k) => {
      merged[id] = (merged[id] as number) + share * (estimate.mass[k] as number);
      present[id] = 1;
    });
  }
  const ids: number[] = [];
  present.forEach((used, id) => used && ids.push(id));
  const n = effectiveSampleSize(ids.map((id) => merged[id] as number));

  const duration = (id: number) => (visible[id] as Row).duration;
  ids.sort((a, b) => duration(a) - duration(b) || a - b);
  let cumulative = 0;
  const positions = ids.map((id) => {
    const mass = merged[id] as number;
    cumulative += mass;
    return ((cumulative - mass / 2) * n + 0.5) / (n + 1);
  });
  return { support: ids.map(duration), positions, elapsed, effectiveSampleSize: n };
}

/** Quantile of `T - elapsed` in seconds; `null` outside supported history. */
export function remainingQuantile(
  d: Distribution,
  q: number,
  config: PredictorConfig,
): number | null {
  if (!isSupported(d, q)) return null;
  const raw = interpolate(q, d.positions, d.support) - d.elapsed;
  if (!isSupported(d, 0.5)) return raw;
  // The uncertainty floor widens around the median; it never narrows and never crosses it.
  const median = interpolate(0.5, d.positions, d.support) - d.elapsed;
  const n = Math.max(d.effectiveSampleSize, 1);
  const fromSample = config.smallSampleFloor / Math.sqrt(n);
  const sigma = fromSample > config.relativeFloor ? fromSample : config.relativeFloor;
  const z = Math.log(q / (1 - q)) / LOGISTIC;
  return q >= 0.5
    ? Math.max(raw, median + (median + d.elapsed) * Math.expm1(sigma * z))
    : Math.min(raw, median * Math.exp(sigma * z));
}

function isSupported({ positions }: Distribution, q: number): boolean {
  const first = positions[0];
  const last = positions[positions.length - 1];
  if (first === undefined || last === undefined) return false;
  return q >= first - EDGE && q <= last + EDGE && q > 0 && q < 1;
}
