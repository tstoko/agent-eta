/** Predicted times of one task, or why there are none. */
import type { ReactNode } from "react";
import type { CurrentTaskForecast, LimitOut, TaskListItem } from "../api/types.ts";
import {
  confidenceText,
  hasOutlasted,
  reasonText,
  remainingText,
  windowOf,
  windowText,
} from "../lib/estimate.ts";
import { useSession } from "../lib/session.tsx";
import { hasEnded, stateOf } from "../lib/state.ts";
import { formatAbout, formatDuration, parseTime } from "../lib/time.ts";
import { Ticking, Time } from "./ui.tsx";

type Timed = Pick<
  TaskListItem,
  | "status"
  | "end_reason"
  | "active_seconds"
  | "active_since"
  | "idle_since"
  | "queued_at"
  | "started_at"
  | "finished_at"
  | "last_event_at"
>;

/** Active seconds so far: what counted before, plus the open interval. */
export function elapsedSeconds(task: Timed, now: number): number | null {
  if (task.active_seconds === null) return null;
  const since = parseTime(task.active_since);
  if (since === null) return task.active_seconds;
  const until = task.end_reason ? (parseTime(task.last_event_at) ?? now) : now;
  return task.active_seconds + Math.max(0, until - since) / 1000;
}

export function Elapsed({ task }: { task: Timed }): ReactNode {
  const { key } = stateOf(task);
  if (key === "unverified") {
    const seen = elapsedSeconds(task, 0);
    return seen === null ? "—" : `At least ${formatDuration(seen)}`;
  }
  if (hasEnded(task.status)) {
    return task.active_seconds === null ? "Not known" : formatDuration(task.active_seconds);
  }
  return (
    <Ticking>
      {(now) => {
        const active = elapsedSeconds(task, now);
        const idle = parseTime(
          task.idle_since ?? (task.started_at === null ? task.queued_at : null),
        );
        if (task.status === "running")
          return active === null ? "Not known" : formatDuration(active);
        const waited = idle === null ? null : formatDuration((now - idle) / 1000);
        if (active !== null && active > 0) {
          return `${formatDuration(active)} active${waited ? `, ${waited} waiting` : ""}`;
        }
        return waited === null ? "Not started" : `Waiting for ${waited}`;
      }}
    </Ticking>
  );
}

/** Finish window and coarse remaining time, renewed as time passes but never counting seconds. */
export function FinishRange({ times }: { times: Record<string, string | null> }): ReactNode {
  const { zone } = useSession();
  const w = windowOf(times);
  if (w === null) return null;
  return (
    <Ticking every={5000}>
      {(now) => (
        <>
          <span className="strong nowrap">{windowText(w, now, zone)}</span>
          <span className="muted sub">{remainingText(w, now)}</span>
        </>
      )}
    </Ticking>
  );
}

export function Limits({ limits, own }: { limits: LimitOut[]; own?: string }): ReactNode {
  const others = limits.filter((l) => (l.task_id ?? l.task_key) !== own);
  if (others.length === 0) return null;
  return (
    <ul className="plain">
      {others.map((l) => (
        <li key={l.task_id ?? l.task_key}>
          <strong>{l.task_key ?? l.task_id}</strong>: {reasonText(l.reason_detail)}
        </li>
      ))}
    </ul>
  );
}

/** `No observable progress for 8 min`, only once a task has outlasted what is known about it. */
export function Silence({ task, detail }: { task: Timed; detail: string | null }): ReactNode {
  const last = parseTime(task.last_event_at);
  if (task.status !== "running" || task.end_reason || last === null || !hasOutlasted(detail)) {
    return null;
  }
  return (
    <Ticking every={5000}>
      {(now) =>
        now - last < 300_000 ? null : (
          <span className="muted sub">
            No observable progress for {formatAbout((now - last) / 1000)}; may be waiting or stalled
          </span>
        )
      }
    </Ticking>
  );
}

export function TaskEstimate({
  task,
  forecast,
}: {
  task: Timed;
  forecast: CurrentTaskForecast | null | undefined;
}): ReactNode {
  if (hasEnded(task.status)) {
    return task.finished_at === null ? (
      "—"
    ) : (
      <span className="muted">
        Ended <Time at={task.finished_at} />
      </span>
    );
  }
  if (task.end_reason) return <span className="muted">None: its end was not observed</span>;
  if (!forecast) return <span className="muted">Estimating…</span>;
  // An estimate made for another state of the task would contradict what is shown next to it.
  if (forecast.status !== task.status) return <span className="muted">Updating…</span>;
  if (windowOf(forecast.predicted_finish_at) === null) {
    return (
      <>
        <span className="muted">{reasonText(forecast.reason_detail)}</span>
        <Silence task={task} detail={forecast.reason_detail} />
      </>
    );
  }
  return <FinishRange times={forecast.predicted_finish_at} />;
}

export function Confidence({
  forecast,
}: {
  forecast: CurrentTaskForecast | null | undefined;
}): ReactNode {
  if (!forecast || windowOf(forecast.predicted_finish_at) === null) return "—";
  return (
    <span title={forecast.confidence_reason ?? undefined}>
      {confidenceText(forecast.confidence_label)}
    </span>
  );
}
