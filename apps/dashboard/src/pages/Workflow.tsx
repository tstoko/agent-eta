import { useEffect, useState, type ReactNode } from "react";
import { segment } from "../api/client.ts";
import type {
  BottleneckOut,
  RunForecastHistory,
  RunList,
  WorkflowDetail,
  WorkflowForecastOut,
} from "../api/types.ts";
import { Changes } from "../components/Changes.tsx";
import { ForecastChart } from "../components/ForecastChart.tsx";
import { Graph } from "../components/Graph.tsx";
import { Schedule } from "../components/Schedule.tsx";
import { Limits } from "../components/estimates.tsx";
import {
  Heading,
  Empty,
  Fact,
  Loaded,
  Notice,
  Section,
  StateBadge,
  Ticking,
  Time,
} from "../components/ui.tsx";
import {
  QUANTILES,
  RANGE_DEFINITION,
  confidenceText,
  reasonText,
  remainingText,
  runReasonText,
  windowOf,
  windowText,
} from "../lib/estimate.ts";
import { Link, paths, useLocation } from "../lib/router.tsx";
import { useFollow, useResource, useSession } from "../lib/session.tsx";
import { hasEnded, shortId, stateOf, stateOfRun, sourceLabel, typeLabel } from "../lib/state.ts";
import { percent } from "../lib/stats.ts";
import { combine, refId, refName, waitsFor, type Step, type StepEdge } from "../lib/steps.ts";
import { formatAbout, formatDuration, formatMoment, parseTime, plural } from "../lib/time.ts";

/** Another viewer's forecast may be this old if nothing was reported since. */
const MAX_AGE_SECONDS = 25;
const RENEW_MS = 30_000;

export function WorkflowPage({ id }: { id: string }): ReactNode {
  const { api } = useSession();
  const { params, go } = useLocation();
  const run = params.get("run");
  useFollow({ workflow_id: id });
  const detail = useResource<WorkflowDetail>(`workflow ${id} ${run ?? ""}`, (signal) =>
    api.get(`/v1/workflows/${segment(id)}`, { run_id: run }, signal),
  );
  const runs = useResource<RunList>(`runs of ${id}`, (signal) =>
    api.get("/v1/runs", { workflow_id: id, limit: 50 }, signal),
  );
  const data = detail.data;
  return (
    <>
      <p className="crumbs">
        <Link to={paths.workflows}>Workflows</Link>
      </p>
      <div className="title">
        <Heading>{data?.name ?? id}</Heading>
        {data?.run && <StateBadge state={stateOfRun(data.run.status, data.tasks)} />}
        {(runs.data?.items.length ?? 0) > 0 && (
          <RunChoice
            runs={runs.data}
            chosen={run}
            latest={run === null ? (data?.run?.run_id ?? null) : null}
            onChange={(next) => go(paths.workflow(id, next), { replace: true })}
          />
        )}
      </div>
      <Loaded of={detail} what="workflow">
        {(d) =>
          d.run === null ? (
            <Empty title="This workflow has not run yet">
              <p>
                {plural(d.graph?.tasks.length ?? 0, "step")} declared. Times appear once a run is
                reported.
              </p>
            </Empty>
          ) : (
            <RunOfWorkflow key={d.run.run_id} detail={d} runId={d.run.run_id} />
          )
        }
      </Loaded>
    </>
  );
}

function RunChoice({
  runs,
  chosen,
  latest,
  onChange,
}: {
  runs: RunList | undefined;
  chosen: string | null;
  latest: string | null;
  onChange: (run: string | undefined) => void;
}): ReactNode {
  const { zone, clock } = useSession();
  const items = runs?.items ?? [];
  return (
    <label className="field inline">
      <span>Run</span>
      <select value={chosen ?? ""} onChange={(e) => onChange(e.target.value || undefined)}>
        <option value="">Latest{latest === null ? "" : ` (${shortId(latest)})`}</option>
        {items.map((r) => {
          const began = parseTime(r.started_at ?? r.last_event_at);
          return (
            <option key={r.run_id} value={r.run_id}>
              {began === null ? "" : `${formatMoment(began, clock.now(), zone, true)} · `}
              {stateOfRun(r.status).label} · {shortId(r.run_id)}
            </option>
          );
        })}
        {chosen !== null && !items.some((r) => r.run_id === chosen) && (
          <option value={chosen}>{shortId(chosen)}</option>
        )}
      </select>
    </label>
  );
}

