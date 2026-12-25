from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from eta_predictor import (
    Forecast,
    History,
    Observation,
    PredictorConfig,
    TaskContext,
    forecast,
    prepare,
)

NOW = datetime(2026, 6, 1, tzinfo=UTC)
CFG = PredictorConfig()


def obs(i: int, seconds: float, **kw: Any) -> Observation:
    base: dict[str, Any] = {
        "observation_id": f"o{i:04d}",
        "target_type": "agent_run",
        "duration_seconds": seconds,
        "outcome": "completed",
        "available_at": NOW - timedelta(hours=1, seconds=i),
        "stratum": "sdk_instrumented",
        "task_category": "research",
        "provider": "acme",
        "model_id": "alpha-1",
    }
    return Observation(**{**base, **kw})


def ctx(**kw: Any) -> TaskContext:
    base: dict[str, Any] = {
        "target_type": "agent_run",
        "as_of": NOW,
        "stratum": "sdk_instrumented",
        "task_category": "research",
        "provider": "acme",
        "model_id": "alpha-1",
    }
    return TaskContext(**{**base, **kw})


def run(history: list[Observation], config: PredictorConfig = CFG, **kw: Any) -> Forecast:
    return forecast(ctx(**kw), History(history), config)


def median(f: Forecast) -> float:
    assert f.distribution is not None, (f.reason, f.detail)
    value = f.distribution.quantile(0.5)
    assert value is not None
    return value


def many(n: int, make: Callable[[int], float], start: int = 0, **kw: Any) -> list[Observation]:
    return [obs(start + i, make(i), **kw) for i in range(n)]


# --- known synthetic workloads ------------------------------------------------------------------


@pytest.mark.parametrize("scale", [0.5, 30.0, 3600.0])
def test_ordered_quantiles_recover_a_known_distribution(scale: float) -> None:
    rng = np.random.default_rng(11)
    f = run(many(2000, lambda i: float(rng.lognormal(math.log(scale), 0.5))))
    assert f.distribution is not None
    p10, p50, p80, p90 = (f.distribution.quantile(q) for q in (0.1, 0.5, 0.8, 0.9))
    assert p10 is not None and p50 is not None and p80 is not None and p90 is not None
    assert p10 < p50 < p80 < p90
    for got, z in ((p10, -1.2816), (p50, 0.0), (p80, 0.8416), (p90, 1.2816)):
        assert got == pytest.approx(scale * math.exp(0.5 * z), rel=0.08)


def test_out_of_sample_coverage_on_a_known_distribution() -> None:
    rng = np.random.default_rng(5)
    hits, n = 0, 400
    for _ in range(n):
        draws = rng.lognormal(3, 0.8, 41)
        f = run(many(40, lambda i, d=draws: float(d[i])))  # type: ignore[misc]
        assert f.distribution is not None
        p80 = f.distribution.quantile(0.8)
        assert p80 is not None
        hits += draws[40] <= p80
    assert 0.74 <= hits / n <= 0.87


def test_elapsed_conditioning_recovers_the_true_residual() -> None:
    """Exponential durations are memoryless: remaining time does not shrink with elapsed time."""
    rng = np.random.default_rng(2)
    history = many(2000, lambda i: float(rng.exponential(100)))
    for elapsed in (0.0, 50.0, 150.0):
        f = run(history, elapsed_active_seconds=elapsed)
        assert f.distribution is not None
        remaining = f.distribution.remaining_quantile(0.5)
        assert remaining == pytest.approx(100 * math.log(2), rel=0.18)


# --- target types, strata, unknown values -------------------------------------------------------


def test_target_types_are_never_mixed() -> None:
    history = many(50, lambda i: 5.0 + i, target_type="model_call")
    f = run(history)
    assert (f.distribution, f.reason, f.detail) == (
        None,
        "insufficient_history",
        "no_comparable_history",
    )


def test_unknown_target_type_abstains_as_unknown() -> None:
    f = run(many(50, lambda i: 5.0 + i), target_type=None)
    assert (f.distribution, f.reason, f.detail) == (None, "unknown", "target_type_unknown")


