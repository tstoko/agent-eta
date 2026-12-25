/** Stored estimates over time against the actual finish. */
import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import { reasonText, runReasonText, windowOf, windowText, type Window } from "../lib/estimate.ts";
import { useSession } from "../lib/session.tsx";
import { TIME_STEPS, ticks } from "../lib/stats.ts";
import { formatClock, formatDuration, parseTime } from "../lib/time.ts";
import { Time } from "./ui.tsx";

export interface ChartForecast {
  forecast_id: string;
  as_of: string;
  predicted_finish_at: Record<string, string | null>;
  reason_detail: string | null;
}
interface Dot {
  id: string;
  at: number;
  window: Window | null;
  reason: string | null;
}

const HEIGHT = 230;
const EDGE = { top: 22, right: 14, bottom: 26, left: 62 };

/** Neighbouring forecasts with an estimate. A refusal interrupts the line. */
export function stretches(dots: readonly Dot[]): Dot[][] {
  const out: Dot[][] = [];
  let open: Dot[] | null = null;
  for (const dot of dots) {
    if (dot.window === null) {
      open = null;
      continue;
    }
    if (open === null) out.push((open = []));
    open.push(dot);
  }
  return out;
}

export function ForecastChart({
  forecasts,
  actual,
  total,
  what,
}: {
  forecasts: readonly ChartForecast[];
  /** When it really finished successfully; null while it has not. */
  actual: number | null;
  total: number;
  what: "run" | "task";
}): ReactNode {
  const { zone } = useSession();
  const box = useRef<HTMLDivElement>(null);
  const hint = useId();
  const [width, setWidth] = useState(0);
  const [at, setAt] = useState<number | null>(null);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const why = what === "run" ? runReasonText : reasonText;
  const dots = forecasts.map((f): Dot => ({
    id: f.forecast_id,
    at: parseTime(f.as_of) ?? 0,
    window: windowOf(f.predicted_finish_at),
    reason: f.reason_detail,
  }));
  const estimates = dots.filter((d) => d.window !== null);
  if (estimates.length === 0) {
    return (
      <p className="muted">
        {dots.length === 0
          ? `No forecast of this ${what} is stored. Forecasts are stored while somebody looks at it or asks for one.`
          : `${dots.length === 1 ? "The only stored forecast" : `None of the ${dots.length} stored forecasts`} gave ${dots.length === 1 ? "no" : "an"} estimate. ${why(dots.at(-1)?.reason ?? null)}`}
      </p>
    );
  }

  const xs = [...dots.map((d) => d.at), ...(actual === null ? [] : [actual])];
  const [x0, x1] = [Math.min(...xs), Math.max(...xs, Math.min(...xs) + 1000)];
  const ys = estimates.flatMap((d) =>
    d.window ? [d.window.low ?? d.window.middle, d.window.high ?? d.window.middle] : [],
  );
  if (actual !== null) ys.push(actual);
  const room = Math.max(1000, Math.max(...ys) - Math.min(...ys)) * 0.08;
  const [y0, y1] = [Math.min(...ys) - room, Math.max(...ys) + room];
  const plot = {
    w: Math.max(10, width - EDGE.left - EDGE.right),
    h: HEIGHT - EDGE.top - EDGE.bottom,
  };
  const x = (t: number): number => EDGE.left + ((t - x0) / (x1 - x0)) * plot.w;
  const y = (t: number): number => EDGE.top + (1 - (t - y0) / (y1 - y0)) * plot.h;
  const line = (points: [number, number][]): string =>
    points.map(([px, py], i) => `${i === 0 ? "M" : "L"}${px.toFixed(1)} ${py.toFixed(1)}`).join("");
  const seconds = (span: number): boolean => span < 600_000;

  const chosen = at === null ? undefined : dots[at];
  const pick = (event: PointerEvent<SVGSVGElement>): void => {
    const px = event.clientX - event.currentTarget.getBoundingClientRect().left;
    let best = 0;
    dots.forEach((d, i) => {
      if (Math.abs(x(d.at) - px) < Math.abs(x(dots[best]?.at ?? 0) - px)) best = i;
    });
    setAt(best);
  };
  const step = (event: KeyboardEvent): void => {
    const last = dots.length - 1;
    const now = at ?? last;
    const moves: Record<string, number> = {
      ArrowLeft: Math.max(0, now - 1),
      ArrowRight: Math.min(last, now + 1),
      Home: 0,
      End: last,
    };
    const next = moves[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setAt(next);
  };
  const describe = (d: Dot): string => {
    if (d.window === null) return why(d.reason);
    return `finish ${windowText(d.window, d.at, zone)}`;
  };
  const off = (d: Dot): string | null => {
    if (d.window === null || actual === null) return null;
    const error = (d.window.middle - actual) / 1000;
    if (Math.abs(error) < 1) return "median within 1s of the actual finish";
    return `median ${formatDuration(Math.abs(error))} too ${error > 0 ? "late" : "early"}`;
  };

  return (
    <div className="chart">
      <ul className="legend">
        <li>
          <span className="key key-line" /> Median estimate
        </li>
        <li>
          <span className="key key-band" /> 20th to 80th percentile
        </li>
        {dots.length > estimates.length && (
          <li>
            <span className="key key-none" /> No estimate given
          </li>
        )}
      </ul>
      <div
        ref={box}
        className="chart-box"
        role="group"
        tabIndex={0}
        aria-label={`Estimated finish of this ${what} over time. ${dots.length} forecasts.`}
        aria-describedby={hint}
        onKeyDown={step}
        onBlur={() => setAt(null)}
        onFocus={(event) => {
          if (event.currentTarget.matches(":focus-visible")) setAt(dots.length - 1);
        }}
      >
        {width > 0 && (
          <svg
            width={width}
            height={HEIGHT}
            aria-hidden="true"
            onPointerMove={pick}
            onPointerDown={pick}
            onPointerLeave={() => setAt(null)}
          >
            {ticks(y0, y1, 5, TIME_STEPS).map((t) => (
              <g key={t}>
                <line className="grid" x1={EDGE.left} x2={EDGE.left + plot.w} y1={y(t)} y2={y(t)} />
                <text className="tick-text" x={EDGE.left - 8} y={y(t)} dy="0.32em" textAnchor="end">
                  {formatClock(t, zone, seconds(y1 - y0))}
                </text>
              </g>
            ))}
            {ticks(x0, x1, Math.max(2, Math.floor(plot.w / 90)), TIME_STEPS).map((t) => (
              <text key={t} className="tick-text" x={x(t)} y={HEIGHT - 8} textAnchor="middle">
                {formatClock(t, zone, seconds(x1 - x0))}
              </text>
            ))}
            {stretches(dots).map((part) => {
              const lows = part.map((d): [number, number] => [
                x(d.at),
                y(d.window?.low ?? d.window?.middle ?? 0),
              ]);
              const highs = part.map((d): [number, number] => [
                x(d.at),
                y(d.window?.high ?? d.window?.middle ?? 0),
              ]);
              const middles = part.map((d): [number, number] => [
                x(d.at),
                y(d.window?.middle ?? 0),
              ]);
              return (
                <g key={part[0]?.id}>
                  <path className="band" d={`${line([...highs, ...lows.toReversed()])}Z`} />
                  <path className="median" d={line(middles)} />
                  {part.length === 1 && lows[0] && highs[0] && (
                    <line
                      className="whisker"
                      x1={lows[0][0]}
                      x2={lows[0][0]}
                      y1={lows[0][1]}
                      y2={highs[0][1]}
                    />
                  )}
                  {part.length <= 40 &&
                    middles.map(([px, py], i) => (
                      <circle key={part[i]?.id} className="dot" cx={px} cy={py} r="4" />
                    ))}
                </g>
              );
            })}
            {dots
              .filter((d) => d.window === null)
              .map((d) => (
                <path
                  key={d.id}
                  className="none"
                  d={`M${x(d.at) - 3.5} ${EDGE.top + plot.h - 7}l7 7m0-7l-7 7`}
                />
              ))}
            {actual !== null && (
              <g>
                <line
                  className="actual"
                  x1={EDGE.left}
                  x2={EDGE.left + plot.w}
                  y1={y(actual)}
                  y2={y(actual)}
                />
                <text
                  className="actual-text"
                  x={EDGE.left + plot.w}
                  y={y(actual) - 6 < EDGE.top ? y(actual) + 14 : y(actual) - 6}
                  textAnchor="end"
                >
                  Actual finish {formatClock(actual, zone, seconds(y1 - y0))}
                </text>
              </g>
            )}
            {chosen && (
              <line
                className="crosshair"
                x1={x(chosen.at)}
                x2={x(chosen.at)}
                y1={EDGE.top}
                y2={EDGE.top + plot.h}
              />
            )}
          </svg>
        )}
        {chosen && (
          <div
            className="tooltip"
            style={
              x(chosen.at) > width / 2
                ? { right: width - x(chosen.at) + 10, top: EDGE.top }
                : { left: x(chosen.at) + 10, top: EDGE.top }
            }
          >
            <strong>
              {chosen.window === null ? "No estimate" : windowText(chosen.window, chosen.at, zone)}
            </strong>
            <span>forecast at {formatClock(chosen.at, zone, true)}</span>
            {chosen.window === null && <span>{why(chosen.reason)}</span>}
            {off(chosen) && <span>{off(chosen)}</span>}
          </div>
        )}
        <span className="visually-hidden" aria-live="polite">
          {chosen && `At ${formatClock(chosen.at, zone, true)}: ${describe(chosen)}`}
        </span>
      </div>
      <p id={hint} className="visually-hidden">
        Use the left and right arrow keys to go through the forecasts, or open the table below.
      </p>
      {total > dots.length && (
        <p className="muted small">
          {dots.length} of {total.toLocaleString("en")} stored forecasts, evenly spread over the
          whole time.
        </p>
      )}
      <details>
        <summary>Show as table</summary>
        <div className="scroll" tabIndex={0} role="group" aria-label="Table of forecasts">
          <table>
            <thead>
              <tr>
                <th scope="col">Forecast at</th>
                <th scope="col">Range of the finish</th>
                <th scope="col">Median</th>
                {actual !== null && <th scope="col">Compared with the actual finish</th>}
              </tr>
            </thead>
            <tbody>
              {dots.toReversed().map((d) => (
                <tr key={d.id}>
                  <td className="figures">
                    <Time at={d.at} seconds />
                  </td>
                  <td>{d.window === null ? why(d.reason) : windowText(d.window, d.at, zone)}</td>
                  <td className="figures">
                    {d.window === null ? "—" : <Time at={d.window.middle} seconds />}
                  </td>
                  {actual !== null && <td>{off(d) ?? "—"}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
