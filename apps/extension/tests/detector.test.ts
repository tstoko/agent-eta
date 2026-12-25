import { beforeEach, describe, expect, test } from "vitest";
import {
  LifecycleDetector,
  type Effect,
  type PageReading,
  type ResumableTask,
} from "../src/core/detector.ts";
import type { CanonicalEvent } from "../src/core/events.ts";
import { idFactory, testId } from "./support.ts";

const T0 = Date.parse("2026-12-24T10:00:00Z");
const RUN = testId("run", 900);

/** Drives the detector with a clock the test controls. */
class Lab {
  now = 0;
  slept = 0;
  effects: Effect[] = [];
  reading: PageReading = {
    ready: true,
    inProgress: false,
    finishMarker: true,
    errors: 0,
    turn: 1,
    answers: 1,
    modelLabel: null,
    broken: false,
  };
  readonly detector = new LifecycleDetector({
    site: "chatgpt",
    adapterVersion: "0.1.0",
    extensionVersion: "0.1.0",
    newId: idFactory(),
  });

  constructor(openTask: ResumableTask | null = null, passive = false) {
    this.enter(openTask, passive);
  }
  get instant() {
    return { at: T0 + this.now + this.slept, mono: this.now };
  }
  private take(effects: Effect[]): void {
    this.effects.push(...effects);
  }
  enter(openTask: ResumableTask | null = null, passive = false, runId = RUN): void {
    this.take(
      this.detector.handle({
        kind: "enter",
        ...this.instant,
        runId,
        openTask,
        passive,
        visible: true,
      }),
    );
  }
  signal(kind: "submit" | "stop" | "escape"): void {
    this.take(this.detector.handle({ kind, ...this.instant }));
  }
  leave(reason: "navigated_away" | "page_closed"): void {
    this.take(this.detector.handle({ kind: "leave", ...this.instant, reason }));
  }
  visible(visible: boolean): void {
    this.take(this.detector.handle({ kind: "visibility", ...this.instant, visible }));
  }
  page(change: Partial<PageReading> = {}, activity = true): void {
    this.reading = { ...this.reading, ...change };
    this.take(
      this.detector.handle({ kind: "page", ...this.instant, reading: this.reading, activity }),
    );
  }
  /** Time passes with the page looked at every second, as the content script does. */
  run(seconds: number, activity = false): void {
    for (let i = 0; i < seconds; i += 1) {
      this.now += 1000;
      this.page({}, activity);
    }
  }
  /** Time passes without anything being looked at. */
  skip(ms: number): void {
    this.now += ms;
  }
  submitAndStart(): void {
    this.run(5);
    this.signal("submit");
    this.skip(300);
    this.page({ inProgress: true, finishMarker: false, turn: this.reading.turn + 1 });
  }
  finish(): void {
    this.page({ inProgress: false, finishMarker: true, answers: this.reading.answers + 1 });
    this.run(2);
  }
  get events(): CanonicalEvent[] {
    return this.effects.flatMap((effect) => (effect.kind === "event" ? [effect.event] : []));
  }
  get types(): string[] {
    return this.events.map((event) => `${event.event_type}:${event.status}`);
  }
  get last(): CanonicalEvent {
    const event = this.events.at(-1);
    if (!event) throw new Error("no event");
    return event;
  }
  /** Seconds since the start of the test. */
  at(event: CanonicalEvent): number {
    return (Date.parse(event.occurred_at) - T0) / 1000;
  }
}

let lab: Lab;
beforeEach(() => {
  lab = new Lab();
});

