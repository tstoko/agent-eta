import type { ViewProps } from "./App.tsx";
import { ask } from "./client.ts";
import { labelOf } from "./Sites.tsx";
import { dayText, historyBasis, outcomeText, rangesText, taskDetail } from "./text.ts";
import { formatClock } from "../core/format.ts";

export function History({ state, run }: ViewProps) {
  if (state.tasks.length === 0) {
    return (
      <section className="intro">
        <h2>No responses yet</h2>
        <p>
          Allow a site and send a message there. Each response is listed here with its duration.
        </p>
      </section>
    );
  }
  const ranges = rangesText(state.ranges);
  const days = Map.groupBy(state.tasks, (task) => dayText(task.firstSeenAt, state.now));
  return (
    <>
      <p className="muted">
        {historyBasis(state)} {ranges}
      </p>
      {[...days].map(([day, tasks]) => (
        <section key={day}>
          <h2>{day}</h2>
          <ul className="plain history">
            {tasks.map((task) => {
              const outcome = outcomeText(task, state.now);
              const detail = taskDetail(task);
              const time = formatClock(task.firstSeenAt);
              const site = labelOf(state, task.site);
              return (
                <li key={task.taskId}>
                  <span className={`mark ${task.status}`} aria-hidden="true" />
                  <div>
                    <strong>{outcome}</strong>
                    <p className="muted">
                      {time} · {site}
                      {task.modelId === null ? "" : ` · ${task.modelId}`}
                    </p>
                    {detail && <p className="muted">{detail}</p>}
                  </div>
                  <button
                    type="button"
                    className="quiet"
                    aria-label={`Delete ${site} response from ${time}`}
                    onClick={() => run(() => ask({ type: "ui/delete-task", taskId: task.taskId }))}
                  >
                    Delete
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      {state.taskCount > state.tasks.length && (
        <p className="muted">
          Showing the newest {state.tasks.length} of {state.taskCount}. The export has all of them.
        </p>
      )}
      <p className="muted">Source: Browser-observed.</p>
    </>
  );
}
