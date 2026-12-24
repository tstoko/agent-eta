/**
 * Watches one tab of a supported site and turns it into canonical events. All site knowledge is in
 * the `SiteProfile`, all lifecycle rules are in the detector.
 *
 * It only listens and reads. It never clicks, types, changes the page or looks at network traffic.
 */
import type { Clock } from "../core/clock.ts";
import {
  LifecycleDetector,
  type DetectorView,
  type Effect,
  type ResumableTask,
  type Signal,
} from "../core/detector.ts";
import type { CanonicalEvent } from "../core/events.ts";
import { captureStructure, type Diagnostics } from "./diagnostics.ts";
import { HealthMonitor } from "./health.ts";
import { findAll, readPage, type Turns } from "./reading.ts";
import type { HealthReport, SiteProfile, SourceAdapter } from "./types.ts";

export interface Conversation {
  runId: string;
  /** The address was already linked to another run, so this is an older conversation. */
  known: boolean;
  openTask: ResumableTask | null;
  /** The open task is reported by another tab. */
  passive: boolean;
}

export interface ConversationSource {
  /** `runId`: the run of a new conversation that has just received its address. */
  open(key: string | null, runId: string | null): Promise<Conversation>;
}

export type Detached = Extract<Effect, { kind: "detached" }>;

export interface AdapterDeps {
  document: Document;
  clock: Clock;
  conversations: ConversationSource;
  newId: (prefix: "evt" | "run" | "task") => string;
  extensionVersion: string;
  /** Scripts of the page can fake events; only the user's own count. */
  isUserEvent?: (event: Event) => boolean;
}

export interface AdapterView {
  onChatPage: boolean;
  health: HealthReport;
  detector: DetectorView;
  /** Last submission while the page was not recognised. */
  unrecognisedSince: number | null;
}

const LOOK_EVERY_MS = 1_000;
const MIN_LOOK_MS = 100;
const NAVIGATION_MS = 2_000;
/** After a change of address the old conversation may stay on screen this long. */
const STALE_MS = 3_000;
const EDITABLE = 'textarea, [contenteditable="true"], [role="textbox"]';

export class BrowserAdapter implements SourceAdapter {
  readonly id: string;
  readonly capabilities: SourceAdapter["capabilities"];
  readonly site: SiteProfile;
  readonly #deps: AdapterDeps;
  readonly #isUserEvent: (event: Event) => boolean;
  readonly #detector: LifecycleDetector;
  readonly #health: HealthMonitor;
  readonly #eventHandlers = new Set<(event: CanonicalEvent) => void>();
  readonly #detachHandlers = new Set<(detached: Detached) => void>();
  readonly #changeHandlers = new Set<() => void>();
  #observer: MutationObserver | null = null;
  #timer: ReturnType<typeof setInterval> | null = null;
  #soon: ReturnType<typeof setTimeout> | null = null;
  #abort: AbortController | null = null;
  #closed = false;
  #lastLook = -Infinity;
  #activity = false;
  #onChatPage = false;
  #key: string | null = null;
  #entered = false;
  /** Signals that arrived while the conversation was being looked up. */
  #waiting: Signal[] | null = null;
  #switch = 0;
  #navigationAt = -Infinity;
  #turns: Turns = { lastRequest: null, lastAnswer: null };
  #stale: { element: Element; since: number } | null = null;
  #composer: Element | null = null;
  #unrecognisedSince: number | null = null;

