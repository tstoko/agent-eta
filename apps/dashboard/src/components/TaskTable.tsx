import type { ReactNode } from "react";
import type { CurrentTaskForecast, TaskListItem } from "../api/types.ts";
import { windowOf } from "../lib/estimate.ts";
import { Link, paths } from "../lib/router.tsx";
import { shortId, sourceLabel, stateOf, taskName, typeLabel } from "../lib/state.ts";
import { Confidence, Elapsed, TaskEstimate } from "./estimates.tsx";
import { StateBadge } from "./ui.tsx";

const isHeld = (task: TaskListItem): boolean =>
  ["waiting", "blocked", "retrying"].includes(task.status) && !task.end_reason;

/** Only of the state shown next to it. */
const hasEstimate = (task: TaskListItem, f: CurrentTaskForecast | null | undefined): boolean =>
  f?.status === task.status && !task.end_reason && windowOf(f.predicted_finish_at) !== null;

function Blockers({ task }: { task: TaskListItem }): ReactNode {
  if (task.waiting_for.length === 0) {
    return isHeld(task) ? <span className="muted">Not reported</span> : "—";
  }
  return (
    <ul className="plain">
      {task.waiting_for.map((b) => {
        const name = b.task_key ?? shortId(b.task_id ?? "");
        const state = stateOf({ status: b.status, planned: b.task_id === null });
        return (
          <li key={b.task_id ?? b.task_key}>
            {b.task_id === null ? name : <Link to={paths.task(b.task_id)}>{name}</Link>}{" "}
            <span className="muted">({state.label.toLowerCase()})</span>
          </li>
        );
      })}
    </ul>
  );
}

export function TaskTable({
  tasks,
  forecasts,
  caption,
  showRun = true,
}: {
  tasks: readonly TaskListItem[];
  /** Newer than those in `tasks`. */
  forecasts: Record<string, CurrentTaskForecast>;
  caption: string;
  showRun?: boolean;
}): ReactNode {
  return (
    <table className="stack tasks">
      <caption className="visually-hidden">{caption}</caption>
      <thead>
        <tr>
          <th scope="col">Task</th>
          <th scope="col">State</th>
          <th scope="col">Model and source</th>
          <th scope="col">Active time</th>
          <th scope="col">Predicted finish</th>
          <th scope="col">Confidence</th>
          <th scope="col">Waiting for</th>
        </tr>
      </thead>
      <tbody>
        {tasks.map((task) => {
          const forecast = forecasts[task.task_id] ?? task.forecast;
          return (
            <tr key={task.task_id}>
              <th scope="row" data-label="Task">
                <Link to={paths.task(task.task_id)}>{taskName(task)}</Link>
                <span className="muted sub">
                  {typeLabel(task.task_type)} {shortId(task.task_id)}
                </span>
                {showRun && (
                  <span className="muted sub">
                    {task.workflow_id === null ? (
                      <Link to={paths.run(task.run_id)}>run {shortId(task.run_id)}</Link>
                    ) : (
                      <Link to={paths.workflow(task.workflow_id, task.run_id)}>
                        {task.workflow_name ?? task.workflow_id}
                      </Link>
                    )}
                  </span>
                )}
              </th>
              <td data-label="State">
                <StateBadge
                  state={stateOf(task)}
                  {...(task.attempt > 1 ? { note: `attempt ${task.attempt}` } : {})}
                />
              </td>
              <td data-label="Model and source">
                <span>{task.model_id ?? <span className="muted">Model unknown</span>}</span>
                <span className="muted sub">
                  {task.provider ? `${task.provider} · ` : ""}
                  {sourceLabel(task.source_type)}
                </span>
              </td>
              <td data-label="Active time" className="figures">
                <Elapsed task={task} />
              </td>
              <td data-label="Predicted finish">
                <TaskEstimate task={task} forecast={forecast} />
              </td>
              <td data-label="Confidence" className={hasEstimate(task, forecast) ? "" : "blank"}>
                {hasEstimate(task, forecast) ? <Confidence forecast={forecast} /> : "—"}
              </td>
              <td
                data-label="Waiting for"
                className={task.waiting_for.length > 0 || isHeld(task) ? "" : "blank"}
              >
                <Blockers task={task} />
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