def test_unknown_elapsed_abstains_as_unknown() -> None:
    f = run(many(50, lambda i: 5.0 + i), elapsed_active_seconds=None)
    assert (f.distribution, f.reason, f.detail) == (None, "unknown", "elapsed_unknown")


def test_source_strata_are_separate_unless_pooling_is_requested() -> None:
    history = many(50, lambda i: 100.0 + i, stratum="browser_observed")
    assert run(history).reason == "insufficient_history"
    pooled = run(history, replace(CFG, pool_strata=True))
    assert pooled.distribution is not None and pooled.cohort_level == "global"
    assert "history from other source strata was pooled" in pooled.notes


def test_unknown_stratum_does_not_match_unknown_stratum() -> None:
    history = many(50, lambda i: 100.0 + i, stratum=None)
    assert run(history, stratum=None).reason == "insufficient_history"


def test_unknown_model_never_matches_unknown_model() -> None:
    history = many(40, lambda i: 100.0 + i, model_id=None, provider=None)
    f = run(history, model_id=None, provider=None)
    assert f.distribution is not None
    assert {lv.level for lv in f.levels}.isdisjoint({"exact_model", "provider_task"})


def test_unknown_category_is_not_a_category_match() -> None:
    history = many(30, lambda i: 1000.0 + i, task_category=None) + many(
        30, lambda i: 10.0 + i, start=100
    )
    f = run(history)
    exact = next(lv for lv in f.levels if lv.level == "exact_model")
    assert exact.n_completed == 30
    assert median(f) < 60


# --- hierarchy ----------------------------------------------------------------------------------


def test_exact_model_cohort_dominates_when_well_supported() -> None:
    history = many(100, lambda i: 60 + i % 7) + many(
        100, lambda i: 600 + i % 7, start=200, model_id="beta", provider="other"
    )
    f = run(history)
    assert f.cohort_level == "exact_model"
    assert 55 < median(f) < 80


def test_sparse_model_is_shrunk_towards_broader_history() -> None:
    broad = many(100, lambda i: 100 + i % 5, start=100, model_id="beta")
    alone = median(run(many(6, lambda i: 10 + i)))
    f = run(many(6, lambda i: 10 + i) + broad)
    shares = {lv.level: lv.share for lv in f.levels}
    assert 0 < shares["exact_model"] < 0.5
    assert sum(shares.values()) == pytest.approx(1)
    assert median(f) > alone


def test_unknown_model_backs_off_to_the_nearest_observed_workload() -> None:
    history = (
        many(40, lambda i: 10 + i % 3, model_id="small", numeric={"input_tokens": 200.0})
        + many(
            40,
            lambda i: 300 + i % 3,
            start=100,
            model_id="big",
            numeric={"input_tokens": 90_000.0},
        )
        + many(
            40,
            lambda i: 900 + i % 3,
            start=200,
            model_id="huge",
            numeric={"input_tokens": 900_000.0},
        )
    )
    f = run(
        history,
        replace(CFG, nearest_models=1),
        model_id="never-seen",
        provider="new",
        numeric={"input_tokens": 210.0},
    )
    assert f.cohort_level == "nearest_model"
    assert f.nearest_models == ("small",)
    assert median(f) < 60


def test_nearest_model_needs_a_measured_feature_not_a_name() -> None:
    history = many(20, lambda i: 10.0 + i, task_category=None) + many(
        20, lambda i: 90.0 + i, start=50, model_id="alpha-2", task_category=None
    )
    f = run(history, model_id="alpha-3", provider="new", task_category=None)
    assert f.cohort_level == "target_type" and f.nearest_models == ()


def test_new_category_backs_off_to_target_type() -> None:
    f = run(many(40, lambda i: 100.0 + i), task_category="never-seen")
    assert f.cohort_level == "target_type" and f.distribution is not None


# --- similarity and recency ---------------------------------------------------------------------


def test_similar_inputs_weigh_more() -> None:
    history = many(60, lambda i: 10 + i % 5, numeric={"input_tokens": 100.0}) + many(
        60, lambda i: 200 + i % 5, start=100, numeric={"input_tokens": 100_000.0}
    )
    assert median(run(history, numeric={"input_tokens": 110.0})) < 20
    assert median(run(history, numeric={"input_tokens": 90_000.0})) > 190


