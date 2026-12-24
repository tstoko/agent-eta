import { useEffect, type ReactNode } from "react";
import { segment } from "../api/client.ts";
import type {
  CurrentTaskForecast,
  TaskDetail,
  TaskForecastBatch,
  TaskForecastHistory,
} from "../api/types.ts";
import { Events } from "../components/Events.tsx";
import { ForecastChart } from "../components/ForecastChart.tsx";
import { Elapsed, Limits, Silence } from "../components/estimates.tsx";
import {
  Heading,
  Fact,
  Loaded,
  Notice,
  Section,
  StateBadge,
  Ticking,
  Time,
} from "../components/ui.tsx";
import {
  RANGE_DEFINITION,
  confidenceText,
  reasonText,
  remainingText,
  windowOf,
  windowText,
} from "../lib/estimate.ts";
import { Link, paths } from "../lib/router.tsx";
import { useFollow, useResource, useSession } from "../lib/session.tsx";
import {
  endReasonText,
  hasEnded,
  shortId,
  sourceLabel,
  stateOf,
  taskName,
  typeLabel,
} from "../lib/state.ts";
import { percent } from "../lib/stats.ts";
import { refName } from "../lib/steps.ts";
import { formatDuration, parseTime, plural } from "../lib/time.ts";

const MAX_AGE_SECONDS = 25;
const RENEW_MS = 30_000;

export function TaskPage({ id }: { id: string }): ReactNode {
  const { api } = useSession();
  const task = useResource<TaskDetail>(`task ${id}`, (signal) =>
    api.get(`/v1/tasks/${segment(id)}`, { include_events: false }, signal),
  );
  // A waiting task depends on others of its run.
  useFollow(task.data ? { run_id: task.data.run_id } : task.error ? {} : null);
  return (
    <>
      <p className="crumbs">
        <Link to={paths.tasks}>Tasks</Link>
      </p>
      <div className="title">
        <Heading>{task.data ? taskName(task.data) : shortId(id)}</Heading>
        {task.data && (
          <StateBadge
            state={stateOf(task.data)}
            {...(task.data.attempt > 1 ? { note: `attempt ${task.data.attempt}` } : {})}
          />
        )}
      </div>
      <Loaded of={task} what="task">
        {(t) => <OneTask task={t} />}
      </Loaded>
    </>
  );
}

