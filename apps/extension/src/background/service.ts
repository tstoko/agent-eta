/**
 * The background worker's logic. The browser may stop the worker at any moment, so nothing that
 * matters is kept in memory: every request is answered from the store.
 */
import type { ForecastFunction } from "@agent-eta/local-predictor";
import { SITES } from "../adapters/index.ts";
import type { Conversation, Detached } from "../adapters/browserAdapter.ts";
import { HEALTH_STATUSES, SIGNAL_NAMES } from "../adapters/types.ts";
import { DETACH_REASONS, INTERRUPTIONS } from "../core/detector.ts";
import type { Diagnostics } from "../adapters/diagnostics.ts";
import {
  SITE_IDS,
  isId,
  sanitizeEvent,
  siteOf,
  type CanonicalEvent,
  type EndReason,
  type SiteId,
} from "../core/events.ts";
import type { ForecastReply, NoForecastReason } from "../core/panel.ts";
import {
  describe as describeTask,
  rangeRecord,
  toObservation,
  toResumable,
  verifiedDuration,
  type Owner,
  type StoredForecast,
  type TaskRecord,
} from "../core/tasks.ts";
import type {
  ExportedTask,
  LocalExport,
  PageCommand,
  PageReplies,
  PageRequest,
  PageSettings,
  UiReplies,
  UiRequest,
  UiState,
} from "../messages.ts";
import { PANEL_CORNERS, type Settings, type SettingsStore } from "../storage/settings.ts";
import { healthKey, type Store, type Write } from "../storage/store.ts";
import { QUEUE_LIMIT, type SyncEngine } from "./sync.ts";

/** A page that has not reported for this long no longer owns its task. Hidden tabs report rarely. */
const OWNER_SILENT_MS = 3 * 60_000;
/** Same limit as the server: an open task that nobody saw for a day is given up. */
const NOT_SEEN_MS = 24 * 60 * 60_000;
const SHOWN_TASKS = 100;
const QUANTILES = [0.2, 0.5, 0.8] as const;

export interface Sender {
  site: SiteId;
  tabId: number;
}

export interface Platform {
  now: () => number;
  newId: (prefix: "evt" | "run" | "task") => string;
  extensionVersion: string;
  forecast: ForecastFunction | null;
  tabExists: (tabId: number) => Promise<boolean>;
  sitePermission: (site: SiteId) => Promise<boolean>;
  /** To every open page of a site. */
  tellPages: (site: SiteId, command: PageCommand) => Promise<void>;
  /** Asks the most recently used tab of a site that shows a conversation. */
  capture: (site: SiteId) => Promise<Diagnostics | null>;
}

export class Background {
  readonly #store: Store;
  readonly #settings: SettingsStore;
  readonly #sync: SyncEngine;
  readonly #platform: Platform;
  /** Writes of one task must not overtake each other. */
  #writes: Promise<unknown> = Promise.resolve();

  constructor(store: Store, settings: SettingsStore, sync: SyncEngine, platform: Platform) {
    this.#store = store;
    this.#settings = settings;
    this.#sync = sync;
    this.#platform = platform;
  }

