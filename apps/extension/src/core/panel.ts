/** What the on-page panel says. Pure, so that every state can be tested without a page. */
import type { HealthReport } from "../adapters/types.ts";
import type { DetectorView, TaskView } from "./detector.ts";
import type { EndReason } from "./events.ts";
import {
  formatAtLeast,
  formatAtMost,
  formatClock,
  formatDuration,
  formatRange,
  plural,
} from "./format.ts";
import type { StoredForecast } from "./tasks.ts";

export type NoForecastReason =
  | "insufficient_history"
  | "outlasted_history"
  | "elapsed_unknown"
  | "predictor_missing"
  | "unavailable";

export type ForecastReply =
  | { kind: "forecast"; forecast: StoredForecast }
  /** `completed`: finished responses with a known duration on this device. */
  | { kind: "none"; reason: NoForecastReason; completed: number };

export interface PanelInput {
  now: number;
  siteLabel: string;
  verifiedOnLiveSite: boolean;
  health: HealthReport;
  detector: DetectorView;
  forecast: ForecastReply | null;
  /** First range given for the task, shown again when it has finished. */
  firstForecast: StoredForecast | null;
  /** Last submission seen while the page is not recognised. */
  unrecognisedSince: number | null;
  timeZone?: string;
}

export interface PanelView {
  tone: "measuring" | "estimate" | "quiet" | "done" | "unknown" | "warning";
  headline: string;
  /** Running timer or final duration; `null` if there is none. */
  elapsed: string | null;
  lines: string[];
  notes: string[];
  /** Spoken once when it changes. Contains no running time. */
  announcement: string;
}

export const RANGE_DEFINITION =
  "Range: 20th to 80th percentile. If this response completes, about 6 in 10 comparable ones end inside it.";
export const SOURCE_LABEL = "Browser-observed";
/** Comparable completions the predictor needs before it says anything. */
export const NEEDED_COMPLETIONS = 5;
const QUIET_MS = 3 * 60_000;
const EARLY_BELOW = 20;

export const END_REASON_TEXT: Readonly<Record<EndReason, string>> = {
  ended_while_not_observed: "It ended while this conversation was not open.",
  finish_time_not_verified: "It ended while the tab was hidden, so the time is not known.",
  observation_gap: "The computer slept or the tab was paused, so the time is not known.",
  clock_changed: "The computer's clock changed, so the time is not known.",
  possibly_stopped: "It may have been stopped with the Escape key.",
  no_finish_evidence: "The page did not show clearly that the response finished.",
  no_progress_signal: "The page did not show the response in progress.",
  superseded: "Another request was sent before it was seen to finish.",
  conversation_changed: "The page switched to another conversation.",
  page_not_recognised: "The page could no longer be read.",
  not_seen_again: "The conversation was not opened again within a day.",
};

const REFUSALS: Readonly<Record<NoForecastReason, (completed: number) => string>> = {
  insufficient_history: (completed) =>
    completed < NEEDED_COMPLETIONS
      ? `${plural(completed, "response")} timed so far on this device; an estimate needs at least ${NEEDED_COMPLETIONS}.`
      : `${plural(completed, "response")} timed so far, but too few are comparable.`,
  outlasted_history: () => "This one has taken longer than the comparable responses so far.",
  elapsed_unknown: () => "The time already spent is not known for this response.",
  predictor_missing: () => "This build does not include the on-device predictor.",
  unavailable: () => "The estimate could not be calculated. Timing continues.",
};

export function basedOn(forecast: StoredForecast): string {
  const groups = forecast.nGroups > 0 ? ` in ${plural(forecast.nGroups, "conversation")}` : "";
  return `Based on ${plural(forecast.nCompleted, "comparable response")}${groups}`;
}

export function rangeText(forecast: StoredForecast): string {
  const { p20, p80, p50 } = forecast;
  if (p20 !== null && p80 !== null) return `Likely ${formatRange(p20, p80)} remaining`;
  if (p20 !== null) return `Likely more than ${formatAtLeast(p20)} remaining`;
  if (p80 !== null) return `Likely less than ${formatAtMost(p80)} remaining`;
  return `Roughly ${formatAtMost(p50)} remaining`;
}

function finishWindow(forecast: StoredForecast, zone: string | undefined): string | null {
  if (forecast.p20 === null || forecast.p80 === null) return null;
  const near = forecast.p80 < 120;
  const from = formatClock(forecast.asOf + forecast.p20 * 1000, near, zone);
  const to = formatClock(forecast.asOf + forecast.p80 * 1000, near, zone);
  return from === to ? `Estimated finish ${to}` : `Estimated finish ${from}–${to}`;
}

