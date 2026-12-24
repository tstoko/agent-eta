import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import type { Forecast, ForecastFunction } from "@agent-eta/local-predictor";
import { beforeEach, describe, expect, test } from "vitest";
import { Background, type Platform } from "../src/background/service.ts";
import { SyncEngine } from "../src/background/sync.ts";
import type { CanonicalEvent, EventStatus, EventType } from "../src/core/events.ts";
import type { TaskRecord } from "../src/core/tasks.ts";
import type { PageCommand, PageRequest } from "../src/messages.ts";
import { IndexedDbStore } from "../src/storage/indexeddb.ts";
import { DEFAULT_SETTINGS, type Settings } from "../src/storage/settings.ts";
import { idFactory, rawEvent, testId } from "./support.ts";

const T0 = Date.parse("2026-12-24T10:00:00Z");
const TAB = { site: "chatgpt" as const, tabId: 1 };
const KEY = "3f0c9a52-7d1e-4c55-9b1f-0a1b2c3d4e5f";

/** Everything that outlives the worker: disk, settings and open tabs. */
class Browser {
  readonly factory = new IDBFactory();
  now = T0;
  tabs = new Set([1, 2]);
  told: PageCommand[] = [];
  settings: Settings = structuredClone(DEFAULT_SETTINGS);
  forecast: ForecastFunction | null = null;
  readonly newId = idFactory();
  worker = this.start();
  /** The browser stopped the worker and starts a new one: all memory is lost. */
  restartWorker(): void {
    this.worker = this.start();
  }
  store(): IndexedDbStore {
    return new IndexedDbStore(this.factory);
  }
  private start(): Background {
    const store = this.store();
    const settings = {
      get: async () => structuredClone(this.settings),
      set: async (next: Settings) => void (this.settings = structuredClone(next)),
    };
    const sync = new SyncEngine({
      store,
      settings,
      allowedOrigins: [],
      fetch: () => Promise.reject(new Error("no network in this test")),
      now: () => this.now,
      hasPermission: async () => true,
    });
    const platform: Platform = {
      now: () => this.now,
      newId: this.newId,
      extensionVersion: "0.1.0",
      forecast: (...args) => {
        if (!this.forecast) throw new Error("no predictor");
        return this.forecast(...args);
      },
      tabExists: async (id) => this.tabs.has(id),
      sitePermission: async () => true,
      tellPages: async (_site, command) => void this.told.push(command),
      capture: async () => null,
    };
    return new Background(store, settings, sync, platform);
  }

  /** Stores the events of one task, one message each. */
  async task(
    n: number,
    parts: [EventType, EventStatus, number][],
    options: { pageId?: string; run?: string; from?: typeof TAB; startedAt?: number } = {},
  ): Promise<CanonicalEvent[]> {
    const startedAt = options.startedAt ?? this.now;
    const events = parts.map(([type, status, seconds], sequence) =>
      rawEvent({
        event_id: this.newId("evt"),
        task_id: testId("task", n),
        run_id: options.run ?? testId("run", 500),
        event_type: type,
        status,
        sequence,
        occurred_at: new Date(startedAt + seconds * 1000).toISOString(),
      }),
    );
    for (const event of events) {
      await this.worker.page(
        { type: "page/events", pageId: options.pageId ?? "page-1", events: [event] },
        options.from ?? TAB,
      );
    }
    return events;
  }
  async record(n: number): Promise<TaskRecord> {
    const record = await this.store().task(testId("task", n));
    if (!record) throw new Error("no such task");
    return record;
  }
}

const START: [EventType, EventStatus, number] = ["task_started", "running", 0];
const DONE: [EventType, EventStatus, number] = ["task_completed", "completed", 30];

let browser: Browser;
beforeEach(() => {
  browser = new Browser();
});

