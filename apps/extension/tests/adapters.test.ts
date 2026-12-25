import { JSDOM } from "jsdom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import {
  BrowserAdapter,
  type Conversation,
  type Detached,
} from "../src/adapters/browserAdapter.ts";
import { SITES, siteForOrigin } from "../src/adapters/index.ts";
import { SIGNAL_NAMES } from "../src/adapters/types.ts";
import { sanitizeEvent, type CanonicalEvent, type SiteId } from "../src/core/events.ts";
import { FakeSite, SECRETS, type FakeOptions } from "./fixtures/fakeSite.js";
import { idFactory, testId } from "./support.ts";

const START = Date.parse("2026-12-24T10:00:00Z");
const PATHS: Record<SiteId, { fresh: string; one: string; two: string }> = {
  chatgpt: { fresh: "/", one: "/c/aaa", two: "/c/bbb" },
  claude: { fresh: "/new", one: "/chat/aaa", two: "/chat/bbb" },
};

/** One tab on a synthetic page, with a background that remembers conversations. */
class Tab {
  readonly dom: JSDOM;
  readonly page: FakeSite;
  readonly events: CanonicalEvent[] = [];
  readonly detached: Detached[] = [];
  readonly opened: { key: string | null; runId: string | null }[] = [];
  readonly adapter: BrowserAdapter;
  runs: Record<string, Conversation> = {};

  constructor(
    readonly site: SiteId,
    options: Partial<FakeOptions> & { path?: string; turns?: number; newId?: () => string } = {},
  ) {
    const path = options.path ?? PATHS[site].fresh;
    this.dom = new JSDOM("<!doctype html><body></body>", {
      url: SITES[site].origin + path,
      pretendToBeVisual: true,
    });
    this.page = new FakeSite(this.document, { ...options, site });
    if (options.turns) this.page.load(options.turns);
    const newId = idFactory();
    this.adapter = new BrowserAdapter(SITES[site], {
      document: this.document,
      clock: () => ({ at: Date.now(), mono: Date.now() - START }),
      newId,
      extensionVersion: "0.1.0",
      isUserEvent: () => true,
      conversations: {
        open: async (key, runId) => {
          this.opened.push({ key, runId });
          const known = key === null ? undefined : this.runs[key];
          if (known) return { ...known, known: true };
          const fresh = {
            runId: runId ?? newId("run"),
            known: false,
            openTask: null,
            passive: false,
          };
          if (key !== null) this.runs[key] = fresh;
          return fresh;
        },
      },
    });
    this.adapter.onEvent((event) => this.events.push(event));
    this.adapter.onDetached((detached) => this.detached.push(detached));
  }
  get document(): Document {
    return this.dom.window.document;
  }
  async open(seconds = 5): Promise<this> {
    await this.adapter.start();
    await this.wait(seconds);
    return this;
  }
  async wait(seconds: number): Promise<void> {
    await vi.advanceTimersByTimeAsync(seconds * 1000);
  }
  goto(path: string): void {
    this.dom.window.history.pushState({}, "", path);
  }
  click(selector: string): void {
    const target = this.document.querySelector(selector);
    if (!target) throw new Error(`no ${selector}`);
    target.dispatchEvent(new this.dom.window.MouseEvent("click", { bubbles: true }));
  }
  key(key: string, init: KeyboardEventInit = {}): void {
    const target = this.document.querySelector("[contenteditable]");
    target?.dispatchEvent(
      new this.dom.window.KeyboardEvent("keydown", { key, bubbles: true, ...init }),
    );
  }
  async send(): Promise<void> {
    this.click("#fake-main-button");
    await this.wait(0.2);
    this.page.submit();
    await this.wait(0.2);
  }
  async stream(seconds: number): Promise<void> {
    for (let i = 0; i < seconds; i += 1) {
      this.page.stream();
      await this.wait(1);
    }
  }
  get types(): string[] {
    return this.events.map((event) => `${event.event_type}:${event.status}`);
  }
  get last(): CanonicalEvent {
    const event = this.events.at(-1);
    if (!event) throw new Error("no events");
    return event;
  }
  seconds(): number {
    const [first] = this.events;
    return (Date.parse(this.last.occurred_at) - Date.parse(first?.occurred_at ?? "")) / 1000;
  }
}

const DONE = ["task_started:running", "task_completed:completed"];