describe("a normal answer", () => {
  test("starts when the user submits and finishes when the page shows it finished", () => {
    lab.submitAndStart();
    lab.run(20, true);
    lab.finish();
    expect(lab.types).toEqual(["task_started:running", "task_completed:completed"]);
    const [start, end] = lab.events as [CanonicalEvent, CanonicalEvent];
    expect(lab.at(start)).toBe(5);
    expect(lab.at(end)).toBe(25.3);
    expect(start.attributes.start_basis).toBe("user_gesture");
    expect(start.run_id).toBe(RUN);
    expect(end.task_id).toBe(start.task_id);
    expect(end.sequence).toBeGreaterThan(start.sequence);
  });

  test("a submission counts only once the page confirms it", () => {
    lab.run(5);
    lab.signal("submit");
    lab.run(20);
    expect(lab.events).toEqual([]);
    expect(lab.detector.view().phase).toBe("idle");
  });

  test("the start is the latest gesture, not an earlier one that did nothing", () => {
    lab.run(5);
    lab.signal("submit");
    lab.run(4);
    lab.signal("submit");
    lab.page({ inProgress: true, turn: 2 });
    expect(lab.at(lab.last)).toBe(9);
  });

  test("a press that only opened a menu does not date the start", () => {
    lab.run(5);
    lab.signal("submit");
    lab.run(5);
    lab.page({ inProgress: true, finishMarker: false });
    expect(lab.at(lab.last)).toBe(10);
    expect(lab.last.attributes.start_basis).toBe("observed_transition");
  });

  test("an answer that is over before it was seen in progress still counts", () => {
    lab.run(5);
    lab.signal("submit");
    lab.skip(400);
    lab.page({ turn: 2, answers: 2, finishMarker: true });
    lab.run(3);
    expect(lab.types).toEqual(["task_started:running", "task_completed:completed"]);
    expect(lab.at(lab.last)).toBe(5.4);
  });

  test("a short pause of the in-progress sign does not end the answer", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.page({ inProgress: false });
    lab.run(1);
    lab.page({ inProgress: true });
    lab.run(5, true);
    lab.finish();
    expect(lab.types).toEqual(["task_started:running", "task_completed:completed"]);
    expect(lab.at(lab.last)).toBe(16.3);
  });

  test("regeneration without a new request is a new task", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.finish();
    lab.run(5);
    lab.signal("submit");
    lab.page({ inProgress: true, finishMarker: false, answers: 1 });
    lab.run(3, true);
    lab.finish();
    expect(lab.types).toEqual([
      "task_started:running",
      "task_completed:completed",
      "task_started:running",
      "task_completed:completed",
    ]);
    expect(new Set(lab.events.map((event) => event.task_id)).size).toBe(2);
  });

  test("the visible model label at the start is recorded, and a later one is not", () => {
    lab.page({ modelLabel: "ChatGPT 5.2" });
    lab.submitAndStart();
    lab.page({ modelLabel: "ChatGPT 5.2 Thinking" });
    lab.finish();
    expect(lab.events.map((event) => event.model_id)).toEqual(["ChatGPT 5.2", "ChatGPT 5.2"]);
    expect(lab.last.attributes.model_id_basis).toBe("visible_label");
  });

  test("no visible label means the model is unknown", () => {
    lab.submitAndStart();
    expect(lab.last.model_id).toBeNull();
    expect(lab.last.attributes).not.toHaveProperty("model_id_basis");
  });

  test("progress is reported at most once a minute", () => {
    lab.submitAndStart();
    lab.run(200, true);
    expect(lab.types.filter((type) => type === "task_progress:running")).toHaveLength(3);
  });

  test("without activity no progress is claimed", () => {
    lab.submitAndStart();
    lab.run(200, false);
    expect(lab.types).toEqual(["task_started:running"]);
  });
});