/** The panel's content, or `null` when there is nothing worth showing. */
export function panelView(input: PanelInput): PanelView | null {
  const { detector, health, now } = input;
  const unverified = input.verifiedOnLiveSite
    ? []
    : [`${input.siteLabel} detection is not verified on the live site`];
  if (health.status === "broken") return brokenView(input, unverified);
  const task = detector.task;
  if (detector.phase === "ended" && task) return endedView(task, input, unverified);
  if (detector.phase === "submitted" || detector.phase === "resuming") {
    return measuring(null, [], unverified);
  }
  if (detector.phase !== "running" || !task) return null;

  const elapsed = formatDuration((now - (task.startedAt ?? task.firstSeenAt)) / 1000);
  if (task.startedAt === null) {
    return measuring(
      `at least ${elapsed}`,
      ["The start was not observed, so there is no estimate."],
      unverified,
    );
  }
  if (task.interrupted) {
    return measuring(
      elapsed,
      ["The computer slept or its clock changed. This response will not be timed."],
      unverified,
    );
  }
  const view = estimateView(elapsed, input, unverified);
  const quiet = now - task.quietSince;
  if (quiet < QUIET_MS) return view;
  const headline = `No observable progress for ${Math.floor(quiet / 60_000)} min; may be waiting or stalled`;
  return {
    ...view,
    tone: "quiet",
    headline,
    lines: [view.headline, ...view.lines],
    announcement: "No observable progress; may be waiting or stalled",
  };
}

function measuring(elapsed: string | null, lines: string[], unverified: string[]): PanelView {
  return {
    tone: "measuring",
    headline: "Measuring activity…",
    elapsed,
    lines,
    notes: [SOURCE_LABEL, ...unverified],
    announcement: "Measuring activity",
  };
}

function estimateView(elapsed: string, input: PanelInput, unverified: string[]): PanelView {
  const reply = input.forecast;
  if (reply === null) return measuring(elapsed, [], unverified);
  if (reply.kind === "none") {
    return {
      ...measuring(elapsed, [REFUSALS[reply.reason](reply.completed)], unverified),
      headline:
        reply.reason === "insufficient_history"
          ? "Not enough comparable data yet"
          : "No estimate for this response",
      announcement: "No estimate available",
    };
  }
  const forecast = reply.forecast;
  const finish = finishWindow(forecast, input.timeZone);
  return {
    tone: "estimate",
    headline: rangeText(forecast),
    elapsed,
    lines: [
      ...(finish ? [finish] : []),
      forecast.nCompleted < EARLY_BELOW
        ? "Early estimate (low confidence)"
        : "Limited confidence: not calibrated",
    ],
    notes: [
      `${SOURCE_LABEL} · ${basedOn(forecast)}`,
      RANGE_DEFINITION,
      `Updated ${formatClock(forecast.asOf, true, input.timeZone)}`,
      ...unverified,
    ],
    announcement: "Estimate available",
  };
}

function endedView(task: TaskView, input: PanelInput, unverified: string[]): PanelView {
  const seconds =
    task.startedAt !== null && task.endedAt !== null && task.outcome !== "unknown"
      ? (task.endedAt - task.startedAt) / 1000
      : null;
  const duration = seconds === null ? null : formatDuration(seconds);
  const lines: string[] = [];
  let headline: string;
  if (task.outcome === "unknown") {
    headline = "Finish time not verified";
    if (task.endReason) lines.push(END_REASON_TEXT[task.endReason]);
  } else {
    const verb = { completed: "Finished", failed: "Ended with an error", cancelled: "Stopped" }[
      task.outcome ?? "completed"
    ];
    const link = task.outcome === "completed" ? "in" : "after";
    headline = duration === null ? verb : `${verb} ${link} ${duration}`;
    if (duration === null) lines.push("The start was not observed, so there is no duration.");
  }
  const first = input.firstForecast;
  if (first && task.outcome === "completed") {
    lines.push(
      `Estimate after ${formatDuration(first.elapsedSeconds)}: ${rangeText(first).toLowerCase()}`,
    );
  }
  const hidden = seconds === null ? 0 : seconds - task.visibleSeconds;
  if (hidden >= 5) lines.push(`Page visible for ${formatDuration(task.visibleSeconds)} of it`);
  return {
    tone: task.outcome === "completed" ? "done" : "unknown",
    headline,
    elapsed: null,
    lines,
    notes: [SOURCE_LABEL, ...unverified],
    announcement: headline,
  };
}

function brokenView(input: PanelInput, unverified: string[]): PanelView {
  const { detector, now } = input;
  const running = detector.phase === "running" ? detector.task : null;
  const since = running?.startedAt ?? input.unrecognisedSince;
  return {
    tone: "warning",
    headline: `${input.siteLabel} page not recognised`,
    elapsed: since === null ? null : formatDuration((now - since) / 1000),
    lines: [
      since === null
        ? "The page may have changed. No estimate can be shown."
        : "Time since your last request. The finish cannot be detected.",
    ],
    notes: [
      `Not found: ${input.health.missing.map((name) => name.replaceAll("_", " ")).join(", ")}`,
      SOURCE_LABEL,
      ...unverified,
    ],
    announcement: "Page not recognised; no estimate",
  };
}
