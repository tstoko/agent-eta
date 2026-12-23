# Predictor algorithm (`similarity_survival_v1`, version 0.1.0)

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
  at start.
- **Context:** the same descriptive fields for the task, `as_of`, `elapsed_active_seconds`, and the
  observation id to exclude (the task itself).

`null` means unknown and never equals anything, including another `null`.

## Steps

0. **Refuse** with `unknown` if `target_type` or the elapsed time is unknown.
1. **Visible history.** Drop durations that are not finite and positive. Keep rows with the same
   `target_type`, `available_at <= as_of`, and a different id. Order by `(available_at, id)`.
2. **Cohorts**, most specific first. `scope` is the same stratum and, if the task's category is
   known, the same known category. If the category is unknown, `scope` spans all categories.

   | level | rows | present when |
   |---|---|---|
   | `exact_model` | scope, same model, provider not known to differ | model known |
   | `provider_task` | scope, same provider | provider known |
   | `nearest_model` | scope, one of the nearest models (step 3) | a neighbour is measurable |
   | `task_category` | scope | no neighbour, category known |
   | `target_type` | same stratum, any category | always |
   | `global` | any stratum | only with `pool_strata` (off by default) |

   Each cohort keeps its `max_cohort_size` most recent rows. Empty cohorts are dropped.
   `target_type` is never relaxed, so "global" means all sources of the same target type.
3. **Nearest models** are chosen by measurement, never by name. A candidate needs
   `min_model_observations` completions among its 200 most recent rows in scope. Its distance is the
   mean absolute gap between the task's `log1p(feature)` and the candidate's median `log1p(feature)`.
   If the task's own model has `min_model_observations` completions, the gap between median
   `log(duration)` is averaged in. Gaps are capped at `max_numeric_distance`, which is also the gap
   of a missing value. With no measurable gap there is no neighbour. Ties break by model id.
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
   Kaplan-Meier.
6. **Shrinkage.** `n_eff = (Σw)² / Σw²` over completions. Skip cohorts without completions. From the most
   specific down, a cohort keeps `n_eff / (n_eff + shrinkage_strength)` of the share still
   unassigned; the broadest takes the rest. Masses of the same observation are added together, so
   nested cohorts do not double count. The pooled `n_eff` uses the added masses.
7. **Conditioning.** Remove completions with duration `<= e` and renormalise the rest together with the
   tail. This is exact conditioning of the pooled estimate: a cohort the task has outlived loses
   influence automatically. Recompute `n_eff`.
8. **Refuse** with `insufficient_history` and the first matching detail:
   `no_comparable_history`, `no_completed_history`, `effective_sample_size_below_minimum` (before
   conditioning), `elapsed_exceeds_supported_history` (after conditioning),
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

The reported `cohort_level` is the most specific cohort whose own `n_eff` reaches
`min_effective_sample_size`, or the broadest one if none does.

## Defaults

`temperature` 1, `recency_half_life_days` 30, `shrinkage_strength` 10, `min_effective_sample_size` 5,
`max_cohort_size` 2000, `nearest_models` 3, `min_model_observations` 5, `relative_floor` 0.05,
`small_sample_floor` 0.25, `max_numeric_distance` 3, `min_numeric_scale` 0.25; weights: numeric 1,
category 2, model 1, provider 0.5, other categorical 0.5.

These were chosen by hand before evaluation and were not fitted to held-out data.

## Reuse by the workflow simulator (M3)

`prepare(context, history, config).at(elapsed)` returns a `Forecast`. Its `distribution` offers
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
