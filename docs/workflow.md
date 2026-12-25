# Workflow forecasts (`monte_carlo_schedule_v1`, simulator 1.0.0)

How `GET /v1/workflows/{id}/forecast` and the start times in `GET /v1/tasks/{id}/forecast` are
computed. The pure part is [`packages/workflow`](../packages/workflow/src/eta_workflow) (NumPy only);
[`eta_api/workflows.py`](../services/api/src/eta_api/workflows.py) applies it to stored runs. Decisions
and their reasons are in [ADR 0004](adr/0004-m3-workflow-forecasting.md).

## Graph and run

A workflow has many runs. **A forecast is about one run**: the one named by `run_id`, or else the run
that started last. Tasks of other runs are only ever used as history.

- A **declared graph** (`PUT /v1/workflows/{id}/graph`) is a template: steps with a stable `key`, finish-to-start
  dependencies between keys, and pool capacities. It applies to every unfinished run, always in its
  current revision.
- A **task** carries out a step if it reported the attribute `task_key` with that key (the SDK sends the task name),
  or if its id equals the key. Several tasks may carry out one step; dependencies then hold for all of them.
- **`dependency_added`** events add dependencies between tasks of one run. The effective graph is the union
  of both. `dependency_removed` only takes back what an event added.
- A step without a task yet is **planned** (`task_id` null). It is forecast from its declared description and
  assumed to happen, unless a task depending on it has already begun: then it is left out.
- `<run_id>.run`, the entry that run events create, is not a task.

Only `declared` dependencies constrain a schedule. The others are returned with `constrains: false`:

| provenance | when |
|---|---|
| `declared` | in the graph; or an event from the SDK, `manual` or `benchmark_run`; or `source_confidence` `instrumented` / `user_supplied` |
| `framework_trace` | from another source without that confidence |
| `inferred_low_confidence` | `source_confidence` is `inferred` |

Nesting (`parent_task_id`) never constrains anything.

## Simulation

2,000 schedules by default (`ETA_WORKFLOW_SIMULATION_RUNS`). In each one:

1. Every open task gets a remaining active time from its own forecast, conditional on the time already
   spent. A draw beyond supported history has no known time. It is never replaced by a number.
2. Running tasks finish after that time and hold their slot until then, even if more run than the capacity allows.
3. A task that has not started, or is waiting with an unfinished dependency, starts at
   `max(finish of all dependencies, a free slot, now)`. Free slots go to the task that has been ready longest,
   then to the one queued first.
4. The workflow completes when the last task that counts has finished.

| status | effect |
|---|---|
| `completed` | no longer constrains anything |
| `running` | keeps running, even if a dependency is unfinished |
| `pending` | starts as in step 3 |
| `waiting`, `blocked` | as `pending` while a dependency is unfinished; otherwise it waits for something unknown and has no start time |
| `retrying` | the next attempt is announced but not started: no start time |
| `failed`, `cancelled` | never finishes, so whatever depends on it has no time until a retry has started |

These do not count towards completion: cancelled tasks; planned steps that were overtaken; and unscheduled
work nested in a task that is still open, because the parent's own time includes it. "Unscheduled" means no
dependency, declared step or limited pool refers to it. With declared steps, other tasks count only while they are open.

**Random numbers.** The seed is derived from workspace and run. Each task has its own stream, derived from
seed and task id. So identical state gives an identical forecast, the order of tasks does not matter, and a change
in one task does not shift the others by chance. Draws are stratified (Latin hypercube).

## Output

- **Quantiles** are order statistics of the simulated times, never sums of per-task quantiles. A quantile among
  schedules without a known time is null. Without a known median all are null and `reason` is set.
  A running task shows its exact quantiles, the same as the task endpoint.
- **`limited_by`** names the tasks a null comes from, with their own reason and the share of schedules affected.
- **Criticality** is the share of schedules in which a task is on a path that delays completion. The path is traced
  back from the last task through whatever each start waited for: a dependency or a slot.
- **`bottlenecks`** lists tasks whose own time is unknown first, then ranks by `critical_seconds`, the mean time a
  task contributes to that path. Criticality alone would always put a final joining step on top.
- **`changes`** says what differs from the previous stored forecast of the run; `p50_shift_seconds` by how much the
  expected finish moved; `affected_tasks` which open tasks that can have moved.

| `reason` | `reason_detail` |
|---|---|
| `blocked` | `task_failed`, `task_cancelled`, `dependency_cycle`, `upstream_failed`, `upstream_cancelled`, `upstream_dependency_cycle` |
| `unknown` | `waiting_time_unknown`, `blocked_time_unknown`, `retry_not_started`, `upstream_not_reported`, `upstream_unpredictable`, `slot_unpredictable`, `overtaken_by_a_dependent_task`, `no_graph`, `no_run`, `no_open_tasks`, `run_finished`, `end_not_observed` (the source lost sight of the task), `too_many_open_tasks` (over 200), or as for a single task |
| `insufficient_history` | `beyond_supported_history`, `upstream_unpredictable`, `slot_unpredictable`, or as in [`predictor.md`](predictor.md) |
| `finished` | `run_completed`, `run_failed`, `run_cancelled`, `all_known_tasks_completed`, `task_…` |

## What it does not know

- Failures and retries are not predicted: every time means "if each attempt completes".
- Task durations are treated as independent. If they rise and fall together, the real spread is wider.
- A capacity counts only the running tasks of the same run. Other runs using the pool are not seen.
- Undeclared dependencies and work nobody has reported.

Every response lists the assumptions that apply to it.
