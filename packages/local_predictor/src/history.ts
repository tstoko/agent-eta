import { compareStrings, logMagnitude } from "./numeric.ts";
import type { Observation, TaskContext } from "./types.ts";

export interface Row {
  observation: Observation;
  /** `availableAt` in seconds, the unit the Python engine compares and subtracts. */
  availableSeconds: number;
  duration: number;
  completed: boolean;
  stopped: boolean;
}

/** Usable observations, ordered by `(availableAt, observationId)`. The input is not touched. */
export function orderHistory(history: Iterable<Observation>): Row[] {
  const rows: Row[] = [];
  for (const observation of history) {
    const duration: unknown = observation.durationSeconds;
    if (typeof duration !== "number") throw new TypeError("durationSeconds must be a number");
    if (!Number.isFinite(duration) || duration <= 0) continue;
    if (typeof observation.observationId !== "string") {
      throw new TypeError("observationId must be a string");
    }
    rows.push({
      observation,
      availableSeconds: seconds("availableAt", observation.availableAt),
      duration,
      completed: observation.outcome === "completed",
      stopped: observation.outcome === "stopped",
    });
  }
  rows.sort(
    (a, b) =>
      a.availableSeconds - b.availableSeconds ||
      compareStrings(a.observation.observationId, b.observation.observationId),
  );
  const seen = new Set<string>();
  for (const { observation } of rows) {
    if (seen.has(observation.observationId)) {
      throw new Error(`observationId must be unique: ${observation.observationId}`);
    }
    seen.add(observation.observationId);
  }
  return rows;
}

/** The rows a forecast of this task may use: same target type, already known, not the task. */
export function visibleRows(context: TaskContext, ordered: readonly Row[]): Row[] {
  const now = seconds("asOf", context.asOf);
  return ordered.filter(
    ({ observation, availableSeconds }) =>
      observation.targetType === context.targetType &&
      availableSeconds <= now &&
      observation.observationId !== context.excludeId,
  );
}

export function seconds(name: "asOf" | "availableAt", milliseconds: number): number {
  if (!Number.isFinite(milliseconds)) {
    throw new RangeError(`${name} must be a finite number of milliseconds since the epoch`);
  }
  return milliseconds / 1000;
}

/** A feature by its own name only, so that `constructor` or `__proto__` are ordinary names. */
export function feature<T>(features: Readonly<Record<string, T>> | null | undefined, key: string) {
  return features && Object.hasOwn(features, key) ? features[key] : undefined;
}

export function logFeature(observation: Observation, key: string, logarithm = Math.log1p): number {
  return logMagnitude(feature(observation.numeric, key), logarithm);
}
