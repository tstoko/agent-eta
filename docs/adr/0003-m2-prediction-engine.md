# ADR 0003: M2 prediction engine, live forecasts and evaluation

**Status:** accepted · **Date:** 2026-12-23

## Context
`TECHNICAL_SPEC.md` §6 fixes the approach: a similarity-weighted cohort with backoff, conditional on
elapsed time, that refuses when evidence is thin. This records how the open points were settled. The
exact algorithm is in [`docs/predictor.md`](../predictor.md).

## Decisions

1. **`eta_predictor` is pure** (NumPy only). It sees opaque strings, numbers and times. The API maps
   tasks to it; the evaluator maps imported records to it.
2. **A forecast is conditional on completion.** Failed and cancelled executions are competing ends.
   Only executions still open are censored. The first version censored failures too; that contradicted
   the stated meaning and inflated upper quantiles where failures were common (found in the AgentTrace
   evaluation, see `docs/evaluations/m2_predictor/FINDINGS.md`).
3. **Backoff is a mixture.** Each cohort keeps `n_eff/(n_eff+10)` of the remaining share. Elapsed time
   conditions the whole mixture, so a cohort the task has outlived loses influence.
4. **"Global baseline" means same target type across sources, and is off.** The spec names a global
   level but also forbids mixing target types and keeps source strata separate. The only reading
   consistent with all three is an opt-in `pool_strata`. It is used only by the leave-one-source-out
   test. Live forecasts never set it.
5. **`task_category` fallback level.** When no neighbouring model can be measured (for example tool
   calls, which have no model), the "nearest model/task" step uses the whole category.
6. **Unsupported quantiles are null one by one.** Plotting positions `k/(n+1)` mean P90 needs about nine
   comparable completions. With five, P50 and P80 are given and P90 is null. Nothing is extrapolated.
7. **Active, waiting and blocked time are separate.** The reducer now derives them per attempt.
   `active_duration_seconds` in task responses therefore excludes waiting and blocked time (before, it
   was finish minus start; the two agree for tasks that never waited). If activity resumes without a
   `task_started` event, active time is unknown: the task is neither forecast nor used as history.
8. **Waiting, blocked and queued tasks get no finish time.** The response gives
   `active_remaining_seconds` and says why `remaining_seconds` is null. Start times need M3.
9. **Features come only from start events** (`task_queued`, `task_retrying`, first `task_started`), for
   history as well as for the task being forecast.
10. **Live history is the workspace's own tasks, nothing else.** No option to use public data as a prior
    was added: the recorded rights exclude hosted production, and the transfer test gives no support
    for it.
11. **Snapshots are immutable in the database.** Triggers reject `UPDATE` on both PostgreSQL and SQLite.
    Deletion stays possible for retention and erasure. The outcome is joined from `tasks` on task and
    attempt instead of being written back.
12. **`GET …/forecast` writes a snapshot.** The spec asks for every forecast to be logged. Calibration
    uses the first estimate per attempt by default so that polling does not dominate.
13. **Confidence is `limited_history` until measured.** `medium` requires 30 finished forecasts in this
    workspace with P80 coverage between 70% and 90%, `n_eff >= 20`, and a model- or provider-specific
    cohort. There is no `high`.
14. **Forecasts run one at a time per process.** They are CPU-bound, and SQLite releases the interpreter
    lock per row: eight overlapping forecasts took about six times longer than eight in a row.
15. **Stale tasks.** An unfinished task silent for over 24 hours (`ETA_STALE_TASK_SECONDS`) is only known
    to have lasted until its last event.
16. **Defaults were not tuned to the held-out results.** Checks on a split inside the training sessions
    found no setting that was consistently better.

## Deviations and deferrals
- Malformed `quantiles` return 400, following the spec's error list, not FastAPI's usual 422.
- `predicted_start_at` is always null until M3.
- Dependency count, agent depth and expected tool count are in the spec's feature list but are not used:
  no source recorded so far provides them at start.
- Only a task's latest attempt is history. Durations of earlier failed attempts are not kept.
- Snapshot retention and deletion endpoints come with M6.
