/** Content script: connects the adapter of this site with the background worker and the panel. */
import { BrowserAdapter, type AdapterView } from "../adapters/browserAdapter.ts";
import { siteForOrigin } from "../adapters/index.ts";
import type { SiteProfile } from "../adapters/types.ts";
import { systemClock } from "../core/clock.ts";
import { panelView, type ForecastReply } from "../core/panel.ts";
import type { StoredForecast } from "../core/tasks.ts";
import type { PageCommand, PageReplies, PageRequest, PageSettings, Reply } from "../messages.ts";
import { Outbox } from "./outbox.ts";
import { Overlay } from "./overlay.ts";

const FORECAST_EVERY_MS = 10_000;
const SEEN_EVERY_MS = 15_000;
const LOOKUP_PATIENCE_MS = 3_000;
/** The background worker may still be starting when the page is ready. */
const HELLO_RETRY_MS = [1_000, 5_000, 15_000];

const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

type WithoutPage<T> = T extends unknown ? Omit<T, "pageId"> : never;

/** False once the extension was updated or removed while this page stayed open. */
const connected = (): boolean => chrome.runtime?.id !== undefined;

// The script can be injected twice: once registered, once into tabs that were already open.
const once = Symbol.for("agent-eta/content");
const scope = globalThis as unknown as Record<symbol, boolean | undefined>;

class ContentScript {
  readonly #pageId = crypto.randomUUID();
  readonly #adapter: BrowserAdapter;
  readonly #overlay: Overlay;
  readonly #outbox = new Outbox<PageRequest>((message) => this.#deliver(message));
  #settings: PageSettings = { panel: false, corner: "bottom-right" };
  #forecast: { taskId: string; askedAt: number; reply: ForecastReply | null } | null = null;
  #first: StoredForecast | null = null;
  #stopped = false;
  #seenAt = 0;
  #health = "";
  /** What the user closed the panel for. */
  #dismissed: string | null = null;