function RunOfWorkflow({ detail, runId }: { detail: WorkflowDetail; runId: string }): ReactNode {
  const { api, zone } = useSession();
  const [selected, setSelected] = useState<string | null>(null);
  const run = detail.run;
  const open = run !== null && !hasEnded(run.status);
  const forecast = useResource<WorkflowForecastOut>(
    open ? `forecast ${runId}` : null,
    (signal) =>
      api.get(
        `/v1/workflows/${segment(detail.workflow_id)}/forecast`,
        { run_id: runId, quantiles: QUANTILES, max_age_seconds: MAX_AGE_SECONDS },
        signal,
      ),
    { every: RENEW_MS },
  );
  const history = useResource<RunForecastHistory>(
    `forecasts of ${runId}`,
    (signal) =>
      api.get(`/v1/runs/${segment(runId)}/forecasts`, { limit: 200, spread: true }, signal),
    { affects: () => false },
  );
  const { reload } = history;
  const newest = forecast.data?.forecast_id;
  useEffect(() => reload(), [newest, run?.status, reload]);

  const { steps, edges } = combine(detail, open ? forecast.data : null);
  const step = steps.find((s) => s.id === selected);
  const actual = run?.status === "completed" ? parseTime(run.finished_at) : null;
  return (
    <>
      <Summary
        detail={detail}
        open={open}
        forecast={open ? forecast.data : undefined}
        history={history.data}
        steps={steps}
      />
      {open && forecast.error && (
        <Notice tone="warning">
          The forecast could not be renewed: {forecast.error.message}. States below are current.
        </Notice>
      )}
      {steps.length === 0 ? (
        <Empty title="No step of this run has been reported yet" />
      ) : (
        <Ticking>
          {(now) => (
            <>
              <Section title="Dependencies">
                {edges.length === 0 && (
                  <p className="muted">
                    No dependencies are known. Declare the workflow&rsquo;s graph to get start times
                    and a finish for the whole run.
                  </p>
                )}
                <Graph
                  steps={steps}
                  edges={edges}
                  selected={selected}
                  onSelect={setSelected}
                  now={now}
                />
                <div aria-live="polite">
                  {step ? (
                    <StepDetail
                      step={step}
                      steps={steps}
                      edges={edges}
                      now={now}
                      open={open}
                      zone={zone}
                    />
                  ) : (
                    <p className="muted small">Select a step to see what it waits for and why.</p>
                  )}
                </div>
              </Section>
              <Section title="Schedule">
                <Schedule steps={steps} edges={edges} open={open} now={now} />
                {detail.omitted_finished_tasks > 0 && (
                  <p className="muted small">
                    {plural(detail.omitted_finished_tasks, "finished task")} outside of the graph
                    not shown. <Link to={paths.run(runId)}>All tasks of the run</Link>
                  </p>
                )}
              </Section>
            </>
          )}
        </Ticking>
      )}
      <div className="columns">
        <Section title="Why the forecast changed">
          <Loaded of={history} what="forecasts">
            {(h) => <Changes forecasts={h.items} />}
          </Loaded>
        </Section>
        {open && forecast.data && <Delays forecast={forecast.data} />}
      </div>
      <Section title="Estimates over time">
        <Loaded of={history} what="forecasts">
          {(h) => <ForecastChart forecasts={h.items} actual={actual} total={h.total} what="run" />}
        </Loaded>
      </Section>
    </>
  );
}

