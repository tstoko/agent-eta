import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { generate, target } from "../scripts/apiTypes.mjs";
import { effectText } from "../src/components/Changes.tsx";
import { elapsedSeconds } from "../src/components/estimates.tsx";
import { stretches } from "../src/components/ForecastChart.tsx";
import { exportEnd, periodText } from "../src/lib/data.ts";
import {
  reasonText,
  remainingText,
  runReasonText,
  startText,
  windowOf,
  windowText,
} from "../src/lib/estimate.ts";
import { layoutGraph, type Edge } from "../src/lib/graph.ts";
import { parseRoute, paths } from "../src/lib/router.tsx";
import { stateOf, stateOfRun } from "../src/lib/state.ts";
import { TIME_STEPS, judge, ticks, wilson } from "../src/lib/stats.ts";
import { changeText, combine, waitsFor } from "../src/lib/steps.ts";
import { formatDuration, formatRange, formatWindow } from "../src/lib/time.ts";
import type { WorkflowDetail, WorkflowForecastOut } from "../src/api/types.ts";

const T = Date.parse("2026-12-24T14:00:00Z");
const at = (seconds: number): string => new Date(T + seconds * 1000).toISOString();

it("the API types are those of docs/openapi.json", () => {
  expect(readFileSync(target, "utf8")).toBe(generate());
});

describe("times", () => {
  it("durations", () => {
    expect([0, 0.4, 42.9, 723, 3840, 187_200].map(formatDuration)).toEqual([
      "0s",
      "<1s",
      "42s",
      "12m 03s",
      "1h 04m",
      "2d 04h",
    ]);
  });
  it("ranges are coarse and contain the exact one", () => {
    expect(formatRange(361, 650)).toBe("6–11 min");
    expect(formatRange(41, 118)).toBe("40 sec–2 min");
    expect(formatRange(-3, 4.2)).toBe("up to 5 sec");
    expect(formatRange(0, 0)).toBe("up to 1 sec");
    for (let low = 0; low < 9000; low += 37) {
      const text = formatRange(low, low + 100);
      expect(text).not.toContain("NaN");
    }
  });
  it("windows show whole minutes, rounded outwards, unless they are narrow and near", () => {
    const show = (from: number, to: number): string =>
      formatWindow(T + from * 1000, T + to * 1000, T, "utc");
    expect(show(310, 640)).toBe("14:05–14:11");
    expect(show(3610, 3625)).toBe("15:00–15:01");
    expect(show(62, 75)).toBe("14:01:02–14:01:15");
    expect(show(5, 5.2)).toBe("14:00:05");
    expect(show(86_400, 86_400 * 2)).toBe("25 Dec, 14:00–26 Dec, 14:00");
  });
});

describe("estimates", () => {
  const times = { p10: null, p20: at(360), p50: at(500), p80: at(650), p90: null };
  it("are ranges", () => {
    const w = windowOf(times);
    if (!w) throw new Error("no window");
    expect(windowText(w, T, "utc")).toBe("14:06–14:11");
    expect(remainingText(w, T)).toBe("Likely 6–11 min remaining");
    // Time goes on without a new forecast: nothing negative, nothing in the past.
    expect(remainingText(w, T + 400_000)).toBe("Likely up to 5 min remaining");
    expect(remainingText(w, T + 700_000)).toBe("Later than estimated");
  });
  it("say when the upper end is not supported, and never fill it in", () => {
    const w = windowOf({ ...times, p80: null });
    if (!w) throw new Error("no window");
    expect(windowText(w, T, "utc")).toBe("after 14:06");
    expect(remainingText(w, T)).toBe("Likely more than 6 min remaining");
  });
  it("only a step that waits for nothing can start now", () => {
    const soon = { low: T + 900, middle: T + 1_000, high: T + 1_200 };
    expect(startText(soon, true, T, "utc")).toBe("Can start now");
    expect(startText(soon, false, T, "utc")).toBe("about 14:00:00–14:00:01");
    expect(startText({ ...soon, high: T + 9_000 }, true, T, "utc")).toMatch(/^about/);
  });
  it("do not exist without a median", () => {
    expect(windowOf({ ...times, p50: null })).toBeNull();
    expect(windowOf(undefined)).toBeNull();
  });
  it("have a reason when missing, also one that is not known here", () => {
    expect(reasonText("no_completed_history")).toContain("Not enough comparable data yet");
    expect(reasonText("something_new")).toBe("No estimate: something new.");
    expect(runReasonText("task_failed")).toBe("A step failed and has not been started again.");
  });
});

