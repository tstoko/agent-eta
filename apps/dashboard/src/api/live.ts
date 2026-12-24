/**
 * Keeps the page informed about changes. The stream is read with `fetch`, because `EventSource`
 * cannot send the key as a header. If a stream cannot be kept open, for example behind a proxy that
 * holds answers back, changes are asked for every few seconds instead.
 */
import { ApiError, query, type Api } from "./client.ts";
import type { ChangesOut } from "./types.ts";

export interface SseMessage {
  id: string | null;
  event: string;
  data: string;
}

/** Splits a stream of text into messages, wherever its pieces were cut. */
export class SseParser {
  #rest = "";
  #id: string | null = null;
  #event = "";
  #data: string[] = [];

  push(text: string): SseMessage[] {
    const messages: SseMessage[] = [];
    this.#rest += text;
    // A "\r" at the very end may be the first half of a line break.
    const lines = this.#rest.split(/\r\n|\n|\r(?!$)/);
    this.#rest = lines.pop() ?? "";
    for (const line of lines) {
      if (line === "") {
        if (this.#data.length > 0) {
          messages.push({
            id: this.#id,
            event: this.#event || "message",
            data: this.#data.join("\n"),
          });
        }
        this.#id = null;
        this.#event = "";
        this.#data = [];
        continue;
      }
      const colon = line.indexOf(":");
      if (colon === 0) continue;
      const name = colon < 0 ? line : line.slice(0, colon);
      const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (name === "id") this.#id = value;
      else if (name === "event") this.#event = value;
      else if (name === "data") this.#data.push(value);
    }
    return messages;
  }
}

export interface LiveScope {
  workflow_id?: string;
  run_id?: string;
}

export type LiveState = "connecting" | "live" | "polling" | "reconnecting" | "paused";
export interface LiveStatus {
  state: LiveState;
  /** Since when, in local milliseconds. */
  since: number;
}

/** `null`: load everything again; it is not known what changed. */
export type LiveListener = (change: ChangesOut | null) => void;

export interface LiveTiming {
  firstRetryMs: number;
  longestRetryMs: number;
  /** Streams that end without a first message before polling is used. */
  failuresBeforePolling: number;
  pollMs: number;
  /** How long to poll before trying a stream again. */
  pollingMs: number;
  /** A stream must begin within this time. */
  helloMs: number;
  /** A hidden page gives its connection back after this time: browsers allow about six per site. */
  hiddenMs: number;
}

export const TIMING: LiveTiming = {
  firstRetryMs: 1_000,
  longestRetryMs: 15_000,
  failuresBeforePolling: 3,
  pollMs: 5_000,
  pollingMs: 60_000,
  helloMs: 10_000,
  hiddenMs: 10_000,
};

interface Hello {
  as_of: string;
  resumed: boolean;
  heartbeat_seconds: number;
}

class Stopped extends Error {}

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve();
    const done = (): void => {
      clearTimeout(timer);
      signal.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", done);
  });
}

export class Live {
  status: LiveStatus = { state: "connecting", since: Date.now() };
  readonly #api: Api;
  readonly #timing: LiveTiming;
  readonly #onServerTime: (asOf: string) => void;
  readonly #listeners = new Set<LiveListener>();
  readonly #watchers = new Set<() => void>();
  #scope: string | null = null;
  #running: AbortController | null = null;
  /** Newest change number known here; where to go on after an interruption. */
  #seq: string | null = null;
  #hidden = false;
  #hiddenTimer: ReturnType<typeof setTimeout> | undefined;

  constructor(
    api: Api,
    onServerTime: (asOf: string) => void = () => {},
    timing: Partial<LiveTiming> = {},
  ) {
    this.#api = api;
    this.#onServerTime = onServerTime;
    this.#timing = { ...TIMING, ...timing };
  }

  listen(listener: LiveListener): () => void {
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  }

  watchStatus = (watcher: () => void): (() => void) => {
    this.#watchers.add(watcher);
    return () => this.#watchers.delete(watcher);
  };

