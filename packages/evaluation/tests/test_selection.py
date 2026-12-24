"""The comparison harness: no held-out rows, disjoint blocks, honest pairing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from eta_evaluation import EvalRow
from eta_evaluation.selection import (
    compare_settings,
    inner_split,
    intraclass_correlation,
    paired,
    spread,
    summarise,
    training_part,
)
from eta_predictor import PredictorConfig

START = datetime(2026, 1, 1, tzinfo=UTC)


def corpus(sessions: int = 60, per_session: int = 12) -> list[EvalRow]:
    """Sessions of four people, each with its own speed."""
    rng = np.random.default_rng(3)
    rows = []
    for s in range(sessions):
        speed = float(rng.normal(3, 1))
        for i in range(per_session):
            rows.append(
                EvalRow(
                    record_id=f"r{s:03d}-{i:02d}",
                    source_id="src",
                    group_key=f"s{s:03d}",
                    reference_time=START + timedelta(hours=6 * s, minutes=20 * i),
                    duration_seconds=float(np.exp(speed + 0.3 * rng.normal())),
                    model_id=f"m{s % 2}",
                    harness=None,
                    input_tokens=None,
                    target_type="model_call",
                    actor_key=f"p{s % 4}",
                )
            )
    return rows


def test_held_out_sessions_never_reach_the_comparison() -> None:
    rows = corpus()
    train, cutoff = training_part(rows)
    assert 0 < len(train) < len(rows)
    assert all(r.reference_time < cutoff for r in train)
    inner = inner_split(train, cutoff)
    assert all(o.available_at <= cutoff for o in inner.observations)
    names = [{r.group_key for r in members} for _, _, members in inner.blocks]
    assert len(names) == 4 and sum(map(len, names)) == len(set().union(*names))
    for _, origin, members in inner.blocks:
        assert members and min(r.reference_time for r in members) >= origin


def test_variants_are_paired_and_an_identical_one_changes_nothing() -> None:
    train, cutoff = training_part(corpus())
    settings = {
        "base": PredictorConfig(),
        "same": PredictorConfig(),
        "refuses": PredictorConfig(min_effective_sample_size=1e9),
    }
    results = compare_settings(train, cutoff, settings, limit=40)
    assert {c.scenario for c in results.cases} >= {"corpus", "team", "workspace", "small"}
    assert all(len(p) == len(results.cases) for p in results.predicted.values())
    table = summarise(results, "base", resamples=50)
    for key, entry in table["same"].items():
        assert entry["log"].get("change", 0.0) == pytest.approx(0.0), key
        assert not entry["log"]["harm"]
    assert table["refuses"]["corpus / start / all"]["abstained"] == 1.0


def test_harm_needs_both_size_and_certainty() -> None:
    clusters = [f"c{i % 20}" for i in range(400)]
    theirs = np.ones(400)

    def change(ours: Any) -> dict[str, Any]:
        return paired(ours, theirs, clusters, 200)

    assert change(theirs * 1.5)["ci95"][0] == pytest.approx(0.5)
    noisy = change(theirs + np.array([(-1.0) ** (i % 20) for i in range(400)]))
    assert noisy["ci95"][0] < 0 < noisy["ci95"][1]
    assert "ci95" not in paired(theirs, theirs, ["one"] * 400, 200)


def test_spread_measures_how_related_sessions_are() -> None:
    rng = np.random.default_rng(0)
    groups = [f"g{i // 20}" for i in range(4000)]
    own = np.repeat(rng.normal(size=200), 20)
    for shared in (0.0, 0.5, 0.9):
        values = np.sqrt(shared) * own + np.sqrt(1 - shared) * rng.normal(size=4000)
        assert intraclass_correlation(values, groups) == pytest.approx(shared, abs=0.06)
    assert intraclass_correlation(values, ["one"] * 4000) is None
    train, cutoff = training_part(corpus())
    rows = spread(inner_split(train, cutoff))
    assert rows and all(0 <= r["recent"]["in_p10_p90"] <= 1 for r in rows)