function Summary({
  detail,
  open,
  forecast,
  history,
  steps,
}: {
  detail: WorkflowDetail;
  open: boolean;
  forecast: WorkflowForecastOut | undefined;
  history: RunForecastHistory | undefined;
  steps: readonly Step[];
}): ReactNode {
  const { zone } = useSession();
  const run = detail.run;
  if (run === null) return null;
  const started = parseTime(run.started_at);
  const finished = parseTime(run.finished_at);
  const w = windowOf(forecast?.predicted_finish_at);
  // The forecast may still describe the state before the last event.
  const updating =
    open && forecast !== undefined && steps.some((s) => s.forecast === null && !hasEnded(s.status));
  const known = history?.items.filter((f) => windowOf(f.predicted_finish_at) !== null) ?? [];
  const first = known[0];
  const firstWindow = windowOf(first?.predicted_finish_at);
  const sources = [...new Set(steps.map((s) => s.source_type).filter((s) => s !== null))];

  let headline: ReactNode;
  if (!open) {
    const took =
      started !== null && finished !== null ? formatDuration((finished - started) / 1000) : null;
    headline = (
      <>
        <p className="hero">
          {stateOf(run).label}
          {took !== null && ` ${run.status === "completed" ? "in" : "after"} ${took}`}
        </p>
        {firstWindow !== null && first && (
          <p>
            The first estimate, made at <Time at={first.as_of} seconds />, was{" "}
            <strong>{windowText(firstWindow, parseTime(first.as_of) ?? 0, zone)}</strong>.
          </p>
        )}
      </>
    );
  } else if (forecast === undefined) {
    headline = <p className="hero quiet">Measuring activity…</p>;
  } else if (w === null) {
    headline = (
      <>
        <p className="hero quiet">No estimate for the whole run</p>
        {forecast.limited_by.length === 0 ? (
          <p>{runReasonText(forecast.reason_detail)}</p>
        ) : (
          <Limits limits={forecast.limited_by} />
        )}
      </>
    );
  } else {
    headline = (
      <Ticking every={5000}>
        {(now) => (
          <>
            <p className="hero">{remainingText(w, now)}</p>
            <p>
              Estimated finish <strong>{windowText(w, now, zone)}</strong>
            </p>
          </>
        )}
      </Ticking>
    );
  }
  return (
    <section className="card summary" aria-label="Finish of the run">
      <div className="headline">
        {headline}
        {open && (
          <p className="muted small">
            {updating
              ? "Updating after the last event…"
              : forecast && (
                  <>
                    Forecast from <Time at={forecast.as_of} seconds />
                  </>
                )}
          </p>
        )}
      </div>
      <dl className="facts">
        {open && w !== null && forecast && (
          <Fact label="Confidence">
            <span title={forecast.confidence_reason}>
              {confidenceText(forecast.confidence_label)}
            </span>
          </Fact>
        )}
        <Fact label="Started">
          {started === null ? "Not reported" : <Time at={started} seconds />}
        </Fact>
        {open ? (
          <Fact label="Elapsed">
            {started === null ? (
              "Not known"
            ) : (
              <Ticking>{(now) => formatDuration((now - started) / 1000)}</Ticking>
            )}
          </Fact>
        ) : (
          <Fact label="Ended">
            {finished === null ? "Not reported" : <Time at={finished} seconds />}
          </Fact>
        )}
        <Fact label="Steps finished">
          {steps.filter((s) => s.status === "completed").length} of{" "}
          {steps.filter((s) => s.status !== "cancelled").length}
        </Fact>
        <Fact label="Source">
          {sources.length === 0 ? "Unknown" : sources.map(sourceLabel).join(", ")}
        </Fact>
        <Fact label="Run">
          <Link to={paths.run(run.run_id)}>{shortId(run.run_id)}</Link>
        </Fact>
      </dl>
      {open && forecast && forecast.assumptions.length > 0 && (
        <details>
          <summary>What this estimate assumes</summary>
          <ul className="bullets">
            <li>{RANGE_DEFINITION}</li>
            {forecast.assumptions.map((a) => (
              <li key={a}>{a}</li>
            ))}
            <li>
              Evidence: {forecast.confidence_reason}. {forecast.simulated_runs.toLocaleString("en")}{" "}
              simulated schedules.
            </li>
          </ul>
        </details>
      )}
    </section>
  );
}

