/** How a task or run is presented. Never says "running" about something that is not. */

export type Tone = "active" | "waiting" | "problem" | "failed" | "done" | "quiet";

export interface StateView {
  key: string;
  label: string;
  tone: Tone;
  /** Name of the icon, so that colour is never the only difference. */
  icon:
    | "running"
    | "queued"
    | "waiting"
    | "blocked"
    | "retry"
    | "done"
    | "failed"
    | "cancelled"
    | "unknown"
    | "planned";
}

const STATES: Readonly<Record<string, StateView>> = {
  pending: { key: "pending", label: "Not started", tone: "waiting", icon: "queued" },
  running: { key: "running", label: "Running", tone: "active", icon: "running" },
  waiting: { key: "waiting", label: "Waiting", tone: "waiting", icon: "waiting" },
  blocked: { key: "blocked", label: "Blocked", tone: "problem", icon: "blocked" },
  retrying: { key: "retrying", label: "Retry announced", tone: "problem", icon: "retry" },
  completed: { key: "completed", label: "Finished", tone: "done", icon: "done" },
  failed: { key: "failed", label: "Failed", tone: "failed", icon: "failed" },
  cancelled: { key: "cancelled", label: "Cancelled", tone: "quiet", icon: "cancelled" },
};
const UNKNOWN: StateView = { key: "unknown", label: "Unknown", tone: "quiet", icon: "unknown" };
const UNVERIFIED: StateView = {
  key: "unverified",
  label: "Finish not verified",
  tone: "quiet",
  icon: "unknown",
};
const PLANNED: StateView = { key: "planned", label: "Planned", tone: "quiet", icon: "planned" };
const IDLE_RUN: StateView = {
  key: "idle",
  label: "No active task",
  tone: "quiet",
  icon: "unknown",
};

const ENDED = new Set(["completed", "failed", "cancelled"]);
export const hasEnded = (status: string): boolean => ENDED.has(status);

export interface Stateful {
  status: string;
  end_reason?: string | null;
  planned?: boolean;
}

export function stateOf(task: Stateful): StateView {
  if (task.planned) return PLANNED;
  if (task.end_reason && !hasEnded(task.status)) return UNVERIFIED;
  return STATES[task.status] ?? UNKNOWN;
}

/**
 * A run stays open on the server until its end is reported, which a browser conversation never
 * does. Without an active task it is not shown as running.
 */
export function stateOfRun(status: string, tasks?: readonly Stateful[]): StateView {
  if (hasEnded(status) || tasks === undefined) return STATES[status] ?? UNKNOWN;
  const active = tasks.some((t) => {
    const { key } = stateOf(t);
    return !hasEnded(key) && key !== "unverified" && key !== "unknown";
  });
  return active ? (STATES["running"] ?? UNKNOWN) : IDLE_RUN;
}

const SOURCES: Readonly<Record<string, string>> = {
  browser_observed: "Browser-observed",
  sdk_instrumented: "SDK-instrumented",
  otel_imported: "OpenTelemetry-imported",
  manual: "Reported manually",
  public_dataset: "Public dataset",
  customer_import: "Imported trace",
  benchmark_run: "Benchmark run",
};
export const sourceLabel = (type: string | null): string =>
  type === null ? "Source unknown" : (SOURCES[type] ?? type);

const TYPES: Readonly<Record<string, string>> = {
  model_call: "Model call",
  agent_run: "Agent run",
  tool_call: "Tool call",
  user_defined: "User-defined task",
  workflow: "Whole workflow run",
};
export const typeLabel = (type: string | null): string =>
  type === null ? "Type unknown" : (TYPES[type] ?? type);

const END_REASONS: Readonly<Record<string, string>> = {
  ended_while_not_observed: "It ended while the page was not being watched.",
  finish_time_not_verified: "It ended, but when could not be verified.",
  observation_gap: "The page was not watched for a while, for example because the computer slept.",
  clock_changed: "The computer's clock was changed meanwhile.",
  possibly_stopped: "It may have been stopped.",
  no_finish_evidence: "The page gave no clear sign that it finished.",
  no_progress_signal: "The page gave no clear sign of progress.",
  superseded: "Another response took its place.",
  conversation_changed: "The conversation was left.",
  page_not_recognised: "The page was no longer recognised.",
  not_seen_again: "It was not seen again.",
};
export const endReasonText = (reason: string): string =>
  END_REASONS[reason] ?? reason.replaceAll("_", " ");

/** What to call a task: its step, its kind of work, or its type. Ids are shown next to it. */
export function taskName(task: {
  task_key: string | null;
  task_id: string | null;
  task_category?: string | null;
}): string {
  return task.task_key ?? task.task_category?.replaceAll("_", " ") ?? task.task_id ?? "Unnamed";
}

/** The end of an id, enough to tell neighbours apart. */
export const shortId = (id: string): string => (id.length <= 14 ? id : `…${id.slice(-8)}`);
