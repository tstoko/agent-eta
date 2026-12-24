/** Turns stored quantiles and refusals into what is said about them. */
import { formatAtLeast, formatRange, formatWindow, parseTime, type Zone } from "./time.ts";

export const QUANTILES = "0.1,0.2,0.5,0.8,0.9";
export const RANGE_DEFINITION =
  "The range is the 20th to 80th percentile: if the task completes, about 6 in 10 comparable ones " +
  "end inside it.";

type Times = Record<string, string | null>;

export interface Window {
  /** 20th percentile; null if the snapshot does not have it. */
  low: number | null;
  middle: number;
  /** 80th percentile; null if history does not reach that far. */
  high: number | null;
}

export function windowOf(times: Times | null | undefined): Window | null {
  const middle = parseTime(times?.["p50"]);
  if (!times || middle === null) return null;
  return { low: parseTime(times["p20"]), middle, high: parseTime(times["p80"]) };
}

/** When a step starts. `ready`: it waits for no other step, so its start can be the present moment. */
export function startText(start: Window, ready: boolean, now: number, zone: Zone): string {
  const present =
    start.middle - now < 2_000 && (start.high ?? Infinity) - (start.low ?? start.middle) < 1_000;
  return ready && present ? "Can start now" : `about ${windowText(start, now, zone)}`;
}

/** `14:30–14:35`, `after 14:30`, `by 14:35`. */
export function windowText(w: Window, now: number, zone: Zone): string {
  if (w.high === null)
    return `after ${formatWindow(w.low ?? w.middle, w.low ?? w.middle, now, zone)}`;
  if (w.low === null) return `by ${formatWindow(w.high, w.high, now, zone)}`;
  return formatWindow(w.low, w.high, now, zone);
}

/** `Likely 6–11 min remaining`. */
export function remainingText(w: Window, now: number): string {
  const left = (at: number): number => (at - now) / 1000;
  if (w.high === null) {
    const least = left(w.low ?? w.middle);
    return least < 1
      ? "Longer than most comparable tasks"
      : `Likely more than ${formatAtLeast(least)} remaining`;
  }
  if (w.high <= now) return "Later than estimated";
  return `Likely ${formatRange(left(w.low ?? now), left(w.high))} remaining`;
}

const REASONS: Readonly<Record<string, string>> = {
  no_comparable_history: "Not enough comparable data yet: nothing comparable has run before.",
  no_completed_history: "Not enough comparable data yet: nothing comparable has completed.",
  effective_sample_size_below_minimum:
    "Not enough comparable data yet: about five comparable completed tasks are needed.",
  elapsed_exceeds_supported_history: "Already longer than every comparable task that completed.",
  median_beyond_supported_history: "Already longer than most of what comparable tasks support.",
  beyond_supported_history: "Longer than comparable history supports.",
  end_not_observed: "Its end was not observed, so there is no remaining time to estimate.",
  start_time_unknown: "When it starts is not known.",
  waiting_time_unknown: "Waiting for something outside the known graph.",
  blocked_time_unknown: "Blocked by something outside the known graph.",
  retry_not_started: "A retry was announced but has not started.",
  task_failed: "It failed and has not been started again.",
  task_cancelled: "It was cancelled.",
  dependency_cycle: "Its dependencies form a circle, so it can never start.",
  upstream_failed: "Something it depends on failed and has not been started again.",
  upstream_cancelled: "Something it depends on was cancelled.",
  upstream_dependency_cycle: "Something it depends on is part of a circle.",
  upstream_not_reported: "It depends on a task that has not been reported.",
  upstream_unpredictable: "The time of something it depends on is not known.",
  slot_unpredictable: "It is not known when a slot in its resource pool becomes free.",
  overtaken_by_a_dependent_task: "The run went on without this step.",
  no_graph: "No dependencies are known, so there may be more to come than is reported.",
  no_run: "There is no run yet.",
  no_open_tasks: "Nothing is running or planned, but the end was not reported.",
  run_finished: "The run has ended.",
  too_many_open_tasks: "More than 200 open tasks; that is not forecast.",
  all_known_tasks_completed: "All known steps are finished.",
  duration_unknown: "How long it takes is not known.",
  target_type_unknown: "Its task type is not known, so nothing is comparable.",
  elapsed_unknown: "How long it has been active is not known.",
};

export function reasonText(detail: string | null): string {
  if (detail === null) return "No estimate.";
  return REASONS[detail] ?? `No estimate: ${detail.replaceAll("_", " ")}.`;
}

/** A few words, for places where it is said about many steps at once. */
export function shortReason(detail: string | null): string {
  if (detail === "upstream_failed") return "Held up by a failed step";
  if (detail === "upstream_cancelled") return "Held up by a cancelled step";
  if (detail === "upstream_unpredictable") return "Depends on a step without an estimate";
  if (detail?.endsWith("_history") || detail === "effective_sample_size_below_minimum") {
    return "Not enough comparable data";
  }
  return reasonText(detail).replace(/\.$/, "");
}

/** The same about a whole run, where the reason lies in one of its steps. */
export function runReasonText(detail: string | null): string {
  const text = reasonText(detail);
  return /^(It|Its|When it|How long it) /.test(text) ? (RUN_REASONS[detail ?? ""] ?? text) : text;
}
const RUN_REASONS: Readonly<Record<string, string>> = {
  task_failed: "A step failed and has not been started again.",
  task_cancelled: "A step that others need was cancelled.",
  dependency_cycle: "Some dependencies form a circle, so those steps can never start.",
  end_not_observed: "The end of a step was not observed.",
};

/** True when silence is worth mentioning: the task has outlasted what is known. */
export const hasOutlasted = (detail: string | null): boolean =>
  detail === "elapsed_exceeds_supported_history" || detail === "median_beyond_supported_history";

export function confidenceText(label: string): string {
  if (label === "medium") return "Medium";
  return label === "limited_history" ? "Early estimate (low)" : "None";
}
