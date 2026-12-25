from __future__ import annotations

import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from eta_evaluation import EvalRow, evaluate
from eta_evaluation.predictor_eval import ElapsedBaseline, evaluate_predictor, to_observation

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def rows(
    n_groups: int, per_group: int = 5, source: str = "src", median: float = 20.0, seed: int = 3
) -> list[EvalRow]:
    """Two models: ``slow`` takes four times as long as ``fast``."""
    rng = random.Random(seed)
    out = []
    for g in range(n_groups):
        for i in range(per_group):
            model = "fast" if (g + i) % 2 else "slow"
            seconds = median * (1 if model == "fast" else 4) * rng.lognormvariate(0, 0.4)
            out.append(
                EvalRow(
                    record_id=f"{source}-{g}-{i}",
                    source_id=source,
                    group_key=f"{source}-{g}",
                    reference_time=T0 + timedelta(hours=g, seconds=i),
                    duration_seconds=seconds,
                    model_id=model,
                    harness="h",
                    input_tokens=100.0,
                    target_type="model_call",
                )
            )
    return out


def run(data: list[EvalRow], **kw: Any) -> dict[str, Any]:
    return evaluate_predictor(data, bootstrap=200, **kw)


def test_uses_the_m1_5_split_and_reproduces_its_baselines() -> None:
    data = rows(200)
    old = evaluate(data)["by_source"]["src"]
    new = run(data)["by_source"]["src"]
    assert (new["cutoff"], new["n_train"], new["n_test"]) == (
        old["cutoff"],
        old["n_train"],
        old["n_test"],
    )
    for name in ("global_quantiles", "per_model"):
        got = new["checkpoints"]["start"]["methods"][name]
        want = old["baselines"][name]
        assert got["quantiles"]["p50"]["pinball"] == pytest.approx(want["pinball_p50"])
        assert got["intervals"]["p10_p90"]["coverage"] == pytest.approx(want["coverage_p10_p90"])


def test_predictor_beats_global_history_when_models_differ() -> None:
    cp = run(rows(300))["by_source"]["src"]["checkpoints"]["start"]
    versus = cp["predictor_vs"]["global_quantiles"]
    assert versus["difference"] < 0 and versus["verdict"] == "better"
    low, high = versus["ci95"]
    assert low <= versus["difference"] <= high < 0
    assert 0.7 < cp["methods"]["predictor"]["intervals"]["p10_p90"]["coverage"] < 0.9


def test_elapsed_checkpoints_only_score_tasks_still_running() -> None:
    data = rows(200)
    result = run(data)["by_source"]["src"]
    start, late = result["checkpoints"]["start"], result["checkpoints"]["train_p80"]
    assert 0 < late["n_running"] < start["n_running"]
    e = late["elapsed_seconds"]
    test = [r for r in data if r.reference_time.isoformat() >= result["cutoff"]]
    assert late["n_running"] == sum(r.duration_seconds > e for r in test)
    naive = late["methods"]["global_naive"]["quantiles"]["p50"]["pinball"]
    assert late["methods"]["predictor"]["quantiles"]["p50"]["pinball"] < naive


def test_elapsed_baselines() -> None:
    train = [replace(r, duration_seconds=float(10 * (i + 1))) for i, r in enumerate(rows(4, 5))]
    naive = ElapsedBaseline("n", [], conditional=False, min_n=5)
    survivors = ElapsedBaseline("c", [], conditional=True, min_n=5)
    naive.fit(train)
    survivors.fit(train)
    late_naive, late_conditional = naive.predict(train[0], 150), survivors.predict(train[0], 150)
    assert late_naive is not None and late_naive[0.5] == 0  # the naive baseline gives up at zero
    assert late_conditional is not None and late_conditional[0.5] == pytest.approx(30)
    assert survivors.predict(train[0], 170) is None


def test_no_time_or_group_leakage() -> None:
    data = rows(100)
    base = run(data)["by_source"]["src"]
    cutoff = datetime.fromisoformat(base["cutoff"])
    # Changing every outcome at or after the cutoff changes scores but never a prediction.
    changed = [
        replace(r, duration_seconds=r.duration_seconds * 7) if r.reference_time >= cutoff else r
        for r in data
    ]
    after = run(changed)["by_source"]["src"]
    a = base["checkpoints"]["start"]["methods"]["predictor"]["intervals"]["p10_p90"]
    b = after["checkpoints"]["start"]["methods"]["predictor"]["intervals"]["p10_p90"]
    assert a["mean_width_seconds"] == b["mean_width_seconds"] and a["coverage"] != b["coverage"]


