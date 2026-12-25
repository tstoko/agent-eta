import type { ReactNode } from "react";
import type { WorkflowList } from "../api/types.ts";
import { FinishRange } from "../components/estimates.tsx";
import { Heading, Empty, Loaded, Pager, StateBadge, Time } from "../components/ui.tsx";
import { runReasonText, windowOf } from "../lib/estimate.ts";
import { Link, paths, useLocation } from "../lib/router.tsx";
import { useFollow, useResource, useSession } from "../lib/session.tsx";
import { hasEnded, stateOfRun } from "../lib/state.ts";
import { plural } from "../lib/time.ts";

const LIMIT = 50;

export function WorkflowsPage(): ReactNode {
  const { api } = useSession();
  const { params, go } = useLocation();
  useFollow({});
  const offset = Math.max(0, Number.parseInt(params.get("offset") ?? "0", 10) || 0);
  const list = useResource<WorkflowList>(`workflows ${offset}`, (signal) =>
    api.get("/v1/workflows", { limit: LIMIT, offset }, signal),
  );
  return (
    <>
      <Heading>Workflows</Heading>
      <Loaded of={list} what="workflows">
        {({ items, total }) => (
          <section className="card flush" aria-label="Workflows">
            {items.length === 0 ? (
              <Empty title="No workflow is known yet">
                <p>
                  A workflow appears here once its graph is declared or a task reports a{" "}
                  <code>workflow_id</code>.
                </p>
              </Empty>
            ) : (
              <table className="stack">
                <caption className="visually-hidden">Workflows, latest activity first</caption>
                <thead>
                  <tr>
                    <th scope="col">Workflow</th>
                    <th scope="col">Latest run</th>
                    <th scope="col">Last stored estimate</th>
                    <th scope="col">Runs</th>
                    <th scope="col">Last activity</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((w) => (
                    <tr key={w.workflow_id}>
                      <th scope="row" data-label="Workflow">
                        <Link to={paths.workflow(w.workflow_id)}>{w.name ?? w.workflow_id}</Link>
                        <span className="muted sub">
                          {w.revision === 0 ? "No declared graph" : `Graph revision ${w.revision}`}
                        </span>
                      </th>
                      <td data-label="Latest run">
                        {w.latest_run === null ? (
                          <span className="muted">Has not run</span>
                        ) : (
                          <StateBadge state={stateOfRun(w.latest_run.status)} />
                        )}
                      </td>
                      <td data-label="Last stored estimate">
                        {w.latest_run === null || hasEnded(w.latest_run.status) ? (
                          w.latest_run?.finished_at ? (
                            <span className="muted">
                              Ended <Time at={w.latest_run.finished_at} />
                            </span>
                          ) : (
                            "—"
                          )
                        ) : w.forecast === null ? (
                          <span className="muted">None yet: open it to get one</span>
                        ) : windowOf(w.forecast.predicted_finish_at) === null ? (
                          <span className="muted">{runReasonText(w.forecast.reason_detail)}</span>
                        ) : (
                          <>
                            <FinishRange times={w.forecast.predicted_finish_at} />
                            {!w.forecast.up_to_date && (
                              <span className="muted sub">
                                From <Time at={w.forecast.as_of} seconds />, before the last event
                              </span>
                            )}
                          </>
                        )}
                      </td>
                      <td data-label="Runs">
                        {plural(w.runs, "run")}
                        {w.open_runs > 0 && <span className="muted sub">{w.open_runs} open</span>}
                      </td>
                      <td data-label="Last activity">
                        {w.last_event_at === null ? "—" : <Time at={w.last_event_at} />}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <Pager
              total={total}
              limit={LIMIT}
              offset={offset}
              onMove={(to) => go(`${paths.workflows}${to === 0 ? "" : `?offset=${to}`}`)}
            />
          </section>
        )}
      </Loaded>
    </>
  );
}
