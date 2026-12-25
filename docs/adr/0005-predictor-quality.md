# ADR 0005: Predictor 0.2.0, related executions and unmeasured neighbours

**Status:** accepted · **Date:** 2026-12-24 · Amends ADR 0003

## Context
The M2 evaluation left four questions: whether neighbour models help an unseen model, why ranges are too
narrow, why long-running tools are forecast badly, and what `n_eff` means when executions are related.
They had to be settled before M4 ports the algorithm. Method, decision rule and results are in
[`docs/evaluations/predictor_quality`](../evaluations/predictor_quality/FINDINGS.md); the choices below were
made on splits inside the training period.

## Decisions

1. **The task's own session is the most specific cohort** (`same_group`). Speed depends on the machine, the
   project and the moment, and earlier executions of the same run share all three. `Observation` and
   `TaskContext` get an optional `group`. Unknown groups match nothing, so callers that do not send one get
   no such cohort.
2. **Condition first, then pool.** Each cohort keeps only what outlasted the elapsed time before its evidence
   is counted. 0.1.0 pooled first. With an own-session cohort that let two or three surviving rows dominate,
   and it was slightly worse without one too.
3. **Neighbour models without a measured speed get at most half of the share.** This deviates from
   `TECHNICAL_SPEC.md` §6.4, where the nearest-model cohort precedes the broader one without a limit. The
   step stays, and it keeps its full weight once the task's model has five completions, because then the
   neighbours are chosen by speed. Always using or never using it was each better for some models only.
4. **Cohort cap 5,000 instead of 2,000.** In the largest corpus 2,000 rows can be one day of work by a few
   people. 5,000 equals the live API's history limit. 20,000 gave no clear further gain.
5. **`n_eff` is not corrected for related rows.** Discounting them refused many forecasts in small workspaces
   and did not lower the loss. The number of groups is reported as `n_groups` instead, so the caller can show
   "120 executions from 3 runs". `n_eff` alone must not be presented as independent evidence.
6. **Ranges are not widened for new sessions.** It brings coverage closer to 80% but makes the forecasts worse
   by a proper score, above all for small histories. A task that opens a new session is forecast with
   ranges that are too narrow; this is a documented limit, not a solved problem.

## Consequences
- `PREDICTOR_VERSION` is 0.2.0. The method name and the public interface stay; new fields are optional.
- The live API passes the run id as `group`, treats `same_group` as a specific cohort in its confidence label
  and says how many runs the evidence comes from. (Added when this work was merged with M3.)
- `LevelEvidence.effective_sample_size` and `share` describe the elapsed time of the forecast, not the start.
- `prepare(...).at(e)` and `at(0).distribution.condition(e)` can differ slightly. The first is the forecast.