  /** Follow this part of the workspace. */
  follow(scope: LiveScope): void {
    const next = query({ ...scope });
    if (next === this.#scope && this.#running !== null) return;
    this.#scope = next;
    this.#seq = null;
    this.#restart();
  }

  setHidden(hidden: boolean): void {
    clearTimeout(this.#hiddenTimer);
    if (!hidden) {
      const was = this.#hidden;
      this.#hidden = false;
      if (was && this.#scope !== null) this.#restart();
      return;
    }
    this.#hiddenTimer = setTimeout(() => {
      this.#hidden = true;
      this.#running?.abort();
      this.#set("paused");
    }, this.#timing.hiddenMs);
  }

  stop(): void {
    clearTimeout(this.#hiddenTimer);
    this.#running?.abort();
    this.#running = null;
  }

  #restart(): void {
    this.#running?.abort();
    if (this.#hidden) return;
    this.#running = new AbortController();
    if (this.status.state !== "live") this.#set("connecting");
    void this.#run(this.#scope ?? "", this.#running.signal);
  }

  #set(state: LiveState): void {
    if (state === this.status.state) return;
    this.status = { state, since: Date.now() };
    for (const watcher of this.#watchers) watcher();
  }

  #tell(change: ChangesOut | null): void {
    for (const listener of [...this.#listeners]) listener(change);
  }

  async #run(scope: string, signal: AbortSignal): Promise<void> {
    let retry = this.#timing.firstRetryMs;
    let withoutHello = 0;
    while (!signal.aborted) {
      let greeted = false;
      try {
        await this.#read(scope, signal, () => {
          greeted = true;
          withoutHello = 0;
          retry = this.#timing.firstRetryMs;
        });
      } catch (error) {
        if (signal.aborted || error instanceof Stopped) return;
        if (error instanceof ApiError) {
          if (error.problem === "unauthorized") return;
          if (error.problem === "not_found" && scope !== "") {
            // It may still be reported: follow everything until the page is left.
            scope = "";
            this.#seq = null;
            continue;
          }
        }
      }
      if (signal.aborted) return;
      this.#set("reconnecting");
      if (!greeted) withoutHello += 1;
      if (withoutHello >= this.#timing.failuresBeforePolling) {
        if (!(await this.#poll(scope, signal))) return;
      }
      await pause(retry * (0.75 + Math.random() / 2), signal);
      retry = Math.min(retry * 2, this.#timing.longestRetryMs);
    }
  }

  /** One stream, until it ends or falls silent. */
  async #read(scope: string, signal: AbortSignal, onHello: () => void): Promise<void> {
    const silent = new AbortController();
    let patience = this.#timing.helloMs;
    let timer = setTimeout(() => silent.abort(), patience);
    const heard = (): void => {
      clearTimeout(timer);
      timer = setTimeout(() => silent.abort(), patience);
    };
    try {
      const response = await this.#api.request(`/v1/stream${scope}`, {
        headers: {
          Accept: "text/event-stream",
          ...(this.#seq === null ? {} : { "Last-Event-ID": this.#seq }),
        },
        signal: AbortSignal.any([signal, silent.signal]),
      });
      if (response.body === null) throw new Error("no body");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      const parser = new SseParser();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) return;
        if (signal.aborted) return;
        heard();
        for (const message of parser.push(decoder.decode(value, { stream: true }))) {
          if (message.id !== null) this.#seq = message.id;
          const data = JSON.parse(message.data) as { as_of?: string; reason?: string };
          if (data.as_of !== undefined) this.#onServerTime(data.as_of);
          if (message.event === "ready") {
            const hello = data as unknown as Hello;
            patience = hello.heartbeat_seconds * 2_500;
            heard();
            onHello();
            this.#set("live");
            if (!hello.resumed) this.#tell(null);
          } else if (message.event === "change") {
            this.#tell(data as unknown as ChangesOut);
          } else if (message.event === "closing") {
            if (data.reason === "key_revoked") {
              this.#api.rejectKey();
              throw new Stopped();
            }
            return;
          }
        }
      }
    } finally {
      clearTimeout(timer);
      silent.abort();
    }
  }

  /** Ask regularly for a while. False if there is no point in going on. */
  async #poll(scope: string, signal: AbortSignal): Promise<boolean> {
    const until = Date.now() + this.#timing.pollingMs;
    while (!signal.aborted && Date.now() < until) {
      try {
        const since = this.#seq === null ? "" : `${scope === "" ? "?" : "&"}since=${this.#seq}`;
        const change = await this.#api.get<ChangesOut>(`/v1/changes${scope}${since}`, {}, signal);
        this.#onServerTime(change.as_of);
        const first = this.#seq === null;
        this.#seq = String(change.seq);
        this.#set("polling");
        if (first || change.truncated) this.#tell(null);
        else if (change.runs.length + change.tasks.length + change.workflows.length > 0) {
          this.#tell(change);
        }
      } catch (error) {
        if (signal.aborted) return false;
        if (error instanceof ApiError && ["unauthorized", "not_found"].includes(error.problem)) {
          return false;
        }
        this.#set("reconnecting");
        return true; // the server is away: go back to trying a stream
      }
      await pause(this.#timing.pollMs, signal);
    }
    return !signal.aborted;
  }
}
