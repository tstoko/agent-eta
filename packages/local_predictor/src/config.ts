import type { PredictorConfig } from "./types.ts";

export const PREDICTOR_VERSION = "0.2.1";
export const METHOD = "similarity_survival_v1";

export const DEFAULT_CONFIG: Readonly<PredictorConfig> = Object.freeze({
  temperature: 1,
  recencyHalfLifeDays: 30,
  shrinkageStrength: 10,
  minEffectiveSampleSize: 5,
  maxCohortSize: 5000,
  nearestModels: 3,
  minModelObservations: 5,
  relativeFloor: 0.05,
  smallSampleFloor: 0.25,
  numericWeight: 1,
  categoryWeight: 2,
  modelWeight: 1,
  providerWeight: 0.5,
  categoricalWeight: 0.5,
  maxNumericDistance: 3,
  minNumericScale: 0.25,
  poolStrata: false,
});

/** The defaults with `overrides` applied. A misspelt or mistyped setting is an error. */
export function resolveConfig(overrides: Partial<PredictorConfig> = {}): PredictorConfig {
  const resolved: Record<string, unknown> = { ...DEFAULT_CONFIG };
  for (const [name, value] of Object.entries(overrides)) {
    if (!Object.hasOwn(DEFAULT_CONFIG, name)) throw new TypeError(`unknown setting: ${name}`);
    if (value === undefined) continue;
    const expected = typeof resolved[name];
    if (typeof value !== expected) throw new TypeError(`${name} must be a ${expected}`);
    resolved[name] = value;
  }
  const config = resolved as unknown as PredictorConfig;
  if (config.maxCohortSize < 1) throw new RangeError("maxCohortSize must be at least 1");
  return config;
}

/** Sizes are used to cut lists, which only a whole number can do. */
export function requireInteger(name: "maxCohortSize" | "nearestModels", value: number): number {
  if (!Number.isInteger(value)) throw new TypeError(`${name} must be an integer`);
  return value;
}
