import { describe, expect, test } from "vitest";
import {
  applyEvents,
  rangeRecord,
  toObservation,
  verifiedDuration,
  type StoredForecast,
  type TaskRecord,
} from "../src/core/tasks.ts";
import { rawEvent, testId } from "./support.ts";

const T0 = Date.parse("2026-12-24T10:00:00Z");
const iso = (seconds: number): string => new Date(T0 + seconds * 1000).toISOString();

const started = rawEvent({ model_id: "Opus 5.6" });
const progress = rawEvent({
  event_id: testId("evt", 2),
  event_type: "task_progress",
  occurred_at: iso(60),
  sequence: 1,
  attributes: { ...started.attributes, page_visible_seconds: 40, conversation_turn: 3 },
});
const completed = rawEvent({
  event_id: testId("evt", 3),
  event_type: "task_completed",
  status: "completed",
  occurred_at: iso(90),
  sequence: 2,
});
const unknown = rawEvent({
  event_id: testId("evt", 3),
  event_type: "task_progress",
  status: "unknown",
  occurred_at: iso(60),
  sequence: 2,
  attributes: { ...started.attributes, end_reason: "ended_while_not_observed" },
});

const reduce = (...events: (typeof started)[]): TaskRecord => {
  const record = applyEvents(null, events);
  if (!record) throw new Error("no record");
  return record;
};

describe("applyEvents", () => {
  test("a finished task has a verified duration", () => {
    const record = reduce(started, progress, completed);
    expect(record).toMatchObject({ status: "completed", modelId: "Opus 5.6", turn: 3 });
    expect(verifiedDuration(record)).toBe(90);
  });

  test("delivery in parts or twice gives the same record", () => {
    const parts = applyEvents(applyEvents(null, [started, progress]), [progress, completed]);
    expect(parts).toEqual(reduce(completed, progress, started));
  });

  test("nothing changes a task that has ended", () => {
    const late = { ...progress, sequence: 9 };
    expect(applyEvents(reduce(started, completed), [late])).toEqual(reduce(started, completed));
  });

  test("an unknown ending has no duration", () => {
    const record = reduce(started, progress, unknown);
    expect(record.status).toBe("unknown");
    expect(record.endReason).toBe("ended_while_not_observed");
    expect(verifiedDuration(record)).toBeNull();
  });
});

describe("toObservation", () => {
  test("only a verified completion is one", () => {
    expect(toObservation(reduce(started, completed))).toMatchObject({
      outcome: "completed",
      durationSeconds: 90,
      group: started.run_id,
      stratum: "browser_observed",
      availableAt: T0 + 90_000,
    });
  });

  test("unknown and running tasks lasted at least until they were last seen", () => {
    for (const record of [reduce(started, progress, unknown), reduce(started, progress)]) {
      expect(toObservation(record)).toMatchObject({ outcome: "open", durationSeconds: 60 });
    }
  });

  test("a stopped task is a stop, not a short completion", () => {
    const cancelled = { ...completed, event_type: "task_cancelled", status: "cancelled" } as const;
    expect(toObservation(reduce(started, cancelled))).toMatchObject({ outcome: "stopped" });
  });

  test("without an observed start there is no duration to learn from", () => {
    const joined = { ...progress, sequence: 0 };
    const record = reduce(joined, completed);
    expect(record.status).toBe("completed");
    expect(toObservation(record)).toBeNull();
  });
});

describe("rangeRecord", () => {
  const forecast = (p20: number | null, p80: number | null): StoredForecast => ({
    asOf: T0,
    elapsedSeconds: 0,
    p20,
    p50: 80,
    p80,
    nCompleted: 6,
    nGroups: 2,
    effectiveSampleSize: 6,
    method: "m",
    predictorVersion: "0",
  });
  test("counts complete ranges of finished tasks only", () => {
    const done = reduce(started, completed);
    expect(
      rangeRecord([
        { ...done, firstForecast: forecast(60, 100) },
        { ...done, firstForecast: forecast(10, 20) },
        { ...done, firstForecast: forecast(null, 100) },
        { ...done, firstForecast: null },
        { ...reduce(started, unknown), firstForecast: forecast(60, 100) },
      ]),
    ).toEqual({ inside: 1, total: 2 });
  });
});
