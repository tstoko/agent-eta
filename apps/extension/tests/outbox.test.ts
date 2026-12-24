import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Outbox } from "../src/content/outbox.ts";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

test("messages arrive one after the other, in order, despite failures", async () => {
  const arrived: number[] = [];
  let failures = 2;
  const box = new Outbox<number>(async (n) => {
    if (n === 1 && failures > 0) {
      failures -= 1;
      throw new Error("worker is starting");
    }
    arrived.push(n);
  });
  for (const n of [1, 2, 3]) box.push(n);
  await vi.advanceTimersByTimeAsync(10_000);
  await box.settled();
  expect(arrived).toEqual([1, 2, 3]);
});

test("a message that never succeeds does not hold up the rest", async () => {
  const arrived: number[] = [];
  const box = new Outbox<number>(async (n) => {
    if (n === 1) throw new Error("no");
    arrived.push(n);
  });
  box.push(1);
  box.push(2);
  await vi.advanceTimersByTimeAsync(200_000);
  expect(arrived).toEqual([2]);
});

test("a closing page hands over everything at once", () => {
  const arrived: number[] = [];
  const box = new Outbox<number>((n) => {
    arrived.push(n);
    return new Promise(() => undefined);
  });
  for (const n of [1, 2, 3]) box.push(n);
  expect(arrived).toEqual([1]);
  box.hurry();
  // The first may not have arrived yet; repeating it is harmless.
  expect(arrived).toEqual([1, 1, 2, 3]);
});
