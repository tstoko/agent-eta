from __future__ import annotations

import math
import random
from datetime import UTC, datetime, timedelta

import pytest
from eta_evaluation import (
    Baseline,
    EvalRow,
    evaluate,
    forecast_metrics,
    pinball,
    quantile,
    quantiles,
    time_group_split,
    token_bucket,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def rows(n_groups: int, per_group: int, seed: int = 7, model: str = "m") -> list[EvalRow]:
    rng = random.Random(seed)
    out = []
    for g in range(n_groups):
        start = T0 + timedelta(minutes=10 * g)
        for i in range(per_group):
            out.append(
                EvalRow(
                    record_id=f"{g}-{i}",
                    source_id="src",
                    group_key=f"g{g}",
                    reference_time=start + timedelta(seconds=i),
                    duration_seconds=rng.lognormvariate(2.0, 0.6),
                    model_id=model,
                    harness="h",
                    input_tokens=float(rng.randint(100, 5000)),
                )
            )
    return out


def test_quantile_and_pinball() -> None:
    assert quantile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert quantile([5.0], 0.9) == 5.0
    q = quantiles([1.0, 2.0, 3.0])
    assert q[0.1] <= q[0.5] <= q[0.9]
    assert pinball(10, 8, 0.9) == pytest.approx(1.8)
    assert pinball(8, 10, 0.9) == pytest.approx(0.2)
    with pytest.raises(ValueError):
        quantile([], 0.5)


def test_split_is_grouped_and_time_separated() -> None:
    data = rows(50, 5)
    s = time_group_split(data, 0.7)
    assert {r.group_key for r in s.train}.isdisjoint({r.group_key for r in s.test})
    assert max(r.reference_time for r in s.train) < s.cutoff
    assert min(r.reference_time for r in s.test) >= s.cutoff
    assert len(s.train) + len(s.test) + s.dropped_train_after_cutoff == len(data)


def test_straddling_group_rows_after_cutoff_are_dropped() -> None:
    data = rows(10, 2)
    # make group g6 (a train group) run past the cutoff
    late = EvalRow("late", "src", "g6", T0 + timedelta(days=1), 1.0, "m", "h", None)
    s = time_group_split([*data, late], 0.7)
    assert late not in s.train and late not in s.test and s.dropped_train_after_cutoff == 1


def test_coverage_on_known_distribution() -> None:
    """Same lognormal distribution in train and test: P10-P90 should cover ~80%."""
    res = evaluate(rows(400, 10), 0.5, 30)
    g = res["by_source"]["src"]["baselines"]["global_quantiles"]
    assert g["abstain_rate"] == 0
    assert 0.75 <= g["coverage_p10_p90"] <= 0.85
    assert 0.55 <= g["coverage_p20_p80"] <= 0.65
    median = math.exp(2.0)
    assert abs(g["actual_median_s"] - median) / median < 0.1


def test_abstains_without_enough_history() -> None:
    res = evaluate(rows(4, 3), 0.5, 30)
    for m in res["by_source"]["src"]["baselines"].values():
        assert m["abstain_rate"] == 1.0 and "mae_s" not in m


def test_backoff_levels() -> None:
    b = Baseline("x", "x", [lambda r: r.model_id], min_n=5)
    train = rows(3, 5, model="known")
    b.fit(train)
    assert b.predict(train[0]).level == "level0"
    unseen = EvalRow("u", "src", "gx", T0, 1.0, "unseen", "h", None)
    assert b.predict(unseen).level == "global"


def test_token_bucket() -> None:
    assert token_bucket(None) == "unknown"
    assert token_bucket(1024) == "2^10"
    assert token_bucket(0) == "2^0"


def test_evaluate_is_deterministic() -> None:
    assert evaluate(rows(60, 4), 0.7, 10) == evaluate(rows(60, 4), 0.7, 10)


# --- forecast metrics ----------------------------------------------------------------------------


def test_forecast_metrics_by_hand() -> None:
    m = forecast_metrics(
        [
            (10.0, {0.1: 5.0, 0.5: 8.0, 0.8: 12.0, 0.9: 14.0}),
            (20.0, {0.1: 6.0, 0.5: 24.0, 0.8: 30.0, 0.9: None}),
        ]
    )
    assert m is not None
    assert (m["n"], m["mae_seconds"], m["median_ae_seconds"]) == (2, 3.0, 3.0)
    assert (m["mean_bias_seconds"], m["median_bias_seconds"]) == (1.0, 1.0)
    assert m["quantiles"]["p50"] == {"n": 2, "coverage": 0.5, "pinball": 1.5}
    assert m["quantiles"]["p90"]["n"] == 1  # a null quantile is not scored
    assert m["intervals"]["p10_p90"] == {"n": 1, "coverage": 1.0, "mean_width_seconds": 9.0}


def test_forecast_metrics_of_nothing_is_null() -> None:
    assert forecast_metrics([]) is None
    assert forecast_metrics([(1.0, {0.5: None})]) is None