def test_missing_candidate_feature_is_treated_as_maximally_distant() -> None:
    history = many(60, lambda i: 500 + i % 5) + many(
        60, lambda i: 10 + i % 5, start=100, numeric={"input_tokens": 1000.0}
    )
    assert median(run(history, numeric={"input_tokens": 1000.0})) < 20


def test_recent_history_weighs_more() -> None:
    old = many(60, lambda i: 500 + i % 5, available_at=NOW - timedelta(days=300))
    new = many(60, lambda i: 10 + i % 5, start=100)
    assert median(run(old + new)) < 20


# --- leakage, censoring, abstention -------------------------------------------------------------


def test_observations_after_forecast_time_are_invisible() -> None:
    past = many(20, lambda i: 10.0 + i)
    future = many(200, lambda i: 9000.0, start=100, available_at=NOW + timedelta(seconds=1))
    a, b = run(past), run(past + future)
    assert a.distribution is not None and b.distribution is not None
    assert a.distribution.support.tolist() == b.distribution.support.tolist()
    assert a.levels == b.levels
    assert run(future).reason == "insufficient_history"


def test_the_task_itself_is_excluded() -> None:
    history = many(5, lambda i: 10.0 + i)
    assert run(history).distribution is not None
    assert run(history, exclude_id="o0000").reason == "insufficient_history"


def test_incomplete_executions_are_never_success_durations() -> None:
    f = run(many(50, lambda i: 10.0 + i, outcome="open"))
    assert (f.reason, f.detail) == ("insufficient_history", "no_completed_history")
    mixed = run(many(20, lambda i: 100.0 + i) + many(20, lambda i: 1.0, start=50, outcome="open"))
    assert mixed.distribution is not None
    assert mixed.distribution.support.min() >= 100
    assert (mixed.n_completed, mixed.n_unfinished, mixed.n_stopped) == (20, 20, 0)


def test_failed_executions_are_counted_but_never_shape_success_durations() -> None:
    done = many(20, lambda i: 100.0 + i)
    for seconds in (1.0, 5000.0):
        f = run(done + many(30, lambda i, s=seconds: s, start=50, outcome="stopped"))  # type: ignore[misc]
        assert (f.n_completed, f.n_stopped, f.n_unfinished) == (20, 30, 0)
        assert median(f) == pytest.approx(median(run(done)))
    f = run(many(50, lambda i: 10.0 + i, outcome="stopped"))
    assert (f.reason, f.detail) == ("insufficient_history", "no_completed_history")


def test_long_running_unfinished_tasks_lengthen_the_forecast() -> None:
    done = many(20, lambda i: 10.0 + i)
    still_running = many(8, lambda i: 25.0, start=50, outcome="open")
    assert median(run(done + still_running)) > median(run(done))


def test_abstains_below_minimum_effective_sample_size() -> None:
    f = run(many(4, lambda i: 10.0 + i))
    assert (f.distribution, f.reason, f.detail) == (
        None,
        "insufficient_history",
        "effective_sample_size_below_minimum",
    )
    assert f.effective_sample_size == pytest.approx(4, rel=1e-3)


def test_empty_history_abstains() -> None:
    f = run([])
    assert (f.distribution, f.reason, f.levels) == (None, "insufficient_history", ())


def test_elapsed_beyond_supported_history_abstains() -> None:
    history = many(40, lambda i: 10.0 + i)
    for elapsed in (47.0, 49.0, 500.0):
        f = run(history, elapsed_active_seconds=elapsed)
        assert (f.distribution, f.reason, f.detail) == (
            None,
            "insufficient_history",
            "elapsed_exceeds_supported_history",
        )


def test_mostly_unfinished_history_abstains_rather_than_guessing_the_median() -> None:
    f = run(many(8, lambda i: 10.0 + i) + many(40, lambda i: 1000.0, start=100, outcome="open"))
    assert (f.reason, f.detail) == ("insufficient_history", "median_beyond_supported_history")