function OneTask({ task }: { task: TaskDetail }): ReactNode {
  const { api } = useSession();
  const forecastable = !hasEnded(task.status) && !task.end_reason;
  const current = useResource<TaskForecastBatch>(
    forecastable ? `forecast ${task.task_id}` : null,
    (signal) =>
      api.post(
        "/v1/tasks/forecasts",
        { task_ids: [task.task_id], max_age_seconds: MAX_AGE_SECONDS },
        signal,
      ),
    { every: RENEW_MS },
  );
  const forecast = forecastable ? current.data?.forecasts[task.task_id] : undefined;
  const history = useResource<TaskForecastHistory>(
    `forecasts of ${task.task_id}`,
    (signal) =>
      api.get(`/v1/tasks/${segment(task.task_id)}/forecasts`, { limit: 200, spread: true }, signal),
    { affects: () => false },
  );
  const { reload } = history;
  useEffect(() => reload(), [forecast?.forecast_id, task.status, reload]);
  const last = history.data?.items.findLast((f) => f.attempt === task.attempt);
  const actual = task.status === "completed" ? parseTime(task.finished_at) : null;

  return (
    <>
      <section className="card summary" aria-label="Finish of the task">
        <div className="headline">
          <Headline task={task} forecast={forecast} before={last} />
        </div>
        <dl className="facts">
          {forecast && windowOf(forecast.predicted_finish_at) !== null && (
            <Fact label="Confidence">{confidenceText(forecast.confidence_label)}</Fact>
          )}
          <Fact label="Active time">
            <Elapsed task={task} />
          </Fact>
          <Fact label="Started">
            {task.started_at === null ? "Not observed" : <Time at={task.started_at} seconds />}
          </Fact>
          <Fact label="Type">{typeLabel(task.task_type)}</Fact>
          <Fact label="Model">
            {task.model_id ?? "Unknown"}
            {task.provider && <span className="muted sub">{task.provider}</span>}
          </Fact>
          <Fact label="Source">
            {sourceLabel(task.source_type)}
            {task.source_name && <span className="muted sub">{task.source_name}</span>}
          </Fact>
          {task.workflow_id !== null && (
            <Fact label="Workflow">
              <Link to={paths.workflow(task.workflow_id, task.run_id)}>{task.workflow_id}</Link>
            </Fact>
          )}
          <Fact label="Run">
            <Link to={paths.run(task.run_id)}>{shortId(task.run_id)}</Link>
          </Fact>
          <Fact label="Id">
            <code>{task.task_id}</code>
          </Fact>
        </dl>
        {forecast && forecast.assumptions.length > 0 && (
          <details>
            <summary>What this estimate assumes</summary>
            <ul className="bullets">
              <li>{RANGE_DEFINITION}</li>
              {forecast.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </details>
        )}
      </section>
      {task.anomalies.length > 0 && (
        <Notice tone="warning">
          {plural(task.anomalies.length, "irregularity", "irregularities")} in its events:
          <ul className="bullets">
            {task.anomalies.slice(0, 5).map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </Notice>
      )}
      <Section title="Estimates over time">
        <Loaded of={history} what="forecasts">
          {(h) => <ForecastChart forecasts={h.items} actual={actual} total={h.total} what="task" />}
        </Loaded>
      </Section>
      <Evidence forecast={forecast ?? last} />
      <Section title="Events">
        <Events path={`/v1/tasks/${segment(task.task_id)}/events`} showTask={false} />
      </Section>
    </>
  );
}

type Shown = Omit<CurrentTaskForecast, "up_to_date">;

function Headline({
  task,
  forecast,
  before,
}: {
  task: TaskDetail;
  forecast: Shown | undefined;
  before: Shown | undefined;
}): ReactNode {
  const { zone } = useSession();
  const [start, finish] = [
    windowOf(forecast?.predicted_start_at),
    windowOf(forecast?.predicted_finish_at),
  ];
  if (hasEnded(task.status)) {
    const estimate = windowOf(before?.predicted_finish_at);
    return (
      <>
        <p className="hero">
          {stateOf(task).label}
          {task.active_seconds !== null &&
            ` ${task.status === "completed" ? "in" : "after"} ${formatDuration(task.active_seconds)}`}
        </p>
        {task.finished_at !== null && (
          <p>
            Ended <Time at={task.finished_at} seconds />
          </p>
        )}
        {estimate !== null && before && (
          <p className="muted">
            Last estimate, from <Time at={before.as_of} seconds />:{" "}
            {windowText(estimate, parseTime(before.as_of) ?? 0, zone)}
          </p>
        )}
      </>
    );
  }
  if (task.end_reason) {
    return (
      <>
        <p className="hero quiet">Finish not verified</p>
        <p>{endReasonText(task.end_reason)}</p>
        {task.last_event_at !== null && (
          <p className="muted">
            Last seen in progress at <Time at={task.last_event_at} seconds />. It may have ended
            since, so it has no estimate. For later estimates it counts only as having lasted at
            least this long.
          </p>
        )}
      </>
    );
  }
  if (forecast === undefined || forecast.status !== task.status) {
    return <p className="hero quiet">Measuring activity…</p>;
  }
  const waiting = forecast.waiting_for;
  return (
    <>
      {finish === null ? (
        <>
          <p className="hero quiet">No estimate</p>
          <p>{reasonText(forecast.reason_detail)}</p>
          <Silence task={task} detail={forecast.reason_detail} />
          <Limits limits={forecast.limited_by} own={task.task_id} />
        </>
      ) : (
        <Ticking every={5000}>
          {(now) => (
            <>
              <p className="hero">{remainingText(finish, now)}</p>
              {start !== null && <p>Expected start about {windowText(start, now, zone)}</p>}
              <p>
                Estimated finish <strong>{windowText(finish, now, zone)}</strong>
              </p>
            </>
          )}
        </Ticking>
      )}
      {waiting.length > 0 && (
        <p>
          Waiting for{" "}
          {waiting.map((up, i) => (
            <span key={refName(up)}>
              {i > 0 && ", "}
              {up.task_id === null ? (
                refName(up)
              ) : (
                <Link to={paths.task(up.task_id)}>{refName(up)}</Link>
              )}{" "}
              ({stateOf({ status: up.status, planned: up.task_id === null }).label.toLowerCase()})
            </span>
          ))}
        </p>
      )}
      <p className="muted small">
        Forecast from <Time at={forecast.as_of} seconds />
      </p>
    </>
  );
}

const LEVELS: Readonly<Record<string, string>> = {
  same_group: "Same run",
  exact_model: "Same model",
  provider_task: "Same provider",
  nearest_model: "Models with a similar measured workload",
  task_category: "Same kind of work",
  target_type: "Same type of task",
  global: "All sources",
};

function Evidence({ forecast }: { forecast: Shown | undefined }): ReactNode {
  if (!forecast) return null;
  const { cohort } = forecast;
  return (
    <Section title="What the estimate is based on">
      <p>
        {forecast.effective_sample_size > 0 ? (
          <>
            Comparable tasks of this workspace, worth about{" "}
            <strong>{forecast.effective_sample_size.toFixed(1)}</strong> equally similar ones
            {forecast.cohort_level && (
              <>
                . Closest group with enough evidence:{" "}
                {(LEVELS[forecast.cohort_level] ?? forecast.cohort_level).toLowerCase()}
              </>
            )}
            .
          </>
        ) : (
          "Nothing comparable that lasted as long is known in this workspace."
        )}
      </p>
      {cohort && cohort.levels.length > 0 && (
        <table className="stack">
          <caption className="visually-hidden">Evidence by group, most similar first</caption>
          <thead>
            <tr>
              <th scope="col">Group</th>
              <th scope="col">Completed</th>
              <th scope="col">Failed or cancelled</th>
              <th scope="col">Still open or end unknown</th>
              <th scope="col">Share of the estimate</th>
            </tr>
          </thead>
          <tbody>
            {cohort.levels.map((l) => (
              <tr key={l.level}>
                <th scope="row" data-label="Group">
                  {LEVELS[l.level] ?? l.level}
                </th>
                <td data-label="Completed" className="figures">
                  {l.n_completed}
                </td>
                <td data-label="Failed or cancelled" className="figures">
                  {l.n_stopped}
                </td>
                <td data-label="Still open or end unknown" className="figures">
                  {l.n_unfinished}
                </td>
                <td data-label="Share of the estimate" className="figures">
                  {percent(l.share)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {forecast.confidence_reason && (
        <p className="muted small">Confidence: {forecast.confidence_reason}.</p>
      )}
      <p className="muted small">
        {forecast.basis === "workflow"
          ? "From a forecast of the whole run, which does not list the groups. "
          : ""}
        Method {forecast.method}, version {forecast.predictor_version}.
      </p>
    </Section>
  );
}