function StepDetail({
  step,
  steps,
  edges,
  now,
  open,
  zone,
}: {
  step: Step;
  steps: readonly Step[];
  edges: readonly StepEdge[];
  now: number;
  open: boolean;
  zone: "local" | "utc";
}): ReactNode {
  const f = step.forecast;
  const ended = hasEnded(step.status);
  const start = windowOf(f?.predicted_start_at);
  const finish = windowOf(f?.predicted_finish_at);
  const waiting = waitsFor(step, steps, edges);
  return (
    <div className="step-detail">
      <p>
        <strong>{step.name}</strong> <StateBadge state={stateOf(step)} />{" "}
        {step.task_id !== null && <Link to={paths.task(step.task_id)}>Open task</Link>}
      </p>
      {waiting.length > 0 && (
        <p>
          Waiting for{" "}
          {waiting.map((s, i) => (
            <span key={s.id}>
              {i > 0 && ", "}
              <strong>{s.name}</strong> ({stateOf(s).label.toLowerCase()})
            </span>
          ))}
          .
        </p>
      )}
      {open && !ended && (
        <p>
          {step.status !== "running" && start !== null && (
            <>Expected start about {windowText(start, now, zone)}; </>
          )}
          {finish !== null
            ? `expected finish ${windowText(finish, now, zone)}.`
            : f !== null && reasonText(f.reason_detail)}
        </p>
      )}
      {f !== null && !ended && (
        <Limits limits={f.limited_by} own={step.task_id ?? step.task_key ?? ""} />
      )}
      <p className="muted small">
        {typeLabel(step.target_type)} · {step.model_id ?? "model unknown"} ·{" "}
        {sourceLabel(step.source_type)}
        {step.resource_pool && ` · pool ${step.resource_pool}`}
        {f !== null && !ended && f.slot_wait_share > 0.05 && (
          <> · waits for a free slot in {percent(f.slot_wait_share)} of the simulated schedules</>
        )}
      </p>
    </div>
  );
}

function Delays({ forecast }: { forecast: WorkflowForecastOut }): ReactNode {
  const limits = new Map(forecast.limited_by.map((l) => [refId(l), l.reason_detail]));
  const note = (b: BottleneckOut): string | null => {
    const limit = limits.get(refId(b));
    if (limit !== undefined) return reasonText(limit);
    return b.critical_seconds >= 1
      ? `adds about ${formatAbout(b.critical_seconds)} on average`
      : null;
  };
  const top = forecast.bottlenecks.filter((b) => b.criticality >= 0.005).slice(0, 5);
  return (
    <Section title="Most likely to delay the finish">
      {top.length === 0 ? (
        <p className="muted">
          {forecast.dependencies.length === 0
            ? "Not known without dependencies."
            : "Nothing stands out."}
        </p>
      ) : (
        <>
          <ol className="meters">
            {top.map((b) => (
              <li key={refName(b)}>
                <span className="meter-name">{refName(b)}</span>
                <span className="meter" aria-hidden="true">
                  <span style={{ width: `${b.criticality * 100}%` }} />
                </span>
                <span className="figures">{percent(b.criticality)}</span>
                <span className="muted sub">{note(b)}</span>
              </li>
            ))}
          </ol>
          <p className="muted small">
            Share of simulated schedules in which the step is on the path that delays the finish.
          </p>
        </>
      )}
    </Section>
  );
}