def test_unusable_durations_are_dropped_and_counted() -> None:
    history = History([*many(10, lambda i: 10.0 + i), obs(90, 0.0), obs(91, math.nan), obs(92, -4)])
    assert len(history) == 10 and history.n_unusable == 3


# --- determinism and numeric safety -------------------------------------------------------------


def test_result_does_not_depend_on_input_order_and_repeats_exactly() -> None:
    rng = np.random.default_rng(0)
    history = many(200, lambda i: float(rng.lognormal(3, 1)), numeric={"input_tokens": 10.0})
    shuffled = [history[i] for i in rng.permutation(200)]
    a, b = run(history, elapsed_active_seconds=4), run(shuffled, elapsed_active_seconds=4)
    assert a.distribution is not None and b.distribution is not None
    assert np.array_equal(a.distribution.support, b.distribution.support)
    assert np.array_equal(a.distribution.mass, b.distribution.mass)
    assert a.levels == b.levels


def test_cohorts_keep_only_the_most_recent_observations() -> None:
    f = run(many(500, lambda i: 10.0 + i), replace(CFG, max_cohort_size=50))
    assert f.n_completed == 50
    assert f.distribution is not None and f.distribution.support.max() < 60


@pytest.mark.parametrize("seed", range(15))
def test_random_histories_never_give_negative_or_crossing_quantiles(seed: int) -> None:
    rng = np.random.default_rng(seed)
    history = [
        obs(
            i,
            float(rng.lognormal(2, 1.5)),
            outcome=("completed", "completed", "completed", "stopped", "open")[rng.integers(5)],
            model_id=[None, "alpha-1", "b", "c"][rng.integers(4)],
            provider=[None, "acme", "other"][rng.integers(3)],
            task_category=[None, "research", "code"][rng.integers(3)],
            numeric={"input_tokens": float(rng.integers(1, 10**6))} if rng.random() < 0.5 else {},
            available_at=NOW - timedelta(days=float(rng.exponential(30))),
        )
        for i in range(int(rng.integers(0, 120)))
    ]
    for elapsed in (0.0, 1.0, 10.0, 100.0):
        f = run(history, elapsed_active_seconds=elapsed, numeric={"input_tokens": 500.0})
        assert (f.distribution is None) == (f.reason is not None)
        if f.distribution is None:
            continue
        got = [f.distribution.remaining_quantile(q) for q in (0.1, 0.2, 0.5, 0.8, 0.9)]
        known = [g for g in got if g is not None]
        assert got[2] is not None and known == sorted(known) and known[0] > 0


# --- reusable prior ------------------------------------------------------------------------------


@pytest.mark.parametrize("elapsed", [0.0, 12.0, 30.0, 47.5, 900.0])
def test_prepared_forecast_conditions_exactly_like_a_direct_one(elapsed: float) -> None:
    history = History(many(40, lambda i: 10.0 + i))
    direct = forecast(ctx(elapsed_active_seconds=elapsed), history, CFG)
    prepared = prepare(ctx(), history, CFG).at(elapsed)
    assert (direct.reason, direct.detail, direct.levels) == (
        prepared.reason,
        prepared.detail,
        prepared.levels,
    )
    assert direct.remaining((0.2, 0.5, 0.8)) == prepared.remaining((0.2, 0.5, 0.8))


def test_remaining_quantiles_match_single_lookups() -> None:
    f = run(many(12, lambda i: 10.0 + i * i), elapsed_active_seconds=11)
    assert f.distribution is not None
    qs = (0.01, 0.2, 0.5, 0.8, 0.99)
    assert f.remaining(qs) == {q: f.distribution.remaining_quantile(q) for q in qs}
    assert f.remaining(qs)[0.99] is None


# --- related executions (one run or session) ----------------------------------------------------


def shares(f: Forecast) -> dict[str, float]:
    return {lv.level: lv.share for lv in f.levels}


def test_earlier_executions_of_the_same_run_lead() -> None:
    others = many(200, lambda i: 100.0 + i % 9, start=100, group="run-0")
    own = many(10, lambda i: 10.0 + i, group="run-1")
    f = run(others + own, group="run-1")
    assert f.cohort_level == "same_group" and median(f) < 30
    assert median(run(others + own, group="run-2")) > 90
    assert (f.n_groups, run(many(9, lambda i: 10.0 + i)).n_groups) == (2, 0)


