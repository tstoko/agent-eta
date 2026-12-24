/** The dependency graph. The schedule below it holds the same information as a table. */
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { reasonText, shortReason, startText, windowOf, windowText } from "../lib/estimate.ts";
import { layoutGraph, pathOf, type Size } from "../lib/graph.ts";
import { useSession } from "../lib/session.tsx";
import { hasEnded, stateOf } from "../lib/state.ts";
import { waitsFor, type Step, type StepEdge } from "../lib/steps.ts";
import { formatDuration, parseTime } from "../lib/time.ts";
import { StateIcon } from "./ui.tsx";

const SIZE: Size = { width: 196, height: 72, gapX: 44, gapY: 16 };
const MARGIN = 10;
const SMALLEST = 0.5;

/** The one line below a step's name: what matters most about it now. */
export function stepLine(step: Step, ready: boolean, now: number, zone: "local" | "utc"): string {
  if (hasEnded(step.status)) {
    const [from, to] = [parseTime(step.started_at), parseTime(step.finished_at)];
    return from === null || to === null || step.status === "cancelled"
      ? stateOf(step).label
      : `${stateOf(step).label} after ${formatDuration((to - from) / 1000)}`;
  }
  if (step.end_reason) return "Finish not verified";
  const f = step.forecast;
  if (f === null) return "Updating…";
  const start = windowOf(f.predicted_start_at);
  const finish = windowOf(f.predicted_finish_at);
  if (step.status !== "running" && start !== null) {
    const text = startText(start, ready, now, zone);
    return text.replace(/^about/, "Starts");
  }
  if (finish !== null) return `Done ${windowText(finish, now, zone)}`;
  return shortReason(f.reason_detail);
}

export function Graph({
  steps,
  edges,
  selected,
  onSelect,
  now,
}: {
  steps: readonly Step[];
  edges: readonly StepEdge[];
  selected: string | null;
  onSelect: (id: string | null) => void;
  now: number;
}): ReactNode {
  const { zone } = useSession();
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  const [wanted, setWanted] = useState<number | null>(null);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setRoom(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // Laid out again only when a step or dependency comes or goes, not when a state changes.
  const shape = JSON.stringify([steps.map((s) => s.id), edges.map((e) => [e.from, e.to])]);
  const layout = useMemo(() => {
    const [ids, pairs] = JSON.parse(shape) as [string[], [string, string][]];
    return layoutGraph(
      ids,
      pairs.map(([from, to]) => ({ from, to })),
      SIZE,
    );
  }, [shape]);
  const width = layout.width + 2 * MARGIN;
  const height = layout.height + 2 * MARGIN;
  const fit = room === 0 ? 1 : Math.min(1, room / width);
  const scale = wanted ?? Math.max(SMALLEST, fit);
  const edgeOf = new Map(edges.map((e) => [`${e.from}>${e.to}`, e]));
  const zoom = (factor: number): void =>
    setWanted(Math.min(1.5, Math.max(Math.min(fit, SMALLEST), scale * factor)));

  return (
    <div className="graph">
      <div className="graph-tools">
        <ul className="legend">
          <li>
            <svg viewBox="0 0 26 10" aria-hidden="true">
              <path className="edge edge-path" d="M1 5h24" />
            </svg>
            Path most likely to delay the finish
          </li>
          {edges.some((e) => !e.constrains) && (
            <li>
              <svg viewBox="0 0 26 10" aria-hidden="true">
                <path className="edge edge-weak" d="M1 5h24" />
              </svg>
              Not declared, only inferred: not used for estimates
            </li>
          )}
        </ul>
        <div className="zoom" role="group" aria-label="Size of the graph">
          <button type="button" aria-label="Smaller" onClick={() => zoom(1 / 1.25)}>
            −
          </button>
          <button type="button" onClick={() => setWanted(null)} aria-pressed={wanted === null}>
            Fit
          </button>
          <button type="button" aria-label="Larger" onClick={() => zoom(1.25)}>
            +
          </button>
        </div>
      </div>
      <div
        className="graph-scroll"
        ref={box}
        role="group"
        aria-label="Dependency graph, from first steps on the left to last on the right"
        tabIndex={width * scale > room ? 0 : -1}
      >
        <div className="graph-size" style={{ width: width * scale, height: height * scale }}>
          <div className="graph-plane" style={{ width, height, transform: `scale(${scale})` }}>
            <svg width={width} height={height} aria-hidden="true">
              <defs>
                {["", "-path"].map((kind) => (
                  <marker
                    key={kind}
                    id={`arrow${kind}`}
                    viewBox="0 0 8 8"
                    refX="7"
                    refY="4"
                    markerWidth={kind ? 10 : 8}
                    markerHeight={kind ? 10 : 8}
                    markerUnits="userSpaceOnUse"
                    orient="auto"
                  >
                    <path className={`arrow${kind}`} d="M0 .5L7.5 4 0 7.5z" />
                  </marker>
                ))}
              </defs>
              <g transform={`translate(${MARGIN} ${MARGIN})`}>
                {layout.edges
                  .map(({ edge, points }) => ({
                    edge,
                    points,
                    info: edgeOf.get(`${edge.from}>${edge.to}`),
                  }))
                  .sort((a, b) => Number(a.info?.onPath ?? 0) - Number(b.info?.onPath ?? 0))
                  .map(({ edge, points, info }) => {
                    const near = selected === edge.from || selected === edge.to;
                    return (
                      <path
                        key={`${edge.from}>${edge.to}`}
                        className={`edge ${info?.onPath ? "edge-path" : ""} ${info?.constrains === false ? "edge-weak" : ""} ${near ? "edge-near" : ""}`}
                        d={pathOf(points)}
                        markerEnd={`url(#arrow${info?.onPath ? "-path" : ""})`}
                      />
                    );
                  })}
              </g>
            </svg>
            {steps.map((step) => {
              const at = layout.nodes.get(step.id);
              if (!at) return null;
              const state = stateOf(step);
              return (
                <button
                  key={step.id}
                  type="button"
                  className={`node tone-${state.tone} ${step.onPath ? "on-path" : ""}`}
                  aria-pressed={selected === step.id}
                  title={
                    step.forecast?.reason_detail && !hasEnded(step.status)
                      ? reasonText(step.forecast.reason_detail)
                      : undefined
                  }
                  style={{
                    left: at.x + MARGIN,
                    top: at.y + MARGIN,
                    width: SIZE.width,
                    height: SIZE.height,
                  }}
                  onClick={() => onSelect(selected === step.id ? null : step.id)}
                >
                  <span className="node-name">
                    <StateIcon name={state.icon} />
                    <span className="clip">{step.name}</span>
                  </span>
                  <span className="node-line">
                    {hasEnded(step.status) || step.end_reason ? "" : state.label}
                    {step.attempt > 1 &&
                      `${hasEnded(step.status) || step.end_reason ? "A" : " · a"}ttempt ${step.attempt}`}
                  </span>
                  <span className="node-line">
                    {stepLine(step, waitsFor(step, steps, edges).length === 0, now, zone)}
                  </span>
                  {step.onPath && (
                    <span className="visually-hidden">
                      On the path most likely to delay the finish
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
