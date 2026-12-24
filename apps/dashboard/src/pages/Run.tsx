import { useEffect, type ReactNode } from "react";
import { segment } from "../api/client.ts";
import type { RunDetail, RunForecastHistory, TaskList } from "../api/types.ts";
import { Events } from "../components/Events.tsx";
import { ForecastChart } from "../components/ForecastChart.tsx";
import { TaskTable } from "../components/TaskTable.tsx";
import {
  Heading,
  Empty,
  Fact,
  Loaded,
  Pager,
  Section,
  StateBadge,
  Time,
} from "../components/ui.tsx";
import { useTaskForecasts } from "../lib/forecasts.ts";
import { Link, paths, useLocation } from "../lib/router.tsx";
import { useFollow, useMay, useResource, useSession } from "../lib/session.tsx";
import { hasEnded, shortId, stateOfRun } from "../lib/state.ts";
import { formatDuration, parseTime } from "../lib/time.ts";

const LIMIT = 50;

export function RunPage({ id }: { id: string }): ReactNode {
  const { api } = useSession();
  const admin = useMay("admin");
  const { params, go } = useLocation();
  const offset = Math.max(0, Number.parseInt(params.get("offset") ?? "0", 10) || 0);
  useFollow({ run_id: id });
  const run = useResource<RunDetail>(`run ${id}`, (signal) =>
    api.get(`/v1/runs/${segment(id)}`, {}, signal),
  );
  const tasks = useResource<TaskList>(`tasks of ${id} ${offset}`, (signal) =>
    api.get("/v1/tasks", { run_id: id, limit: LIMIT, offset }, signal),
  );
  const forecasts = useTaskForecasts(tasks.data?.items);
  const history = useResource<RunForecastHistory>(
    `forecasts of ${id}`,
    (signal) => api.get(`/v1/runs/${segment(id)}/forecasts`, { limit: 200, spread: true }, signal),
    { affects: () => false },
  );
  const { reload } = history;
  useEffect(() => reload(), [forecasts, run.data?.status, reload]);

  return (
    <>
      <p className="crumbs">
        <Link to={paths.tasks}>Tasks</Link>
      </p>
      <div className="title">
        <Heading>{`Run ${shortId(id)}`}</Heading>
        {run.data && <StateBadge state={stateOfRun(run.data.status, run.data.tasks)} />}
        {run.data && admin && (
          <Link className="aside" to={paths.data(id)}>
            Delete this run…
          </Link>
        )}
      </div>
      <Loaded of={run} what="run">
        {(r) => {
          const [from, to] = [parseTime(r.started_at), parseTime(r.finished_at)];
          return (
            <section className="card summary" aria-label="Run">
              <dl className="facts">
                <Fact label="Started">
                  {from === null ? "Not reported" : <Time at={from} seconds />}
                </Fact>
                <Fact label="Ended">{to === null ? "Not reported" : <Time at={to} seconds />}</Fact>
                {from !== null && to !== null && (
                  <Fact label="Duration">{formatDuration((to - from) / 1000)}</Fact>
                )}
                <Fact label="Events">{r.event_count.toLocaleString("en")}</Fact>
                {r.workflow_id !== null && (
                  <Fact label="Workflow">
                    <Link to={paths.workflow(r.workflow_id, r.run_id)}>{r.workflow_id}</Link>
                  </Fact>
                )}
                <Fact label="Id">
                  <code>{r.run_id}</code>
                </Fact>
              </dl>
              {r.started_at === null && !hasEnded(r.status) && (
                <p className="muted small">
                  Its source reports no beginning or end of the run. For a browser conversation
                  there is none to observe.
                </p>
              )}
            </section>
          );
        }}
      </Loaded>
      <Section title="Tasks">
        <Loaded of={tasks} what="tasks">
          {({ items, total }) =>
            items.length === 0 ? (
              <Empty title="No task of this run has been reported" />
            ) : (
              <>
                <TaskTable
                  tasks={items}
                  forecasts={forecasts}
                  caption="Tasks of this run"
                  showRun={false}
                />
                <Pager
                  total={total}
                  limit={LIMIT}
                  offset={offset}
                  onMove={(to) => go(`${paths.run(id)}${to === 0 ? "" : `?offset=${to}`}`)}
                />
              </>
            )
          }
        </Loaded>
      </Section>
      {run.data?.workflow_id != null && (
        <Section title="Estimates over time">
          <Loaded of={history} what="forecasts">
            {(h) => (
              <ForecastChart
                forecasts={h.items}
                actual={h.status === "completed" ? parseTime(h.actual_finished_at) : null}
                total={h.total}
                what="run"
              />
            )}
          </Loaded>
        </Section>
      )}
      <Section title="Events">
        <Events path={`/v1/runs/${segment(id)}/events`} showTask />
      </Section>
    </>
  );
}
