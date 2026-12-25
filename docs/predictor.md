# Predictor algorithm (`similarity_survival_v1`, version 0.2.1)

Exact specification of `packages/predictor` (`eta_predictor`). A port (for example the TypeScript
predictor in M4) is equivalent when it reproduces every case in
[`tests/fixtures/predictor/golden.json`](../tests/fixtures/predictor/golden.json) to a relative
tolerance of 1e-9. [`reference.py`](../packages/predictor/tests/reference.py) is a second,
stdlib-only implementation written as straight-line code; it is the easiest starting point for a port.

## What is predicted

`T` is the **active** duration of one execution of a given `target_type`, from start to verified
successful completion. Waiting and blocked time is not part of `T`. A forecast is the distribution
of `T - e` given `T > e`, where `e` is the active time already spent.

Every forecast means "time to completion **if this execution completes**". Failure is not predicted.
Accordingly, past executions have one of three outcomes:

- `completed`: a verified success. Only these are durations.
- `stopped`: failed or cancelled. It ended and will never complete, so it is a *competing end*, not
  something that would have run longer.
- `open`: not known to have ended. It is right-censored: it lasts at least as long as observed. This
  assumes that being unfinished says nothing else about how long it will take.

## Inputs

- **Observation:** id, `target_type`, `duration_seconds`, `outcome`, `available_at`, `stratum`
  (source type), `task_category`, `provider`, `model_id`, `numeric` and `categorical` features known
  at start, and `group`: the run or session it belongs to.
- **Context:** the same descriptive fields for the task, `as_of`, `elapsed_active_seconds`, and the
  observation id to exclude (the task itself).

`null` means unknown and never equals anything, including another `null`.

## Steps

0. **Refuse** with `unknown` if `target_type` or the elapsed time is unknown. (The server also answers `unknown` /
   `end_not_observed` without asking the predictor, when the source lost sight of the task.)
1. **Visible history.** Drop durations that are not finite and positive. Keep rows with the same
   `target_type`, `available_at <= as_of`, and a different id. Order by `(available_at, id)`.
2. **Cohorts**, most specific first. `scope` is the same stratum and, if the task's category is
   known, the same known category. If the category is unknown, `scope` spans all categories.

   | level | rows | present when |
   |---|---|---|
   | `same_group` | scope, same group | group known |
   | `exact_model` | scope, same model, provider not known to differ | model known |
   | `provider_task` | scope, same provider | provider known |
   | `nearest_model` | scope, one of the nearest models (step 3) | a neighbour is measurable |
   | `task_category` | scope | no neighbour chosen, category known |
   | `target_type` | same stratum, any category | always |
   | `global` | any stratum | only with `pool_strata` (off by default) |

   Each cohort keeps its `max_cohort_size` most recent rows. Empty cohorts are dropped.
   `target_type` is never relaxed, so "global" means all sources of the same target type.
3. **Nearest models** are chosen by measurement, never by name. A candidate needs
   `min_model_observations` completions among its 200 most recent rows in scope. Its distance is the
   mean absolute gap between the task's `log1p(feature)` and the candidate's median `log1p(feature)`.
   If the task's own model has `min_model_observations` completions, its speed is **measured**, and
   the gap between median `log(duration)` is averaged in. Gaps are capped at `max_numeric_distance`,
   which is also the gap of a missing value. With no measurable gap there is no neighbour. Equal
   computed distances are ordered by model id.
4. **Weights** within every cohort: `w = exp(-D / temperature) * 0.5^(age_days / half_life)`.
   `D` adds two parts and uses only features known for the task:
   - numeric: `numeric_weight * sqrt(mean(d²))` with
     `d = min(|log1p x - log1p x'| / scale, max_numeric_distance)`. `scale` is the population
     standard deviation of the known values in the broadest cohort, at least `min_numeric_scale`.
     An unknown candidate value gets the maximum distance;
   - categorical: the feature's weight when the candidate differs or is unknown, else 0.
5. **Completion-time estimate** per cohort (weighted Aalen-Johansen, conditional on completing). Sort
   by duration; at ties completed, then stopped, then open. Walk up with survival `S = 1`. Each
   completed or stopped row has hazard `h = w / (sum of remaining w)`. A completed row gets mass
   `S*h`. Then `S *= 1 - h` for both. Open rows only leave the remaining weight. The final `S` is the
   **unresolved tail**. Divide the masses and the tail by their sum. With no open rows this is exactly
   the weighted distribution of completed durations, whatever failed; with no stopped rows it is
   Kaplan-Meier. A cohort without completions is dropped.
6. **Conditioning.** In every cohort, remove completions with duration `<= e` and divide the remaining
   masses and the tail by their sum. Drop cohorts with no completion left.
