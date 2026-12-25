/**
 * The arithmetic of the Python engine, reproduced where JavaScript would differ. Summation order
 * matters because thresholds compare sums, and string order decides ties.
 */

/** Orders strings by code point, as Python does. `<` orders by UTF-16 code unit instead. */
export function compareStrings(a: string, b: string): number {
  const length = Math.min(a.length, b.length);
  for (let i = 0; i < length; i++) {
    if (a.charCodeAt(i) !== b.charCodeAt(i)) {
      return (a.codePointAt(i) ?? 0) - (b.codePointAt(i) ?? 0);
    }
  }
  return a.length - b.length;
}

/** `numpy.sum`: pairwise summation in blocks of at most 128, unrolled by eight. */
export function sum(values: ArrayLike<number>, start = 0, count = values.length): number {
  const at = (i: number) => values[start + i] as number;
  if (count < 8) {
    let total = 0;
    for (let i = 0; i < count; i++) total += at(i);
    return total;
  }
  if (count > 128) {
    const half = Math.floor(count / 2) - (Math.floor(count / 2) % 8);
    return sum(values, start, half) + sum(values, start + half, count - half);
  }
  let r0 = at(0);
  let r1 = at(1);
  let r2 = at(2);
  let r3 = at(3);
  let r4 = at(4);
  let r5 = at(5);
  let r6 = at(6);
  let r7 = at(7);
  let i = 8;
  for (; i < count - (count % 8); i += 8) {
    r0 += at(i);
    r1 += at(i + 1);
    r2 += at(i + 2);
    r3 += at(i + 3);
    r4 += at(i + 4);
    r5 += at(i + 5);
    r6 += at(i + 6);
    r7 += at(i + 7);
  }
  let total = r0 + r1 + (r2 + r3) + (r4 + r5 + (r6 + r7));
  for (; i < count; i++) total += at(i);
  return total;
}

/** Python's `sum` of floats (3.12 and later): Neumaier's compensated summation. */
export function compensatedSum(values: readonly number[]): number {
  let total = 0;
  let lost = 0;
  for (const x of values) {
    const next = total + x;
    lost += Math.abs(total) >= Math.abs(x) ? total - next + x : x - next + total;
    total = next;
  }
  return lost !== 0 && Number.isFinite(lost) ? total + lost : total;
}

/** Middle value, or the mean of the two middle values. `values` must not be empty. */
export function median(values: readonly number[]): number {
  const sorted = Float64Array.from(values).sort();
  const upper = sorted.length >> 1;
  const high = sorted[upper] as number;
  return sorted.length % 2 === 1 ? high : ((sorted[upper - 1] as number) + high) / 2;
}

/** Population standard deviation; 0 for no values. */
export function standardDeviation(values: readonly number[]): number {
  if (values.length === 0) return 0;
  const mean = sum(values) / values.length;
  return Math.sqrt(sum(values.map((v) => (v - mean) * (v - mean))) / values.length);
}

/** `numpy.interp` at one point: linear between `(xs, ys)`, clamped at both ends. */
export function interpolate(x: number, xs: ArrayLike<number>, ys: ArrayLike<number>): number {
  const last = xs.length - 1;
  if (Number.isNaN(x)) return x;
  if (x > (xs[last] as number)) return ys[last] as number;
  if (x < (xs[0] as number)) return ys[0] as number;
  // The last position not above `x`.
  let low = 0;
  let high = xs.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((xs[middle] as number) <= x) low = middle + 1;
    else high = middle;
  }
  const j = low - 1;
  const x0 = xs[j] as number;
  const y0 = ys[j] as number;
  if (j === last || x0 === x) return y0;
  const slope = ((ys[j + 1] as number) - y0) / ((xs[j + 1] as number) - x0);
  return slope * (x - x0) + y0;
}

/** `log1p` of a non-negative magnitude; NaN when it is unknown or unusable. */
export function logMagnitude(value: unknown, logarithm = Math.log1p): number {
  if (value === null || value === undefined) return NaN;
  if (typeof value !== "number") throw new TypeError("a numeric feature must be a number");
  return Number.isFinite(value) && value >= 0 ? logarithm(value) : NaN;
}