def test_unknown_group_is_never_a_match() -> None:
    f = run(many(40, lambda i: 10.0 + i))
    assert "same_group" not in shares(f)
    assert "same_group" not in shares(run(many(40, lambda i: 10.0 + i, group="a")))


def test_only_executions_that_lasted_longer_count_as_evidence() -> None:
    """Two survivors of the run weigh as two, so they neither dominate nor block a forecast."""
    others = many(200, lambda i: 20.0 + i, start=100, group="run-0")
    own = many(50, lambda i: 10.0 + i * 0.1, group="run-1") + many(
        2, lambda i: 500.0 + i, start=60, group="run-1"
    )
    history = others + own
    assert shares(run(history, group="run-1"))["same_group"] > 0.8
    late = run(history, group="run-1", elapsed_active_seconds=60.0)
    assert late.distribution is not None
    assert shares(late)["same_group"] == pytest.approx(2 / 12, rel=1e-3)
    assert sum(shares(late).values()) == pytest.approx(1)
    assert late.effective_sample_size >= CFG.min_effective_sample_size


def test_neighbours_without_a_measured_speed_never_outweigh_broader_history() -> None:
    size = {"input_tokens": 1000.0}
    others = many(200, lambda i: 10.0 + i % 7, start=100, model_id="beta", numeric=size) + many(
        200, lambda i: 90.0 + i % 7, start=400, model_id="gamma", numeric={"input_tokens": 1e5}
    )
    unseen: dict[str, Any] = {"model_id": "new", "provider": None, "numeric": size}
    config = replace(CFG, nearest_models=1)
    for elapsed in (0.0, 12.5):
        f = run(others, config, **unseen, elapsed_active_seconds=elapsed)
        assert f.nearest_models == ("beta",)
        assert shares(f)["nearest_model"] == pytest.approx(0.5)
    own = many(5, lambda i: 11.0 + i, model_id="new", numeric=size)
    known = shares(run(others + own, config, **unseen))
    assert known["nearest_model"] > 0.9 * (1 - known["exact_model"])


# --- numerical edge cases (0.2.1) ----------------------------------------------------------------


def test_a_cohort_exactly_at_the_minimum_is_reported() -> None:
    """Five equal weights add up to 4.999999999999999 effective completions."""
    own_run = [
        obs(i, 100.0 + i, group="r1", available_at=NOW - timedelta(days=2)) for i in range(5)
    ]
    f = run([*own_run, *many(20, lambda i: 10.0 + i, start=5, model_id="other")], group="r1")
    assert f.levels[0].level == "same_group"
    assert f.levels[0].effective_sample_size == pytest.approx(5)
    assert f.cohort_level == "same_group"


def test_a_weight_that_underflows_to_zero_is_ignored() -> None:
    config = replace(CFG, recency_half_life_days=1.0)
    recent = many(12, lambda i: 10.0 + i)
    for outcome in ("completed", "stopped", "open"):
        ancient = obs(99, 5000.0, outcome=outcome, available_at=NOW - timedelta(days=1100))
        assert median(run([*recent, ancient], config)) == pytest.approx(median(run(recent, config)))


def test_no_shrinkage_with_neighbours_of_unmeasured_speed() -> None:
    """Such neighbours get at most half of the share; that holds without shrinkage too."""
    history = many(8, lambda i: 10.0 + i, model_id="beta", numeric={"input_tokens": 100.0})
    f = run(
        history,
        replace(CFG, shrinkage_strength=0.0),
        model_id="new",
        provider=None,
        numeric={"input_tokens": 100.0},
    )
    assert {e.level: e.share for e in f.levels} == {"nearest_model": 0.5, "target_type": 0.5}


@pytest.mark.parametrize("size", [0, -1])
def test_a_cohort_size_below_one_is_refused(size: int) -> None:
    with pytest.raises(ValueError, match="max_cohort_size"):
        replace(CFG, max_cohort_size=size)
