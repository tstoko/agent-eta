/**
 * Correctly rounded natural logarithms.
 *
 * The algorithm orders neighbour models by distances between medians of logarithms, and two models
 * can be exactly as close in real arithmetic. The last bit then picks the neighbour. JavaScript
 * engines may round `Math.log` either way (Node misses the nearest double in about 1% of calls),
 * while the C libraries behind the Python engine almost never do. So the logarithm is computed
 * here with twice the precision of a double and rounded once, which also gives the same result in
 * every browser. That costs far more than `Math.log`, so only the neighbour ranking uses it.
 */

/** A number held as the unevaluated sum of two doubles. */
type Double2 = readonly [high: number, low: number];

/** `high + low` as a normalised pair; needs `|high| >= |low|`. */
function normalise(high: number, low: number): Double2 {
  const sum = high + low;
  return [sum, low - (sum - high)];
}

function exactSum(a: number, b: number): Double2 {
  const sum = a + b;
  const virtual = sum - a;
  return [sum, a - (sum - virtual) + (b - virtual)];
}

/** Two halves of at most 26 bits, whose products are exact. */
function split(x: number): Double2 {
  const scaled = 134_217_729 * x; // 2^27 + 1
  const high = scaled - (scaled - x);
  return [high, x - high];
}

function exactProduct(a: number, b: number): Double2 {
  const product = a * b;
  const [ah, al] = split(a);
  const [bh, bl] = split(b);
  return [product, ah * bh - product + ah * bl + al * bh + al * bl];
}

function add(a: Double2, b: Double2): Double2 {
  const [high, low] = exactSum(a[0], b[0]);
  return normalise(high, low + a[1] + b[1]);
}

function multiply(a: Double2, b: Double2): Double2 {
  const [high, low] = exactProduct(a[0], b[0]);
  return normalise(high, low + a[0] * b[1] + a[1] * b[0]);
}

function divide(a: Double2, b: Double2): Double2 {
  const first = a[0] / b[0];
  const rest = add(a, multiply([-first, 0], b));
  const second = rest[0] / b[0];
  const last = add(rest, multiply([-second, 0], b));
  return add(normalise(first, second), [last[0] / b[0], 0]);
}

const LN2: Double2 = [0.6931471805599453, 2.3190468138462996e-17];
/** 1, 1/3, 1/5 and so on: the leading terms of the series of `atanh(s) / s` in `s^2`. */
const LEADING: readonly Double2[] = Array.from({ length: 7 }, (_, n) =>
  divide([1, 0], [2 * n + 1, 0]),
);
/** The terms after those. Each is below 1e-11 of the sum, so one double holds it well enough. */
const FOLLOWING: readonly number[] = Array.from({ length: 11 }, (_, n) => 1 / (2 * n + 15));

/** `ln(x)` of a positive finite double, to twice double precision. */
function preciseLog(x: number): Double2 {
  // x = m * 2^k with m near 1. Two halves, because 2^k alone can leave the range of a double.
  const k = Math.round(Math.log2(x));
  const half = Math.trunc(k / 2);
  const m = x / 2 ** half / 2 ** (k - half);
  // ln(m) = 2 atanh(s) with s = (m - 1) / (m + 1), and |s| < 0.18.
  const s = divide([m - 1, 0], exactSum(m, 1));
  const square = multiply(s, s);
  const tail = FOLLOWING.reduceRight((total, term) => total * square[0] + term);
  const series = LEADING.reduceRight<Double2>(
    (total, term) => add(multiply(total, square), term),
    [tail, 0],
  );
  const [high, low] = multiply(s, series);
  return add(multiply([k, 0], LN2), [2 * high, 2 * low]);
}

export function log(x: number): number {
  if (!(x > 0) || x === Infinity) return Math.log(x);
  const [high, low] = preciseLog(x);
  return high + low;
}

export function log1p(x: number): number {
  // The built-in already has the exact answers for these, including the sign of zero.
  if (!(x > -1) || x === Infinity || x === 0) return Math.log1p(x);
  // ln(1 + x) - ln(x) is below 1e-18 here, and dividing by numbers near the maximum overflows.
  if (x > 2 ** 60) return log(x);
  const [u, lost] = exactSum(1, x);
  // ln(u + lost) = ln(u) + c - c^2 / 2, where c = lost / u is below 2^-52.
  const c = divide([lost, 0], [u, 0]);
  const [high, low] = add(preciseLog(u), add(c, [(-c[0] * c[0]) / 2, 0]));
  return high + low;
}
