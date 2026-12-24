/** Why the forecast of a run changed, newest first. */
import { useState, type ReactNode } from "react";
import type { RunForecast } from "../api/types.ts";
import { reasonText, windowOf, windowText } from "../lib/estimate.ts";
import { useSession } from "../lib/session.tsx";
import { changeText } from "../lib/steps.ts";
import { formatDuration, parseTime } from "../lib/time.ts";
import { Time } from "./ui.tsx";

const SHOWN = 8;

/** What happened to the expected finish, in words. */
export function effectText(
  f: Pick<RunForecast, "p50_shift_seconds" | "predicted_finish_at" | "reason_detail">,
  before: Pick<RunForecast, "predicted_finish_at"> | undefined,
): string {
  const had = before !== undefined && windowOf(before.predicted_finish_at) !== null;
  const has = windowOf(f.predicted_finish_at) !== null;
  if (!has) {
    return `${had ? "Estimate withdrawn" : "Still no estimate"}: ${reasonText(f.reason_detail)}`;
  }
  if (!had) return "Estimate available";
  const shift = f.p50_shift_seconds;
  if (shift === null) return "Estimate available";
  if (Math.abs(shift) < 1) return "Expected finish unchanged";
  return `Expected finish ${formatDuration(Math.abs(shift))} ${shift > 0 ? "later" : "earlier"}`;
}

export function Changes({ forecasts }: { forecasts: readonly RunForecast[] }): ReactNode {
  const { zone, clock } = useSession();
  const [all, setAll] = useState(false);
  const entries = forecasts
    .map((f, i) => ({
      f,
      before: forecasts[i - 1],
      changes: f.changes.map(changeText).filter((c) => c !== null),
    }))
    .filter((e) => e.changes.length > 0)
    .reverse();
  if (entries.length === 0) return <p className="muted">No forecast of this run is stored yet.</p>;
  const shown = all ? entries : entries.slice(0, SHOWN);
  return (
    <>
      <ol className="feed">
        {shown.map(({ f, before, changes }) => {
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
                  {effectText(f, before)}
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
