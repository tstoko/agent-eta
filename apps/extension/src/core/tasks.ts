/** Stored tasks, derived from their events, and their use as history. */
import type { Observation } from "@agent-eta/local-predictor";
import {
  SOURCE_TYPE,
  TASK_CATEGORY,
  TASK_TYPE,
  siteOf,
  type CanonicalEvent,
  type EndReason,
  type EventStatus,
  type SiteId,
} from "./events.ts";
import type { DetachReason, Interruption, ResumableTask } from "./detector.ts";

/** A range that was given for a task, kept to compare it with what happened. */
export interface StoredForecast {
  asOf: number;
  elapsedSeconds: number;
  /** Seconds that remained, by quantile. */
  p20: number | null;
  p50: number;
  p80: number | null;
  nCompleted: number;
  nGroups: number;
  effectiveSampleSize: number;
  method: string;
  predictorVersion: string;
}

export interface Owner {
  tabId: number;
  /** New for every load of a page. */
  pageId: string;
  seenAt: number;
}

export interface TaskRecord {
  taskId: string;
  runId: string;
  site: SiteId;
  provider: string;
  modelId: string | null;
  status: EventStatus;
  /** `null` when the start was not observed. */
  startedAt: number | null;
  firstSeenAt: number;
  endedAt: number | null;
  lastObservedAt: number;
  visibleSeconds: number;
  endReason: EndReason | null;
  turn: number | null;
  lastSequence: number;
  /** The page that currently reports this task. */
  owner: Owner | null;
  /** Why an open task is not being observed. */
  detached: DetachReason | null;
  interrupted: Interruption | null;
  /** Created while sync was on. Earlier tasks are never sent. */
  sync: boolean;
  firstForecast: StoredForecast | null;
}

export function applyEvents(
  previous: TaskRecord | null,
  events: readonly CanonicalEvent[],
): TaskRecord | null {
  let record = previous;
  for (const event of [...events].sort((a, b) => a.sequence - b.sequence)) {
    const at = Date.parse(event.occurred_at);
    record ??= {
      taskId: event.task_id,
      runId: event.run_id,
      site: siteOf(event),
      provider: event.provider,
      modelId: null,
      status: "running",
      startedAt: null,
      firstSeenAt: at,
      endedAt: null,
      lastObservedAt: at,
      visibleSeconds: 0,
      endReason: null,
      turn: null,
      lastSequence: -1,
      owner: null,
      detached: null,
      interrupted: null,
      sync: false,
      firstForecast: null,
    };
    if (event.sequence <= record.lastSequence || record.status !== "running") continue;
    record = {
      ...record,
      lastSequence: event.sequence,
      status: event.status,
      modelId: event.model_id ?? record.modelId,
      turn: event.attributes.conversation_turn ?? record.turn,
      visibleSeconds: event.attributes.page_visible_seconds ?? record.visibleSeconds,
      lastObservedAt: Math.max(record.lastObservedAt, at),
    };
    if (event.event_type === "task_started") record.startedAt = at;
    if (event.status !== "running") {
      record.endedAt = at;
      record.endReason = event.attributes.end_reason ?? null;
      record.owner = null;
      record.detached = null;
    }
  }
  return record;
}

/** Seconds from the observed start to the verified end, or `null`. */
export function verifiedDuration(record: TaskRecord): number | null {
  if (record.status === "running" || record.status === "unknown") return null;
  if (record.startedAt === null || record.endedAt === null) return null;
  const seconds = (record.endedAt - record.startedAt) / 1000;
  return seconds > 0 ? seconds : null;
}

export function toObservation(record: TaskRecord): Observation | null {
  if (record.startedAt === null) return null;
  const verified = verifiedDuration(record);
  const known = record.status !== "running" && record.status !== "unknown";
  if (known && verified === null) return null;
  const until = known && record.endedAt !== null ? record.endedAt : record.lastObservedAt;
  const durationSeconds = verified ?? (until - record.startedAt) / 1000;
  if (durationSeconds <= 0) return null;
  return {
    observationId: record.taskId,
    targetType: TASK_TYPE,
    durationSeconds,
    outcome: !known ? "open" : record.status === "completed" ? "completed" : "stopped",
    availableAt: until,
    ...describe(record),
  };
}

export function describe(record: TaskRecord) {
  return {
    stratum: SOURCE_TYPE,
    taskCategory: TASK_CATEGORY,
    provider: record.provider,
    modelId: record.modelId,
    numeric: {},
    categorical: {},
    group: record.runId,
  };
}

export function toResumable(record: TaskRecord): ResumableTask {
  return {
    taskId: record.taskId,
    startedAt: record.startedAt,
    turn: record.turn,
    modelId: record.modelId,
    lastSequence: record.lastSequence,
    lastObservedAt: record.lastObservedAt,
    visibleSeconds: record.visibleSeconds,
    interrupted: record.interrupted,
  };
}

/** How often the first range given for a finished task contained what happened. */
export function rangeRecord(records: readonly TaskRecord[]): { inside: number; total: number } {
  let inside = 0;
  let total = 0;
  for (const record of records) {
    const forecast = record.firstForecast;
    if (record.status !== "completed" || record.endedAt === null || forecast === null) continue;
    if (forecast.p20 === null || forecast.p80 === null) continue;
    const remained = (record.endedAt - forecast.asOf) / 1000;
    if (remained < 0) continue;
    total += 1;
    if (remained >= forecast.p20 && remained <= forecast.p80) inside += 1;
  }
  return { inside, total };
}
