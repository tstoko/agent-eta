/** Wording of the popup, kept apart from its layout. */
import { END_REASON_TEXT, rangeText } from "../core/panel.ts";
import { formatClock, formatDuration, plural } from "../core/format.ts";
import { verifiedDuration, type TaskRecord } from "../core/tasks.ts";
import type { SiteState, UiState } from "../messages.ts";
import type { SyncStatus } from "../background/sync.ts";

export const siteStatus = (site: SiteState): { text: string; warn: boolean } => {
  if (!site.granted) return { text: "Off. The extension cannot see this site.", warn: false };
  if (!site.health) return { text: "On. Reload or open a chat to begin.", warn: false };
  const names = site.health.missing.map((name) => name.replaceAll("_", " ")).join(", ");
  switch (site.health.status) {
    case "broken":
      return { text: `Page not recognised. Not found: ${names}. No estimates.`, warn: true };
    case "degraded":
      return { text: `Page partly recognised. Uncertain: ${names}.`, warn: true };
    default:
      return { text: "On. The page was recognised at the last visit.", warn: false };
  }
};

export function outcomeText(task: TaskRecord, now: number): string {
  const seconds = verifiedDuration(task);
  switch (task.status) {
    case "running": {
      if (task.detached !== null) {
        return `Not seen since ${formatClock(task.lastObservedAt)}; may still be running`;
      }
      if (task.startedAt === null) return "Running, start not observed";
      return `Running for ${formatDuration((now - task.startedAt) / 1000)}`;
    }
    case "completed":
      return seconds === null
        ? "Finished, start not observed"
        : `Finished in ${formatDuration(seconds)}`;
    case "cancelled":
      return seconds === null ? "Stopped" : `Stopped after ${formatDuration(seconds)}`;
    case "failed":
      return seconds === null ? "Error" : `Error after ${formatDuration(seconds)}`;
    case "unknown":
      return "Finish time not verified";
  }
}

export function taskDetail(task: TaskRecord): string | null {
  if (task.status === "unknown") return task.endReason ? END_REASON_TEXT[task.endReason] : null;
  const first = task.firstForecast;
  if (!first) return null;
  return `Estimate after ${formatDuration(first.elapsedSeconds)}: ${rangeText(first).toLowerCase()}`;
}

export function historyBasis(state: UiState): string {
  const timed = plural(state.timedCount, "response");
  if (state.timedCount < 5) {
    return `${timed} timed so far. Estimates begin after about 5 comparable ones.`;
  }
  return `${timed} timed. Estimates come only from these, on this device.`;
}

/** Below this, the share says more about chance than about the estimates. */
const ENOUGH_RANGES = 10;

export function rangesText({ inside, total }: UiState["ranges"]): string | null {
  if (total < ENOUGH_RANGES) return null;
  return `The first range, before rounding, contained the actual time in ${inside} of ${total} finished responses (about 60% would be expected).`;
}

const PROBLEMS: Readonly<Record<NonNullable<SyncStatus["problem"]>, string>> = {
  unreachable: "The server could not be reached.",
  unauthorized: "The server refused the key.",
  refused: "The server gave an unexpected answer.",
  permission_missing: "The browser permission for this server is missing.",
};

export function syncText(sync: SyncStatus): string {
  if (sync.problem) {
    const next = sync.stopped
      ? "No further automatic attempts."
      : sync.nextAttemptAt === null
        ? ""
        : `Next attempt after ${formatClock(sync.nextAttemptAt)}.`;
    return `${PROBLEMS[sync.problem]} ${next}`.trim();
  }
  if (sync.lastSuccessAt === null) return "Nothing has been sent yet.";
  return `Last sent at ${formatClock(sync.lastSuccessAt)}.`;
}

export function queueText(sync: SyncStatus): string {
  const parts = [`${plural(sync.waiting, "event")} waiting`];
  if (sync.rejected > 0) parts.push(`${sync.rejected} refused by the server`);
  if (sync.overflow > 0) parts.push(`${sync.overflow} not queued because the queue was full`);
  return parts.join(", ");
}

export function dayText(at: number, now: number): string {
  const day = (time: number): string => new Date(time).toDateString();
  if (day(at) === day(now)) return "Today";
  if (day(at) === day(now - 86_400_000)) return "Yesterday";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(at);
}