7. **Shrinkage.** `n_eff = (Σw)² / Σw²` over the completions left in a cohort, `w` from step 4. For the
   `nearest_model` cohort, `n_eff` counts as at most `shrinkage_strength` here unless the speed of the
   task's own model is measured (step 3): such neighbours are evidence about other models and get at
   most half of the share. From the most specific cohort down, each keeps
   `n_eff / (n_eff + shrinkage_strength)` of the share still unassigned; the broadest takes the rest.
   Masses of the same observation are added together, so nested cohorts do not double count. The pooled
   `n_eff` uses the added masses.
8. **Refuse** with `insufficient_history` and the first matching detail:
   `no_comparable_history`, `no_completed_history`, `effective_sample_size_below_minimum` (pooled
   `n_eff` of steps 6 and 7 with `e = 0`), `elapsed_exceeds_supported_history` (with the actual `e`),
   `median_beyond_supported_history` (P50 is null in step 9).
9. **Quantiles.** Completion `i` with mass `m_i` sits at probability
   `((m_1 + … + m_{i-1} + m_i/2) * n_eff + 0.5) / (n_eff + 1)`. Equal weights give `i/(n+1)`, the
   expected probability that a new duration falls below the i-th smallest. Interpolate linearly.
   Outside the first and last positions the quantile is `null`: P90 needs about nine comparable
   completions, P80 four. Subtract `e`.
10. **Uncertainty floor.** With `m` the median remaining time,
    `σ = max(relative_floor, small_sample_floor / sqrt(max(n_eff, 1)))` and `z = ln(q/(1-q)) / 1.702`:
    for `q >= 0.5` return at least `m + (m + e) * (exp(σz) - 1)`; for `q < 0.5` return at most
    `m * exp(σz)`. Quantiles stay ordered and positive.

The reported `cohort_level` is the most specific cohort whose own `n_eff` at this elapsed time (without
the limit for neighbours) reaches `min_effective_sample_size`, or the broadest one left if none does.

Steps 6 and 7 are in this order on purpose: evidence is what lasted longer than the task has, not
everything that was ever seen. With the reverse order, a few long rows of the task's own session can
dominate a forecast that the broader history supports well.

`n_eff` does not discount related rows. `n_groups`, the number of distinct known groups among the
completions used, is reported next to it; it changes no number. The reasons are in ADR 0005.

## Defaults

`temperature` 1, `recency_half_life_days` 30, `shrinkage_strength` 10, `min_effective_sample_size` 5,
`max_cohort_size` 5000, `nearest_models` 3, `min_model_observations` 5, `relative_floor` 0.05,
`small_sample_floor` 0.25, `max_numeric_distance` 3, `min_numeric_scale` 0.25; weights: numeric 1,
category 2, model 1, provider 0.5, other categorical 0.5.

They were chosen by hand before the first evaluation. `max_cohort_size` was raised from 2000 in 0.2.0. All
changes since 0.1.0 were chosen on splits inside the training period, see
[`evaluations/predictor_quality`](evaluations/predictor_quality/FINDINGS.md).

## Changes in 0.2.1

Numerical edge cases only; found by the TypeScript port. The evaluations were run with 0.2.0.

- `cohort_level` compares `n_eff` with the minimum with the same tolerance (1e-9) as the refusals. Before, five
  equal weights could add up to 4.999999999999999 and their cohort went unreported.
- Executions whose weight underflows to zero are left out. One of them could turn a forecast into a refusal.
- With `shrinkage_strength` 0, neighbours without a measured speed get half of the share instead of a division by zero.
- `max_cohort_size` below 1 is refused. 0 used to mean "everything".

## Changes in 0.2.0

- New first cohort `same_group` and the optional `group` fields. Without groups it is absent.
- Cohorts are conditioned on `T > e` before they are weighed against each other (steps 6 and 7).
- Neighbour models without a measured speed of the task's model get at most half of the share.
- `max_cohort_size` 5000 instead of 2000.
- `n_groups` is reported. `n_eff` and `share` of each level now refer to the elapsed time of the forecast.

## Reuse by the workflow simulator (M3)

`prepare(context, history, config).at(elapsed)` returns a `Forecast`. Use it for a running task:
`at(0).distribution.condition(elapsed)` is valid conditioning too, but keeps the cohort shares of the
start. Its `distribution` offers
`remaining_quantiles`, `condition` and `sample_remaining(size, rng)`. Samples go through the same
interpolation and floors as the quantiles. A draw past supported history is `inf`; a simulator must
report it as unpredictable rather than substitute a number.

## Golden cases

Regenerate only on a deliberate algorithm change, together with a new `PREDICTOR_VERSION`:

```bash
PYTHONPATH=packages/predictor/src uv run --no-sync python tests/fixtures/predictor/generate.py
```

Each case has `config`, `context`, `history`, `quantiles` and `expected`. `expected.remaining` maps
each quantile to active seconds left; it is `null` when the predictor refuses.
