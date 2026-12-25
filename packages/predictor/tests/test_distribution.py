from __future__ import annotations

import math

import numpy as np
import pytest
from eta_predictor import DurationDistribution, effective_sample_size, mix, product_limit


def dist(
    durations: list[float],
    completed: list[bool] | None = None,
    weights: list[float] | None = None,
    stopped: list[bool] | None = None,
    **kw: float,
) -> DurationDistribution:
    n = len(durations)
    done = completed if completed is not None else [True] * n
    w = weights if weights is not None else [1.0] * n
    ended = None if stopped is None else np.array(stopped)
    km = product_limit(np.array(durations), np.array(done), np.array(w), np.arange(n), ended)
    return mix([(1.0, km)], relative_floor=kw.get("floor", 0.0), small_sample_floor=0.0)


def test_effective_sample_size_formula() -> None:
    assert effective_sample_size(np.array([1.0, 1.0, 1.0])) == pytest.approx(3.0)
    assert effective_sample_size(np.array([2.0, 1.0])) == pytest.approx(9 / 5)
    assert effective_sample_size(np.array([])) == 0.0


def test_quantiles_use_expected_coverage_positions() -> None:
    d = dist([10, 20, 30, 40])  # positions 0.2, 0.4, 0.6, 0.8
    assert d.quantile(0.2) == pytest.approx(10)
    assert d.quantile(0.5) == pytest.approx(25)
    assert d.quantile(0.8) == pytest.approx(40)


def test_quantiles_outside_sample_resolution_are_null() -> None:
    d = dist([10, 20, 30, 40])
    assert d.quantile(0.9) is None
    assert d.quantile(0.1) is None


def test_censored_observations_push_mass_later() -> None:
    # Product-limit by hand: S(10)=3/4; the censored 15 leaves the risk set; S(20)=3/8; S(30)=0.
    d = dist([10, 15, 20, 30], [True, False, True, True])
    assert d.support.tolist() == [10, 20, 30]
    assert d.mass.tolist() == pytest.approx([1 / 4, 3 / 8, 3 / 8])
    assert d.tail_mass == pytest.approx(0)


def test_failures_do_not_change_success_durations() -> None:
    """ "If it completes" excludes executions that ended otherwise; they are not "still going"."""
    stopped = np.array([False, True, False, True, True, False])
    km = product_limit(
        np.array([10.0, 12.0, 20.0, 25.0, 90.0, 30.0]),
        ~stopped,
        np.ones(6),
        np.arange(6),
        stopped,
    )
    assert km.durations.tolist() == [10, 20, 30]
    assert km.mass.tolist() == pytest.approx([1 / 3] * 3)
    assert km.tail_mass == pytest.approx(0)


def test_failures_still_count_as_competing_ends_next_to_open_executions() -> None:
    # By hand: 5 at risk. S: 10 -> 4/5 (mass 1/5); failure 15 -> 3/5; open 18 leaves;
    # 20 -> 3/10 (mass 3/10); open 40 leaves 3/10 unresolved. Success or unresolved: 8/10.
    km = product_limit(
        np.array([10.0, 15.0, 18.0, 20.0, 40.0]),
        np.array([True, False, False, True, False]),
        np.ones(5),
        np.arange(5),
        np.array([False, True, False, False, False]),
    )
    assert km.mass.tolist() == pytest.approx([0.25, 0.375])
    assert km.tail_mass == pytest.approx(0.375)


def test_event_precedes_censoring_at_equal_time() -> None:
    d = dist([10, 10, 20], [False, True, True])
    assert d.mass.tolist() == pytest.approx([1 / 3, 2 / 3])


def test_last_censored_leaves_unresolved_tail_not_a_fake_duration() -> None:
    d = dist([10, 20, 30, 40, 50, 60], [True, True, True, False, False, False])
    assert d.tail_mass == pytest.approx(0.5)
    assert d.quantile(0.3) is not None
    assert d.quantile(0.8) is None


def test_conditioning_is_not_median_minus_elapsed() -> None:
    d = dist([10, 10, 10, 100, 100, 100, 100])
    assert d.quantile(0.4) is not None
    c = d.condition(50)
    assert c.quantile(0.5) == pytest.approx(100)
    assert c.remaining_quantile(0.5) == pytest.approx(50)
    assert c.effective_sample_size == pytest.approx(4)