beforeEach(() => {
  vi.useFakeTimers({ now: START });
});
afterEach(() => {
  vi.useRealTimers();
});

describe.each(["chatgpt", "claude"] as const)("%s adapter on synthetic pages", (site) => {
  const paths = PATHS[site];

  test("declares what it can observe and that the live site is unchecked", () => {
    const { adapter } = new Tab(site);
    expect(adapter.id).toBe(`${site}@${SITES[site].adapterVersion}`);
    expect(adapter.capabilities).toEqual(["run_start", "run_finish", "model_identity"]);
    expect(SITES[site].verifiedOnLiveSite).toBe(false);
  });

  test("submit, progress and finish in an existing conversation", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 2 }).open();
    await tab.send();
    await tab.stream(20);
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types).toEqual(DONE);
    expect(tab.seconds()).toBeCloseTo(20.4, 0);
    expect(tab.last.model_id).toBe(site === "chatgpt" ? "ChatGPT 5.2 Thinking" : "Opus 5.6");
    expect(tab.adapter.view().health).toEqual({ status: "ok", missing: [] });
  });

  test("Enter in the composer submits; Shift+Enter and an open input method do not", async () => {
    const tab = await new Tab(site).open();
    tab.key("Enter", { shiftKey: true });
    tab.key("Enter", { isComposing: true });
    expect(tab.adapter.view().detector.phase).toBe("idle");
    tab.key("Enter");
    expect(tab.adapter.view().detector.phase).toBe("submitted");
  });

  test("a new chat keeps its run when it receives an address", async () => {
    const tab = await new Tab(site).open();
    await tab.send();
    tab.goto(paths.one);
    await tab.stream(5);
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types).toEqual(DONE);
    const run = tab.events[0]?.run_id;
    expect(tab.opened).toEqual([
      { key: null, runId: null },
      { key: "aaa", runId: run },
    ]);
    expect(tab.last.run_id).toBe(run);
  });

  test("opening an old conversation from a running new chat is not taken for its address", async () => {
    const tab = await new Tab(site).open();
    tab.runs["bbb"] = { runId: testId("run", 77), known: true, openTask: null, passive: false };
    await tab.send();
    tab.goto(paths.two);
    tab.page.load(1);
    await tab.wait(5);
    expect(tab.types).toEqual(["task_started:running"]);
    expect(tab.detached).toMatchObject([{ reason: "navigated_away" }]);
  });

  test("a link followed from a running new chat leads to another conversation", async () => {
    const tab = await new Tab(site).open();
    await tab.send();
    tab.click("nav a");
    tab.goto(paths.two); // never opened before, so only the click tells
    tab.page.load(1);
    await tab.wait(5);
    expect(tab.types).toEqual(["task_started:running"]);
    expect(tab.opened.at(-1)).toEqual({ key: "bbb", runId: null });
  });

  test("stopped by the user", async () => {
    const tab = await new Tab(site).open();
    await tab.send();
    await tab.stream(3);
    tab.click('[data-testid="stop-button"]');
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types.at(-1)).toBe("task_cancelled:cancelled");
  });

  test("an error in the answer", async () => {
    const tab = await new Tab(site).open();
    await tab.send();
    await tab.stream(3);
    tab.page.fail();
    await tab.wait(3);
    expect(tab.types.at(-1)).toBe("task_failed:failed");
  });

  test("regeneration is a task of its own in the same run", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 1 }).open();
    tab.click(
      site === "chatgpt"
        ? '[data-testid="regenerate-turn-button"]'
        : '[data-testid="action-bar-retry"]',
    );
    tab.page.regenerate();
    await tab.wait(1);
    await tab.stream(3);
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types).toEqual(DONE);
    expect(tab.events[0]?.attributes).toMatchObject({ start_basis: "user_gesture" });
  });

  test("going to another conversation leaves the task open, and that one is not touched", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 1 }).open();
    await tab.send();
    await tab.stream(3);
    tab.goto(paths.two);
    await tab.wait(3.5); // the old conversation is still on screen
    tab.page.load(4);
    await tab.wait(20);
    expect(tab.types).toEqual(["task_started:running"]);
    expect(tab.detached).toMatchObject([{ reason: "navigated_away" }]);
  });

  test("coming back to a running answer resumes it", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 1 }).open();
    await tab.send();
    await tab.stream(5);
    const started = tab.events[0] as CanonicalEvent;
    tab.goto(paths.two);
    tab.page.load(4);
    await tab.wait(10);
    const [left] = tab.detached as [Detached];
    tab.runs["aaa"] = {
      runId: started.run_id,
      known: true,
      passive: false,
      openTask: {
        taskId: started.task_id,
        startedAt: Date.parse(started.occurred_at),
        turn: site === "chatgpt" ? 3 : 2,
        modelId: started.model_id,
        lastSequence: started.sequence,
        lastObservedAt: left.lastObservedAt,
        visibleSeconds: left.visibleSeconds,
        interrupted: null,
      },
    };
    tab.goto(paths.one);
    tab.page.load(1);
    tab.page.submit();
    await tab.wait(1);
    await tab.stream(10);
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types).toEqual(DONE);
    expect(tab.last.task_id).toBe(started.task_id);
  });

  test("replacing every node of the page changes nothing", async () => {
    const tab = await new Tab(site).open();
    await tab.send();
    for (let i = 0; i < 10; i += 1) {
      tab.page.stream();
      tab.page.render();
      await tab.wait(0.5);
    }
    tab.page.finish();
    await tab.wait(1);
    tab.page.render();
    await tab.wait(5);
    expect(tab.types).toEqual(DONE);
  });

  test("an open menu that hides the page from screen readers ends nothing", async () => {
    const tab = await new Tab(site).open();
    await tab.send();
    await tab.stream(2);
    const root = tab.document.querySelector("#fake-page");
    root?.setAttribute("aria-hidden", "true");
    await tab.wait(20);
    expect(tab.adapter.view().detector.phase).toBe("running");
    root?.removeAttribute("aria-hidden");
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types).toEqual(DONE);
  });

  test("another button that stops something is not an answer in progress", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 1 }).open();
    const button = tab.document.createElement("button");
    button.setAttribute("aria-label", "Stop dictation");
    tab.document.querySelector("main")?.append(button);
    await tab.wait(5);
    expect(tab.events).toEqual([]);
    expect(tab.adapter.view().detector.phase).toBe("idle");
  });

  test("two tabs do not affect each other", async () => {
    const one = await new Tab(site, { path: paths.one, turns: 1 }).open();
    const two = await new Tab(site, { path: paths.two, turns: 1 }).open();
    await one.send();
    await two.send();
    await one.stream(4);
    one.page.finish();
    await one.wait(3);
    expect(one.types).toEqual(DONE);
    expect(two.types).toEqual(["task_started:running"]);
    expect(two.adapter.view().detector.phase).toBe("running");
  });

  test("an answer that was running before the page was opened has no start", async () => {
    const tab = new Tab(site, { path: paths.one, turns: 1 });
    tab.page.submit();
    await tab.open();
    await tab.stream(3);
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types).toEqual(["task_progress:running", "task_completed:completed"]);
    expect(tab.events[0]?.attributes.start_basis).toBe("not_observed");
  });

  test("closing the page leaves the task open", async () => {
    const tab = await new Tab(site).open();
    await tab.send();
    tab.dom.window.dispatchEvent(new tab.dom.window.Event("pagehide"));
    await tab.wait(5);
    expect(tab.types).toEqual(["task_started:running"]);
    expect(tab.detached).toMatchObject([{ reason: "page_closed" }]);
  });

  test("losing one selector is survived by another and reported", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 1 }).open();
    tab.page.render = () => {
      FakeSite.prototype.render.call(tab.page);
      const box = tab.document.querySelector("[contenteditable]");
      box?.removeAttribute("id");
      box?.removeAttribute("data-testid");
    };
    tab.page.render();
    await tab.wait(15);
    expect(tab.adapter.view().health).toEqual({ status: "degraded", missing: ["composer"] });
    await tab.send();
    await tab.stream(3);
    tab.page.finish();
    await tab.wait(3);
    expect(tab.types).toEqual(DONE);
  });

  test("without the composer the adapter is broken and stores nothing", async () => {
    const tab = await new Tab(site, { drop: ["composer"] }).open(15);
    expect(tab.adapter.view().health).toEqual({ status: "broken", missing: ["composer"] });
    tab.key("Enter");
    expect(tab.adapter.view().unrecognisedSince).toBe(Date.now());
    tab.page.submit();
    await tab.wait(5);
    tab.page.finish();
    await tab.wait(5);
    expect(tab.events).toEqual([]);
  });

  test("without turns an existing conversation is broken", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 2, drop: ["turns"] }).open(15);
    expect(tab.adapter.view().health.status).toBe("broken");
    expect(tab.adapter.view().health.missing).toContain("request_turn");
  });

  test("without a sign of progress the adapter notices and claims no finish", async () => {
    const tab = await new Tab(site, {
      path: paths.one,
      turns: 1,
      drop: ["stop_control", "streaming", "finished_controls"],
    }).open();
    await tab.send();
    await tab.stream(40);
    tab.page.finish();
    await tab.wait(5);
    expect(tab.types).not.toContain("task_completed:completed");
    expect(tab.adapter.view().health).toEqual({
      status: "broken",
      missing: ["stop_control", "streaming"],
    });
  });

  test("without finished controls the end is unknown", async () => {
    const tab = await new Tab(site, { drop: ["finished_controls"] }).open();
    await tab.send();
    await tab.stream(3);
    tab.page.finish();
    await tab.wait(15);
    expect(tab.types.at(-1)).toBe("task_progress:unknown");
    expect(tab.last.attributes.end_reason).toBe("no_finish_evidence");
  });

  test("without a model control the model is unknown", async () => {
    const tab = await new Tab(site, { drop: ["model"] }).open();
    await tab.send();
    expect(tab.last.model_id).toBeNull();
  });

  test("a name written by a user is not taken for a model", async () => {
    const tab = await new Tab(site, { model: "SECRET-TITLE-44de helper 2" }).open();
    await tab.send();
    expect(tab.last.model_id).toBeNull();
  });

  test("events hold no text, address or identifier of the page", async () => {
    const tab = await new Tab(site, { path: paths.one.replace("aaa", SECRETS[5] ?? "") }).open();
    tab.page.load(1);
    await tab.wait(5);
    await tab.send();
    await tab.stream(70);
    tab.page.fail();
    await tab.wait(5);
    expect(tab.events.length).toBeGreaterThan(2);
    const stored = JSON.stringify([tab.events, tab.detached, tab.adapter.view()]);
    for (const secret of SECRETS) expect(stored).not.toContain(secret);
    for (const event of tab.events) expect(sanitizeEvent(event)).toEqual(event);
  });

  test("pages that are not conversations are left alone", async () => {
    const tab = await new Tab(site, { path: "/settings" }).open(15);
    expect(tab.adapter.view()).toMatchObject({ onChatPage: false });
    expect(tab.opened).toEqual([]);
  });

  test("the page is never changed", async () => {
    const tab = await new Tab(site, { path: paths.one, turns: 1 }).open();
    const before = tab.document.documentElement.outerHTML;
    await tab.wait(30);
    expect(tab.document.documentElement.outerHTML).toBe(before);
  });

  test("events faked by the page are ignored", async () => {
    const tab = new Tab(site);
    const adapter = new BrowserAdapter(SITES[site], {
      document: tab.document,
      clock: () => ({ at: Date.now(), mono: Date.now() }),
      newId: idFactory(),
      extensionVersion: "0.1.0",
      conversations: {
        open: async () => ({
          runId: testId("run", 1),
          known: false,
          openTask: null,
          passive: false,
        }),
      },
    });
    await adapter.start();
    await tab.wait(5);
    tab.click("#fake-main-button");
    expect(adapter.view().detector.phase).toBe("idle");
    await adapter.stop();
  });
});

describe("site profiles", () => {
  test("belong to exactly one origin", () => {
    expect(siteForOrigin("https://chatgpt.com")?.id).toBe("chatgpt");
    expect(siteForOrigin("https://claude.ai")?.id).toBe("claude");
    expect(siteForOrigin("https://chatgpt.com.example.org")).toBeNull();
  });

  test("look for every signal, and for the essential ones in several ways", () => {
    for (const site of Object.values(SITES)) {
      for (const name of SIGNAL_NAMES) expect(site.signals[name].length).toBeGreaterThan(0);
      for (const name of ["composer", "stop_control", "request_turn", "answer_turn"] as const) {
        expect(site.signals[name].length).toBeGreaterThan(1);
      }
    }
  });

  test("a placeholder address is not an identifier", () => {
    expect(SITES.chatgpt.conversationKey("/c/WEB:123")).toBeNull();
    expect(SITES.chatgpt.conversationKey("/g/g-abc/c/123")).toBe("123");
  });
});
