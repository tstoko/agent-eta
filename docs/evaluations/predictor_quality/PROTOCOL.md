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
