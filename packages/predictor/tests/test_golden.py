"""Shared golden cases: the engine, the independent reference and (M4) TypeScript must agree."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from eta_predictor import History, Observation, PredictorConfig, TaskContext, forecast
from reference import reference_forecast

FILE = Path(__file__).resolve().parents[3] / "tests/fixtures/predictor/golden.json"
CASES: list[dict[str, Any]] = json.loads(FILE.read_text())["cases"] if FILE.exists() else []


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text)


def engine_forecast(case: dict[str, Any]) -> dict[str, Any]:
    history = [
        Observation(**{**r, "available_at": _when(r["available_at"])}) for r in case["history"]
    ]
    context = TaskContext(**{**case["context"], "as_of": _when(case["context"]["as_of"])})
    f = forecast(context, History(history), PredictorConfig(**case["config"]))
    out: dict[str, Any] = {
        "reason": f.reason,
        "detail": f.detail,
        "cohort_level": f.cohort_level,
        "remaining": None,
    }
    if f.distribution is not None:
        out["effective_sample_size"] = f.effective_sample_size
        out["remaining"] = {str(q): v for q, v in f.remaining(case["quantiles"]).items()}
    return out


def assert_same(got: dict[str, Any], want: dict[str, Any]) -> None:
    for key in ("reason", "detail", "cohort_level"):
        assert got[key] == want[key]
    assert (got["remaining"] is None) == (want["remaining"] is None)
    if want["remaining"] is not None:
        assert got["effective_sample_size"] == pytest.approx(
            want["effective_sample_size"], rel=1e-9
        )
        assert got["remaining"] == {
            q: None if v is None else pytest.approx(v, rel=1e-9, abs=1e-9)
            for q, v in want["remaining"].items()
        }


def test_golden_file_covers_every_outcome() -> None:
    details = {c["expected"]["detail"] for c in CASES}
    assert details >= {
        None,
        "target_type_unknown",
        "elapsed_unknown",
        "no_comparable_history",
        "no_completed_history",
        "effective_sample_size_below_minimum",
        "elapsed_exceeds_supported_history",
        "median_beyond_supported_history",
    }
    assert {c["expected"]["cohort_level"] for c in CASES} >= {
        "same_group",
        "exact_model",
        "provider_task",
        "nearest_model",
        "task_category",
        "target_type",
        "global",
    }


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_engine_matches_golden(case: dict[str, Any]) -> None:
    assert_same(engine_forecast(case), case["expected"])


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_independent_reference_matches_golden(case: dict[str, Any]) -> None:
    assert_same(reference_forecast(case), case["expected"])


def test_hand_computed_case() -> None:
    """Values derivable on paper, so the golden file is anchored outside both programs."""
    case = next(c for c in CASES if c["name"] == "equal_weights_hand_computed")
    assert case["expected"]["remaining"] == {
        "0.2": pytest.approx(20),
        "0.5": pytest.approx(50),
        "0.8": pytest.approx(80),
        "0.9": pytest.approx(90),
        "0.95": None,
    }