describe("storage across restarts of the worker", () => {
  test("a task begun before a restart is finished after it", async () => {
    const [start] = await browser.task(1, [START]);
    browser.restartWorker();
    await browser.worker.page(
      {
        type: "page/events",
        pageId: "page-1",
        events: [
          rawEvent({
            ...start,
            event_id: testId("evt", 99),
            event_type: "task_completed",
            status: "completed",
            occurred_at: new Date(T0 + 30_000).toISOString(),
            sequence: 1,
          }),
        ],
      },
      TAB,
    );
    expect(await browser.record(1)).toMatchObject({
      status: "completed",
      startedAt: T0,
      endedAt: T0 + 30_000,
      owner: null,
    });
  });

  test("a repeated delivery changes nothing", async () => {
    const events = await browser.task(1, [START, DONE]);
    const before = await browser.record(1);
    browser.restartWorker();
    await browser.worker.page({ type: "page/events", pageId: "page-1", events }, TAB);
    expect(await browser.record(1)).toEqual(before);
    expect(await browser.store().events()).toHaveLength(2);
  });

  test("a conversation keeps its run across restarts and page loads", async () => {
    const open = (pageId: string) =>
      browser.worker.page({ type: "page/open", pageId, key: KEY, runId: null }, TAB);
    const first = await open("page-1");
    browser.restartWorker();
    const second = await open("page-2");
    expect(second.runId).toBe(first.runId);
    expect([first.known, second.known]).toEqual([false, true]);
  });

  test("a new chat keeps its run when it receives an address", async () => {
    const runId = testId("run", 42);
    const request = { type: "page/open", pageId: "page-1", key: KEY, runId } as const;
    expect(await browser.worker.page(request, TAB)).toMatchObject({ runId, known: false });
    expect(await browser.worker.page({ ...request, runId: testId("run", 43) }, TAB)).toMatchObject({
      runId,
      known: true,
    });
  });

  test("the site's identifier is stored nowhere", async () => {
    await browser.worker.page({ type: "page/open", pageId: "page-1", key: KEY, runId: null }, TAB);
    expect(await dump(browser.factory)).not.toContain(KEY);
  });

  test("the same conversation is stored differently in every installation", async () => {
    const hashes = await Promise.all(
      [new Browser(), new Browser()].map(async ({ worker, factory }) => {
        await worker.page({ type: "page/open", pageId: "p", key: KEY, runId: null }, TAB);
        // The salt is stored next to it; compare the key of the link itself.
        const db = await new Promise<IDBDatabase>((resolve) => {
          const request = factory.open("agent-eta");
          request.onsuccess = () => resolve(request.result);
        });
        const request = db.transaction("conversations").objectStore("conversations").getAllKeys();
        return new Promise((resolve) => (request.onsuccess = () => resolve(request.result[0])));
      }),
    );
    expect(hashes[0]).toMatch(/^[0-9a-f]{64}$/);
    expect(hashes[0]).not.toBe(hashes[1]);
  });
});

describe("tasks that are left and found again", () => {
  const detach = (reason: "navigated_away" | "page_closed") =>
    browser.worker.page(
      {
        type: "page/detached",
        pageId: "page-1",
        detached: {
          kind: "detached",
          taskId: testId("task", 1),
          reason,
          lastObservedAt: T0 + 20_000,
          visibleSeconds: 12,
          interrupted: null,
        },
      },
      TAB,
    );
  const link = (run: string) =>
    browser.worker.page({ type: "page/open", pageId: "page-1", key: KEY, runId: run }, TAB);
  const reopen = (pageId: string, tabId = 1) =>
    browser.worker.page(
      { type: "page/open", pageId, key: KEY, runId: null },
      { site: "chatgpt", tabId },
    );

  test("navigation away and back hands the open task over", async () => {
    await link(testId("run", 500));
    await browser.task(1, [START]);
    await detach("navigated_away");
    expect(await browser.record(1)).toMatchObject({
      status: "running",
      detached: "navigated_away",
      owner: null,
      visibleSeconds: 12,
    });
    const back = await reopen("page-1");
    expect(back).toMatchObject({
      passive: false,
      openTask: { taskId: testId("task", 1), startedAt: T0, lastObservedAt: T0 + 20_000 },
    });
  });

  test("a closed tab leaves the task open but not observed", async () => {
    await browser.task(1, [START]);
    await browser.worker.tabClosed(1);
    expect(await browser.record(1)).toMatchObject({ status: "running", detached: "page_closed" });
  });

  test("closing another tab does not matter", async () => {
    await browser.task(1, [START]);
    await browser.worker.tabClosed(2);
    expect((await browser.record(1)).detached).toBeNull();
  });

  test("a restart of the browser ends observation, and the task can still be resumed", async () => {
    await link(testId("run", 500));
    await browser.task(1, [START]);
    browser.now += 60_000;
    browser.restartWorker();
    await browser.worker.browserStarted();
    expect(await browser.record(1)).toMatchObject({ status: "running", detached: "page_closed" });
    expect((await reopen("page-9", 7)).openTask?.taskId).toBe(testId("task", 1));
  });

  test("a day without being seen makes it unknown at the last observation, never completed", async () => {
    await browser.task(1, [START]);
    await detach("page_closed");
    browser.now += 25 * 3_600_000;
    await browser.worker.tidy();
    expect(await browser.record(1)).toMatchObject({
      status: "unknown",
      endReason: "not_seen_again",
      endedAt: T0 + 20_000,
    });
    const last = (await browser.store().events()).at(-1);
    expect(last).toMatchObject({ event_type: "task_progress", status: "unknown" });
  });

  test("a second tab on a task that is being observed only watches", async () => {
    await link(testId("run", 500));
    await browser.task(1, [START]);
    expect(await reopen("page-2", 2)).toMatchObject({ passive: true });
    expect((await browser.record(1)).owner?.pageId).toBe("page-1");
  });

  test("the second tab takes over once the first is silent", async () => {
    await link(testId("run", 500));
    await browser.task(1, [START]);
    browser.now += 10 * 60_000;
    expect(await reopen("page-2", 2)).toMatchObject({ passive: false });
  });

  test("the same answer seen starting in two tabs is one task", async () => {
    await browser.task(1, [START]);
    const second = rawEvent({
      event_id: testId("evt", 77),
      task_id: testId("task", 2),
      run_id: testId("run", 500),
      attributes: { ...rawEvent().attributes, start_basis: "observed_transition" },
    });
    const reply = await browser.worker.page(
      { type: "page/events", pageId: "page-2", events: [second] },
      { site: "chatgpt", tabId: 2 },
    );
    expect(reply).toEqual({ result: "elsewhere" });
    expect(await browser.store().tasks()).toHaveLength(1);
  });

  test("a new request in the conversation closes what was left open", async () => {
    await browser.task(1, [START]);
    await detach("page_closed");
    await browser.task(2, [START]);
    expect(await browser.record(1)).toMatchObject({ status: "unknown", endReason: "superseded" });
  });

  test("reports of a page that no longer owns the task are ignored", async () => {
    await browser.task(1, [START]);
    await browser.worker.page(
      {
        type: "page/seen",
        pageId: "page-old",
        taskId: testId("task", 1),
        lastObservedAt: T0 + 999_000,
        visibleSeconds: 999,
        interrupted: null,
      },
      TAB,
    );
    expect((await browser.record(1)).lastObservedAt).toBe(T0);
  });
});

