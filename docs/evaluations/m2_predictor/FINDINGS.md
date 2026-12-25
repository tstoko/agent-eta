# M2 predictor findings (2026-12-23)

> These are the results of predictor 0.1.0. The questions left open here are answered in
> [`../predictor_quality/FINDINGS.md`](../predictor_quality/FINDINGS.md), which led to 0.2.0.

Hand-written notes on the generated reports: [`model_call`](model_call/README.md),
[`tool_call`](tool_call/README.md), [`agent_session`](agent_session/README.md), each with a
`results.json`. All numbers are measured on the pinned M1.5 imports. No accuracy target is set.

"Loss" is the mean pinball loss over P50, P80 and P90 in seconds; lower is better. Ranges are 95%
bootstrap intervals over sessions. Test rows are later sessions than all training rows, as in M1.5.
SyFI is scored on 5,000 test rows per target, chosen by record-id hash.

## In short

- On the only large source (SyFI), the predictor beats every M1.5 baseline for **model calls** at task
  start, by 3% to 5%. For **tool calls** it beats global history by 7% but not a plain per-tool table.
- For tasks **still running at a fixed elapsed time**, it is far better than "median minus elapsed" and
  slightly better than, or level with, conditional baselines, except for tool calls past 30 seconds.
- Its P10-P90 range is **too narrow**: 77% of model calls and 71% of tool calls fall inside, not 80%.
- **Cold start on an unseen model does not work reliably.** It is worse than global history for three
  of eight models.
- **Agent sessions cannot be evaluated.** No source confirms that one succeeded, so the predictor
  refuses all of them.

These gains are small. They do not support an accuracy claim in the product.

## Task start

| SyFI target | predictor | global | per model / per tool | best M1.5 baseline | difference to best |
|---|---|---|---|---|---|
| model_call | 4.391 | 4.612 | 4.588 | 4.520 (model × input size) | -0.129 [-0.179, -0.074] |
| tool_call | 7.979 | 8.623 | 7.806 | - | per tool: +0.173 [-0.091, 0.502] |

- The improvement comes mostly from the upper quantiles and long calls. The **median absolute error is
  worse** than global history: 2.90 s against 2.75 s for model calls, 0.28 s against 0.18 s for tool calls.
- By model, the predictor is worse than global history for `gpt-5.3-codex` (+0.554 [0.37, 0.56], 103
  rows) and undecided for two others. By tool it is not worse anywhere, but only 53% of `Read`
  calls fall in the P10-P90 range. The cause is not established: across the two periods their median
  barely moved (0.036 s to 0.035 s), while P90 fell from 0.48 s to 0.34 s.
- `harvard_freeinference` model calls: **worse than global** (+0.176 [0.000, 0.320]) and worse than the
  conditional baselines at every fixed checkpoint they can answer. That is 69 rows from 5 sessions,
  so it is weak evidence, but there is nothing in the predictor's favour there either.
- `harvard_freeinference` tool calls: better than global and per tool, on 46 rows from 5 sessions.
- `agenttrace` tool calls mostly take less than 10 ms. At task start the predictor beats global history and
  loses to the per-tool table by less than a millisecond.

## While running

Fixed checkpoints, SyFI. "Naive" is the per-model or per-tool median minus elapsed, stopped at zero;
"conditional" uses only training rows that lasted longer.

| target, elapsed | rows | predictor | naive | conditional (per model/tool) | against conditional |
|---|---|---|---|---|---|
| model_call, 5.8 s | 2,457 | 6.424 | 7.387 | 6.607 | better |
| model_call, 12.9 s | 1,108 | 8.931 | 13.390 | 9.061 | better |
| model_call, 33.8 s | 358 | 13.086 | 24.471 | 13.120 | inconclusive |
| tool_call, 0.2 s | 2,509 | 14.595 | 14.803 | 14.584 | inconclusive |
| tool_call, 2.1 s | 1,110 | 30.505 | 32.266 | 30.547 | inconclusive |
| tool_call, 30 s | 290 | 89.227 | 102.261 | 80.944 | **worse** (+8.3 [1.2, 16.5]) |

The predictor keeps only the 2,000 most recent rows per cohort. Few of them outlast 30 seconds, and
some are hours long (probably idle clients, see the M1.5 findings), so upper quantiles become unstable. The baselines
use all 285,733 training completions.

