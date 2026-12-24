/** The on-device port of `eta_predictor.engine`; `docs/predictor.md` specifies the algorithm. */

import { selectCohorts } from "./cohorts.ts";
import { METHOD, PREDICTOR_VERSION, resolveConfig } from "./config.ts";
import {
  condition,
  effectiveSampleSize,
  mix,
  productLimit,
  remainingQuantile,
  type Distribution,
  type ProductLimit,
} from "./distribution.ts";
import { orderHistory, visibleRows, type Row } from "./history.ts";
import type { Forecast, ForecastFunction, LevelEvidence, PredictorConfig } from "./types.ts";
import { similarityWeights } from "./weights.ts";

type Counts = Pick<Forecast, "nCompleted" | "nStopped" | "nUnfinished">;

interface Cohort extends Counts {
  level: string;
  estimate: ProductLimit;
  /** Most completions this cohort may count as when shares are computed. */
  evidenceLimit: number;
}

/** Everything about a task except its elapsed time. */
interface Prepared extends Counts {
  visible: Row[];
  cohorts: Cohort[];
  prior: Distribution;
  priorLevels: LevelEvidence[];
  nGroups: number;
  nearestModels: string[];
  notes: string[];
}

export const forecast: ForecastFunction = (context, history, quantiles, overrides) => {
  const config = resolveConfig(overrides);
  const ordered = orderHistory(history);
  const elapsed = context.elapsedActiveSeconds;
  /** Every quantile is `null` unless `seconds` says otherwise. */
  const answer = (
    result: Omit<Forecast, "remaining" | "method" | "predictorVersion">,
    seconds: (q: number) => number | null = () => null,
  ): Forecast => ({
    remaining: quantiles.map((q) => ({ q, seconds: seconds(q) })),
    ...result,
    method: METHOD,
    predictorVersion: PREDICTOR_VERSION,
  });
  if (context.targetType != null && elapsed == null) {
    return answer(refusal("unknown", "elapsed_unknown"));
  }

  const prepared =
    context.targetType == null
      ? refusal("unknown", "target_type_unknown")
      : prepare(context, ordered, config);
  if (elapsed != null && typeof elapsed !== "number") {
    throw new TypeError("elapsedActiveSeconds must be a number or null");
  }
  // As Python's `elapsed or 0.0`: -0 counts as 0, NaN stays.
  const e = elapsed == null || elapsed === 0 ? 0 : elapsed;
  if (e < 0) throw new RangeError("elapsedActiveSeconds must be >= 0");
  if (!("cohorts" in prepared)) return answer(prepared);

  const { posterior, levels } = pool(prepared.cohorts, prepared.visible, e, config);
  const minimum = config.minEffectiveSampleSize;
  let detail: string | null = null;
  if (prepared.prior.effectiveSampleSize < minimum - 1e-9) {
    detail = "effective_sample_size_below_minimum";
  } else if (posterior.effectiveSampleSize < minimum - 1e-9) {
    detail = "elapsed_exceeds_supported_history";
  } else if (remainingQuantile(posterior, 0.5, config) === null) {
    detail = "median_beyond_supported_history";
  }
  const supported = levels.find((l) => l.effectiveSampleSize >= minimum) ?? levels.at(-1);

  return answer(
    {
      reason: detail === null ? null : "insufficient_history",
      detail,
      cohortLevel: detail === null ? (supported?.level ?? null) : null,
      levels: levels.length > 0 ? levels : prepared.priorLevels,
      effectiveSampleSize: posterior.effectiveSampleSize,
      nCompleted: prepared.nCompleted,
      nStopped: prepared.nStopped,
      nUnfinished: prepared.nUnfinished,
      nGroups: prepared.nGroups,
      nearestModels: prepared.nearestModels,
      notes: prepared.notes,
    },
    detail === null ? (q) => remainingQuantile(posterior, q, config) : undefined,
  );
};

