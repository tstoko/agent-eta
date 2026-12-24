/** Local persistence of the extension. Implemented on IndexedDB in the extension's own origin. */
import type { CanonicalEvent, SiteId } from "../core/events.ts";
import type { TaskRecord } from "../core/tasks.ts";
import type { HealthReport } from "../adapters/types.ts";

export interface QueueEntry {
  eventId: string;
  /** `rejected`: the server refused this event; it is not sent again. */
  state: "waiting" | "rejected";
  reason: string | null;
}

export interface SyncProgress {
  /** Failed deliveries in a row. */
  attempts: number;
  nextAttemptAt: number;
  problem: SyncProblem | null;
  lastSuccessAt: number | null;
}
export type SyncProblem = "unreachable" | "unauthorized" | "refused" | "permission_missing";

/** Small values that must not be readable by content scripts, unlike `chrome.storage`. */
export interface MetaValues {
  /** Makes conversation identifiers unrecognisable in the store. */
  salt: string;
  apiKey: string;
  syncProgress: SyncProgress;
  /** Set when events could not be queued because the queue was full. */
  queueOverflow: number;
  "health/chatgpt": StoredHealth;
  "health/claude": StoredHealth;
}
export interface StoredHealth {
  report: HealthReport;
  adapterVersion: string;
  at: number;
}
export const healthKey = (site: SiteId): `health/${SiteId}` => `health/${site}`;

export interface Write {
  events: readonly CanonicalEvent[];
  /** Applied to the record after the events. */
  patch?: Partial<Omit<TaskRecord, "taskId" | "runId">>;
}

export interface Store {
  /** Stores events, the task derived from them and their queue entries, or nothing at all. */
  write(taskId: string, write: Write, queueLimit: number): Promise<TaskRecord | null>;
  task(taskId: string): Promise<TaskRecord | null>;
  tasks(): Promise<TaskRecord[]>;
  openTasks(): Promise<TaskRecord[]>;
  events(): Promise<CanonicalEvent[]>;
  deleteTask(taskId: string): Promise<void>;
  /** History, queue and conversation links. Settings and the sync key stay. */
  deleteHistory(): Promise<void>;

  runOf(conversation: string): Promise<string | null>;
  linkRun(conversation: string, runId: string): Promise<void>;

  /** Oldest waiting events, at most `limit`. */
  waiting(limit: number): Promise<CanonicalEvent[]>;
  settle(delivered: readonly string[], rejected: ReadonlyMap<string, string>): Promise<void>;
  queueCounts(): Promise<{ waiting: number; rejected: number }>;
  clearQueue(): Promise<void>;

  getMeta<K extends keyof MetaValues>(key: K): Promise<MetaValues[K] | null>;
  setMeta<K extends keyof MetaValues>(key: K, value: MetaValues[K] | null): Promise<void>;
}
