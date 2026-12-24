/** The stored events of a task or run, newest first. */
import { useState, type ReactNode } from "react";
import type { EventList, EventOut } from "../api/types.ts";
import { Link, paths } from "../lib/router.tsx";
import { useResource, useSession } from "../lib/session.tsx";
import { endReasonText, shortId } from "../lib/state.ts";
import { formatAbout, parseTime } from "../lib/time.ts";
import { Loaded, Pager, Time } from "./ui.tsx";

const LIMIT = 50;
/** Delays below this are ordinary delivery. */
const LATE_SECONDS = 60;

const NAMES: Readonly<Record<string, string>> = {
  run_started: "Run started",
  run_completed: "Run ended",
  task_queued: "Queued",
  task_started: "Started",
  task_progress: "Progress",
  tool_started: "Tool started",
  tool_finished: "Tool finished",
  task_waiting: "Waiting",
  task_blocked: "Blocked",
  task_retrying: "Retry announced",
  task_completed: "Finished",
  task_failed: "Failed",
  task_cancelled: "Cancelled",
  dependency_added: "Dependency added",
  dependency_removed: "Dependency removed",
};

/** Attributes the source reported, without the empty ones. Metadata only, by the event schema. */
export function details(event: EventOut): [string, string][] {
  const attributes = event.payload["attributes"];
  if (typeof attributes !== "object" || attributes === null) return [];
  return Object.entries(attributes)
    .filter(([, value]) => value !== null && value !== undefined)
    .map(([name, value]) => [
      name.replaceAll("_", " "),
      typeof value === "object" ? JSON.stringify(value) : String(value),
    ]);
}

function Name({ event }: { event: EventOut }): ReactNode {
  const attributes = event.payload["attributes"] as Record<string, unknown> | undefined;
  const reason = attributes?.["end_reason"];
  if (event.payload["status"] === "unknown" && typeof reason === "string") {
    return (
      <>
        Lost sight of it <span className="muted sub">{endReasonText(reason)}</span>
      </>
    );
  }
  return NAMES[event.event_type] ?? event.event_type;
}

export function Events({ path, showTask }: { path: string; showTask: boolean }): ReactNode {
  const { api } = useSession();
  const [offset, setOffset] = useState(0);
  const events = useResource<EventList>(`${path} ${offset}`, (signal) =>
    api.get(path, { limit: LIMIT, offset, order: "desc" }, signal),
  );
  return (
    <Loaded of={events} what="events">
      {({ items, total }) => (
        <>
          <table className="stack">
            <caption className="visually-hidden">Events, newest first</caption>
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Event</th>
                {showTask && <th scope="col">Task</th>}
                <th scope="col">Details</th>
              </tr>
            </thead>
            <tbody>
              {items.map((event) => {
                const late =
                  ((parseTime(event.received_at) ?? 0) - (parseTime(event.occurred_at) ?? 0)) /
                  1000;
                const task = String(event.payload["task_id"] ?? "");
                const key = (event.payload["attributes"] as { task_key?: string } | undefined)
                  ?.task_key;
                return (
                  <tr key={event.event_id}>
                    <td data-label="Time" className="figures">
                      <Time at={event.occurred_at} seconds />
                      {late > LATE_SECONDS && (
                        <span className="muted sub">received {formatAbout(late)} later</span>
                      )}
                    </td>
                    <td data-label="Event">
                      <Name event={event} />
                    </td>
                    {showTask && (
                      <td data-label="Task">
                        {event.event_type.startsWith("run_") ? (
                          "—"
                        ) : (
                          <Link to={paths.task(task)}>{key ?? shortId(task)}</Link>
                        )}
                      </td>
                    )}
                    <td data-label="Details">
                      <span className="muted details-list">
                        {details(event)
                          .map(([name, value]) => `${name}: ${value}`)
                          .join(" · ") || "—"}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <Pager total={total} limit={LIMIT} offset={offset} onMove={setOffset} />
        </>
      )}
    </Loaded>
  );
}