  constructor(site: SiteProfile, deps: AdapterDeps) {
    this.id = `${site.id}@${site.adapterVersion}`;
    this.capabilities = [...site.capabilities];
    this.site = site;
    this.#deps = deps;
    this.#isUserEvent = deps.isUserEvent ?? ((event) => event.isTrusted);
    this.#health = new HealthMonitor(site);
    this.#detector = new LifecycleDetector({
      site: site.id,
      adapterVersion: site.adapterVersion,
      extensionVersion: deps.extensionVersion,
      newId: deps.newId,
    });
  }

  onEvent(handler: (event: CanonicalEvent) => void): () => void {
    this.#eventHandlers.add(handler);
    return () => this.#eventHandlers.delete(handler);
  }

  onDetached(handler: (detached: Detached) => void): () => void {
    this.#detachHandlers.add(handler);
    return () => this.#detachHandlers.delete(handler);
  }

  /** Called after every look at the page. */
  onChange(handler: () => void): () => void {
    this.#changeHandlers.add(handler);
    return () => this.#changeHandlers.delete(handler);
  }

  async start(): Promise<void> {
    if (this.#abort) return;
    const { document } = this.#deps;
    const window = this.#window();
    this.#abort = new window.AbortController();
    const listen = { capture: true, passive: true, signal: this.#abort.signal };
    document.addEventListener("click", (event) => this.#onClick(event), listen);
    document.addEventListener("keydown", (event) => this.#onKey(event), listen);
    document.addEventListener("visibilitychange", () => this.#onVisibility(), listen);
    window.addEventListener("popstate", () => (this.#navigationAt = this.#deps.clock().at), listen);
    window.addEventListener("pagehide", () => this.#onPageHide(), listen);
    window.addEventListener("pageshow", () => this.#onPageShow(), listen);
    this.#observer = new window.MutationObserver((records) => this.#onMutations(records));
    this.#observer.observe(document, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: true,
      attributeFilter: ["data-testid", "data-is-streaming", "aria-label", "aria-busy", "hidden"],
    });
    this.#timer = setInterval(() => this.#look(), LOOK_EVERY_MS);
    this.#look();
  }

  async stop(): Promise<void> {
    if (!this.#abort) return;
    this.#leave("page_closed");
    this.#abort.abort();
    this.#abort = null;
    this.#observer?.disconnect();
    if (this.#timer !== null) clearInterval(this.#timer);
    if (this.#soon !== null) clearTimeout(this.#soon);
    this.#timer = this.#soon = null;
  }

  view(): AdapterView {
    return {
      onChatPage: this.#onChatPage,
      health: this.#health.report,
      detector: this.#detector.view(),
      unrecognisedSince: this.#unrecognisedSince,
    };
  }

  /** Where the message box with its buttons is, so that nothing is put on top of it. */
  composerBox(): Record<"left" | "top" | "right" | "bottom", number> | null {
    const composer = this.#composer?.isConnected ? this.#composer : null;
    if (!composer) return null;
    // The buttons may be outside of the form, or there may be no form.
    const buttons = (["send_control", "stop_control"] as const).flatMap((name) =>
      findAll(this.#deps.document, this.site, name),
    );
    const boxes = [composer.closest("form, fieldset") ?? composer, ...buttons]
      .map((element) => element.getBoundingClientRect())
      .filter(({ width, height }) => width > 0 && height > 0);
    if (boxes.length === 0) return null;
    return {
      left: Math.min(...boxes.map(({ left }) => left)),
      top: Math.min(...boxes.map(({ top }) => top)),
      right: Math.max(...boxes.map(({ right }) => right)),
      bottom: Math.max(...boxes.map(({ bottom }) => bottom)),
    };
  }

  /** Structure of the page without any of its text. Only on the user's request. */
  capture(): Diagnostics | null {
    if (!this.#onChatPage) return null;
    const { document, extensionVersion } = this.#deps;
    return captureStructure(document, this.site, readPage(document, this.site, this.#key), {
      health: this.#health.report,
      extensionVersion,
      hasConversation: this.#key !== null,
    });
  }

  /** The stored task was deleted by the user. */
  forgetTask(): void {
    this.#detector.forget();
  }

  /** Another tab already reports this task. */
  yieldTask(): void {
    this.#detector.yieldTask();
  }

  get #visible(): boolean {
    return this.#deps.document.visibilityState === "visible";
  }

  // --- what the user does -----------------------------------------------------------------------

  #onClick(event: Event): void {
    const target = event.target;
    if (!this.#isUserEvent(event) || !(target instanceof this.#window().Element)) return;
    const hits = (name: "send_control" | "stop_control" | "regenerate_control"): boolean =>
      this.site.signals[name].some(({ selector }) => target.closest(selector) !== null);
    if (target.closest("a[href]")) this.#navigationAt = this.#deps.clock().at;
    if (hits("stop_control")) this.#feed({ kind: "stop", ...this.#deps.clock() });
    else if (hits("send_control") || hits("regenerate_control")) this.#onSubmit();
  }

  #onKey(event: KeyboardEvent): void {
    if (!this.#isUserEvent(event) || event.isComposing) return;
    if (event.key === "Escape") {
      this.#feed({ kind: "escape", ...this.#deps.clock() });
      return;
    }
    if (event.key !== "Enter" || event.shiftKey) return;
    const target = event.target;
    if (!(target instanceof this.#window().Element)) return;
    const composer = this.#composer ?? findAll(this.#deps.document, this.site, "composer")[0];
    if (composer?.contains(target)) this.#onSubmit();
    else if (this.#health.report.status === "broken" && target.closest(EDITABLE)) this.#onSubmit();
  }

  #onSubmit(): void {
    const now = this.#deps.clock();
    if (this.#health.report.status === "broken") this.#unrecognisedSince = now.at;
    this.#feed({ kind: "submit", ...now });
  }

  #onVisibility(): void {
    this.#feed({ kind: "visibility", ...this.#deps.clock(), visible: this.#visible });
    this.#look();
  }

  #onPageHide(): void {
    this.#leave("page_closed");
    this.#closed = true;
  }

  /** Also a page that returns from the back/forward cache; it starts over. */
  #onPageShow(): void {
    if (this.#closed) {
      this.#closed = false;
      this.#entered = false;
      this.#switch += 1;
      this.#waiting = null;
    }
    this.#look();
  }

  #window(): Window & typeof globalThis {
    return this.#deps.document.defaultView as Window & typeof globalThis;
  }

  // --- what the page shows ----------------------------------------------------------------------

  #onMutations(records: MutationRecord[]): void {
    if (!this.#activity) this.#activity = records.some((record) => this.#isActivity(record));
    const since = this.#deps.clock().mono - this.#lastLook;
    // Timers of hidden tabs can be a minute late, so nothing is put off there.
    if (since >= MIN_LOOK_MS || !this.#visible) this.#look();
    else this.#soon ??= setTimeout(() => this.#look(), MIN_LOOK_MS - since);
  }

  /** A change in the conversation, as opposed to typing or menus. Only the place is looked at. */
  #isActivity(record: MutationRecord): boolean {
    if (record.type === "attributes") return false;
    const main = this.#deps.document.querySelector("main");
    if (main && !main.contains(record.target)) return false;
    const composer = this.#composer;
    const box = composer?.closest("form, fieldset") ?? composer;
    return !box?.contains(record.target);
  }

  #look(): void {
    if (!this.#abort || this.#closed) return;
    if (this.#soon !== null) clearTimeout(this.#soon);
    this.#soon = null;
    const { document, clock } = this.#deps;
    const now = clock();
    this.#lastLook = now.mono;
    const activity = this.#activity;
    this.#activity = false;
    this.#checkAddress(now.at);
    if (this.#onChatPage) {
      const look = readPage(document, this.site, this.#key);
      this.#composer = look.composer;
      this.#turns = look.turns;
      const health = this.#health.update(now.at, look, this.#key, this.#visible);
      if (health.status !== "broken") this.#unrecognisedSince = null;
      this.#feed({
        kind: "page",
        ...now,
        activity,
        reading: {
          ...look.reading,
          ready: look.reading.ready && !this.#isStale(now.at),
          broken: health.status === "broken",
        },
      });
    }
    for (const handler of this.#changeHandlers) handler();
  }

  /** The address changes before the page does: the last turn of the old conversation may remain. */
  #isStale(at: number): boolean {
    if (this.#stale === null) return false;
    if (this.#stale.element.isConnected && at - this.#stale.since < STALE_MS) return true;
    this.#stale = null;
    return false;
  }

  // --- which conversation it is -----------------------------------------------------------------

  #checkAddress(at: number): void {
    const path = this.#deps.document.location.pathname;
    const onChatPage = this.site.isChatPage(path);
    const key = onChatPage ? this.site.conversationKey(path) : null;
    if (this.#entered && key === this.#key && onChatPage === this.#onChatPage) return;
    const phase = this.#detector.view().phase;
    const gotAddress =
      this.#entered &&
      onChatPage &&
      this.#onChatPage &&
      this.#key === null &&
      key !== null &&
      (phase === "submitted" || phase === "running") &&
      at - this.#navigationAt > NAVIGATION_MS;
    this.#onChatPage = onChatPage;
    this.#key = key;
    if (!onChatPage) {
      this.#switch += 1;
      this.#waiting = null;
      this.#entered = false;
      this.#leave("navigated_away");
      return;
    }
    this.#entered = true;
    void this.#open(key, gotAddress ? this.#detector.view().runId : null);
  }

  async #open(key: string | null, boundRun: string | null): Promise<void> {
    const turn = (this.#switch += 1);
    const enteredAt = this.#deps.clock();
    if (boundRun === null) this.#moveOn(enteredAt.at);
    this.#waiting = [];
    let conversation: Conversation;
    try {
      conversation = await this.#deps.conversations.open(key, boundRun);
    } catch {
      // Without the background worker the page can still be timed.
      const runId = boundRun ?? this.#deps.newId("run");
      conversation = { runId, known: false, openTask: null, passive: false };
    }
    if (turn !== this.#switch) return;
    // An older conversation after all: what was seen meanwhile cannot be assigned to either.
    const mistaken = boundRun !== null && conversation.known;
    const waiting = mistaken ? [] : (this.#waiting ?? []);
    this.#waiting = null;
    if (mistaken) this.#moveOn(enteredAt.at);
    if (boundRun === null || mistaken) {
      const { runId, openTask, passive } = conversation;
      this.#feed({
        kind: "enter",
        ...(mistaken ? this.#deps.clock() : enteredAt),
        runId,
        openTask,
        passive,
        visible: this.#visible,
      });
    }
    for (const signal of waiting) this.#feed(signal);
  }

  #moveOn(at: number): void {
    this.#leave("navigated_away");
    this.#health.reset();
    this.#unrecognisedSince = null;
    const element = this.#turns.lastAnswer ?? this.#turns.lastRequest;
    this.#stale = element ? { element, since: at } : null;
  }

  #leave(reason: "navigated_away" | "page_closed"): void {
    this.#run({ kind: "leave", ...this.#deps.clock(), reason });
  }

  #feed(signal: Signal): void {
    if (this.#waiting) this.#waiting.push(signal);
    else this.#run(signal);
  }

  #run(signal: Signal): void {
    for (const effect of this.#detector.handle(signal)) {
      if (effect.kind === "event") {
        for (const handler of this.#eventHandlers) handler(effect.event);
      } else if (effect.kind === "detached") {
        for (const handler of this.#detachHandlers) handler(effect);
      } else {
        this.#health.progressUnseen();
      }
    }
  }
}
