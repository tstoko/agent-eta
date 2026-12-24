/** Why the forecast of a run changed, newest first. */
import { useState, type ReactNode } from "react";
import type { RunForecast } from "../api/types.ts";
import { runReasonText, windowOf, windowText } from "../lib/estimate.ts";
import { useSession } from "../lib/session.tsx";
import { changeText } from "../lib/steps.ts";
import { formatDuration, parseTime } from "../lib/time.ts";
import { Time } from "./ui.tsx";

const SHOWN = 8;

type Effect = Pick<RunForecast, "predicted_finish_at" | "reason_detail">;

/** What happened to the expected finish since the last forecast that had one, in words. */
export function effectText(f: Effect, earlier: readonly Effect[]): string {
  const now = windowOf(f.predicted_finish_at);
  const previous = earlier.at(-1);
  const interrupted = previous !== undefined && windowOf(previous.predicted_finish_at) === null;
  if (now === null) {
    const had = previous !== undefined && !interrupted;
    return `${had ? "Estimate withdrawn" : "No estimate"}: ${runReasonText(f.reason_detail)}`;
  }
  const known = earlier.findLast((e) => windowOf(e.predicted_finish_at) !== null);
  const before = windowOf(known?.predicted_finish_at);
  if (before === null) return "First estimate";
  const shift = (now.middle - before.middle) / 1000;
  const size = formatDuration(Math.abs(shift));
  const moved =
    Math.abs(shift) < 1 ? "hardly changed" : `${size} ${shift > 0 ? "later" : "earlier"}`;
  return interrupted
    ? `Estimate available again: ${Math.abs(shift) < 1 ? "hardly changed" : `${moved} than before`}`
    : `Expected finish ${moved}`;
}

export function Changes({ forecasts }: { forecasts: readonly RunForecast[] }): ReactNode {
  const { zone, clock } = useSession();
  const [all, setAll] = useState(false);
  const entries = forecasts
    .map((f, i) => ({
      f,
      earlier: forecasts.slice(0, i),
      changes: f.changes.map(changeText).filter((c) => c !== null),
    }))
    .filter((e) => e.changes.length > 0)
    .reverse();
  if (entries.length === 0) return <p className="muted">No forecast of this run is stored yet.</p>;
  const shown = all ? entries : entries.slice(0, SHOWN);
  return (
    <>
      <ol className="feed">
        {shown.map(({ f, earlier, changes }) => {
          const w = windowOf(f.predicted_finish_at);
          return (
            <li key={f.forecast_id}>
              <Time at={f.as_of} seconds />
              <div>
                <ul className="plain">
                  {changes.map((c, i) => (
                    <li key={i}>
                      {c.step !== null && <strong>{c.step}</strong>} {c.text}
                    </li>
                  ))}
                </ul>
                <span className="muted sub">
                  {effectText(f, earlier)}
                  {w !== null && ` (${windowText(w, parseTime(f.as_of) ?? clock.now(), zone)})`}
                </span>
              </div>
            </li>
          );
        })}
      </ol>
      {entries.length > SHOWN && (
        <button type="button" className="quiet" onClick={() => setAll(!all)} aria-expanded={all}>
          {all ? "Show fewer" : `Show all ${entries.length}`}
        </button>
      )}
    </>
  );
}
