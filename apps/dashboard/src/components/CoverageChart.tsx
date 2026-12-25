/** How often the actual finish came before each predicted quantile, against how often it should. */
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { ForecastMetrics } from "../api/types.ts";
import { ENOUGH, percent, wilson } from "../lib/stats.ts";

const HEIGHT = 260;
const EDGE = { top: 14, right: 16, bottom: 40, left: 46 };

interface Mark {
  name: string;
  nominal: number;
  measured: number;
  n: number;
  low: number;
  high: number;
}

export function marksOf(metrics: ForecastMetrics): Mark[] {
  return Object.entries(metrics.quantiles)
    .map(([name, score]) => {
      const [low, high] = wilson(score.coverage, score.n);
      return {
        name: name.toUpperCase(),
        nominal: Number(name.slice(1)) / 100,
        measured: score.coverage,
        n: score.n,
        low,
        high,
      };
    })
    .sort((a, b) => a.nominal - b.nominal);
}

const sentence = (m: Mark): string =>
  `${m.name}: ${percent(m.measured)} of ${m.n} finished by then; ${percent(m.nominal)} expected`;

export function CoverageChart({ metrics }: { metrics: ForecastMetrics }): ReactNode {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [chosen, setChosen] = useState<Mark | null>(null);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const marks = marksOf(metrics);
  const w = Math.max(10, width - EDGE.left - EDGE.right);
  const h = HEIGHT - EDGE.top - EDGE.bottom;
  const x = (v: number): number => EDGE.left + v * w;
  const y = (v: number): number => EDGE.top + (1 - v) * h;
  return (
    <div className="chart">
      <ul className="legend">
        <li>
          <span className="key key-dot" /> Measured, with 95% interval
        </li>
        <li>
          <span className="key key-actual" /> Expected
        </li>
      </ul>
      <div ref={box} className="chart-box">
        {width > 0 && (
          <svg
            width={width}
            height={HEIGHT}
            role="group"
            aria-label="Coverage of predicted quantiles"
          >
            {[0, 0.25, 0.5, 0.75, 1].map((v) => (
              <g key={v} aria-hidden="true">
                <line className="grid" x1={EDGE.left} x2={EDGE.left + w} y1={y(v)} y2={y(v)} />
                <text className="tick-text" x={EDGE.left - 8} y={y(v)} dy="0.32em" textAnchor="end">
                  {percent(v)}
                </text>
              </g>
            ))}
            <line className="actual" x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} />
            {marks.map((m) => (
              <g key={m.name}>
                <text
                  className="tick-text"
                  x={x(m.nominal)}
                  y={EDGE.top + h + 16}
                  textAnchor="middle"
                  aria-hidden="true"
                >
                  {m.name}
                </text>
                <g
                  className={`coverage ${m.n < ENOUGH ? "coverage-few" : ""}`}
                  tabIndex={0}
                  role="img"
                  aria-label={sentence(m)}
                  onPointerEnter={() => setChosen(m)}
                  onPointerLeave={() => setChosen(null)}
                  onFocus={() => setChosen(m)}
                  onBlur={() => setChosen(null)}
                >
                  <rect
                    x={x(m.nominal) - 14}
                    y={EDGE.top}
                    width={28}
                    height={h}
                    fill="transparent"
                  />
                  <line
                    className="whisker"
                    x1={x(m.nominal)}
                    x2={x(m.nominal)}
                    y1={y(m.low)}
                    y2={y(m.high)}
                  />
                  <circle className="dot" cx={x(m.nominal)} cy={y(m.measured)} r="5" />
                </g>
              </g>
            ))}
            <text
              className="tick-text"
              x={EDGE.left + w / 2}
              y={HEIGHT - 6}
              textAnchor="middle"
              aria-hidden="true"
            >
              Predicted quantile
            </text>
          </svg>
        )}
        {chosen && (
          <div
            className="tooltip"
            aria-hidden="true"
            style={
              chosen.nominal > 0.5
                ? { right: width - x(chosen.nominal) + 14, top: EDGE.top }
                : { left: x(chosen.nominal) + 14, top: EDGE.top }
            }
          >
            <strong>{percent(chosen.measured)}</strong>
            <span>
              of {chosen.n} finished by {chosen.name}
            </span>
            <span>{percent(chosen.nominal)} expected</span>
            <span>
              95% interval {percent(chosen.low)}–{percent(chosen.high)}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
