/**
 * Optional delivery of events to a server the user chose. Runs only in the background worker, only
 * after consent, and only while the browser permission for that server exists.
 */
import type { CanonicalEvent } from "../core/events.ts";
import { SYNC_OFF, CONSENT_VERSION, type SettingsStore } from "../storage/settings.ts";
import type { Store, SyncProblem, SyncProgress } from "../storage/store.ts";

export const QUEUE_LIMIT = 10_000;
const BATCH = 100;
/** Batches sent per run, so that one run ends well before the browser suspends the worker. */
const BATCHES_PER_RUN = 20;
const TIMEOUT_MS = 15_000;
/** After this many failures in a row nothing is sent until the user asks for it. */
export const MAX_ATTEMPTS = 10;
const FIRST_DELAY_MS = 30_000;
const LONGEST_DELAY_MS = 60 * 60_000;

const NO_PROGRESS: SyncProgress = {
  attempts: 0,
  nextAttemptAt: 0,
  problem: null,
  lastSuccessAt: null,
};
const LOOPBACK = new Set(["127.0.0.1", "localhost"]);

export interface Endpoint {
  /** Base address without a trailing slash. */
  base: string;
  /** Host permission it needs. */
  permission: string;
}

/**
 * Accepts loopback servers and those named when the extension was built (`allowed` origins). There is
 * no hosted service, and asking for every website would contradict the narrow permissions.
 */
export function parseEndpoint(input: string, allowed: readonly string[]): Endpoint | string {
  let url: URL;
  try {
    url = new URL(input.trim());
  } catch {
    return "Enter a complete address, for example http://127.0.0.1:8000";
  }
  if (url.username || url.password || url.search || url.hash) {
    return "The address must not contain a user name, a password or parameters";
  }
  const local = url.protocol === "http:" && LOOPBACK.has(url.hostname);
  if (!local && !(url.protocol === "https:" && allowed.includes(url.origin))) {
    return allowed.length === 0
      ? "This build can only send to a server on this computer (127.0.0.1 or localhost)"
      : `This build can only send to this computer or to ${allowed.join(", ")}`;
  }
  return {
    base: url.origin + url.pathname.replace(/\/+$/, ""),
    permission: `${url.protocol}//${url.hostname}/*`,
  };
}

export interface SyncStatus {
  state: "off" | "awaiting_permission" | "on";
  endpoint: string | null;
  /** Servers other than this computer that this build can send to. */
  allowedOrigins: readonly string[];
  hasApiKey: boolean;
  waiting: number;
  rejected: number;
  /** Events never queued because the queue was full. */
  overflow: number;
  problem: SyncProblem | null;
  /** Automatic attempts have ended. */
  stopped: boolean;
  nextAttemptAt: number | null;
  lastSuccessAt: number | null;
}

export interface SyncDeps {
  store: Store;
  settings: SettingsStore;
  allowedOrigins: readonly string[];
  fetch: typeof fetch;
  now: () => number;
  hasPermission: (pattern: string) => Promise<boolean>;
}

type Delivery =
  | { kind: "done"; rejected: Map<string, string> }
  | { kind: "split" }
  | { kind: "failed"; problem: SyncProblem };

export class SyncEngine {
  readonly #deps: SyncDeps;
  #running: Promise<void> | null = null;

  constructor(deps: SyncDeps) {
    this.#deps = deps;
  }

  /** The user agreed to the shown text. Nothing is sent before `activate` finds the permission. */
  async consent(endpointText: string, apiKey: string): Promise<Endpoint | string> {
    const { store, settings, allowedOrigins, now } = this.#deps;
    const endpoint = parseEndpoint(endpointText, allowedOrigins);
    if (typeof endpoint === "string") return endpoint;
    const key = apiKey.trim();
    if (!/^[\x21-\x7e]*$/.test(key)) return "The key contains characters that a key cannot have";
    await store.setMeta("apiKey", key === "" ? null : key);
    await store.setMeta("syncProgress", null);
    await settings.set({
      ...(await settings.get()),
      sync: {
        state: "awaiting_permission",
        endpoint: endpoint.base,
        consentAt: now(),
        consentVersion: CONSENT_VERSION,
      },
    });
    return endpoint;
  }

