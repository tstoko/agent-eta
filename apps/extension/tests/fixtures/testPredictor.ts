/**
 * Stand-in for the on-device predictor in browser tests, used only while the workspace package does
 * not export `forecast`. Same contract, deliberately trivial: order statistics of comparable
 * completions, nothing below five.
 */
import type { ForecastFunction } from "../../../../packages/local_predictor/src/types.ts";

export const forecast: ForecastFunction = (context, history, quantiles) => {
  const elapsed = context.elapsedActiveSeconds ?? 0;
  const rows = [...history].filter(
    (row) =>
      row.outcome === "completed" &&
      row.stratum === context.stratum &&
      row.observationId !== context.excludeId &&
      row.availableAt <= context.asOf,
  );
  const lasting = rows.map((row) => row.durationSeconds).filter((seconds) => seconds > elapsed);
  lasting.sort((a, b) => a - b);
  const enough = rows.length >= 5 && lasting.length > 0;
  return {
    remaining: quantiles.map((q) => ({
      q,
      seconds: enough
        ? (lasting[Math.min(lasting.length - 1, Math.floor(q * lasting.length))] ?? 0) - elapsed
        : null,
    })),
    reason: enough ? null : "insufficient_history",
    detail: enough
      ? null
      : rows.length >= 5
        ? "elapsed_exceeds_supported_history"
        : "effective_sample_size_below_minimum",
    cohortLevel: "target_type",
    levels: [],
    effectiveSampleSize: rows.length,
    nCompleted: rows.length,
    nStopped: 0,
    nUnfinished: 0,
    nGroups: new Set(rows.map((row) => row.group)).size,
    nearestModels: [],
    notes: [],
    method: "test_stand_in",
    predictorVersion: "0.0.0",
  };
};
