# Predictor quality: findings behind 0.2.0 (2026-12-24)

Answers to the four questions left open by [M2](../m2_predictor/FINDINGS.md). The method and the decision rule
were committed before any comparison ([`PROTOCOL.md`](PROTOCOL.md)). Choices were made on splits inside the
training period ([`inner/`](inner/README.md), all variants including the failures). The held-out
sessions were then scored once ([`held_out/`](held_out/)). **They are not a blind test:** M2 had already
published results on them, and those results raised these questions.

"Log loss" is the mean pinball loss of `ln(duration)` over P10 to P90. "Loss" in seconds is M2's mean pinball
loss of P50, P80 and P90. Changes are relative to 0.1.0, negative is better, with 95% bootstrap intervals.
"Live-like" means history up to the moment of each forecast, for one developer (`workspace`) or for all
together (`team`).

## In short

| question | answer | change in 0.2.0 |
|---|---|---|
| 1. Do neighbour models help an unseen model? | Yes once the model has five runs of its own. Before that it depends on the model. | at most half weight until then |
| 2. Why are ranges too narrow? | Sessions differ more than rows within one. Ranges are about right when the task's own session is in the history, and too narrow when it is not. | own-session cohort; new sessions stay too narrow |
| 3. Why are long-running tools forecast badly? | Partly the 2,000-row cap, partly pooling before conditioning | cap 5,000; condition first |
| 4. Median error and `n_eff`? | The median missed what the session knows. Correcting `n_eff` for related rows did harm. | own-session cohort; `n_groups` reported |

The live API passes the run id as `group` since the merge with M3 (ADR 0005). How much live forecasts gain is
not measured.

## 1. Unseen models

Log loss for models removed from history, 10 models, up to 250 rows per model and origin:

| history of the model | never use neighbours | only with own measured speed | at most half weight until then (chosen) |
|---|---|---|---|
| none | -3.2% [-5.8, -0.3], better in 2 of 4 origins | same | **-7.3% [-8.7, -5.8], better in 4 of 4** |
| 5 runs | +3.5% [1.5, 5.6] | 0 | 0 |
| 20 runs | +0.6% [-0.4, 1.7] | 0 | 0 |

(Never and only-with-speed: first round, up to 100 rows. Chosen: confirmation.)

- With five runs, neighbours are chosen by speed as well as input size, and dropping them hurts.
- With none, they are chosen by input size alone. That helped small fast models (`claude-haiku-4-5`,
  `gpt-5.3-codex-spark`, `codex-auto-review`) and hurt the large ones. Nothing known at that moment tells the
  two cases apart, so half weight is a hedge, not a better match. It is still worse than full weight for
  `claude-haiku-4-5` (+4.2%) and `gpt-5.3-codex-spark` (+8.1%).
- An unseen model stays hard: 70% of calls fall in the P10-P90 range, up from 64%.
- SyFI has no provider field. In live data a known provider with much history takes most of the weight
  before neighbours are reached. That cohort has the same weakness, and it could not be tested.

## 2. Narrow ranges, and `Read`

Coverage of P10-P90 at the start in 0.1.0, for single developers with 10 to 100 past executions:

| | session already in history | new session |
|---|---|---|
| model calls | 0.79 | 0.71 |
| tool calls | 0.79 | 0.68 |

The M2 evaluation freezes history at the cutoff, so **every** row it scores belongs to a new session. That is
the hard case, not the usual one: in the live-like replays 0.1.0 already covered 0.80 to 0.81.

**`Read`** is the extreme case. 60% to 66% of the variance of its log duration lies between sessions (about 20%
for `exec_command`, 5% to 35% for most models), because it measures the machine: developers' medians range
from 0.01 s to over 0.5 s. The newest 2,000 `Read` rows came from 5 to 17 developers. In one training origin their
P10-P90 range held only 57% of later rows, as in the held-out period, and all earlier rows held 78%. So the cause is
that few machines stood in for all of them.

Widening was tried and rejected:

| tried, for new sessions | coverage, model / tool | log loss, model / tool | loss in seconds, model / tool |
|---|---|---|---|
| count related rows as 10% correlated | 0.76 / 0.74 | +0.5% / -0.7% | +6.0% / +21.9% |
| 30% correlated | 0.84 / 0.81 | +2.5% / +0.1% | +47% / +43% |

