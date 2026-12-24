import { useState, type ReactNode } from "react";
import type { CalibrationOut, ForecastMetrics, TargetCalibration } from "../api/types.ts";
import { CoverageChart } from "../components/CoverageChart.tsx";
import { Heading, Empty, Fact, Loaded, Notice, Section } from "../components/ui.tsx";
import { useFollow, useResource, useSession } from "../lib/session.tsx";
import { sourceLabel, stateOf, typeLabel } from "../lib/state.ts";
import { ENOUGH, judge, percent, wilson } from "../lib/stats.ts";
import { formatDuration, plural } from "../lib/time.ts";

const SELECTIONS = [
  ["first", "First estimate of each"],
  ["last", "Last estimate of each"],
  ["all", "Every stored estimate"],
] as const;

export function CalibrationPage(): ReactNode {
  const { api } = useSession();
  const [selection, setSelection] = useState("first");
  useFollow({});
  const report = useResource<CalibrationOut>(
    `calibration ${selection}`,
    (signal) => api.get("/v1/metrics/calibration", { selection }, signal),
    // Reads every stored forecast: not after each change.
    { affects: () => false, every: 60_000 },
  );
  return (
    <>
      <Heading>Calibration</Heading>
      <p className="lead">
        Stored estimates compared with what actually happened in this workspace. If the ranges are
        right, 80% of tasks finish by their P80.
      </p>
      <form className="filters" aria-label="Filters" onSubmit={(event) => event.preventDefault()}>
        <label className="field">
          <span>Count</span>
          <select value={selection} onChange={(event) => setSelection(event.target.value)}>
            {SELECTIONS.map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </label>
      </form>
      {selection === "all" && (
        <Notice>
          Estimates of the same task are alike, so this counts long-watched tasks many times and the
          intervals below are too narrow.
        </Notice>
      )}
      <Loaded of={report} what="calibration">
        {(data) => {
          const targets = Object.entries(data.target_types);
          if (targets.length === 0) {
            return (
              <Empty title="No forecast has been stored yet">
                <p>
                  Forecasts are stored while somebody looks at a running task or asks for one. They
                  are compared once the task has finished.
                </p>
              </Empty>
            );
          }
          return (
            <>
              {data.truncated && (
                <Notice>Only the most recent 20,000 forecasts are counted.</Notice>
              )}
              {targets.map(([name, target]) => (
                <Section key={name} title={typeLabel(name === "unknown" ? null : name)}>
                  <Target target={target} of={name === "workflow" ? "run" : "task"} />
                </Section>
              ))}
            </>
          );
        }}
      </Loaded>
    </>
  );
}

const VERDICTS = {
  too_few: "Too few to judge",
  consistent: "Consistent with it",
  too_low: "Too rarely inside: ranges too narrow or shifted",
  too_high: "Too often inside: ranges too wide",
} as const;

function biasText(seconds: number, typical: number): string {
  if (Math.abs(seconds) < Math.max(0.5, typical * 0.02)) return "Neither too long nor too short";
  const size =
    Math.abs(seconds) < 60 ? `${Math.abs(seconds).toFixed(1)}s` : formatDuration(Math.abs(seconds));
  return `${size} too ${seconds > 0 ? "long" : "short"}`;
}

function Target({ target, of }: { target: TargetCalibration; of: string }): ReactNode {
  const { metrics, excluded, n_scored: scored } = target;
  const reasons = [
    [excluded.still_open, "still open or with an unknown end"],
    [excluded.not_successful, "failed or cancelled"],
    [excluded.superseded_by_retry, "replaced by a retry"],
    [excluded.generated_after_finish, "made after the finish"],
  ] as const;
  const left = reasons.filter(([n]) => n > 0);
  return (
    <>
      {scored < ENOUGH && (
        <Notice tone="warning">
          <strong>Too little data to judge.</strong> {plural(scored, `finished ${of}`)} with an
          estimate; at least {ENOUGH} are needed before these numbers say anything about accuracy.
        </Notice>
      )}
      {metrics !== null && (
        <>
          <dl className="facts">
            <Fact label="Compared">{plural(metrics.n, "estimate")}</Fact>
            <Fact label="Average error of the median">{formatShort(metrics.mae_seconds)}</Fact>
            <Fact label="Bias, average">
              {biasText(metrics.mean_bias_seconds, metrics.mae_seconds)}
            </Fact>
            <Fact label="Bias, median">
              {biasText(metrics.median_bias_seconds, metrics.mae_seconds)}
            </Fact>
            <Fact label="Without an estimate">{percent(target.abstention_rate)}</Fact>
          </dl>
          <div className="columns">
            <CoverageChart metrics={metrics} />
            <Intervals metrics={metrics} />
          </div>
          <Segments target={target} />
        </>
      )}
      <p className="muted small">
        {plural(target.n_forecasts, "stored forecast")}.
        {left.length > 0 &&
          ` Not compared: ${left.map(([n, why]) => `${n.toLocaleString("en")} ${why}`).join(", ")}.`}
      </p>
    </>
  );
}

const formatShort = (seconds: number): string =>
  seconds < 60 ? `${seconds.toFixed(1)}s` : formatDuration(seconds);

const INTERVALS = [
  ["p20_p80", "P20 to P80 (the range shown)", 0.6],
  ["p10_p90", "P10 to P90", 0.8],
] as const;

function Intervals({ metrics }: { metrics: ForecastMetrics }): ReactNode {
  return (
    <table className="stack">
      <caption>Actual finish inside the range</caption>
      <thead>
        <tr>
          <th scope="col">Range</th>
          <th scope="col">Expected</th>
          <th scope="col">Measured</th>
          <th scope="col">Judgement</th>
        </tr>
      </thead>
      <tbody>
        {INTERVALS.map(([key, name, nominal]) => {
          const score = metrics.intervals[key];
          const [low, high] = score ? wilson(score.coverage, score.n) : [0, 1];
          return (
            <tr key={key}>
              <th scope="row" data-label="Range">
                {name}
              </th>
              <td data-label="Expected" className="figures">
                {percent(nominal)}
              </td>
              <td data-label="Measured" className="figures">
                {score ? (
                  <>
                    {percent(score.coverage)} of {score.n}
                    <span className="muted sub">
                      95% interval {percent(low)}–{percent(high)}; mean width{" "}
                      {formatShort(score.mean_width_seconds)}
                    </span>
                  </>
                ) : (
                  "Never supported by history"
                )}
              </td>
              <td data-label="Judgement">
                {score ? VERDICTS[judge(score.coverage, nominal, score.n)] : "—"}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

const DIMENSIONS: Readonly<Record<string, string>> = {
  source_type: "Source",
  task_category: "Kind of work",
  provider: "Provider",
  model_id: "Model",
  status: "State when estimated",
  workflow_id: "Workflow",
};

function valueText(dimension: string, value: string): string {
  if (value === "unknown") return "Unknown";
  if (dimension === "source_type") return sourceLabel(value);
  return dimension === "status" ? stateOf({ status: value }).label : value;
}

function Segments({ target }: { target: TargetCalibration }): ReactNode {
  const rows = Object.entries(target.segments).flatMap(([dimension, values]) =>
    Object.entries(values).map(([value, metrics]) => ({ dimension, value, metrics })),
  );
  return (
    <details open={target.n_scored >= ENOUGH}>
      <summary>By source, model and kind of work</summary>
      <table className="stack">
        <caption className="visually-hidden">Calibration of parts</caption>
        <thead>
          <tr>
            <th scope="col">Part</th>
            <th scope="col">Compared</th>
            <th scope="col">Average error</th>
            <th scope="col">Bias, median</th>
            <th scope="col">Inside P20 to P80 (60% expected)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ dimension, value, metrics }) => {
            const range = metrics.intervals["p20_p80"];
            return (
              <tr key={`${dimension} ${value}`}>
                <th scope="row" data-label="Part">
                  {valueText(dimension, value)}
                  <span className="muted sub">{DIMENSIONS[dimension] ?? dimension}</span>
                </th>
                <td data-label="Compared" className="figures">
                  {metrics.n}
                </td>
                <td data-label="Average error" className="figures">
                  {formatShort(metrics.mae_seconds)}
                </td>
                <td data-label="Bias, median">
                  {biasText(metrics.median_bias_seconds, metrics.mae_seconds)}
                </td>
                <td data-label="Inside P20 to P80 (60% expected)">
                  {range === undefined ? (
                    "—"
                  ) : (
                    <>
                      <span className="figures">
                        {percent(range.coverage)} of {range.n}
                      </span>
                      <span className="muted sub">
                        {VERDICTS[judge(range.coverage, 0.6, range.n)]}
                      </span>
                    </>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </details>
  );
}