describe("forecasts", () => {
  const made: Forecast = {
    remaining: [
      { q: 0.2, seconds: 10 },
      { q: 0.5, seconds: 20 },
      { q: 0.8, seconds: 30 },
    ],
    reason: null,
    detail: null,
    cohortLevel: "same_group",
    levels: [],
    effectiveSampleSize: 6,
    nCompleted: 6,
    nStopped: 0,
    nUnfinished: 0,
    nGroups: 2,
    nearestModels: [],
    notes: [],
    method: "similarity_survival_v1",
    predictorVersion: "0.2.0",
  };
  const ask = (n = 9) =>
    browser.worker.page(
      { type: "page/forecast", pageId: "page-1", taskId: testId("task", n) },
      TAB,
    );

  test("a page learns nothing about a task of the other site", async () => {
    await browser.task(1, [START, DONE]);
    await browser.task(9, [START]);
    browser.forecast = () => made;
    const answer = await browser.worker.page(
      { type: "page/forecast", pageId: "page-1", taskId: testId("task", 9) },
      { site: "claude", tabId: 2 },
    );
    expect(answer).toMatchObject({ reply: { kind: "none", completed: 0 }, first: null });
    expect((await ask()).reply.kind).not.toBe("none");
  });

  test("the predictor receives verified completions, stops and open tasks as such", async () => {
    await browser.task(1, [START, DONE]);
    await browser.task(2, [START, ["task_cancelled", "cancelled", 5]]);
    await browser.task(3, [START, ["task_progress", "unknown", 12]]);
    await browser.task(9, [START]);
    browser.now += 7_000;
    let seen: Parameters<ForecastFunction> | undefined;
    browser.forecast = (...args) => {
      seen = args;
      return made;
    };
    const { reply, first } = await ask();
    const [context, history, quantiles] = seen as Parameters<ForecastFunction>;
    expect(context).toMatchObject({
      stratum: "browser_observed",
      targetType: "model_call",
      group: testId("run", 500),
      elapsedActiveSeconds: 7,
      excludeId: testId("task", 9),
      modelId: null,
    });
    expect([...history].map((o) => [o.outcome, o.durationSeconds])).toEqual([
      ["completed", 30],
      ["stopped", 5],
      ["open", 12],
    ]);
    expect(quantiles).toEqual([0.2, 0.5, 0.8]);
    expect(reply).toMatchObject({ kind: "forecast", forecast: { p20: 10, p50: 20, p80: 30 } });
    expect(first).toMatchObject({ p50: 20, elapsedSeconds: 7 });
  });

  test("the first forecast is kept for comparison", async () => {
    await browser.task(9, [START]);
    browser.forecast = () => made;
    await ask();
    browser.now += 10_000;
    browser.forecast = () => ({ ...made, remaining: [{ q: 0.5, seconds: 999 }] });
    await ask();
    expect((await browser.record(9)).firstForecast).toMatchObject({ p50: 20, asOf: T0 });
  });

  test.each([
    [
      "no history",
      { reason: "insufficient_history", detail: "no_comparable_history" },
      "insufficient_history",
    ],
    [
      "history outlasted",
      { reason: "insufficient_history", detail: "elapsed_exceeds_supported_history" },
      "outlasted_history",
    ],
    ["an impossible value", { remaining: [{ q: 0.5, seconds: -1 }] }, "unavailable"],
    ["a missing median", { remaining: [] }, "insufficient_history"],
  ] as const)("%s gives no number", async (_name, change, reason) => {
    await browser.task(9, [START]);
    browser.forecast = () => ({ ...made, ...change });
    expect(await ask()).toMatchObject({ reply: { kind: "none", reason }, first: null });
  });

  test("a failing predictor does not stop anything else", async () => {
    await browser.task(9, [START]);
    browser.forecast = null;
    expect((await ask()).reply).toMatchObject({ kind: "none", reason: "unavailable" });
  });

  test("an unobserved start is never forecast", async () => {
    await browser.task(9, [["task_progress", "running", 0]]);
    browser.forecast = () => made;
    expect((await ask()).reply).toMatchObject({ kind: "none", reason: "elapsed_unknown" });
  });
});

