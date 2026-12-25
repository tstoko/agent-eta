# ADR 0004: M3 workflow graphs and schedule simulation

**Status:** accepted · **Date:** 2026-12-24

## Context
`TECHNICAL_SPEC.md` §7 fixes the approach: a Monte Carlo simulation of a finish-to-start graph with resource
pools. This records how the open points were settled. The rules are in [`docs/workflow.md`](../workflow.md).

## Decisions

1. **A declared graph is a template keyed by `task_key`.** The SDK reuses one `workflow_id` for every run and gives
   tasks random ids, so a graph of task ids could describe only one run. The key is a new optional event attribute.
   It is left out of the stored payload when absent, so digests of earlier events, and thereby replays, stay valid.
2. **A forecast covers one run**, by default the one that started last. Runs are never mixed.
3. **Template and `dependency_added` edges are combined.** The current revision applies to all unfinished runs:
   a capacity is a fact about now, not about when a run started.
4. **Both ends of a dependency must share run and workflow.** Ingestion rejects others with 422 and the event's index,
   so the SDK drops one event and not its batch. An upstream task that is not known yet is accepted, because events arrive in
   any order; until it is reported, forecasts name it as missing.
5. **PUT needs `If-Match` to change an existing graph.** Stale or missing gives 409, as the task and the spec's
   error list ask (plain HTTP would use 412 and 428). An identical graph is accepted without it and stores nothing.
   The SDK sends `If-Match: *`, because the program is the authority on its own graph.
6. **Unknown stays unknown.** Draws beyond history, tasks without history, failures and external waits propagate as
   "no known time". A quantile that reaches them is null, and `limited_by` names the origin.
7. **A failed task prevents a completion forecast even if nothing depends on it.** Completion means every step succeeded.
   A cancelled task is taken as called off, unless something still depends on it.
8. **An announced retry (`retrying`) has no start time.** When the next attempt begins is not known until it does.
9. **Nested, otherwise unscheduled work does not extend the workflow while its parent is open.** The parent's duration
   already includes it. Counting both would double count, and one tool call without history would
   hide the forecast of the whole workflow.
10. **Bottlenecks are ranked by expected time on the delaying path**, not by criticality alone, which always puts the final join
    first. Both numbers are returned.
11. **Everything is recomputed on every read; nothing is cached.** When one task changes, no earlier estimate remains exactly
    valid: a finished task is new history for all tasks of its type, and the clock changes every running task's estimate and
    every recency weight. A cache would therefore serve stale values. What is saved instead: history is read once per task type,
    finished tasks are left out of the simulation, and separate random streams keep unrelated tasks from moving by chance.
    For 20 steps, 1,000 history rows and a limited pool this takes about 70 ms: 24 ms reading history, 16 ms
    predicting and 27 ms simulating. `affected_tasks` tells a client which tasks a change can have moved.
12. **Snapshots** (`workflow_forecasts`) and graph revisions are immutable by trigger. A snapshot stores its inputs, so the next one
    can say what changed.
13. **Forecasts of waiting tasks are scored apart.** Calibration has a `status` segment, and the confidence label of a running
    task looks only at earlier forecasts of running tasks.
14. **Limits:** 200 steps per graph and 200 open tasks per forecast. Beyond that it refuses.

## Fixed on the way
- **Ingestion re-read every event of a run on every batch.** It now reads the run's own events and one aggregate, and does not
  validate stored events again. PostgreSQL, 100 events per batch: about 100 ms with 6,000 stored events and 150 to 180 ms with 20,000.
  Before, SQLite needed 94 ms at the start of a run and 319 ms at 6,000.
- **More than about 15 simultaneous requests stalled for 30 s and failed.** Authentication kept its database connection while
  the request waited for a worker thread. Found by the load smoke test, reproduced in `test_concurrency.py`.

## Deviations and deferrals
- `predicted_start_at` of a running task is null; `started_at` has the observed value.
- `GET /v1/workflows/{id}/graph` was added, because an ETag must belong to the resource it guards.
- Adding a dependency never makes a start earlier only with unlimited capacity. With limited pools
  the opposite can really happen (Graham's scheduling anomalies), so that property is tested without limits.
- The retry-risk scenario the spec calls optional is not offered: no failure rate has been measured.
- One very long task still costs time proportional to its own events: about 190 to 280 ms per batch of 100 at 6,000 events in one task.
- Every read stores a snapshot, about 7 KB in PostgreSQL for 20 steps. Retention comes with M6; a polling client should pace itself.
- Accuracy of workflow forecasts is not measured on live data. Coverage is tested on simulated workflows only.
- SSE, the dashboard and a list of workflows belong to M5.