  #inOrder<T>(work: () => Promise<T>): Promise<T> {
    const next = this.#writes.then(work, work);
    this.#writes = next.catch(() => undefined);
    return next;
  }

  // --- pages ------------------------------------------------------------------------------------

  async page<R extends PageRequest>(request: R, from: Sender): Promise<PageReplies[R["type"]]>;
  async page(request: PageRequest, from: Sender): Promise<PageReplies[PageRequest["type"]]> {
    const owner = { tabId: from.tabId, pageId: request.pageId, seenAt: this.#platform.now() };
    switch (request.type) {
      case "page/hello":
        return this.#pageSettings(from.site, await this.#settings.get());
      case "page/open":
        return this.#inOrder(() => this.#open(from.site, request.key, request.runId, owner));
      case "page/events":
        return this.#inOrder(() => this.#append(from.site, request.events, owner));
      case "page/seen": {
        const { taskId, lastObservedAt, visibleSeconds, interrupted } = request;
        await this.#inOrder(() =>
          this.#patchOwned(taskId, owner, { lastObservedAt, visibleSeconds, interrupted }),
        );
        return null;
      }
      case "page/detached":
        await this.#inOrder(() => this.#detach(request.detached, owner));
        return null;
      case "page/forecast":
        return this.#inOrder(() => this.#forecast(from.site, request.taskId));
      case "page/health":
        await this.#store.setMeta(healthKey(from.site), {
          report: {
            status: known(HEALTH_STATUSES, request.health.status) ?? "starting",
            missing: SIGNAL_NAMES.filter((name) => request.health.missing.includes(name)),
          },
          adapterVersion: SITES[from.site].adapterVersion,
          at: this.#platform.now(),
        });
        return null;
    }
  }

  #pageSettings(site: SiteId, settings: Settings): PageSettings {
    return { panel: settings.panel[site], corner: settings.corner };
  }

  /** Only a salted hash of the site's identifier is stored. It leaves neither store nor device. */
  async #conversationHash(site: SiteId, key: string): Promise<string> {
    let salt = await this.#store.getMeta("salt");
    if (salt === null) {
      salt = hex(crypto.getRandomValues(new Uint8Array(32)));
      await this.#store.setMeta("salt", salt);
    }
    const data = new TextEncoder().encode(`${salt}/${site}/${key}`);
    return hex(new Uint8Array(await crypto.subtle.digest("SHA-256", data)));
  }

  async #open(
    site: SiteId,
    key: string | null,
    runId: string | null,
    owner: Owner,
  ): Promise<Conversation> {
    const own = isId(runId, "run") ? runId : this.#platform.newId("run");
    if (key === null) return { runId: own, known: false, openTask: null, passive: false };
    const conversation = await this.#conversationHash(site, key);
    const known = await this.#store.runOf(conversation);
    if (known === null) {
      await this.#store.linkRun(conversation, own);
      return { runId: own, known: false, openTask: null, passive: false };
    }
    if (known === runId) return { runId: known, known: false, openTask: null, passive: false };
    const open = (await this.#openTasksOf(known)).at(0);
    if (!open) return { runId: known, known: true, openTask: null, passive: false };
    const passive = await this.#ownedByAnother(open, owner);
    if (!passive)
      await this.#store.write(open.taskId, { events: [], patch: { owner } }, QUEUE_LIMIT);
    return { runId: known, known: true, openTask: toResumable(open), passive };
  }

  /** Newest first. */
  async #openTasksOf(runId: string): Promise<TaskRecord[]> {
    const open = await this.#store.openTasks();
    return open
      .filter((task) => task.runId === runId)
      .sort((a, b) => b.firstSeenAt - a.firstSeenAt);
  }

  async #ownedByAnother(task: TaskRecord, page: Owner): Promise<boolean> {
    const { owner, detached } = task;
    if (owner === null || detached !== null || owner.pageId === page.pageId) return false;
    // A page that was reloaded or replaced in the same tab is gone.
    if (owner.tabId === page.tabId) return false;
    if (this.#platform.now() - owner.seenAt > OWNER_SILENT_MS) return false;
    return this.#platform.tabExists(owner.tabId);
  }

  async #append(
    site: SiteId,
    raw: readonly unknown[],
    owner: Owner,
  ): Promise<PageReplies["page/events"]> {
    const events = raw
      .map(sanitizeEvent)
      .filter((event): event is CanonicalEvent => event !== null && siteOf(event) === site);
    const [first] = events;
    if (!first || events.some((event) => event.task_id !== first.task_id))
      return { result: "gone" };
    const existing = await this.#store.task(first.task_id);
    let write: Write = { events, patch: { owner, detached: null } };
    if (existing === null) {
      // Without its beginning, a task was deleted by the user and must not come back.
      if (first.sequence !== 0) return { result: "gone" };
      const others = await this.#openTasksOf(first.run_id);
      for (const other of others) {
        const elsewhere = await this.#ownedByAnother(other, owner);
        if (elsewhere && first.attributes.start_basis !== "user_gesture") {
          return { result: "elsewhere" };
        }
        if (!elsewhere) await this.#giveUp(other, "superseded");
      }
      write = { events, patch: { owner, detached: null, sync: await this.#sync.isOn() } };
    } else if (existing.status === "running" && (await this.#ownedByAnother(existing, owner))) {
      return { result: "elsewhere" };
    }
    if (events.some((event) => event.status !== "running")) {
      write = { ...write, patch: { ...write.patch, owner: null } };
    }
    const record = await this.#store.write(first.task_id, write, QUEUE_LIMIT);
    if (record?.sync) void this.#sync.flush();
    return { result: "stored" };
  }

  async #patchOwned(
    taskId: string,
    owner: Owner,
    change: Pick<TaskRecord, "lastObservedAt" | "visibleSeconds" | "interrupted">,
  ): Promise<void> {
    const task = await this.#store.task(taskId);
    if (task?.status !== "running" || task.owner?.pageId !== owner.pageId) return;
    if (!Number.isFinite(change.lastObservedAt) || !Number.isFinite(change.visibleSeconds)) return;
    await this.#store.write(
      taskId,
      {
        events: [],
        patch: {
          visibleSeconds: change.visibleSeconds,
          interrupted: known(INTERRUPTIONS, change.interrupted),
          owner,
          lastObservedAt: Math.max(task.lastObservedAt, change.lastObservedAt),
        },
      },
      QUEUE_LIMIT,
    );
  }

  async #detach(detached: Detached, owner: Owner): Promise<void> {
    const task = await this.#store.task(detached.taskId);
    if (task?.status !== "running" || task.owner?.pageId !== owner.pageId) return;
    const { lastObservedAt, visibleSeconds } = detached;
    if (!Number.isFinite(lastObservedAt) || !Number.isFinite(visibleSeconds)) return;
    await this.#store.write(
      task.taskId,
      {
        events: [],
        patch: {
          lastObservedAt: Math.max(task.lastObservedAt, lastObservedAt),
          visibleSeconds,
          interrupted: known(INTERRUPTIONS, detached.interrupted),
          detached: known(DETACH_REASONS, detached.reason) ?? "page_closed",
          owner: null,
        },
      },
      QUEUE_LIMIT,
    );
  }

  /** Ends an open task as unknown at the last moment it was seen. */
  async #giveUp(task: TaskRecord, reason: EndReason): Promise<void> {
    const now = this.#platform.now();
    const event = sanitizeEvent({
      event_id: this.#platform.newId("evt"),
      run_id: task.runId,
      task_id: task.taskId,
      source_name: `browser-extension/${task.site}`,
      model_id: task.modelId,
      event_type: "task_progress",
      status: "unknown",
      occurred_at: new Date(task.lastObservedAt).toISOString(),
      observed_at: new Date(now).toISOString(),
      sequence: task.lastSequence + 1,
      attributes: {
        adapter_version: SITES[task.site].adapterVersion,
        extension_version: this.#platform.extensionVersion,
        end_reason: reason,
        ...(task.turn === null ? {} : { conversation_turn: task.turn }),
        page_visible_seconds: task.visibleSeconds,
      },
    });
    if (event) await this.#store.write(task.taskId, { events: [event] }, QUEUE_LIMIT);
  }

  // --- forecasts --------------------------------------------------------------------------------

  async #forecast(site: SiteId, taskId: string): Promise<PageReplies["page/forecast"]> {
    const tasks = await this.#store.tasks();
    const task = tasks.find((candidate) => candidate.taskId === taskId);
    // A page of one site gets no answer about the other, not even that the task exists.
    if (task && task.site !== site) {
      return { reply: { kind: "none", reason: "elapsed_unknown", completed: 0 }, first: null };
    }
    const history = tasks.map(toObservation).filter((observation) => observation !== null);
    const completed = history.filter(({ outcome }) => outcome === "completed").length;
    const none = (reason: NoForecastReason): PageReplies["page/forecast"] => ({
      reply: { kind: "none", reason, completed },
      first: task?.firstForecast ?? null,
    });
    const { forecast, now } = this.#platform;
    if (forecast === null) return none("predictor_missing");
    if (!task || task.startedAt === null || task.interrupted !== null)
      return none("elapsed_unknown");
    const asOf = now();
    const elapsedSeconds = Math.max(0, (asOf - task.startedAt) / 1000);
    let reply: ForecastReply;
    try {
      const made = forecast(
        {
          ...describeTask(task),
          targetType: "model_call",
          asOf,
          elapsedActiveSeconds: elapsedSeconds,
          excludeId: taskId,
        },
        history,
        QUANTILES,
      );
      if (made.reason === "insufficient_history") {
        const outlasted = made.detail === "elapsed_exceeds_supported_history";
        return none(outlasted ? "outlasted_history" : "insufficient_history");
      }
      if (made.reason !== null) return none("elapsed_unknown");
      const [p20, p50, p80] = QUANTILES.map((q) => {
        const seconds = made.remaining.find((entry) => entry.q === q)?.seconds ?? null;
        if (seconds !== null && !(Number.isFinite(seconds) && seconds >= 0)) {
          throw new Error("the predictor returned an impossible value");
        }
        return seconds;
      }) as [number | null, number | null, number | null];
      if (p50 === null) return none("insufficient_history");
      reply = {
        kind: "forecast",
        forecast: {
          asOf,
          elapsedSeconds,
          p20,
          p50,
          p80,
          nCompleted: made.nCompleted,
          nGroups: made.nGroups,
          effectiveSampleSize: made.effectiveSampleSize,
          method: made.method,
          predictorVersion: made.predictorVersion,
        } satisfies StoredForecast,
      };
    } catch {
      return none("unavailable");
    }
    let first = task.firstForecast;
    if (first === null && task.status === "running") {
      first = reply.forecast;
      await this.#store.write(taskId, { events: [], patch: { firstForecast: first } }, QUEUE_LIMIT);
    }
    return { reply, first };
  }

  // --- popup ------------------------------------------------------------------------------------

  async ui<R extends UiRequest>(request: R): Promise<UiReplies[R["type"]]>;
  async ui(request: UiRequest): Promise<UiReplies[UiRequest["type"]]> {
    switch (request.type) {
      case "ui/state":
        return this.#state();
      case "ui/panel": {
        const settings = await this.#settings.get();
        const panel = { ...settings.panel, [request.site]: request.shown };
        await this.#changeSettings({ ...settings, panel });
        return null;
      }
      case "ui/corner":
        if (PANEL_CORNERS.includes(request.corner)) {
          await this.#changeSettings({ ...(await this.#settings.get()), corner: request.corner });
        }
        return null;
      case "ui/delete-task":
        await this.#inOrder(() => this.#store.deleteTask(request.taskId));
        await this.#tellAll({ type: "forget", taskId: request.taskId });
        return null;
      case "ui/delete-all":
        await this.#inOrder(() => this.#store.deleteHistory());
        await this.#tellAll({ type: "forget", taskId: null });
        return null;
      case "ui/export":
        return this.#export();
      case "ui/capture":
        return this.#platform.capture(request.site);
      case "ui/sync-consent": {
        const endpoint = await this.#sync.consent(request.endpoint, request.apiKey);
        return typeof endpoint === "string"
          ? { problem: endpoint }
          : { permission: endpoint.permission };
      }
      case "ui/sync-activate": {
        const on = await this.#sync.activate();
        if (on) void this.#sync.flush();
        return on;
      }
      case "ui/sync-off": {
        const endpoint = await this.#inOrder(() => this.#sync.turnOff());
        return { permission: endpoint?.permission ?? null };
      }
      case "ui/sync-retry":
        await this.#sync.retry();
        return null;
    }
  }

  async #changeSettings(settings: Settings): Promise<void> {
    await this.#settings.set(settings);
    await Promise.all(
      SITE_IDS.map((site) =>
        this.#platform.tellPages(site, {
          type: "settings",
          settings: this.#pageSettings(site, settings),
        }),
      ),
    );
  }

  async #tellAll(command: PageCommand): Promise<void> {
    await Promise.all(SITE_IDS.map((site) => this.#platform.tellPages(site, command)));
  }

  async #state(): Promise<UiState> {
    const { now, extensionVersion, forecast, sitePermission } = this.#platform;
    const [settings, tasks, sync] = await Promise.all([
      this.#settings.get(),
      this.#store.tasks(),
      this.#sync.status(),
    ]);
    const sites = await Promise.all(
      Object.values(SITES).map(async (site) => {
        const health = await this.#store.getMeta(healthKey(site.id));
        return {
          id: site.id,
          label: site.label,
          permission: `${site.origin}/*`,
          granted: await sitePermission(site.id),
          verifiedOnLiveSite: site.verifiedOnLiveSite,
          adapterVersion: site.adapterVersion,
          panel: settings.panel[site.id],
          health: health?.report ?? null,
          healthAt: health?.at ?? null,
        };
      }),
    );
    return {
      now: now(),
      extensionVersion,
      hasPredictor: forecast !== null,
      corner: settings.corner,
      sites,
      tasks: tasks.sort((a, b) => b.firstSeenAt - a.firstSeenAt).slice(0, SHOWN_TASKS),
      taskCount: tasks.length,
      timedCount: tasks.filter((t) => t.status === "completed" && verifiedDuration(t) !== null)
        .length,
      ranges: rangeRecord(tasks),
      sync,
    };
  }

  async #export(): Promise<LocalExport> {
    const [events, tasks] = await Promise.all([this.#store.events(), this.#store.tasks()]);
    return {
      format: "agent-eta-local-export",
      version: 1,
      exported_at: new Date(this.#platform.now()).toISOString(),
      extension_version: this.#platform.extensionVersion,
      events,
      tasks: tasks.map(exportTask),
    };
  }

  // --- housekeeping -----------------------------------------------------------------------------

  /** The browser was started: no page from before exists any more. */
  async browserStarted(): Promise<void> {
    await this.#inOrder(async () => {
      for (const task of await this.#store.openTasks()) await this.#disown(task);
    });
    await this.tidy();
  }

  async tabClosed(tabId: number): Promise<void> {
    await this.#inOrder(async () => {
      for (const task of await this.#store.openTasks()) {
        if (task.owner?.tabId === tabId) await this.#disown(task);
      }
    });
  }

  async #disown(task: TaskRecord): Promise<void> {
    const patch = { owner: null, detached: task.detached ?? ("page_closed" as const) };
    await this.#store.write(task.taskId, { events: [], patch }, QUEUE_LIMIT);
  }

  async tidy(): Promise<void> {
    await this.#inOrder(async () => {
      const oldest = this.#platform.now() - NOT_SEEN_MS;
      for (const task of await this.#store.openTasks()) {
        if (task.lastObservedAt < oldest) await this.#giveUp(task, "not_seen_again");
      }
    });
    await this.#sync.flush();
  }
}

/** The value if it is one of the listed ones: pages cannot store free text. */
const known = <T>(list: readonly T[], value: unknown): T | null =>
  list.find((entry) => entry === value) ?? null;

/** Which tab reported a task and whether it is sent somewhere concerns only this browser. */
function exportTask(task: TaskRecord): ExportedTask {
  const copy: Partial<TaskRecord> = { ...task };
  delete copy.owner;
  delete copy.sync;
  return copy as ExportedTask;
}

const hex = (bytes: Uint8Array): string =>
  [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
