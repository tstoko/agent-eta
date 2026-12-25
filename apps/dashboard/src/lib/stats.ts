/** How much a measured share says. */

/** Scored forecasts below which nothing is concluded; the server uses the same number. */
export const ENOUGH = 30;

/** 95% Wilson interval of a share. Valid for small numbers and for shares of 0 and 1. */
export function wilson(share: number, n: number): [number, number] {
  if (n <= 0) return [0, 1];
  const z = 1.96;
  const centre = share + (z * z) / (2 * n);
  const spread = z * Math.sqrt((share * (1 - share)) / n + (z * z) / (4 * n * n));
  const scale = 1 + (z * z) / n;
  return [Math.max(0, (centre - spread) / scale), Math.min(1, (centre + spread) / scale)];
}

export type Verdict = "too_few" | "consistent" | "too_low" | "too_high";

/** Whether a measured coverage can still be the nominal one. */
export function judge(share: number, nominal: number, n: number): Verdict {
  if (n < ENOUGH) return "too_few";
  const [low, high] = wilson(share, n);
  if (nominal < low) return "too_high";
  return nominal > high ? "too_low" : "consistent";
}

export const percent = (share: number): string => `${Math.round(share * 100)}%`;

/** Round values that cover a range, at most `most` of them. */
export function ticks(low: number, high: number, most: number, steps: readonly number[]): number[] {
  const step = steps.find((s) => (high - low) / s <= most) ?? steps.at(-1) ?? 1;
  const out: number[] = [];
  for (let at = Math.ceil(low / step) * step; at <= high; at += step) out.push(at);
  return out;
}

const SECOND = 1000;
const MINUTE = 60 * SECOND;
const HOUR = 60 * MINUTE;
export const TIME_STEPS: readonly number[] = [
  ...[1, 2, 5, 10, 15, 30].map((n) => n * SECOND),
  ...[1, 2, 5, 10, 15, 30].map((n) => n * MINUTE),
  ...[1, 2, 3, 6, 12, 24, 48, 168, 720].map((n) => n * HOUR),
];