describe("endings that are not a success", () => {
  test("stopped by the user", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.signal("stop");
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_cancelled:cancelled");
  });

  test("an old press of stop that had no effect does not cancel a later finish", () => {
    lab.submitAndStart();
    lab.signal("stop");
    lab.run(30, true);
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_completed:completed");
  });

  test("an error shown by the page", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.page({ inProgress: false, finishMarker: false, errors: 1 });
    lab.run(2);
    expect(lab.types.at(-1)).toBe("task_failed:failed");
  });

  test("a second error after a retry counts, although the number of errors is the same", () => {
    lab.page({ errors: 1, finishMarker: false });
    lab.run(5);
    lab.signal("submit");
    lab.page({ inProgress: true, errors: 0 });
    lab.run(5, true);
    lab.page({ inProgress: false, errors: 1 });
    lab.run(2);
    expect(lab.types.at(-1)).toBe("task_failed:failed");
  });

  test("an error next to a finished answer proves neither", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.page({ inProgress: false, finishMarker: true, answers: 2, errors: 1 });
    lab.run(12);
    expect(lab.last.attributes.end_reason).toBe("no_finish_evidence");
  });

  test("an error that was already there does not fail the next answer", () => {
    lab.page({ errors: 1 });
    lab.submitAndStart();
    lab.run(5, true);
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_completed:completed");
  });

  test("Escape just before the end could have stopped it", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.signal("escape");
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_progress:unknown");
    expect(lab.last.attributes.end_reason).toBe("possibly_stopped");
  });

  test("without evidence of a finish the end stays unknown", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.page({ inProgress: false, finishMarker: false });
    lab.run(15);
    expect(lab.types.at(-1)).toBe("task_progress:unknown");
    expect(lab.last.attributes.end_reason).toBe("no_finish_evidence");
    expect(lab.at(lab.last)).toBeLessThanOrEqual(10.3);
  });

  test("a confirmed request whose answer is never seen in progress reports the missing signal", () => {
    lab.run(5);
    lab.signal("submit");
    lab.page({ turn: 2, finishMarker: false });
    lab.run(40, true);
    expect(lab.last.attributes.end_reason).toBe("no_progress_signal");
    expect(lab.effects).toContainEqual({ kind: "progress_signal_missing" });
  });

  test("a page that stops being recognisable never yields a finish", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.page({ broken: true, inProgress: false, finishMarker: true });
    lab.run(20);
    expect(lab.types.at(-1)).toBe("task_progress:unknown");
    expect(lab.last.attributes.end_reason).toBe("page_not_recognised");
  });

  test("a new request while one is running ends the first as unknown", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.signal("submit");
    lab.page({ turn: 3 });
    expect(lab.types).toEqual([
      "task_started:running",
      "task_progress:unknown",
      "task_started:running",
    ]);
    expect(lab.events[1]?.attributes.end_reason).toBe("superseded");
  });

  test("a different conversation under the same address ends it as unknown", () => {
    lab.submitAndStart();
    lab.run(10, true);
    lab.page({ turn: 7, inProgress: false, finishMarker: true, answers: 7 });
    lab.run(5);
    expect(lab.last.attributes.end_reason).toBe("conversation_changed");
  });
});