def test_conditioning_equals_refit_on_survivors() -> None:
    durations = [3.0, 5, 8, 9, 14, 20, 21, 35, 60]
    done = [True, True, False, True, True, False, True, True, True]
    stop = [False, False, False, False, False, True, False, False, False]
    w = [1.0, 0.4, 0.8, 1, 0.2, 0.5, 1, 0.7, 0.3]
    c = dist(durations, done, w, stop).condition(8.5)
    keep = [i for i, d in enumerate(durations) if d > 8.5]
    refit = dist(*([column[i] for i in keep] for column in (durations, done, w, stop)))  # type: ignore[arg-type]
    assert c.support.tolist() == refit.support.tolist()
    assert c.mass.tolist() == pytest.approx(refit.mass.tolist())
    assert c.tail_mass == pytest.approx(refit.tail_mass)


def test_conditioning_composes_and_boundary_is_strict() -> None:
    d = dist([10, 20, 30, 40, 50])
    assert d.condition(20).support.tolist() == [30, 40, 50]
    assert d.condition(5).condition(20).mass.tolist() == pytest.approx(d.condition(20).mass)
    with pytest.raises(ValueError):
        d.condition(20).condition(10)


def test_conditioning_past_all_history_is_empty() -> None:
    c = dist([10, 20, 30]).condition(31)
    assert c.support.size == 0 and c.effective_sample_size == 0
    assert c.quantile(0.5) is None


def test_mixture_reweights_by_survival() -> None:
    """A fast cohort loses influence once a task has outlived it (Bayes, not fixed weights)."""
    fast = product_limit(np.full(10, 5.0), np.full(10, True), np.ones(10), np.arange(10))
    slow = product_limit(np.full(10, 90.0), np.full(10, True), np.ones(10), np.arange(10, 20))
    d = mix([(0.9, fast), (0.1, slow)], relative_floor=0.0, small_sample_floor=0.0)
    assert d.quantile(0.5) == pytest.approx(5)
    assert d.condition(10).quantile(0.5) == pytest.approx(90)


def test_shared_observations_are_not_double_counted() -> None:
    a = product_limit(np.array([1.0, 2.0]), np.full(2, True), np.ones(2), np.array([0, 1]))
    d = mix([(0.5, a), (0.5, a)], relative_floor=0.0, small_sample_floor=0.0)
    assert d.effective_sample_size == pytest.approx(2)


def test_uncertainty_floor_widens_identical_history() -> None:
    d = dist([60.0] * 30, floor=0.05)
    p20, p50, p80 = (d.quantile(q) for q in (0.2, 0.5, 0.8))
    assert p20 is not None and p50 is not None and p80 is not None
    assert p20 < p50 == 60 < p80
    late = d.condition(59.9)  # 0.1 s left at the median: the upper range still reflects 60 s
    r50, r80 = late.remaining_quantile(0.5), late.remaining_quantile(0.8)
    assert r50 is not None and r80 is not None and 0 < r50 < 1 < r80


@pytest.mark.parametrize("seed", range(20))
def test_quantiles_are_monotone_and_remaining_non_negative(seed: int) -> None:
    rng = np.random.default_rng(seed)
    n = int(rng.integers(5, 80))
    d = mix(
        [
            (
                1.0,
                product_limit(
                    rng.lognormal(2, 1.2, n),
                    rng.random(n) < 0.7,
                    rng.random(n) + 0.01,
                    np.arange(n),
                ),
            )
        ],
        relative_floor=0.05,
        small_sample_floor=0.25,
    )
    for elapsed in (0.0, 3.0, 9.0, 40.0):
        c = d.condition(elapsed)
        qs = [c.remaining_quantile(q) for q in np.linspace(0.01, 0.99, 60)]
        got = [q for q in qs if q is not None]
        assert got == sorted(got)
        assert all(q > 0 for q in got)
        # Nulls only at the unsupported ends, never in the middle.
        known = [i for i, q in enumerate(qs) if q is not None]
        assert not known or known == list(range(known[0], known[-1] + 1))


def test_samples_follow_the_quantiles_and_are_seeded() -> None:
    rng = np.random.default_rng(3)
    d = dist(rng.lognormal(3, 0.5, 400).tolist(), floor=0.05).condition(10)
    s = d.sample_remaining(20_000, np.random.default_rng(1))
    assert np.array_equal(s, d.sample_remaining(20_000, np.random.default_rng(1)))
    for q in (0.2, 0.5, 0.8, 0.9):
        expected = d.remaining_quantile(q)
        assert expected is not None
        assert np.quantile(s, q) == pytest.approx(expected, rel=0.04)


def test_samples_in_unresolved_tail_are_infinite_not_invented() -> None:
    d = dist([10, 20, 30, 40, 50, 60], [True, True, True, False, False, False])
    s = d.sample_remaining(4000, np.random.default_rng(0))
    assert math.isinf(s.max())
    assert np.isinf(s).mean() > 0.4
    assert s[np.isfinite(s)].max() <= 30
