/** Which history counts, from most to least specific (steps 2 and 3 of the specification). */

import { requireInteger } from "./config.ts";
import { feature, logFeature, type Row } from "./history.ts";
import { log, log1p } from "./log.ts";
import { compareStrings, compensatedSum, logMagnitude, median } from "./numeric.ts";
import type { PredictorConfig, TaskContext } from "./types.ts";

/** Most recent executions summarised in a model's measured profile. */
const PROFILE_ROWS = 200;

export interface Cohort {
  level: string;
  /** Positions in the visible rows, ascending. */
  rows: readonly number[];
}

export interface Selection {
  cohorts: Cohort[];
  nearestModels: string[];
  /** Whether the task model's own measured speed took part in choosing the neighbours. */
  bySpeed: boolean;
  notes: string[];
}

type Field = "stratum" | "taskCategory" | "provider" | "modelId" | "group";

/** Every constraint requires two known, equal values: `null` or absent never matches. */
export function selectCohorts(
  context: TaskContext,
  visible: readonly Row[],
  config: PredictorConfig,
): Selection {
  const notes: string[] = [];
  const found: Cohort[] = [];
  let nearest = { nearestModels: [] as string[], bySpeed: false };
  const all = visible.map((_, i) => i);
  const where = (rows: readonly number[], field: Field, value: string) =>
    rows.filter((i) => (visible[i] as Row).observation[field] === value);

  if (context.stratum == null) {
    notes.push("source type unknown");
  } else {
    const stratum = where(all, "stratum", context.stratum);
    let scope = stratum;
    if (context.taskCategory == null) {
      notes.push("task category unknown; cohorts span all categories");
    } else {
      scope = where(stratum, "taskCategory", context.taskCategory);
    }
    if (context.group != null) {
      found.push({ level: "same_group", rows: where(scope, "group", context.group) });
    }
    if (context.modelId == null) {
      notes.push("model unknown");
    } else {
      let rows = where(scope, "modelId", context.modelId);
      if (context.provider != null) {
        rows = rows.filter((i) => {
          const { provider } = (visible[i] as Row).observation;
          return provider == null || provider === context.provider;
        });
      }
      found.push({ level: "exact_model", rows });
    }
    if (context.provider != null) {
      found.push({ level: "provider_task", rows: where(scope, "provider", context.provider) });
    }
    nearest = findNearestModels(context, visible, scope, config);
    if (nearest.nearestModels.length > 0) {
      const chosen = new Set(nearest.nearestModels);
      const rows = scope.filter((i) => {
        const model = (visible[i] as Row).observation.modelId;
        return model != null && chosen.has(model);
      });
      found.push({ level: "nearest_model", rows });
    } else if (context.taskCategory != null) {
      found.push({ level: "task_category", rows: scope });
    }
    found.push({ level: "target_type", rows: stratum });
  }
  if (config.poolStrata) {
    found.push({ level: "global", rows: all });
    notes.push("history from other source strata was pooled");
  }
  const cohorts = found
    .filter((c) => c.rows.length > 0)
    .map(({ level, rows }) => ({
      level,
      // As Python's `rows[-size:]`: 0 keeps every row.
      rows: rows.slice(-requireInteger("maxCohortSize", config.maxCohortSize)),
    }));
  return { cohorts, notes, ...nearest };
}

interface Profile {
  completed: number;
  /** Median log duration of the completed executions. */
  speed: number;
  /** Median log value of each requested feature; NaN when none is known. */
  features: number[];
}

function measure(rows: readonly Row[], keys: readonly string[]): Profile | null {
  const recent = rows.slice(-PROFILE_ROWS);
  const done = recent.filter((r) => r.completed);
  if (done.length === 0) return null;
  const features = keys.map((key) => {
    const known = recent
      .map((r) => logFeature(r.observation, key, log1p))
      .filter((v) => !Number.isNaN(v));
    return known.length > 0 ? median(known) : NaN;
  });
  return { completed: done.length, speed: median(done.map((r) => log(r.duration))), features };
}

/**
 * Observed models whose measured workload (and speed, once this model has some history) is
 * closest. Names are never compared; without a shared measurement there is no neighbour.
 */
function findNearestModels(
  context: TaskContext,
  visible: readonly Row[],
  scope: readonly number[],
  config: PredictorConfig,
): { nearestModels: string[]; bySpeed: boolean } {
  const byModel = new Map<string, Row[]>();
  for (const i of scope) {
    const row = visible[i] as Row;
    const model = row.observation.modelId;
    if (model == null) continue;
    const rows = byModel.get(model);
    if (rows) rows.push(row);
    else byModel.set(model, [row]);
  }
  const wanted = Object.keys(context.numeric ?? {})
    .sort(compareStrings)
    .map((key) => ({ key, value: logMagnitude(feature(context.numeric, key), log1p) }))
    .filter(({ value }) => !Number.isNaN(value));
  const keys = wanted.map(({ key }) => key);

  let ownSpeed: number | null = null;
  if (context.modelId != null) {
    const own = measure(byModel.get(context.modelId) ?? [], []);
    if (own && own.completed >= config.minModelObservations) ownSpeed = own.speed;
  }

  const cap = config.maxNumericDistance;
  const ranked: { distance: number; model: string }[] = [];
  for (const [model, rows] of byModel) {
    if (model === context.modelId) continue;
    const profile = measure(rows, keys);
    if (!profile || profile.completed < config.minModelObservations) continue;
    const gaps = wanted.map(({ value }, k) => {
      const theirs = profile.features[k] as number;
      return Number.isNaN(theirs) ? null : Math.abs(value - theirs);
    });
    if (ownSpeed !== null) gaps.push(Math.abs(ownSpeed - profile.speed));
    if (gaps.every((g) => g === null)) continue;
    const capped = gaps.map((g) => (g === null || cap < g ? cap : g));
    ranked.push({ distance: compensatedSum(capped) / gaps.length, model });
  }
  ranked.sort((a, b) => a.distance - b.distance || compareStrings(a.model, b.model));
  const count = requireInteger("nearestModels", config.nearestModels);
  return {
    nearestModels: ranked.slice(0, count).map((r) => r.model),
    bySpeed: ownSpeed !== null,
  };
}
