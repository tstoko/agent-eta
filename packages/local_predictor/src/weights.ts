/**
 * `exp(-distance / temperature) * 0.5^(age / halfLife)` (step 4). Only features known for the task
 * contribute. An unknown candidate value is as far away as the metric allows, so missing data can
 * never look like a match.
 */

import { feature, logFeature, seconds, type Row } from "./history.ts";
import { compareStrings, logMagnitude, standardDeviation } from "./numeric.ts";
import type { Observation, PredictorConfig, TaskContext } from "./types.ts";

const DAY_SECONDS = 86_400;

type Difference = { differs: (o: Observation) => boolean; weight: number };

/** `broadest` is the widest cohort: numeric gaps are scaled by the spread within it. */
export function similarityWeights(
  context: TaskContext,
  visible: readonly Row[],
  broadest: readonly number[],
  config: PredictorConfig,
): Float64Array {
  const now = seconds("asOf", context.asOf);
  const differences: Difference[] = [];
  const named = [
    ["taskCategory", config.categoryWeight],
    ["modelId", config.modelWeight],
    ["provider", config.providerWeight],
  ] as const;
  for (const [field, weight] of named) {
    const wanted = context[field];
    if (wanted != null) differences.push({ differs: (o) => o[field] !== wanted, weight });
  }
  for (const key of Object.keys(context.categorical ?? {}).sort(compareStrings)) {
    const wanted = feature(context.categorical, key);
    if (wanted != null) {
      differences.push({
        differs: (o) => feature(o.categorical, key) !== wanted,
        weight: config.categoricalWeight,
      });
    }
  }

  const numeric: { key: string; target: number; scale: number }[] = [];
  for (const key of Object.keys(context.numeric ?? {}).sort(compareStrings)) {
    const target = logMagnitude(feature(context.numeric, key));
    if (Number.isNaN(target)) continue;
    const known = broadest
      .map((i) => logFeature((visible[i] as Row).observation, key))
      .filter((v) => !Number.isNaN(v));
    const spread = standardDeviation(known);
    const scale = spread > config.minNumericScale ? spread : config.minNumericScale;
    numeric.push({ key, target, scale });
  }

  const cap = config.maxNumericDistance;
  return Float64Array.from(visible, ({ observation, availableSeconds }) => {
    let distance = 0;
    if (numeric.length > 0) {
      let squares = 0;
      for (const { key, target, scale } of numeric) {
        const raw = Math.abs(logFeature(observation, key) - target) / scale;
        const gap = Number.isNaN(raw) ? cap : Math.min(raw, cap);
        squares += gap * gap;
      }
      distance += config.numericWeight * Math.sqrt(squares / numeric.length);
    }
    for (const { differs, weight } of differences) distance += differs(observation) ? weight : 0;
    const ageDays = Math.max(now - availableSeconds, 0) / DAY_SECONDS;
    return (
      Math.exp(-distance / config.temperature) * Math.pow(0.5, ageDays / config.recencyHalfLifeDays)
    );
  });
}