describe("what was not observed", () => {
  test("an answer already in progress has no start and no duration", () => {
    lab.page({ inProgress: true, finishMarker: false });
    lab.run(10, true);
    lab.finish();
    expect(lab.types).toEqual(["task_progress:running", "task_completed:completed"]);
    expect(lab.events[0]?.attributes.start_basis).toBe("not_observed");
    expect(lab.detector.view().task?.startedAt).toBeNull();
  });

  test("a watched idle page that starts by itself has a start", () => {
    lab.run(10);
    lab.page({ inProgress: true, finishMarker: false });
    expect(lab.last.event_type).toBe("task_started");
    expect(lab.last.attributes.start_basis).toBe("observed_transition");
  });

  test("a page that is still loading is not read as an ending", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.page({ ready: false, inProgress: false, finishMarker: false, turn: 0, answers: 0 });
    lab.run(3);
    lab.page({ ready: true, inProgress: true, turn: 2, answers: 1 });
    lab.run(3, true);
    lab.finish();
    expect(lab.types).toEqual(["task_started:running", "task_completed:completed"]);
  });

  test.each([
    ["the machine slept", (l: Lab) => (l.slept += 3_600_000), "observation_gap"],
    ["the tab was frozen", (l: Lab) => l.skip(300_000), "observation_gap"],
    ["the clock was set back", (l: Lab) => (l.slept -= 60_000), "clock_changed"],
  ])("%s: no duration, even though the finish is seen", (_name, interrupt, reason) => {
    lab.submitAndStart();
    lab.run(10, true);
    interrupt(lab);
    lab.run(5, true);
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_progress:unknown");
    expect(lab.last.attributes.end_reason).toBe(reason);
    expect(lab.at(lab.last)).toBeLessThanOrEqual(15.3);
  });

  test("timers of a hidden tab may be a minute apart without this being a gap", () => {
    lab.submitAndStart();
    lab.visible(false);
    for (let i = 0; i < 4; i += 1) {
      lab.skip(60_000);
      lab.page({}, true);
    }
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_completed:completed");
  });

  test("a finish that was seen while hidden counts", () => {
    lab.submitAndStart();
    lab.visible(false);
    lab.run(30, false);
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_completed:completed");
    expect(lab.at(lab.last)).toBe(35.3);
  });

  test("a finish that only appears when the tab is shown again has no known time", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.visible(false);
    lab.run(60, false);
    lab.visible(true);
    lab.page({}, false);
    lab.skip(200);
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_progress:unknown");
    expect(lab.last.attributes.end_reason).toBe("finish_time_not_verified");
    expect(lab.at(lab.last)).toBe(10.3);
  });

  test("a glance at another tab does not cost the finish", () => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.visible(false);
    lab.run(3, false);
    lab.visible(true);
    lab.skip(200);
    lab.finish();
    expect(lab.types.at(-1)).toBe("task_completed:completed");
  });
});