The reports also give checkpoints at 10% to 75% of each task's **actual** duration, as
`DATA_INGESTION.md` §8 asks. Read them with care: "this task is at 75% of its life" is information no
forecaster has, and it implies little time is left. Every method that properly conditions on elapsed
time looks too slow there. On SyFI the predictor loses to conditional global history from the 25%
checkpoint on, and at 75% even the naive countdown wins.

## Abstention

At task start the predictor answered every scored SyFI row. It refused 1.4% of model calls and 1.7% of
tool calls at the last fixed checkpoint, where fewer than five comparable executions had lasted
longer. For agent sessions it refused all 565 test contexts (`no_completed_history`).

## Transfer

**Leave one model out** (SyFI, up to 500 rows each). "Global" is history without that model.

| model | against global | against knowing the model | in P10-P90 |
|---|---|---|---|
| claude-haiku-4-5 | better | worse | 0.50 |
| claude-opus-4-6 | **worse** | worse | 0.56 |
| claude-opus-4-7 | inconclusive | inconclusive | 0.75 |
| claude-opus-4-8 (truly unseen) | inconclusive | - | 0.69 |
| claude-sonnet-4-6 | **worse** | worse | 0.57 |
| codex-auto-review | **worse** | worse | 0.62 |
| gpt-5.4 | inconclusive | worse | 0.65 |
| gpt-5.5 | inconclusive | worse | 0.73 |

Models with similar prompt sizes do not have similar speeds. Until a model has some history of its own,
the `nearest_model` step adds confidence it has not earned. The specification requires the step, so it
stays, but such forecasts say so in `assumptions` and can never be labelled `medium`. **Recommendation:**
decide before M4 whether to replace it with the task-category cohort.

**Leave one source out.** Only SyFI has enough later rows (500 scored). Forecasting it from the other
sources is worse than from its own history for model calls (+0.329 [0.118, 0.560]) and undecided for tool
calls. This supports keeping sources separate. The reverse direction was not run: 69, 95 and 46 usable
test rows, below the minimum of 100.

## A mistake found by this evaluation

The first version treated failed executions as censored, as if they would have taken longer. But a
forecast means "time to completion if this completes", and only completed rows are scored. In AgentTrace,
where 160 of 268 `bash` calls failed, upper quantiles were inflated and the loss was 0.030 against 0.004 for
global history. Failures are now competing ends (see `docs/predictor.md`, ADR 0003).

| | before | after |
|---|---|---|
| agenttrace tool_call, start | 0.030 | 0.001 |
| SyFI tool_call, start | 7.988 | 7.979 |
| SyFI tool_call, 30 s elapsed | 100.2 | 89.2 |
| SyFI tool_call P10-P90 coverage, start | 0.750 | 0.709 |

Model calls did not change, because no model-call row is a failure. The correction follows from the
definition of the forecast, but it was prompted by held-out results, so the tool-call numbers are not a
fully blind test.

## Settings

Defaults were chosen before the evaluation. Alternatives (temperature, half-life, shrinkage, cohort size)
were compared on a split inside the training sessions. None was consistently better across both targets
and all checkpoints, so none was changed.

## Limits of this evaluation

- One large source: coding agents used by 43 developers, timed by the client. It says little about chat
  or research agents. All three sources lack a confirmed session outcome.
- History is frozen at the cutoff. A live workspace keeps learning, which should help new models and
  drift; this was not measured.
- 16.8% of Codex rounds were rejected at import (see the M1.5 findings), so Codex results are biased.
- Means are dominated by rare very long rows, some of them idle time in client logs.
- Rows within a session are related. The intervals account for that; `n_eff` does not, so it overstates
  evidence when history comes from few sessions.

## Repeat

```bash
export ETA_DATABASE_URL=sqlite:///./.data/m15.db      # with the M1.5 imports from the README
uv run eta-api migrate
uv run eta-data snapshot --name m2-calls --target-type model_call --include-unsuccessful
uv run eta-data evaluate-predictor <snapshot_id> --out docs/evaluations/m2_predictor/model_call
```

The same with `tool_call` and `agent_session`. Each large run takes about two minutes and 1.2 GB of memory.