describe("states", () => {
  it("only running tasks are shown as running", () => {
    for (const status of ["pending", "waiting", "blocked", "retrying", "unknown", "surprise"]) {
      expect(stateOf({ status }).tone, status).not.toBe("active");
      expect(stateOf({ status }).label, status).not.toContain("Running");
    }
  });
  it("a task whose end was not observed is not active", () => {
    const lost = { status: "running", end_reason: "observation_gap" };
    expect(stateOf(lost).label).toBe("Finish not verified");
    expect(stateOf({ ...lost, status: "completed" }).label).toBe("Finished");
    expect(stateOfRun("running", [lost, { status: "completed" }]).label).toBe("No active task");
    expect(stateOfRun("running", [lost, { status: "waiting" }]).label).toBe("Running");
  });
  it("the time of a lost task stops when it was last seen", () => {
    const task = {
      status: "running",
      end_reason: null as string | null,
      active_seconds: 10,
      active_since: at(0),
      idle_since: null,
      queued_at: null,
      started_at: at(-10),
      finished_at: null,
      last_event_at: at(20),
    };
    expect(elapsedSeconds(task, T + 60_000)).toBe(70);
    expect(elapsedSeconds({ ...task, end_reason: "observation_gap" }, T + 60_000)).toBe(30);
    expect(elapsedSeconds({ ...task, active_seconds: null }, T)).toBeNull();
  });
});

describe("the graph", () => {
  const size = { width: 100, height: 40, gapX: 20, gapY: 10 };
  /** Reproducible random graphs. */
  function random(seed: number, n: number): { ids: string[]; edges: Edge[] } {
    let state = seed;
    const next = (): number => (state = (state * 48271) % 2147483647) / 2147483647;
    const ids = Array.from({ length: n }, (_, i) => `n${i}`);
    const edges: Edge[] = [];
    for (let to = 1; to < n; to += 1) {
      for (let k = 0; k < 1 + next() * 2; k += 1) {
        const from = Math.floor(next() * to);
        if (!edges.some((e) => e.from === `n${from}` && e.to === `n${to}`)) {
          edges.push({ from: `n${from}`, to: `n${to}` });
        }
      }
    }
    return { ids, edges };
  }
  it("5 to 50 steps: nothing overlaps, and dependencies go from left to right", () => {
    for (let seed = 1; seed <= 60; seed += 1) {
      const { ids, edges } = random(seed, 5 + (seed % 46));
      const { nodes, width, height, edges: drawn } = layoutGraph(ids, edges, size);
      const placed = [...nodes.values()];
      placed.forEach((a, i) => {
        expect(a.x >= 0 && a.x + size.width <= width).toBe(true);
        expect(a.y >= -1e-6 && a.y + size.height <= height + 1e-6).toBe(true);
        for (const b of placed.slice(i + 1)) {
          expect(a.x !== b.x || Math.abs(a.y - b.y) >= size.height + size.gapY - 1e-6).toBe(true);
        }
      });
      expect(drawn).toHaveLength(edges.length);
      for (const { edge, points } of drawn) {
        expect((nodes.get(edge.from)?.x ?? 0) < (nodes.get(edge.to)?.x ?? 0)).toBe(true);
        expect(points[0]?.x).toBe((nodes.get(edge.from)?.x ?? 0) + size.width);
      }
      expect(Math.min(...placed.map((p) => p.y))).toBeLessThan(size.height * 2);
    }
  });
  it("survives circles, unknown steps and nothing at all", () => {
    const circle = [
      { from: "a", to: "b" },
      { from: "b", to: "a" },
      { from: "a", to: "ghost" },
    ];
    expect(layoutGraph(["a", "b"], circle, size).nodes.size).toBe(2);
    expect(layoutGraph([], [], size)).toMatchObject({ width: 0, height: 0 });
  });
});