/** A refusal that no elapsed time could change. */
function refusal(
  reason: "insufficient_history" | "unknown",
  detail: string,
  counts: Counts = { nCompleted: 0, nStopped: 0, nUnfinished: 0 },
  notes: string[] = [],
) {
  return {
    reason,
    detail,
    cohortLevel: null,
    levels: [],
    effectiveSampleSize: 0,
    ...counts,
    nGroups: 0,
    nearestModels: [],
    notes,
  };
}

function prepare(
  context: Parameters<ForecastFunction>[0],
  ordered: readonly Row[],
  config: PredictorConfig,
): Prepared | ReturnType<typeof refusal> {
  const visible = visibleRows(context, ordered);
  const selection = selectCohorts(context, visible, config);
  const broadest = selection.cohorts.at(-1);
  if (!broadest) {
    return refusal("insufficient_history", "no_comparable_history", undefined, selection.notes);
  }

  const weights = similarityWeights(context, visible, broadest.rows, config);
  const cohorts = selection.cohorts.map(({ level, rows }): Cohort => {
    // Neighbours picked without a measured speed are evidence about other models: they never
    // outweigh the broader history.
    const unproven = level === "nearest_model" && !selection.bySpeed;
    return {
      level,
      ...count(rows, visible),
      estimate: productLimit(rows, visible, weights),
      evidenceLimit: unproven ? config.shrinkageStrength : Infinity,
    };
  });

  const used = [...new Set(selection.cohorts.flatMap((c) => c.rows))];
  const counts = count(used, visible);
  const { posterior: prior, levels: priorLevels } = pool(cohorts, visible, 0, config);
  if (priorLevels.length === 0) {
    return refusal("insufficient_history", "no_completed_history", counts, selection.notes);
  }
  const groups = used
    .map((i) => visible[i] as Row)
    .filter((r) => r.completed && r.observation.group != null)
    .map((r) => r.observation.group);
  return {
    visible,
    cohorts,
    prior,
    priorLevels,
    ...counts,
    nGroups: new Set(groups).size,
    nearestModels: selection.nearestModels,
    notes: selection.notes,
  };
}

function count(rows: readonly number[], visible: readonly Row[]): Counts {
  let nCompleted = 0;
  let nStopped = 0;
  for (const i of rows) {
    const row = visible[i] as Row;
    if (row.completed) nCompleted++;
    if (row.stopped) nStopped++;
  }
  return { nCompleted, nStopped, nUnfinished: rows.length - nCompleted - nStopped };
}

/** Conditions every cohort on `T > elapsed`, then mixes those that still have completions. */
function pool(
  cohorts: readonly Cohort[],
  visible: readonly Row[],
  elapsed: number,
  config: PredictorConfig,
): { posterior: Distribution; levels: LevelEvidence[] } {
  const alive = cohorts.flatMap((cohort) => {
    const estimate = condition(cohort.estimate, elapsed);
    const n = effectiveSampleSize(estimate.weights);
    return n > 0 ? [{ cohort, estimate, n }] : [];
  });
  const shares = shrinkageShares(
    alive.map(({ cohort, n }) => (cohort.evidenceLimit < n ? cohort.evidenceLimit : n)),
    config.shrinkageStrength,
  );
  const components = alive.map((a, i) => ({ ...a, share: shares[i] as number }));
  return {
    posterior: mix(components, visible, elapsed),
    levels: components.map(({ cohort, n, share }) => ({
      level: cohort.level,
      nCompleted: cohort.nCompleted,
      nStopped: cohort.nStopped,
      nUnfinished: cohort.nUnfinished,
      effectiveSampleSize: n,
      share,
    })),
  };
}

/**
 * Each level keeps `n / (n + strength)` of what more specific levels left over; the broadest level
 * takes the rest.
 */
function shrinkageShares(sizes: readonly number[], strength: number): number[] {
  let left = 1;
  return sizes.map((n, i) => {
    let keep = 1;
    if (i < sizes.length - 1) {
      // Python raises here too (a zero strength with a capped cohort gives 0 / 0).
      if (n + strength === 0) throw new RangeError("shrinkageStrength 0 cannot weigh this cohort");
      keep = n / (n + strength);
    }
    const share = left * keep;
    left *= 1 - keep;
    return share;
  });
}