It reaches the nominal number by being vague, not by knowing more. Balancing sessions within a cohort
and limiting the rows per session (100, 200) also failed: each made at least one
scenario clearly worse.

What did help is using the session itself. **Own-session cohort with conditioning before pooling**, confirmation
round:

| log loss | start | running | coverage at start |
|---|---|---|---|
| tool calls, `team` | -19.1% [-21.2, -17.2] | -14.1% [-15.8, -12.1] | 0.80 → 0.82 |
| tool calls, `workspace` | -11.2% [-13.0, -9.9] | -8.9% [-10.6, -5.8] | 0.80 → 0.81 |
| tool calls, 5 to 100 past executions | -1.1% [-1.5, -0.6] | -1.3% [-2.1, -0.6] | 0.74 → 0.74 |
| model calls, `workspace` | -6.5% [-15.3, -1.8] | -0.7% [-1.2, 0.2] | 0.81 → 0.82 |
| model calls, 5 to 100 past executions | -0.2% [-0.6, 0.2] | +0.3% [-0.2, 0.7] | 0.75 → 0.76 |

With frozen history it changes nothing at the start, because there the session is never known.

## 3. Tool calls still running after 30 seconds

- Raising the cap alone helped the frozen corpus (-3.2% while running at 10,000 rows) and hurt the live-like replays
  (+2.0% to +2.6%), where recent rows matter most. With the own-session cohort in place, which now
  carries recency, that cost shrinks to 0.3% to 0.4% at 5,000, and the gain on the frozen corpus stays:
  -2.1% [-3.6, -0.9] against the same predictor with 2,000, in all four origins.
- 20,000 rows gave -2.7% [-4.1, -1.4], not clearly better, at a higher cost. 5,000 equals the live history limit.
- Conditioning first helped on its own: -3.1% [-6.0, -1.2] in seconds for running tool calls, and -1.9%
  [-2.9, -1.0] log loss for running model calls. Without it, the own-session cohort raised refusals of
  running model calls by 7 points.
- For the tasks past about 30 s alone, the frozen inner comparison is inconclusive (-2.7% [-7.0, 0.8]);
  live-like it is clear (-6.5% and -11.8%).

## 4. Median error and `n_eff`

- The median was worse than global history because the tool or model says less about a fast operation than
  the machine does. With the own session known, the median error of tool calls falls from 0.17 s to 0.09 s
  (`team`) and from 0.12 s to 0.09 s (`workspace`). Dropping the similarity weights was worse.
- `n_eff` does overstate evidence. But replacing it by a session-aware count made the predictor refuse
  86% instead of 45% of tool calls with 10 past executions (correlation 0.1), without a lower loss, and
  coverage did not depend on how many sessions stood behind a forecast, only on whether the task's own was among
  them. So the number is kept and `n_groups` is reported beside it.

## Held-out sessions, scored once (not blind)

SyFI, the same 5,000 rows per target as M2, 0.1.0 → 0.2.0. **History frozen at the cutoff**, as in M2:

| | loss, s | in P10-P90 | median abs. error, s |
|---|---|---|---|
| tool call, start | 7.979 → 7.813 | 0.709 → 0.745 | 0.279 → 0.130 |
| tool call, after 0.2 s | 14.595 → 14.620 | 0.729 → 0.815 | 1.467 → 1.564 |
| tool call, after 2.1 s | 30.505 → 29.946 | 0.841 → 0.850 | 7.512 → 6.825 |
| tool call, after 30 s | **89.227 → 77.269** | 0.728 → 0.814 | 77.1 → 60.0 |
| model call, start | 4.391 → 4.389 | **0.774 → 0.761** | 2.899 → 2.849 |
| model call, after 5.8 s | 6.424 → 6.447 | 0.786 → 0.776 | 4.694 → 4.442 |
| model call, after 12.9 s | 8.931 → 8.965 | 0.772 → 0.780 | 7.561 → 7.287 |
| model call, after 33.8 s | **13.086 → 13.469** | 0.757 → 0.758 | 10.926 → 11.148 |

