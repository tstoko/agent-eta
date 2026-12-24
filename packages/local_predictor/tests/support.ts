/** Shared helpers: the snake_case JSON of the Python fixtures, mapped onto the TypeScript contract. */

import type { Observation, PredictorConfig, TaskContext } from "../src/index.ts";

export interface WireDescribed {
  stratum: string | null;
  task_category: string | null;
  provider: string | null;
  model_id: string | null;
  numeric: Record<string, number>;
  categorical: Record<string, string>;
  group: string | null;
}

export interface WireObservation extends WireDescribed {
  observation_id: string;
  target_type: string;
  duration_seconds: number;
  outcome: Observation["outcome"];
  available_at: string;
}

export interface WireContext extends WireDescribed {
  target_type: string | null;
  as_of: string;
  elapsed_active_seconds: number | null;
  exclude_id: string | null;
}

/** Milliseconds since the epoch. Refuses what `Date` would silently truncate or guess. */
export function millis(text: string): number {
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,3})?(Z|[+-]\d\d:\d\d)$/.test(text)) {
    throw new Error(`timestamp a Date cannot hold exactly: ${text}`);
  }
  return Date.parse(text);
}

function described(r: WireDescribed): Omit<Observation, keyof ObservationOnly> {
  return {
    stratum: r.stratum,
    taskCategory: r.task_category,
    provider: r.provider,
    modelId: r.model_id,
    numeric: r.numeric,
    categorical: r.categorical,
    group: r.group,
  };
}

interface ObservationOnly {
  observationId: string;
  targetType: string;
  durationSeconds: number;
  outcome: Observation["outcome"];
  availableAt: number;
}

export function observation(r: WireObservation): Observation {
  return {
    ...described(r),
    observationId: r.observation_id,
    targetType: r.target_type,
    durationSeconds: r.duration_seconds,
    outcome: r.outcome,
    availableAt: millis(r.available_at),
  };
}

export function context(c: WireContext): TaskContext {
  return {
    ...described(c),
    targetType: c.target_type,
    asOf: millis(c.as_of),
    elapsedActiveSeconds: c.elapsed_active_seconds,
    excludeId: c.exclude_id,
  };
}

/** Every key is mapped, so a setting added in Python cannot be ignored here unnoticed. */
export function config(wire: Record<string, number | boolean>): Partial<PredictorConfig> {
  return Object.fromEntries(
    Object.entries(wire).map(([key, value]) => [
      key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()),
      value,
    ]),
  ) as Partial<PredictorConfig>;
}

/** `|got - want| / max(|got|, |want|)`; 0 when identical, infinite when only one is missing. */
export function relativeDifference(got: number | null, want: number | null): number {
  if (got === want) return 0;
  if (got === null || want === null) return Infinity;
  const difference = Math.abs(got - want) / Math.max(Math.abs(got), Math.abs(want));
  return Number.isNaN(difference) ? Infinity : difference;
}

export const TOLERANCE = 1e-9;
