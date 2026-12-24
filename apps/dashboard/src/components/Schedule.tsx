/** Every step with its times, as a table with a time line in the last column. */
import type { ReactNode } from "react";
import { canStartNow, shortReason, windowOf, windowText, type Window } from "../lib/estimate.ts";
import { Link, paths } from "../lib/router.tsx";
import { useSession } from "../lib/session.tsx";
import { hasEnded, stateOf } from "../lib/state.ts";
import { TIME_STEPS, ticks } from "../lib/stats.ts";
import { waitsFor, type Step, type StepEdge } from "../lib/steps.ts";
import { formatClock, parseTime } from "../lib/time.ts";
import { StateBadge, Time } from "./ui.tsx";

interface Row {
  step: Step;
  started: number | null;
  finished: number | null;
  start: Window | null;
  finish: Window | null;
}

/** In order of start, real or expected; those without either last, in the order of the graph. */
export function rowsOf(steps: readonly Step[]): Row[] {
  const rows = steps.map((step) => ({
    step,
    started: parseTime(step.started_at),
    finished: parseTime(step.finished_at),
    start: windowOf(step.forecast?.predicted_start_at),
    finish: windowOf(step.forecast?.predicted_finish_at),
  }));
  const begins = (r: Row): number => r.started ?? r.start?.middle ?? Number.MAX_VALUE;
  return rows.sort((a, b) => begins(a) - begins(b));
}

/** The time shown: from the first start to the latest expected finish. */
export function spanOf(rows: readonly Row[], now: number, open: boolean): [number, number] | null {
  const known = rows.flatMap((r) => [
    r.started,
    r.finished,
    r.start?.low ?? r.start?.middle ?? null,
    r.finish?.high ?? r.finish?.middle ?? null,
  ]);
  if (open) known.push(now);
  const at = known.filter((t) => t !== null);
  if (at.length === 0) return null;
  const [from, to] = [Math.min(...at), Math.max(...at)];
  return [from, Math.max(to, from + 1000) + Math.max(to - from, 1000) * 0.03];
}

export function Schedule({
  steps,
  edges,
  open,
  now,
}: {
  steps: readonly Step[];
  edges: readonly StepEdge[];
  open: boolean;
  now: number;
}): ReactNode {
  const { zone } = useSession();
  const rows = rowsOf(steps);
  const span = spanOf(rows, now, open);
  const share = (at: number): number =>
    span === null ? 0 : Math.min(100, Math.max(0, ((at - span[0]) / (span[1] - span[0])) * 100));
  const between = (from: number, to: number): { left: string; width: string } => ({
    left: `${share(from)}%`,
    width: `${Math.max(0, share(to) - share(from))}%`,
  });
  const marks = span === null ? [] : ticks(span[0], span[1], 5, TIME_STEPS);
  const withSeconds = span !== null && span[1] - span[0] < 600_000;
  const lines = (
    <>
      {marks.map((at) => (
        <span key={at} className="tick" style={{ left: `${share(at)}%` }} />
      ))}
      {open && <span className="now" style={{ left: `${share(now)}%` }} />}
    </>
  );

  const bars = ({ step, started, finished, start, finish }: Row): ReactNode => {
    const { tone } = stateOf(step);
    if (started !== null && finished !== null) {
      return <span className={`bar bar-past tone-${tone}`} style={between(started, finished)} />;
    }
    const last = finish?.high ?? finish?.middle ?? null;
    const past =
      started !== null && step.status === "running" && !step.end_reason ? (
        <span className="bar bar-past tone-active" style={between(started, now)} />
      ) : null;
    const from = past === null ? (start?.low ?? start?.middle ?? null) : now;
    return (
      <>
        {past}
        {from !== null && last !== null && (
          <span className="bar bar-possible" style={between(from, last)} />
        )}
        {past === null && start !== null && finish !== null && (
          <span className="bar bar-likely" style={between(start.middle, finish.middle)} />
        )}
        {past !== null && finish !== null && (
          <span className="bar bar-likely" style={between(now, finish.middle)} />
        )}
      </>
    );
  };

  return (
    <>
      <table className="stack schedule">
        <caption className="visually-hidden">
          Steps with their state, start and finish. Expected times are the 20th to 80th percentile.
        </caption>
        <thead>
          <tr>
            <th scope="col">Step</th>
            <th scope="col">State</th>
            <th scope="col">Start</th>
            <th scope="col">Finish</th>
            <th scope="col" className="line-head" aria-hidden="true">
              <span className="axis">
                {marks.map((at) => (
                  <span key={at} style={{ left: `${share(at)}%` }}>
                    {formatClock(at, zone, withSeconds)}
                  </span>
                ))}
              </span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const { step, started, finished, start, finish } = row;
            const waiting = waitsFor(step, steps, edges);
            const ended = hasEnded(step.status);
            return (
              <tr key={step.id}>
                <th scope="row" data-label="Step">
                  {step.task_id === null ? (
                    step.name
                  ) : (
                    <Link to={paths.task(step.task_id)}>{step.name}</Link>
                  )}
                  {step.agent_id && <span className="muted sub">{step.agent_id}</span>}
                </th>
                <td data-label="State">
                  <StateBadge
                    state={stateOf(step)}
                    {...(step.attempt > 1 ? { note: `attempt ${step.attempt}` } : {})}
                  />
                  {waiting.length > 0 && (
                    <span className="muted sub">
                      Waiting for {waiting.map((s) => s.name).join(", ")}
                    </span>
                  )}
                </td>
                <td data-label="Start" className="figures">
                  {started !== null ? (
                    <Time at={started} seconds={withSeconds} />
                  ) : start !== null && !ended ? (
                    <span>
                      {canStartNow(start, now)
                        ? "Can start now"
                        : `about ${windowText(start, now, zone)}`}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td data-label="Finish" className="figures">
                  {finished !== null ? (
                    <Time at={finished} seconds={withSeconds} />
                  ) : finish !== null && !ended ? (
                    <span>{windowText(finish, now, zone)}</span>
                  ) : ended || !open ? (
                    "—"
                  ) : (
                    <span className="muted">
                      {step.end_reason
                        ? "Not observed"
                        : step.forecast === null
                          ? "Updating…"
                          : shortReason(step.forecast.reason_detail)}
                    </span>
                  )}
                </td>
                <td className="line-cell" aria-hidden="true">
                  <span className="line">
                    {lines}
                    {bars(row)}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <ul className="legend" aria-hidden="true">
        <li>
          <span className="key bar-past tone-done" /> Took place
        </li>
        {open && (
          <>
            <li>
              <span className="key bar-likely" /> Expected (median)
            </li>
            <li>
              <span className="key bar-possible" /> From the early to the late end of the range
            </li>
            <li>
              <span className="key key-now" /> Now
            </li>
          </>
        )}
      </ul>
    </>
  );
}
