/**
 * Canonical events v1 (`packages/schemas/src/eta_schemas/events.py`), restricted to what a browser
 * can observe. `sanitizeEvent` rebuilds an event field by field, so nothing outside this list can be
 * stored, exported or sent.
 */
import { cleanModelLabel } from "./modelLabel.ts";

export const SOURCE_TYPE = "browser_observed";
/** One visible answer to one request. It may hide tool calls, which the page does not report. */
export const TASK_TYPE = "model_call";
export const TASK_CATEGORY = "chat_response";

export const SITE_IDS = ["chatgpt", "claude"] as const;
export type SiteId = (typeof SITE_IDS)[number];

export const PROVIDERS: Readonly<Record<SiteId, string>> = {
  chatgpt: "openai",
  claude: "anthropic",
};

export type EventType =
  "task_started" | "task_progress" | "task_completed" | "task_failed" | "task_cancelled";

export type EventStatus = "running" | "completed" | "failed" | "cancelled" | "unknown";

export const START_BASES = [
  /** The user pressed send and the page confirmed it. */
  "user_gesture",
  /** An idle, watched page began to answer without a gesture we recognised. */
  "observed_transition",
  /** The answer was already in progress when observation began. */
  "not_observed",
] as const;
export type StartBasis = (typeof START_BASES)[number];

/** Why an ending could not be verified. Such a task is never `completed`. */
export const END_REASONS = [
  "ended_while_not_observed",
  "finish_time_not_verified",
  "observation_gap",
  "clock_changed",
  "possibly_stopped",
  "no_finish_evidence",
  "no_progress_signal",
  "superseded",
  "conversation_changed",
  "page_not_recognised",
  "not_seen_again",
] as const;
export type EndReason = (typeof END_REASONS)[number];

export interface EventAttributes {
  adapter_version: string;
  extension_version: string;
  start_basis?: StartBasis;
  end_reason?: EndReason;
  /** Position of the request in its conversation. */
  conversation_turn?: number;
  page_visible_seconds?: number;
  model_id_basis?: "visible_label";
}

export interface CanonicalEvent {
  schema_version: "1.0";
  event_id: string;
  run_id: string;
  task_id: string;
  source_type: typeof SOURCE_TYPE;
  source_name: string;
  source_confidence: "observed";
  provider: string;
  model_id: string | null;
  task_type: typeof TASK_TYPE;
  task_category: typeof TASK_CATEGORY;
  event_type: EventType;
  status: EventStatus;
  occurred_at: string;
  observed_at: string;
  sequence: number;
  attributes: EventAttributes;
}

export const sourceName = (site: SiteId): string => `browser-extension/${site}`;

export function siteOf(event: CanonicalEvent): SiteId {
  return event.source_name === sourceName("claude") ? "claude" : "chatgpt";
}

const STATUSES: Readonly<Record<EventType, readonly EventStatus[]>> = {
  task_started: ["running"],
  task_progress: ["running", "unknown"],
  task_completed: ["completed"],
  task_failed: ["failed"],
  task_cancelled: ["cancelled"],
};

const ID = /^(evt|run|task)_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const VERSION = /^\d{1,4}\.\d{1,4}\.\d{1,4}$/;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

export const isId = (value: unknown, prefix: "evt" | "run" | "task"): value is string =>
  typeof value === "string" && value.startsWith(`${prefix}_`) && ID.test(value);

function utc(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? new Date(time).toISOString() : null;
}

const count = (value: unknown): value is number =>
  Number.isSafeInteger(value) && Number(value) >= 0;

/** Rebuilds an event from known fields and values only. `null` if it is not a valid one. */
export function sanitizeEvent(raw: unknown): CanonicalEvent | null {
  if (!isRecord(raw) || !isRecord(raw["attributes"])) return null;
  const attributes = raw["attributes"];
  const site = SITE_IDS.find((id) => raw["source_name"] === sourceName(id));
  const type = raw["event_type"] as EventType;
  const status = raw["status"] as EventStatus;
  const occurred = utc(raw["occurred_at"]);
  const observed = utc(raw["observed_at"]);
  if (
    site === undefined ||
    !Object.hasOwn(STATUSES, type) ||
    !STATUSES[type].includes(status) ||
    !isId(raw["event_id"], "evt") ||
    !isId(raw["run_id"], "run") ||
    !isId(raw["task_id"], "task") ||
    occurred === null ||
    observed === null ||
    !count(raw["sequence"]) ||
    typeof attributes["adapter_version"] !== "string" ||
    !VERSION.test(attributes["adapter_version"]) ||
    typeof attributes["extension_version"] !== "string" ||
    !VERSION.test(attributes["extension_version"])
  ) {
    return null;
  }
  const kept: EventAttributes = {
    adapter_version: attributes["adapter_version"],
    extension_version: attributes["extension_version"],
  };
  const basis = START_BASES.find((known) => known === attributes["start_basis"]);
  if (basis) kept.start_basis = basis;
  const reason = END_REASONS.find((known) => known === attributes["end_reason"]);
  if (reason) kept.end_reason = reason;
  const turn = attributes["conversation_turn"];
  if (count(turn)) kept.conversation_turn = turn;
  const visible = attributes["page_visible_seconds"];
  if (typeof visible === "number" && Number.isFinite(visible) && visible >= 0) {
    kept.page_visible_seconds = Math.round(visible * 10) / 10;
  }
  const model = typeof raw["model_id"] === "string" ? cleanModelLabel(raw["model_id"]) : null;
  if (model !== null) kept.model_id_basis = "visible_label";
  return {
    schema_version: "1.0",
    event_id: raw["event_id"],
    run_id: raw["run_id"],
    task_id: raw["task_id"],
    source_type: SOURCE_TYPE,
    source_name: sourceName(site),
    source_confidence: "observed",
    provider: PROVIDERS[site],
    model_id: model,
    task_type: TASK_TYPE,
    task_category: TASK_CATEGORY,
    event_type: type,
    status,
    occurred_at: occurred,
    observed_at: observed,
    sequence: raw["sequence"],
    attributes: kept,
  };
}
