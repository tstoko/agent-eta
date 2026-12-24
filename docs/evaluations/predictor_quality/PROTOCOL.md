# Protocol for the M2 predictor quality questions

Written and committed **before** any of the comparisons below were run. Amendments are listed at the
end with the reason; nothing above that list is edited afterwards.

## What is already known

The M2 held-out period (sessions after the 70% cutoff) has been inspected in
`../m2_predictor/FINDINGS.md`, and it raised these questions. It is therefore no longer blind. It is not
used to choose anything here. It is evaluated once, after the choice is implemented, and reported
whatever it says.

## Data for choosing

Only SyFI rows that the M2 evaluation used as *training* history: sessions that started before the 70%
cutoff, and only what was known by then. Rows still running at the cutoff are not scored.

| scenario | history of a forecast | scored rows | why |
|---|---|---|---|
| `corpus` | all developers, frozen at an origin | sessions that start between this origin and the next | same setting as the held-out evaluation |
| `workspace` | the same developer's own rows, up to the moment of the forecast | the same rows as `corpus` | closest to live use, which only ever sees one workspace |
| `small` | the same developer's last 5, 10, 20, 50 or 100 executions | the executions that follow | small workspaces are the normal live case |
| `unseen` | `corpus` without the scored model, plus its last 0, 5 or 20 rows | rows of that model | question 1 |
| `synthetic` | 5 to 100 generated tasks with a known distribution | new draws from it | true coverage is known; includes related tasks in sessions |

- Origins: 40%, 55%, 70% and 85% of the training sessions in order of start, which gives four disjoint
  test blocks.
- Checkpoints: start, and after the P50, P80 and P95 of the durations completed before the origin. In
  `small`: start and the median of the visible history.
- Rows are subsampled by record-id hash, never by outcome except "still running at the checkpoint".
- Both targets, `model_call` and `tool_call`, are always reported. Agent sessions have no verified
  completion and cannot be scored.

## Measures

- **Log loss** (primary): pinball loss of `ln(total duration)`, mean of P10, P20, P50, P80, P90. Quantiles do
  not change under a monotone transform, so this scores the same forecasts, but a few hours-long rows
  cannot decide the result. It is a proper score: widening a range only to reach coverage makes it worse.
- **Seconds loss** (secondary): mean pinball of P50, P80 and P90 in seconds, as in the M2 report.
- Reported, never optimised: P10-P90 coverage, median absolute error, abstention, share of null
  quantiles.
- A row is compared on the quantiles both variants give. 95% intervals come from a seeded bootstrap over
  sessions (`corpus`, `unseen`) or developers (`workspace`, `small`).

## Decision rule

A change replaces current behaviour only if all of these hold.

1. **It fixes its question.** Pooled over the four origins, log loss is lower and the interval excludes
   zero on the scenarios named below, and the sign agrees in at least three of four origins.
2. **It does no harm elsewhere.** In no combination of target, scenario and start/running is either loss
   worse by more than 1% with an interval that excludes zero.
3. **It works with small history.** Rule 2 holds in every history size of `small` and in `synthetic`, and
   abstention there does not rise by more than two percentage points.
4. **Coverage** may not move further from 80% on the scenarios of rule 1.
5. Between changes that pass, the one with fewer new parameters wins, unless the more complex one is better
   with an interval that excludes zero. If none passes, current behaviour stays.

| question | alternatives fixed in advance | scenarios for rule 1 |
|---|---|---|
| 1 unseen models | always (now); never; only once the model has 5 measured completions of its own | `unseen` |
| 2 narrow ranges | session-aware `n_eff`; balancing sessions within a cohort; larger cohort cap | `corpus` and `workspace`, start |
| 3 long-running tools | cohort cap 5,000, 10,000, 20,000 | `corpus` `tool_call`, running |
| 4 `n_eff` and median | session-aware `n_eff` (full or partial correlation); no kernel | `small`, `workspace`, `synthetic` |

Alternatives suggested by the diagnosis may be added. They are marked as added and face the same rule.
All alternatives tried are reported, including the failures.

## Amendments

**1. After the first round** (all alternatives of the table above, inner splits only). None passed the rule.
What the round showed, and what is therefore added; the rule itself does not change:

- Coverage of the current ranges is close to 80% when the session of the task is already in the history and
  clearly lower when the task opens a new session. Added: `same_session`, a most specific cohort of rows
  from the task's own session; and `new_session_range_*`, which counts related rows as partly dependent
  (correlation 0.1 or 0.3) only for the width of the range, never for refusing, and only when the task's
  session is not in the history. `range_all_0.1` does the same for every task.
- A larger cap helped the frozen corpus and hurt the replay of single workspaces, where recent rows matter.
  Added: `session_rows_*`, at most 100 or 200 rows of one session inside the 2,000; and
  `cap20k_half_life_*`, a large cap with a half-life of 7 or 14 days.
- Neighbour models helped or hurt depending on the model. Added: `nearest_counts_models`, where a
  neighbour cohort chosen without a measured speed weighs as many observations as it has models, and
  `nearest_half`, where it takes at most half of the share.
- Added scenario `team`: all developers as one workspace, with history up to the moment of the forecast.
- Added references, not candidates: `ref_all` and `ref_key`, plain quantiles over every visible execution
  (all, or of the same tool or model) that lasted longer than the elapsed time.

**2. After the second round.** Wider ranges for new sessions brought coverage closer to 80% but did not lower
the loss, so they fail. The own-session cohort lowered log loss a lot at the start, but it fails rule 2 while
running: when a task has outlived most of its session, two or three surviving rows dominate the pool, so
refusals rise and long forecasts get worse. Added:

- `condition_first`: every cohort is conditioned on `T > elapsed` before its evidence is counted and the
  shares are computed, instead of pooling first and conditioning the pool. No new parameter.
- `own` = `same_session` with `condition_first`; and `own` together with the caps and per-session limits above,
  because an own-session cohort may take over the role of recency in the broader cohorts. The per-session
  limit does not apply to the own-session cohort.
- The abstention limit of rule 3 is applied to every scenario, not only `small`.

**3. Before the confirmation round.** The finalists are `own`, `nearest_half`, and a cap of 5,000 or 20,000 on
top of them. They are repeated with 1,000 instead of 400 rows per block (the 400 are among the 1,000), and
the caps are judged against `own`, not against the old behaviour, so that they cannot borrow its gain.

**4. Before the held-out run.** Chosen: `own`, `nearest_half` and a cap of 5,000, as predictor 0.2.0. The held-out
evaluation of M2 is run once with it. That evaluation freezes history at the cutoff, so no scored task ever
has earlier executions of its own session, and the main change cannot show. A section `up_to_date` is
therefore added to it: the same scored rows, forecast from everything known at their start, compared with the
same forecast without session information, with the frozen forecast, and with plain quantiles over
the same history. It was specified before any held-out number of 0.2.0 was seen.
