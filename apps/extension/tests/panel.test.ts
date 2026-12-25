import { describe, expect, test } from "vitest";
import type { DetectorView, TaskView } from "../src/core/detector.ts";
import {
  RANGE_DEFINITION,
  panelView,
  type ForecastReply,
  type PanelInput,
  type PanelView,
} from "../src/core/panel.ts";
import type { StoredForecast } from "../src/core/tasks.ts";

const T0 = Date.parse("2026-12-24T14:20:00Z");

const task = (change: Partial<TaskView> = {}): TaskView => ({
  taskId: "task",
  startedAt: T0 - 240_000,
  firstSeenAt: T0 - 240_000,
  endedAt: null,
  outcome: null,
  endReason: null,
  lastObservedAt: T0,
  visibleSeconds: 240,
  interrupted: null,
  quietSince: T0,
  modelId: null,
  turn: 1,
  ...change,
});
const running = (change: Partial<TaskView> = {}): DetectorView => ({
  phase: "running",
  runId: "run",
  passive: false,
  task: task(change),
});
const ended = (change: Partial<TaskView>): DetectorView => ({
  ...running({ endedAt: T0, outcome: "completed", ...change }),
  phase: "ended",
});
const forecast = (change: Partial<StoredForecast> = {}): StoredForecast => ({
  asOf: T0,
  elapsedSeconds: 240,
  p20: 365,
  p50: 500,
  p80: 655,
  nCompleted: 24,
  nGroups: 6,
  effectiveSampleSize: 20,
  method: "similarity_survival_v1",
  predictorVersion: "0.2.0",
  ...change,
});
const given = (change?: Partial<StoredForecast>): ForecastReply => ({
  kind: "forecast",
  forecast: forecast(change),
});
function show(change: Partial<PanelInput>): PanelView {
  const view = panelView({
    now: T0,
    siteLabel: "Claude",
    verifiedOnLiveSite: false,
    health: { status: "ok", missing: [] },
    detector: running(),
    forecast: null,
    firstForecast: null,
    unrecognisedSince: null,
    timeZone: "UTC",
    ...change,
  });
  if (!view) throw new Error("nothing shown");
  return view;
}
const textOf = (view: PanelView): string => JSON.stringify(view);

describe("while a response is running", () => {
  test("before a forecast: elapsed time only", () => {
    expect(show({})).toMatchObject({ headline: "Measuring activity…", elapsed: "4m 00s" });
  });

  test("a forecast shows range, finish, evidence, definition and source", () => {
    const view = show({ forecast: given() });
    expect(view.headline).toBe("Likely 6–11 min remaining");
    expect(view.lines).toContain("Estimated finish 14:26–14:30");
    expect(view.notes).toContain(
      "Browser-observed · Based on 24 comparable responses in 6 conversations",
    );
    expect(view.notes).toContain(RANGE_DEFINITION);
    expect(view.notes).toContain("Updated 14:20:00");
  });

  test("little history is called an early estimate", () => {
    expect(show({ forecast: given({ nCompleted: 6 }) }).lines).toContain(
      "Early estimate (low confidence)",
    );
  });

  test("a missing side of the range is not filled in", () => {
    expect(show({ forecast: given({ p80: null }) }).headline).toBe(
      "Likely more than 6 min remaining",
    );
    expect(show({ forecast: given({ p80: null }) }).lines.join()).not.toContain("finish");
  });

  test("without history it says so and how much is missing", () => {
    const view = show({
      forecast: { kind: "none", reason: "insufficient_history", completed: 1 },
    });
    expect(view.headline).toBe("Not enough comparable data yet");
    expect(view.lines[0]).toContain("1 response timed so far");
    expect(view.elapsed).toBe("4m 00s");
  });

  test("longer than all history is not called a lack of data", () => {
    const view = show({ forecast: { kind: "none", reason: "outlasted_history", completed: 9 } });
    expect(view.headline).toBe("No estimate for this response");
    expect(view.lines[0]).toContain("longer than");
  });

  test("silence is described without a diagnosis", () => {
    const view = show({
      forecast: given(),
      detector: running({ quietSince: T0 - 8 * 60_000 - 5000 }),
    });
    expect(view.headline).toBe("No observable progress for 8 min; may be waiting or stalled");
    expect(view.lines[0]).toBe("Likely 6–11 min remaining");
  });

  test.each([
    ["an unobserved start", { startedAt: null }, "at least 4m 00s"],
    ["sleep", { interrupted: "observation_gap" as const }, "4m 00s"],
  ])("%s means no estimate, even if one arrives", (_name, change, elapsed) => {
    const view = show({ detector: running(change), forecast: given() });
    expect(view.elapsed).toBe(elapsed);
    expect(textOf(view)).not.toMatch(/Likely|finish 1/);
  });
});

describe("after a response", () => {
  test("finished, with the estimate given before", () => {
    const view = show({
      detector: ended({ startedAt: T0 - 723_000, visibleSeconds: 60 }),
      firstForecast: forecast({ elapsedSeconds: 0 }),
    });
    expect(view.headline).toBe("Finished in 12m 03s");
    expect(view.lines).toContain("Estimate after 0s: likely 6–11 min remaining");
    expect(view.lines).toContain("Page visible for 1m 00s of it");
  });

  test.each([
    ["cancelled", "Stopped after 4m 00s"],
    ["failed", "Ended with an error after 4m 00s"],
  ] as const)("%s", (outcome, headline) => {
    expect(show({ detector: ended({ outcome }) }).headline).toBe(headline);
  });

  test("an unverified end claims neither a finish nor a duration", () => {
    const view = show({
      detector: ended({ outcome: "unknown", endReason: "ended_while_not_observed" }),
      firstForecast: forecast(),
    });
    expect(view.headline).toBe("Finish time not verified");
    expect(textOf(view)).not.toMatch(/Finished|4m/);
  });
});

test("nothing is shown on an idle page", () => {
  expect(
    panelView({
      now: T0,
      siteLabel: "Claude",
      verifiedOnLiveSite: true,
      health: { status: "ok", missing: [] },
      detector: { phase: "idle", runId: "run", passive: false, task: null },
      forecast: null,
      firstForecast: null,
      unrecognisedSince: null,
    }),
  ).toBeNull();
});

test("a broken adapter shows a timer and a warning, never an estimate or a finish", () => {
  const view = show({
    health: { status: "broken", missing: ["composer", "stop_control"] },
    detector: ended({}),
    forecast: given(),
    firstForecast: forecast(),
    unrecognisedSince: T0 - 42_000,
  });
  expect(view).toMatchObject({ tone: "warning", elapsed: "42s" });
  expect(view.notes[0]).toBe("Not found: composer, stop control");
  expect(textOf(view)).not.toMatch(/Likely|Finished|Based on/);
});

test("the live site status is stated until it is verified", () => {
  const note = "Claude detection is not verified on the live site";
  expect(show({}).notes).toContain(note);
  expect(show({ verifiedOnLiveSite: true }).notes).not.toContain(note);
});

test("the announcement does not change with the running time", () => {
  const later = { now: T0 + 5000, forecast: given({ asOf: T0 + 5000, p20: 300 }) };
  expect(show(later).announcement).toBe(show({ forecast: given() }).announcement);
});