describe("a run and its forecast", () => {
  const task = (key: string, status: string, attempt = 1): object => ({
    task_id: status === "planned" ? null : `id-${key}`,
    task_key: key,
    planned: status === "planned",
    status: status === "planned" ? "pending" : status,
    attempt,
  });
  const link = (from: string, to: string, constrains = true): object => ({
    upstream: { task_id: `id-${from}`, task_key: from },
    downstream: { task_id: `id-${to}`, task_key: to },
    constrains,
  });
  const detail = {
    tasks: [task("a", "failed"), task("b", "waiting"), task("c", "running")],
    dependencies: [link("a", "b"), link("c", "b", false)],
  } as unknown as WorkflowDetail;
  const forecast = (status: string): WorkflowForecastOut =>
    ({
      tasks: [task("a", status), task("b", "waiting"), task("c", "running")],
      critical_path: { tasks: [task("a", status), task("b", "waiting")] },
    }) as unknown as WorkflowForecastOut;

  it("an estimate made for an earlier state of a step is not shown with the new one", () => {
    expect(combine(detail, forecast("running")).steps[0]?.forecast).toBeNull();
    expect(combine(detail, forecast("failed")).steps[0]?.forecast).not.toBeNull();
  });
  it("a step waits only for unfinished steps it was declared to depend on", () => {
    const { steps, edges } = combine(detail, forecast("failed"));
    const b = steps[1];
    if (!b) throw new Error("missing");
    expect(waitsFor(b, steps, edges).map((s) => s.name)).toEqual(["a"]);
    expect(edges.map((e) => e.onPath)).toEqual([true, false]);
  });
  it("changes are put into words", () => {
    const change = { task_id: "id-a", task_key: "a" };
    expect(
      changeText({ ...change, kind: "task_status", detail: "failed -> running (attempt 1 -> 2)" }),
    ).toEqual({
      step: "a",
      text: "failed → running (attempt 1 → 2)",
    });
    expect(changeText({ ...change, kind: "time_elapsed", detail: "" })).toBeNull();
  });
  it("after a failure the new estimate is compared with the last one there was", () => {
    const made = (p50: number | null, reason_detail: string | null = null) => ({
      predicted_finish_at: { p50: p50 === null ? null : at(p50) },
      reason_detail,
    });
    const [first, failed] = [made(100), made(null, "task_failed")];
    expect(effectText(first, [])).toBe("First estimate");
    expect(effectText(failed, [first])).toBe(
      "Estimate withdrawn: A step failed and has not been started again.",
    );
    expect(effectText(made(170), [first, failed])).toBe(
      "Estimate available again: 1m 10s later than before",
    );
    expect(effectText(made(95), [first])).toBe("Expected finish 5s earlier");
  });
  it("a refusal interrupts the line of estimates", () => {
    const window = { low: null, middle: T, high: null };
    const dots = [window, window, null, window].map((w, i) => ({
      id: String(i),
      at: i,
      window: w,
      reason: null,
    }));
    expect(stretches(dots).map((s) => s.length)).toEqual([2, 1]);
  });
});

describe("calibration", () => {
  it("the interval of a share", () => {
    const [low, high] = wilson(0.8, 100);
    expect(low).toBeCloseTo(0.7112, 3); // published example values of the Wilson interval
    expect(high).toBeCloseTo(0.8666, 3);
    expect(wilson(1, 5)[1]).toBe(1);
    expect(wilson(0, 0)).toEqual([0, 1]);
  });
  it("nothing is concluded from a few forecasts, however far off", () => {
    expect(judge(0, 0.6, 29)).toBe("too_few");
    expect(judge(0.1, 0.6, 30)).toBe("too_low");
    expect(judge(0.95, 0.6, 60)).toBe("too_high");
    expect(judge(0.55, 0.6, 60)).toBe("consistent");
  });
  it("axis marks are round and few", () => {
    const marks = ticks(T + 700, T + 61_000, 5, TIME_STEPS);
    expect(marks.length).toBeLessThanOrEqual(5);
    expect(marks.every((m) => m % 15_000 === 0)).toBe(true);
  });
});

it("addresses lead back to what they were made for", () => {
  for (const id of ["a", "run:1.x", "50%", "a/b"]) {
    expect(parseRoute(paths.task(id))).toEqual({ page: "task", id });
    expect(parseRoute(paths.workflow(id))).toEqual({ page: "workflow", id });
  }
  expect(parseRoute("/dashboard")).toEqual({ page: "tasks" });
  expect(parseRoute("/dashboard/tasks/%E0")).toEqual({ page: "missing" });
  expect(parseRoute("/dashboard/tasks/a/b")).toEqual({ page: "missing" });
});

describe("data and privacy", () => {
  it("only takes a file with its last line for a complete export", () => {
    const end = '{"type":"end","lines":{"event":2}}';
    expect(exportEnd(`{"type":"event"}\n${end}\n`)).toBe(true);
    for (const cut of [
      "",
      '{"type":"event"}\n',
      `x\n${end.slice(0, -1)}`,
      `${end}\n{"type":"run"}\n`,
    ]) {
      expect(exportEnd(cut)).toBe(false);
    }
  });
  it("names periods, and keeping as what it is", () => {
    expect([null, 1, 30, 365, 400].map(periodText)).toEqual([
      "Until somebody deletes them",
      "1 day",
      "30 days",
      "1 year",
      "400 days",
    ]);
  });
  it("has an address, with the run to delete", () => {
    expect(paths.data("a/b")).toBe("/dashboard/data?run=a%2Fb");
    expect(parseRoute("/dashboard/data")).toEqual({ page: "data" });
    expect(parseRoute("/dashboard/data/x")).toEqual({ page: "missing" });
  });
});