  /** Turns sync on once the browser permission exists. */
  async activate(): Promise<boolean> {
    const { settings } = this.#deps;
    const current = await settings.get();
    if (current.sync.state !== "awaiting_permission") return current.sync.state === "on";
    if (!(await this.#permitted(current.sync.endpoint))) return false;
    await settings.set({ ...current, sync: { ...current.sync, state: "on" } });
    return true;
  }

  /** Also deletes what is waiting and the key. */
  async turnOff(): Promise<Endpoint | null> {
    const { store, settings, allowedOrigins } = this.#deps;
    const current = await settings.get();
    await settings.set({ ...current, sync: SYNC_OFF });
    await store.setMeta("apiKey", null);
    await store.setMeta("syncProgress", null);
    await store.clearQueue();
    const endpoint = parseEndpoint(current.sync.endpoint ?? "", allowedOrigins);
    return typeof endpoint === "string" ? null : endpoint;
  }

  async isOn(): Promise<boolean> {
    return (await this.#deps.settings.get()).sync.state === "on";
  }

  async status(): Promise<SyncStatus> {
    const { store, settings } = this.#deps;
    const { sync } = await settings.get();
    const [counts, progress, key, overflow] = await Promise.all([
      store.queueCounts(),
      store.getMeta("syncProgress"),
      store.getMeta("apiKey"),
      store.getMeta("queueOverflow"),
    ]);
    const { attempts, nextAttemptAt, problem, lastSuccessAt } = progress ?? NO_PROGRESS;
    const stopped = attempts >= MAX_ATTEMPTS || problem === "unauthorized";
    return {
      state: sync.state,
      endpoint: sync.endpoint,
      allowedOrigins: this.#deps.allowedOrigins,
      hasApiKey: key !== null,
      ...counts,
      overflow: overflow ?? 0,
      problem,
      stopped,
      nextAttemptAt: problem === null || stopped ? null : nextAttemptAt,
      lastSuccessAt,
    };
  }

  /** The user asked to try again now. */
  async retry(): Promise<void> {
    const progress = await this.#deps.store.getMeta("syncProgress");
    if (progress) {
      await this.#deps.store.setMeta("syncProgress", {
        ...progress,
        attempts: 0,
        nextAttemptAt: 0,
        problem: null,
      });
    }
    await this.flush();
  }

  /** Sends what is due. Never throws; only one run at a time. */
  flush(): Promise<void> {
    this.#running ??= this.#flush()
      .catch(() => undefined)
      .finally(() => {
        this.#running = null;
      });
    return this.#running;
  }

  async #permitted(endpoint: string | null): Promise<boolean> {
    const parsed = parseEndpoint(endpoint ?? "", this.#deps.allowedOrigins);
    return typeof parsed !== "string" && (await this.#deps.hasPermission(parsed.permission));
  }

  async #flush(): Promise<void> {
    const { store, settings, now } = this.#deps;
    let size = BATCH;
    for (let i = 0; i < BATCHES_PER_RUN; i += 1) {
      const { sync } = await settings.get();
      if (sync.state !== "on" || sync.endpoint === null) return;
      const progress = (await store.getMeta("syncProgress")) ?? NO_PROGRESS;
      if (progress.attempts >= MAX_ATTEMPTS || progress.problem === "unauthorized") return;
      if (now() < progress.nextAttemptAt) return;
      const events = await store.waiting(size);
      if (events.length === 0) return;
      if (!(await this.#permitted(sync.endpoint))) {
        await store.setMeta("syncProgress", { ...progress, problem: "permission_missing" });
        return;
      }
      const delivery = await this.#send(sync.endpoint, events);
      // Turned off while the request was on its way: leave nothing behind.
      if (!(await this.isOn())) return;
      if (delivery.kind === "split") {
        size = Math.max(1, Math.floor(events.length / 2));
        continue;
      }
      if (delivery.kind === "failed") {
        const attempts = progress.attempts + 1;
        const delay = Math.min(FIRST_DELAY_MS * 2 ** (attempts - 1), LONGEST_DELAY_MS);
        await store.setMeta("syncProgress", {
          ...progress,
          attempts,
          problem: delivery.problem,
          nextAttemptAt: now() + delay,
        });
        return;
      }
      await store.settle(
        events.map((event) => event.event_id).filter((id) => !delivery.rejected.has(id)),
        delivery.rejected,
      );
      await store.setMeta("syncProgress", { ...NO_PROGRESS, lastSuccessAt: now() });
      size = Math.min(BATCH, size * 2);
    }
  }

  async #send(base: string, events: CanonicalEvent[]): Promise<Delivery> {
    const key = await this.#deps.store.getMeta("apiKey");
    let response: Response;
    let body: unknown;
    try {
      response = await this.#deps.fetch(`${base}/v1/events`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(key === null ? {} : { Authorization: `Bearer ${key}` }),
        },
        body: JSON.stringify({ events }),
        credentials: "omit",
        cache: "no-store",
        referrerPolicy: "no-referrer",
        // The key must not follow a redirect to another server.
        redirect: "error",
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      body = await response.json().catch(() => null);
    } catch {
      return { kind: "failed", problem: "unreachable" };
    }
    if (response.ok) return readReceipt(body, events);
    if (response.status === 401 || response.status === 403) {
      return { kind: "failed", problem: "unauthorized" };
    }
    if (response.status === 413 || response.status === 409 || response.status === 422) {
      // The server stores a batch completely or not at all, so the culprit is found by halving.
      if (events.length > 1) return { kind: "split" };
      const [event] = events as [CanonicalEvent];
      return { kind: "done", rejected: new Map([[event.event_id, `HTTP ${response.status}`]]) };
    }
    const temporary = response.status >= 500 || response.status === 429 || response.status === 408;
    return { kind: "failed", problem: temporary ? "unreachable" : "refused" };
  }
}

/** Only events the server names as stored leave the queue. */
function readReceipt(body: unknown, events: readonly CanonicalEvent[]): Delivery {
  const items: unknown = typeof body === "object" && body !== null && "items" in body && body.items;
  if (!Array.isArray(items)) return { kind: "failed", problem: "refused" };
  const states = new Map<unknown, unknown>(
    items.map((item: { event_id?: unknown; status?: unknown } | null) => [
      item?.event_id,
      item?.status,
    ]),
  );
  const rejected = new Map<string, string>();
  for (const { event_id: id } of events) {
    const state = states.get(id);
    if (state === "conflict") rejected.set(id, "conflict");
    else if (state !== "accepted" && state !== "duplicate") {
      return { kind: "failed", problem: "refused" };
    }
  }
  return { kind: "done", rejected };
}
