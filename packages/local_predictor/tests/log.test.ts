/** Logarithms decide ties between neighbour models, so they are rounded as the C library does. */

import { expect, test } from "vitest";
import { log, log1p } from "../src/log.ts";

// Expected values computed to 50 digits with Python's `decimal`, then rounded to a double. Each
// of the first four of either list is one where Node 26's own `Math.log` or `Math.log1p` differs.
test.each([
  [1.232, 0.208638865111328],
  [3.116, 1.136550128008502],
  [7.205, 1.9747752294514853],
  [36.377, 3.593936706798026],
  [20.99, 3.0440461338325417],
  [1, 0],
])("log(%f) is correctly rounded", (x, expected) => {
  expect(log(x)).toBe(expected);
});

test.each([
  [7196537, 15.789110635015534],
  [2579183, 14.76298362780126],
  [5585640, 15.535709755609608],
  [2766625, 14.833139085195507],
  [1, 0.6931471805599453],
  [1e-20, 1e-20],
  // Where 1 + x loses most of x.
  [1.5456656554899105e-16, 1.5456656554899105e-16],
  [2.5889694780656354e-15, 2.5889694780656322e-15],
  [3.8405743922232775e-16, 3.840574392223277e-16],
])("log1p(%f) is correctly rounded", (x, expected) => {
  expect(log1p(x)).toBe(expected);
});

test("the ends of the range", () => {
  expect([log(0), log(Infinity), log(-1), log(Number.NaN)]).toEqual([
    -Infinity,
    Infinity,
    Number.NaN,
    Number.NaN,
  ]);
  expect([log1p(-1), log1p(Infinity), log1p(Number.NaN)]).toEqual([
    -Infinity,
    Infinity,
    Number.NaN,
  ]);
  expect(Object.is(log1p(0), 0)).toBe(true);
  expect(Object.is(log1p(-0), -0)).toBe(true);
  expect(log(Number.MIN_VALUE)).toBe(-744.4400719213812);
  expect(log(Number.MAX_VALUE)).toBe(709.782712893384);
  expect(log1p(Number.MAX_VALUE)).toBe(709.782712893384);
});
