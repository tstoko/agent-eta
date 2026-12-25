/**
 * Public contract of the on-device predictor. Same meaning as `eta_predictor` in Python; the
 * algorithm is specified in `docs/predictor.md`. Pure values only: no browser or site types.
 *
 * `null` always means unknown. It never equals anything, including another `null`.
 */

export type Outcome =
  /** Verified successful finish. Only these are durations. */
  | "completed"
  /** Ended without success (failed, cancelled). It will never complete. */
  | "stopped"
  /** Not known to have ended: it lasted at least this long. */
  | "open";

interface Described {
  /** Source type, for example `browser_observed`. Different strata are never pooled by default. */
  stratum: string | null;
  taskCategory: string | null;
  provider: string | null;
  modelId: string | null;
  /** Non-negative magnitudes known at the start (tokens, bytes). */
  numeric: Readonly<Record<string, number>>;
  categorical: Readonly<Record<string, string>>;
  /** Run or session this execution belongs to. */
  group: string | null;
}

export interface Observation extends Described {
  observationId: string;
  targetType: string;
  /** Active seconds, excluding observed waiting time. */
  durationSeconds: number;
  outcome: Outcome;
  /** When this became known, in milliseconds since the epoch. Invisible to earlier forecasts. */
  availableAt: number;
}

export interface TaskContext extends Described {
  targetType: string | null;
  /** Moment of the forecast, in milliseconds since the epoch. */
  asOf: number;
  /** Active seconds already spent; `null` when that cannot be known. */
  elapsedActiveSeconds: number | null;
  /** Observation to ignore: the task itself. */
  excludeId: string | null;
}

export interface LevelEvidence {
  level: string;
  nCompleted: number;
  nStopped: number;
  nUnfinished: number;
  effectiveSampleSize: number;
  share: number;
}

export interface Forecast {
  /** Seconds still needed, one entry per requested quantile. `null` where history has no support. */
  remaining: readonly { q: number; seconds: number | null }[];
  /** Set exactly when no forecast is given; every quantile is then `null`. */
  reason: "insufficient_history" | "unknown" | null;
  detail: string | null;
  cohortLevel: string | null;
  levels: readonly LevelEvidence[];
  effectiveSampleSize: number;
  nCompleted: number;
  nStopped: number;
  nUnfinished: number;
  /** Distinct runs or sessions among the completions used. */
  nGroups: number;
  nearestModels: readonly string[];
  notes: readonly string[];
  method: string;
  predictorVersion: string;
}

export interface PredictorConfig {
  temperature: number;
  recencyHalfLifeDays: number;
  shrinkageStrength: number;
  minEffectiveSampleSize: number;
  maxCohortSize: number;
  nearestModels: number;
  minModelObservations: number;
  relativeFloor: number;
  smallSampleFloor: number;
  numericWeight: number;
  categoryWeight: number;
  modelWeight: number;
  providerWeight: number;
  categoricalWeight: number;
  maxNumericDistance: number;
  minNumericScale: number;
  poolStrata: boolean;
}

/** `forecast(context, history, quantiles, config?)`, exported by the package index. */
export type ForecastFunction = (
  context: TaskContext,
  history: Iterable<Observation>,
  quantiles: readonly number[],
  config?: Partial<PredictorConfig>,
) => Forecast;