def test_training_row_unfinished_at_the_cutoff_is_censored_there() -> None:
    r = replace(rows(1)[0], reference_time=T0, duration_seconds=100.0)
    done = to_observation(r, T0 + timedelta(seconds=101))
    open_ = to_observation(r, T0 + timedelta(seconds=40))
    assert (done.outcome, done.duration_seconds) == ("completed", 100)
    assert (open_.outcome, open_.duration_seconds) == ("open", 40)
    assert open_.available_at == T0 + timedelta(seconds=40)


def test_failed_rows_are_history_but_never_scored() -> None:
    data = rows(100)
    failed = [
        replace(r, record_id=f"f{i}", outcome="stopped", duration_seconds=0.5)
        for i, r in enumerate(data)
    ]
    plain, mixed = run(data)["by_source"]["src"], run([*data, *failed])["by_source"]["src"]
    assert mixed["n_test"] == plain["n_test"] and mixed["cutoff"] == plain["cutoff"]
    assert mixed["n_train_stopped"] > 0 and mixed["n_train_open"] == plain["n_train_open"]
    p = mixed["checkpoints"]["start"]["methods"]["predictor"]["quantiles"]["p50"]["pinball"]
    q = plain["checkpoints"]["start"]["methods"]["predictor"]["quantiles"]["p50"]["pinball"]
    assert p == pytest.approx(q)


def test_leave_one_model_out_removes_the_model() -> None:
    out = run(rows(300), transfer_min_test=50)["by_source"]["src"]["leave_one_model_out"]
    assert set(out) == {"fast", "slow"}
    slow = out["slow"]
    assert "exact_model" not in slow["without_model"]["cohort_levels"]
    assert "exact_model" in slow["with_model"]["cohort_levels"]
    pinball = [
        slow[k]["metrics"]["quantiles"]["p50"]["pinball"] for k in ("with_model", "without_model")
    ]
    assert pinball[0] < pinball[1]


def test_leave_one_source_out_uses_only_other_sources() -> None:
    data = rows(120) + rows(120, source="other", median=200.0, seed=4)
    out = run(data, transfer_min_test=20)["leave_one_source_out"]
    assert set(out) == {"src", "other"}
    held = out["src"]
    assert held["other_sources"]["cohort_levels"].keys() == {"global"}
    assert (
        held["other_sources"]["metrics"]["mae_seconds"]
        > held["own_source"]["metrics"]["mae_seconds"]
    )


def test_source_without_completions_reports_abstention_not_scores() -> None:
    data = [replace(r, outcome="open") for r in rows(50)]
    entry = run(data)["by_source"]["src"]
    assert entry["n_test"] == 0 and "checkpoints" not in entry
    assert entry["abstention_check"]["abstention_rate"] == 1.0
    assert entry["abstention_check"]["reasons"] == {"no_completed_history": 75}


def test_deterministic_including_subsampling() -> None:
    a, b = run(rows(80), max_test_rows=40), run(rows(80), max_test_rows=40)
    assert a == b
    assert a["by_source"]["src"]["n_scored_sample"] == 40


def test_up_to_date_history_uses_earlier_executions_of_the_same_session() -> None:
    """Every session has its own speed, which only its own earlier rows reveal."""
    rng = random.Random(1)
    data = []
    for g in range(120):
        speed = rng.lognormvariate(3, 1.2)
        for i in range(15):
            at = T0 + timedelta(hours=12 * g, minutes=30 * i)
            row = rows(1)[0]
            data.append(
                replace(
                    row,
                    record_id=f"g{g}-{i}",
                    group_key=f"g{g}",
                    reference_time=at,
                    duration_seconds=speed * rng.lognormvariate(0, 0.1),
                    model_id="m",
                )
            )
    live = run(data)["by_source"]["src"]["up_to_date"]["start"]
    for other in ("without_sessions", "frozen_history", "all_visible"):
        assert live["predictor_vs"][other]["verdict"] == "better", other