  constructor(site: SiteProfile) {
    this.#adapter = new BrowserAdapter(site, {
      document,
      clock: systemClock,
      newId: (prefix) => `${prefix}_${crypto.randomUUID()}`,
      extensionVersion: chrome.runtime.getManifest().version,
      conversations: {
        open: async (key, runId) => {
          // A task left a moment ago must be stored before it can be found again.
          await Promise.race([this.#outbox.settled(), wait(LOOKUP_PATIENCE_MS)]);
          return this.#ask({ type: "page/open", key, runId });
        },
      },
    });
    this.#overlay = new Overlay(document, {
      onResize: () => this.#draw(),
      onDismiss: () => {
        this.#dismissed = this.#subject(this.#adapter.view());
        this.#draw();
      },
    });
  }

  async start(): Promise<void> {
    this.#adapter.onEvent((event) => this.#push({ type: "page/events", events: [event] }));
    this.#adapter.onDetached((detached) => this.#push({ type: "page/detached", detached }));
    this.#adapter.onChange(() => this.#update());
    chrome.runtime.onMessage.addListener(this.#listen);
    this.#settings = await this.#hello();
    if (this.#stopped) return;
    await this.#adapter.start();
    // After the adapter's own listener, which has reported the open task by then.
    window.addEventListener("pagehide", () => this.#outbox.hurry(), { capture: true });
  }

  async #hello(): Promise<PageSettings> {
    for (const delay of HELLO_RETRY_MS) {
      try {
        return await this.#ask({ type: "page/hello" });
      } catch {
        await wait(delay);
      }
    }
    return this.#ask({ type: "page/hello" });
  }

  readonly #listen = (
    command: PageCommand,
    sender: chrome.runtime.MessageSender,
    reply: (value: unknown) => void,
  ): void => {
    if (sender.id === chrome.runtime.id) this.#obey(command, reply);
  };

  async #stop(): Promise<void> {
    this.#stopped = true;
    // Allows a new start in this page if the site is turned on again.
    scope[once] = false;
    if (connected()) chrome.runtime.onMessage.removeListener(this.#listen);
    await this.#adapter.stop();
    this.#outbox.hurry();
    this.#overlay.remove();
  }

  #obey(command: PageCommand, reply: (value: unknown) => void): void {
    switch (command.type) {
      case "settings":
        this.#settings = command.settings;
        this.#draw();
        break;
      case "forget":
        if (command.taskId === null || command.taskId === this.#forecast?.taskId) {
          this.#forecast = null;
          this.#first = null;
        }
        if (
          command.taskId === null ||
          command.taskId === this.#adapter.view().detector.task?.taskId
        ) {
          this.#adapter.forgetTask();
        }
        this.#draw();
        break;
      case "capture":
        reply(this.#adapter.capture());
        break;
      case "stop":
        if (command.site === this.#adapter.site.id) void this.#stop();
        break;
    }
  }

  async #ask<R extends WithoutPage<PageRequest>>(request: R): Promise<PageReplies[R["type"]]> {
    const message = { ...request, pageId: this.#pageId };
    const reply = await chrome.runtime.sendMessage<
      unknown,
      Reply<PageReplies[R["type"]]> | undefined
    >(message);
    if (!reply?.ok) throw new Error("the background worker did not answer");
    return reply.value;
  }

  #push(request: WithoutPage<PageRequest>): void {
    this.#outbox.push({ ...request, pageId: this.#pageId } as PageRequest);
  }

  async #deliver(message: PageRequest): Promise<void> {
    const value = await this.#ask(message);
    if (message.type !== "page/events") return;
    const { result } = value as PageReplies["page/events"];
    const taskId = message.events[0]?.task_id;
    if (taskId !== this.#adapter.view().detector.task?.taskId) return;
    if (result === "gone") this.#adapter.forgetTask();
    if (result === "elsewhere") this.#adapter.yieldTask();
  }

  #update(): void {
    if (!connected()) {
      void this.#stop();
      return;
    }
    const view = this.#adapter.view();
    const now = Date.now();
    const { phase, task, passive } = view.detector;
    if (phase === "submitted" || (task && this.#dismissed !== this.#subject(view))) {
      this.#dismissed = null;
    }
    if (view.onChatPage) {
      const health = JSON.stringify(view.health);
      if (health !== this.#health && view.health.status !== "starting") {
        this.#health = health;
        this.#push({ type: "page/health", health: view.health });
      }
    }
    if (phase === "running" && task) {
      if (!passive && now - this.#seenAt >= SEEN_EVERY_MS) {
        this.#seenAt = now;
        const { taskId, lastObservedAt, visibleSeconds, interrupted } = task;
        this.#push({ type: "page/seen", taskId, lastObservedAt, visibleSeconds, interrupted });
      }
      const isNew = this.#forecast?.taskId !== task.taskId;
      const due = now - (this.#forecast?.askedAt ?? 0) >= FORECAST_EVERY_MS;
      const visible = document.visibilityState === "visible";
      if (task.startedAt !== null && !task.interrupted && (isNew || (due && visible))) {
        void this.#askForecast(task.taskId, now, isNew);
      }
    }
    this.#draw();
  }

  async #askForecast(taskId: string, now: number, isNew: boolean): Promise<void> {
    if (isNew) this.#first = null;
    const asked = { taskId, askedAt: now, reply: isNew ? null : (this.#forecast?.reply ?? null) };
    this.#forecast = asked;
    try {
      await this.#outbox.settled();
      const { reply, first } = await this.#ask({ type: "page/forecast", taskId });
      if (this.#forecast !== asked) return;
      asked.reply = reply;
      this.#first = first;
      this.#draw();
    } catch {
      // Keeps the last answer and its time; asked again soon.
    }
  }

  /** What the panel is about, so that hiding it lasts exactly as long as that. */
  #subject(view: AdapterView): string {
    return view.health.status === "broken" ? "broken" : (view.detector.task?.taskId ?? "none");
  }

  #draw(): void {
    const view = this.#adapter.view();
    const { site } = this.#adapter;
    const taskId = view.detector.task?.taskId;
    const isCurrent = taskId !== undefined && this.#forecast?.taskId === taskId;
    const hidden =
      !this.#settings.panel || !view.onChatPage || this.#dismissed === this.#subject(view);
    this.#overlay.show(
      hidden
        ? null
        : panelView({
            now: Date.now(),
            siteLabel: site.label,
            verifiedOnLiveSite: site.verifiedOnLiveSite,
            health: view.health,
            detector: view.detector,
            forecast: isCurrent ? (this.#forecast?.reply ?? null) : null,
            firstForecast: isCurrent ? this.#first : null,
            unrecognisedSince: view.unrecognisedSince,
          }),
      this.#settings.corner,
      hidden ? null : this.#adapter.composerBox(),
    );
  }
}

const site = siteForOrigin(location.origin);
if (site && window.top === window && !scope[once]) {
  scope[once] = true;
  new ContentScript(site).start().catch(() => {
    scope[once] = false;
  });
}
