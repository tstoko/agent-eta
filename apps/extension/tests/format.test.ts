import { expect, test } from "vitest";
import { formatAtLeast, formatClock, formatDuration, formatRange } from "../src/core/format.ts";

test.each([
  [0, "0s"],
  [59.9, "59s"],
  [723, "12m 03s"],
  [3840, "1h 04m"],
])("%d seconds is %s", (seconds, text) => expect(formatDuration(seconds)).toBe(text));

test.each([
  [365, 655, "6–11 min"],
  [12, 48, "10–50 sec"],
  [40, 100, "40 sec–2 min"],
  [3.2, 3.9, "3–4 sec"],
  [600, 7300, "10 min–2.5 h"],
  [0.2, 0.4, "1 sec"],
  [56, 59, "55 sec–1 min"],
  [70, 100, "1–2 min"],
])("%d to %d seconds is %s", (low, high, text) => expect(formatRange(low, high)).toBe(text));

test("a lower bound is never rounded up", () => expect(formatAtLeast(119)).toBe("1 min"));

test("clock times use the given zone", () => {
  const at = Date.parse("2026-12-24T23:05:09Z");
  expect(formatClock(at, true, "Europe/Berlin")).toBe("00:05:09");
});