describe("leaving and coming back", () => {
  const open: ResumableTask = {
    taskId: testId("task", 700),
    startedAt: T0 - 120_000,
    turn: 1,
    modelId: "Opus 5.6",
    lastSequence: 4,
    lastObservedAt: T0 - 60_000,
    visibleSeconds: 30,
    interrupted: null,
  };

  test.each(["navigated_away", "page_closed"] as const)("%s leaves the task open", (reason) => {
    lab.submitAndStart();
    lab.run(5, true);
    lab.leave(reason);
    expect(lab.types).toEqual(["task_started:running"]);
    expect(lab.effects.at(-1)).toMatchObject({
      kind: "detached",
      reason,
      lastObservedAt: T0 + 10_300,
    });
    expect(lab.detector.view().phase).toBe("idle");
  });

  test("a task that is still in progress is resumed and can finish", () => {
    lab = new Lab(open);
    lab.page({ inProgress: true, finishMarker: false });
    lab.run(30, true);
    lab.finish();
    expect(lab.last.event_type).toBe("task_completed");
    expect(lab.last.task_id).toBe(open.taskId);
    expect(lab.last.sequence).toBeGreaterThan(4);
    expect(lab.last.model_id).toBe("Opus 5.6");
    expect(lab.detector.view().task?.startedAt).toBe(open.startedAt);
  });

  test("a task that ended meanwhile is unknown from the last observation on", () => {
    lab = new Lab(open);
    lab.run(12);
    expect(lab.types).toEqual(["task_progress:unknown"]);
    expect(lab.last.attributes.end_reason).toBe("ended_while_not_observed");
    expect(lab.at(lab.last)).toBe(-60);
  });

  test("nothing is concluded while the conversation is loading", () => {
    lab = new Lab(open);
    lab.page({ turn: 0, answers: 0, finishMarker: false });
    lab.run(12);
    expect(lab.events).toEqual([]);
    expect(lab.detector.view().phase).toBe("resuming");
  });

  test("a later request in the conversation closes the old task", () => {
    lab = new Lab(open);
    lab.page({ turn: 4, inProgress: true, finishMarker: false });
    lab.run(2, true);
    expect(lab.types[0]).toBe("task_progress:unknown");
    expect(lab.events[0]?.attributes.end_reason).toBe("superseded");
    expect(lab.events[1]?.task_id).not.toBe(open.taskId);
  });

  test("a request sent right after coming back has a start", () => {
    lab = new Lab(open);
    lab.run(2);
    lab.signal("submit");
    lab.skip(200);
    lab.page({ turn: 2, inProgress: true, finishMarker: false });
    expect(lab.types).toEqual(["task_progress:unknown", "task_started:running"]);
    expect(lab.at(lab.last)).toBe(2);
  });

  test("an interruption is remembered across a return", () => {
    lab = new Lab({ ...open, interrupted: "observation_gap" });
    lab.page({ inProgress: true, finishMarker: false });
    lab.run(30, true);
    lab.finish();
    expect(lab.last.attributes.end_reason).toBe("observation_gap");
  });

  test("sleep while another conversation was open also counts", () => {
    lab.submitAndStart();
    const startedAt = lab.instant.at;
    lab.leave("navigated_away");
    lab.enter(null, false, testId("run", 901));
    lab.run(5);
    lab.slept += 3_600_000;
    lab.run(5);
    lab.leave("navigated_away");
    lab.enter({ ...open, startedAt, turn: 2, lastObservedAt: startedAt });
    lab.page({ inProgress: true, turn: 2 });
    lab.run(10, true);
    lab.finish();
    expect(lab.last.attributes.end_reason).toBe("observation_gap");
  });

  test("a second tab on the same task watches without reporting", () => {
    lab = new Lab(open, true);
    lab.page({ inProgress: true, finishMarker: false });
    lab.run(130, true);
    lab.finish();
    expect(lab.effects).toEqual([]);
    expect(lab.detector.view()).toMatchObject({ phase: "ended", passive: true });
  });

  test("a new request in the second tab is reported again", () => {
    lab = new Lab(open, true);
    lab.page({ inProgress: true, finishMarker: false });
    lab.finish();
    lab.submitAndStart();
    expect(lab.types).toEqual(["task_started:running"]);
  });
});

describe("view", () => {
  test("wall-clock and visible time are counted separately", () => {
    lab.submitAndStart();
    lab.run(10, true);
    lab.visible(false);
    lab.run(20, true);
    lab.visible(true);
    lab.run(5, true);
    lab.finish();
    const task = lab.detector.view().task;
    expect(task?.visibleSeconds).toBeCloseTo(15.3, 1);
    expect(((task?.endedAt ?? 0) - (task?.startedAt ?? 0)) / 1000).toBeCloseTo(35.3, 1);
    expect(lab.last.attributes.page_visible_seconds).toBeCloseTo(15.3, 1);
  });

  test("silence is measured from the last visible change", () => {
    lab.submitAndStart();
    lab.run(10, true);
    lab.run(300, false);
    expect(lab.detector.view().task?.quietSince).toBe(T0 + 15_300);
  });

  test("time in a hidden tab is not silence", () => {
    lab.submitAndStart();
    lab.visible(false);
    lab.run(300, false);
    lab.visible(true);
    expect(lab.detector.view().task?.quietSince).toBe(lab.instant.at);
  });

  test("dropping a deleted task forgets it", () => {
    lab.submitAndStart();
    lab.detector.forget();
    lab.run(10, true);
    lab.finish();
    expect(lab.types).toEqual(["task_started:running"]);
    expect(lab.detector.view().task).toBeNull();
    lab.submitAndStart();
    expect(lab.types).toEqual(["task_started:running", "task_started:running"]);
  });
});

test("the same signals always give the same events", () => {
  const play = (): CanonicalEvent[] => {
    const l = new Lab();
    l.submitAndStart();
    l.run(70, true);
    l.finish();
    return l.events;
  };
  expect(play()).toEqual(play());
});