- After 30 s, tool calls were worse than the per-tool conditional baseline (+8.3) and are now undecided
  (-3.4 [-6.7, 0.7]). At the start they are level with the per-tool table (+0.007 [-0.14, 0.15]).
- **Worse than before:** model calls after 33.8 s now lose to the per-model conditional baseline (+0.45
  [0.06, 0.91]; it was undecided). Coverage of model calls at the start fell by one point. By tool,
  `apply_patch` fell from 0.90 to 0.72 and `exec_command` from 0.83 to 0.75, while `Read` rose from 0.53 to
  0.65 and `Bash` from 0.71 to 0.78.
- Part of the gain past 30 s comes from no longer refusing: 1.7% of those rows were refused before, none now.
  The before and after rows therefore differ slightly.

**Up-to-date history**, the same rows as a live workspace would see them (all developers together):

| loss, s | plain quantiles per tool or model | 0.2.0 without sessions | 0.2.0 | sessions against no sessions |
|---|---|---|---|---|
| tool call, start | 7.751 | 7.651 | **7.035** | -0.616 [-0.838, -0.405] |
| tool call, after 30 s | 77.541 | 76.618 | **73.650** | -2.967 [-5.445, -1.091] |
| model call, start | 4.538 | 4.301 | **3.979** | -0.321 [-0.428, -0.231] |
| model call, after 33.8 s | 12.980 | 12.922 | **12.507** | -0.415 [-0.975, 0.047] |

- Here 0.2.0 beats the plain quantiles at every checkpoint of both targets. Coverage is 0.83 (tools) and 0.82
  (models) at the start, and 0.79 to 0.84 while running. Median error at the start is 0.07 s and 2.35 s.
- This replay did not exist for 0.1.0; "without sessions" is the closest stand-in.

**Leave one model out**, against global history: worse for 2 of 8 models instead of 3 (`claude-opus-4-6`
+0.22 instead of +1.18, `codex-auto-review` +0.52 instead of +0.64), better for 5 instead of 1.
`claude-haiku-4-5` paid for it: still better than global, but by 0.39 instead of 0.74.

**Other sources.** `harvard_freeinference` and `agenttrace` are too small to decide anything. Their
forecasts at the start did not change. Agent sessions are still all refused (no confirmed completion).

## Where the decision was not mechanical

- Rule 1 asks for a gain in every scenario named for a question. The own-session cohort cannot act where the
  session is never in the history (`corpus`, `synthetic`): forecasts at the start are identical there. It was accepted
  on the scenarios where it can act.
- Rule 4 says coverage may not move away from 80%. For model calls in `workspace` it moved from 0.806 to 0.823.
  Read literally, that fails. It was accepted because log loss fell by 6.5%.
- The alternatives of amendments 1 and 2 were designed after seeing inner results. The confirmation round
  has more rows but overlaps the earlier ones, so its intervals are somewhat optimistic.
- About 20 variants were compared. No correction for that was made; the accepted effects are large or agree
  in every origin, except the cap, which is a small gain.

## Limits

- New sessions still get ranges that are too narrow, most of all with little history.
- One source: coding agents of 38 developers. Whether runs of other agents are as alike is unknown. No agent
  session has a confirmed outcome, so whole-run forecasts remain unmeasured.
- 3% to 4% of the rows are copies of the same execution in a second session. They inflate `n_eff` slightly.
  They cannot leak: a copy only becomes visible after the row it copies has started.
- Executions still open at a training origin are missing from the inner histories (the held-out run has them).

## Repeat

The rejected settings exist only in the experimental commit. Check out `0bba48e` for the inner comparisons:

```bash
export ETA_DATABASE_URL=sqlite:///./.data/m15_real.db    # M1.5 imports and M2 snapshots
uv run eta-data compare-settings <snapshot_id> --scenario workspace --limit 1000 \
  --settings docs/evaluations/predictor_quality/settings.json --only base,own,own_cap5k --out /tmp/w.json
```

One scenario and three settings take one to three minutes and about 0.4 GB. Rounds 1 to 3 used `--limit 400`.
In the current code the same command compares any `PredictorConfig` overrides.

```bash
uv run eta-data evaluate-predictor <snapshot_id> --out docs/evaluations/predictor_quality/held_out/tool_call
```