describe("the user's control over the data", () => {
  test("deleting everything also forgets conversations and stops running reports", async () => {
    await browser.worker.page(
      { type: "page/open", pageId: "page-1", key: KEY, runId: testId("run", 500) },
      TAB,
    );
    const [start] = await browser.task(1, [START]);
    await browser.worker.ui({ type: "ui/delete-all" });
    expect(browser.told).toContainEqual({ type: "forget", taskId: null });
    expect(await dump(browser.factory)).not.toMatch(/evt_|run_|task_/);
    const late = { ...rawEvent({ ...start }), event_id: testId("evt", 98), sequence: 1 };
    expect(
      await browser.worker.page({ type: "page/events", pageId: "page-1", events: [late] }, TAB),
    ).toEqual({ result: "gone" });
    expect(await browser.store().tasks()).toEqual([]);
  });

  test("deleting one task leaves the others", async () => {
    await browser.task(1, [START, DONE]);
    await browser.task(2, [START, DONE]);
    await browser.worker.ui({ type: "ui/delete-task", taskId: testId("task", 1) });
    const rest = await browser.store().events();
    expect(new Set(rest.map((event) => event.task_id))).toEqual(new Set([testId("task", 2)]));
  });

  test("the export has the events and no internals", async () => {
    await browser.task(1, [START, DONE]);
    const file = await browser.worker.ui({ type: "ui/export" });
    expect(file.events).toHaveLength(2);
    expect(file.tasks[0]).toMatchObject({ status: "completed" });
    expect(Object.keys(file.tasks[0] ?? {})).not.toContain("owner");
  });

  test("a page cannot store anything but clean events of its own site", async () => {
    const event = { ...rawEvent(), prompt: "SECRET", model_id: "SECRET" };
    await browser.worker.page({ type: "page/events", pageId: "p", events: [event] }, TAB);
    expect(await dump(browser.factory)).not.toContain("SECRET");
    const other = rawEvent({ task_id: testId("task", 5), source_name: "browser-extension/claude" });
    await browser.worker.page({ type: "page/events", pageId: "p", events: [other] }, TAB);
    expect(await browser.store().task(testId("task", 5))).toBeNull();
  });

  test("status reports of a page are reduced to known values", async () => {
    await browser.task(1, [START]);
    const send = (message: object) => browser.worker.page(message as PageRequest, TAB);
    const pageId = "page-1";
    const health = { status: "SECRET", missing: ["SECRET", "composer"], note: "SECRET" };
    await send({ type: "page/health", pageId, health });
    const taskId = testId("task", 1);
    const seen = { taskId, lastObservedAt: T0 + 1000, visibleSeconds: 1, interrupted: "SECRET" };
    await send({ type: "page/seen", pageId, ...seen });
    await send({ type: "page/detached", pageId, detached: { ...seen, reason: "SECRET" } });
    expect(await dump(browser.factory)).not.toContain("SECRET");
    expect(await browser.record(1)).toMatchObject({ detached: "page_closed", interrupted: null });
  });

  test("state for the popup counts only verified durations as timed", async () => {
    await browser.task(1, [START, DONE]);
    await browser.task(2, [START, ["task_progress", "unknown", 12]]);
    const state = await browser.worker.ui({ type: "ui/state" });
    expect(state).toMatchObject({ taskCount: 2, timedCount: 1, sync: { state: "off" } });
  });
});

/** All rows and keys of all object stores as text. */
async function dump(factory: IDBFactory): Promise<string> {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const request = factory.open("agent-eta");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  const all = await Promise.all(
    [...db.objectStoreNames].flatMap((name) => {
      const store = db.transaction(name).objectStore(name);
      return [store.getAll(), store.getAllKeys()].map(
        (request) =>
          new Promise((resolve) => {
            request.onsuccess = () => resolve(request.result);
          }),
      );
    }),
  );
  db.close();
  return JSON.stringify(all);
}
