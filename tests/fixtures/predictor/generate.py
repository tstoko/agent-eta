"""Regenerate golden.json from the inputs below.

    PYTHONPATH=packages/predictor/src uv run --no-sync python tests/fixtures/predictor/generate.py

All histories are synthetic. Expected values come from the Python engine; the test-suite checks
them against an independent reference implementation (packages/predictor/tests/reference.py).
"""

from __future__ import annotations

import json
import math
import random
import sys
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from eta_predictor import METHOD, PREDICTOR_VERSION, PredictorConfig

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages/predictor/tests"))

NOW = datetime(2026, 6, 1, 12, tzinfo=UTC)
QUANTILES = [0.1, 0.2, 0.5, 0.8, 0.9]


def when(**ago: float) -> str:
    return (NOW - timedelta(**ago)).isoformat().replace("+00:00", "Z")


def row(i: int, seconds: float, **kw: Any) -> dict[str, Any]:
    return {
        "observation_id": f"o{i:03d}",
        "target_type": "agent_run",
        "duration_seconds": seconds,
        "outcome": "completed",
        "available_at": when(minutes=i + 1),
        "stratum": "sdk_instrumented",
        "task_category": "research",
        "provider": "acme",
        "model_id": "alpha-1",
        "numeric": {},
        "categorical": {},
        "group": None,
        **kw,
    }


def case(
    name: str,
    description: str,
    history: list[dict[str, Any]],
    *,
    config: dict[str, Any] | None = None,
    quantiles: list[float] | None = None,
    **context: Any,
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "config": asdict(PredictorConfig(**(config or {}))),
        "context": {
            "target_type": "agent_run",
            "as_of": when(),
            "elapsed_active_seconds": 0.0,
            "stratum": "sdk_instrumented",
            "task_category": "research",
            "provider": "acme",
            "model_id": "alpha-1",
            "numeric": {},
            "categorical": {},
            "exclude_id": None,
            "group": None,
            **context,
        },
        "quantiles": quantiles or QUANTILES,
        "history": history,
    }


def ramp(n: int, start: float = 10, step: float = 5, first: int = 0, **kw: Any) -> list[Any]:
    return [row(first + i, start + step * i, **kw) for i in range(n)]


def varied(seed: int, n: int) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    return [
        row(
            i,
            round(math.exp(rng.gauss(3, 1)), 3),
            outcome=rng.choice(["completed"] * 6 + ["stopped", "open"]),
            available_at=when(hours=round(rng.expovariate(1 / 400), 2)),
            task_category=rng.choice([None, "research", "code"]),
            provider=rng.choice([None, "acme", "other"]),
            model_id=rng.choice([None, "alpha-1", "beta", "gamma"]),
            numeric={"input_tokens": rng.randint(10, 200_000)} if rng.random() < 0.7 else {},
            categorical={"harness": rng.choice(["x", "y"])} if rng.random() < 0.5 else {},
            group=rng.choice([None, "s1", "s2", "s3"]),
        )
        for i in range(n)
    ]


def cases() -> list[dict[str, Any]]:
    other = {"stratum": "browser_observed"}
    flat = {"relative_floor": 0.0, "small_sample_floor": 0.0, "recency_half_life_days": 1e12}
    tokens = {"input_tokens": 1000}
    two_models = [
        *ramp(8, 10, 1, model_id="small", provider="p1", numeric={"input_tokens": 900}),
        *ramp(8, 300, 10, 20, model_id="big", provider="p2", numeric={"input_tokens": 90_000}),
    ]
    session = ramp(8, 10, 1, group="run-1") + ramp(60, 100, 2, 20, group="run-0")
    return [
        case(
            "equal_weights_hand_computed",
            "Nine equal observations 10..90 sit at positions k/10; P95 is beyond their support.",
            ramp(9, 10, 10),
            config=flat,
            quantiles=[0.2, 0.5, 0.8, 0.9, 0.95],
        ),
        case("fresh_task", "Recency weights, floors and nested cohorts.", ramp(12)),
        case(
            "running_task_conditional",
            "Conditional on T > 32: not the unconditional median minus 32.",
            ramp(20),
            elapsed_active_seconds=32.0,
        ),
        case(
            "elapsed_equals_an_observation",
            "Survival is strict: durations equal to elapsed are excluded.",
            ramp(20),
            elapsed_active_seconds=30.0,
        ),
        case(
            "censored_history",
            "Executions still running move probability later.",
            ramp(12) + ramp(5, 22, 6, 20, outcome="open"),
        ),
        case(
            "failures_do_not_shift_durations",
            "Failed/cancelled executions ended: they neither count as durations nor as open.",
            ramp(12) + ramp(8, 22, 60, 20, outcome="stopped"),
        ),
        case(
            "failures_next_to_open_executions",
            "Competing ends and censoring together.",
            ramp(12) + ramp(5, 21, 7, 20, outcome="stopped") + ramp(5, 24, 9, 30, outcome="open"),
            elapsed_active_seconds=18.0,
        ),
        case(
            "unresolved_tail",
            "The longest executions never finished: upper quantiles are null.",
            ramp(12, 10, 2) + ramp(5, 100, 1, 20, outcome="open"),
        ),
        case(
            "event_before_censoring_ties",
            "At equal durations completions precede censorings.",
            ramp(8, 40, 0) + ramp(4, 40, 0, 10, outcome="open") + ramp(6, 60, 5, 20),
        ),
        case(
            "identical_durations_get_a_floor",
            "Uncertainty floor for degenerate history.",
            ramp(30, 60, 0),
        ),
        case(
            "floor_near_the_end",
            "The upper floor scales with total duration, not with the remaining second.",
            ramp(30, 60, 0),
            elapsed_active_seconds=59.0,
        ),
        case(
            "sparse_model_shrinks",
            "Six exact-model runs are pooled with broader history.",
            ramp(6, 10, 1) + ramp(30, 100, 2, 10, model_id="beta"),
        ),
        case(
            "known_model_wrong_provider",
            "Same model name from a different known provider is not an exact match.",
            ramp(10, 10, 1, provider="other") + ramp(10, 100, 2, 20, model_id="beta"),
        ),
        case(
            "unknown_provider_model",
            "Model known, provider unknown on both sides.",
            ramp(12, provider=None),
            provider=None,
        ),
        case(
            "unseen_model_nearest_by_tokens",
            "Neighbour chosen by measured workload.",
            two_models,
            config={"nearest_models": 1},
            model_id="new",
            provider="p9",
            numeric=tokens,
        ),
        case(
            "new_model_nearest_by_own_speed",
            "Five own runs are enough to compare measured speed.",
            [*two_models, *ramp(5, 280, 5, 50, model_id="new", provider="p9")],
            config={"nearest_models": 1, "min_effective_sample_size": 6.0},
            model_id="new",
            provider="p9",
        ),
        case(
            "unseen_model_without_measurements",
            "No shared measurement: fall back to the task category.",
            ramp(12),
            model_id="new",
            provider="p9",
        ),
        case(
            "unseen_model_nearest_while_running",
            "The limit on neighbours without a measured speed also holds after conditioning.",
            two_models,
            config={"nearest_models": 1},
            model_id="new",
            provider="p9",
            numeric=tokens,
            elapsed_active_seconds=12.5,
        ),
        case(
            "same_group_leads",
            "Eight earlier executions of the same run outweigh sixty slower ones.",
            session,
            group="run-1",
        ),
        case(
            "same_group_other_category",
            "The run's executions of another category do not count as its own cohort.",
            ramp(8, 10, 1, group="run-1", task_category="code") + ramp(20, 100, 2, 20),
            group="run-1",
        ),
        case(
            "new_group",
            "A run without earlier executions changes nothing.",
            session,
            group="run-2",
        ),
        case(
            "unknown_group_is_no_group",
            "Rows without a group are not the group of a task without one.",
            session,
        ),
        case(
            "group_partly_outlived",
            "Two of the run's eight executions lasted longer: they count as two, not as eight.",
            session,
            group="run-1",
            elapsed_active_seconds=15.5,
        ),
        case(
            "group_outlived",
            "Nothing in the run lasted this long: the broader cohorts decide.",
            session,
            group="run-1",
            elapsed_active_seconds=40.0,
        ),
        case(
            "group_with_open_executions_while_running",
            "The unresolved tail of a cohort is conditioned with it.",
            session + ramp(3, 30, 1, 90, group="run-1", outcome="open"),
            group="run-1",
            elapsed_active_seconds=13.5,
        ),
        case(
            "unseen_category",
            "Only the target-type cohort remains.",
            ramp(12),
            task_category="never-seen",
        ),
        case(
            "unknown_category_spans_all",
            "Unknown category: cohorts are not restricted by category.",
            ramp(8) + ramp(8, 100, 5, 20, task_category="code"),
            task_category=None,
        ),
        case(
            "unknown_everything_optional",
            "Nulls never match nulls.",
            ramp(12, model_id=None, provider=None, task_category=None),
            model_id=None,
            provider=None,
            task_category=None,
        ),
        case(
            "similar_input_size",
            "Kernel on log input size; missing sizes are maximally distant.",
            ramp(10, 10, 1, numeric={"input_tokens": 1100})
            + ramp(10, 100, 5, 20, numeric={"input_tokens": 64_000})
            + ramp(5, 400, 5, 40),
            numeric=tokens,
        ),
        case(
            "categorical_feature",
            "Extra categorical features down-weight mismatches.",
            ramp(10, categorical={"tool_name": "read"})
            + ramp(10, 200, 5, 20, categorical={"tool_name": "bash"}),
            categorical={"tool_name": "read"},
        ),
        case(
            "old_history_fades",
            "Thirty-day half-life.",
            ramp(10) + ramp(10, 200, 5, 20, available_at=when(days=120)),
        ),
        case(
            "cohort_cap",
            "Only the most recent observations are used.",
            ramp(30),
            config={"max_cohort_size": 10},
        ),
        case(
            "future_history_is_invisible",
            "available_at after as_of is ignored.",
            ramp(10) + ramp(10, 900, 5, 20, available_at=when(seconds=-1)),
        ),
        case(
            "self_is_excluded",
            "The task's own row never predicts itself.",
            ramp(10),
            exclude_id="o009",
        ),
        case(
            "strata_pooled_when_asked",
            "The global level is opt-in.",
            ramp(12, **other),
            config={"pool_strata": True},
        ),
        case("strata_separate_by_default", "Other source types do not count.", ramp(12, **other)),
        case(
            "target_types_never_mix",
            "Model calls cannot predict agent runs.",
            ramp(20, target_type="model_call"),
        ),
        case("empty_history", "Nothing to compare with.", []),
        case(
            "only_censored",
            "No verified completion.",
            ramp(10, outcome="open") + ramp(10, first=20, outcome="stopped"),
        ),
        case("four_runs", "Below the minimum effective sample size.", ramp(4)),
        case(
            "elapsed_beyond_history",
            "Fewer than five completions outlasted this task.",
            ramp(20),
            elapsed_active_seconds=95.0,
        ),
        case(
            "median_unresolved",
            "Most comparable executions never finished.",
            ramp(8) + ramp(40, 1000, 1, 20, outcome="open"),
        ),
        case("unknown_target_type", "No target type.", ramp(20), target_type=None),
        case("unknown_elapsed", "Start not observed.", ramp(20), elapsed_active_seconds=None),
        case(
            "mixed_random_fresh",
            "Everything at once.",
            varied(1, 90),
            numeric=tokens,
            categorical={"harness": "x"},
        ),
        case(
            "mixed_random_grouped",
            "Everything at once, with earlier executions of the same run.",
            varied(3, 90),
            numeric=tokens,
            categorical={"harness": "x"},
            group="s1",
        ),
        case(
            "mixed_random_running",
            "Everything at once, conditional.",
            varied(2, 90),
            numeric=tokens,
            group="s2",
            categorical={"harness": "y"},
            elapsed_active_seconds=9.5,
        ),
    ]


def main() -> None:
    from test_golden import engine_forecast  # shares the JSON -> engine mapping with the tests

    out = [{**c, "expected": engine_forecast(c)} for c in cases()]
    document = {
        "format_version": 1,
        "method": METHOD,
        "predictor_version": PREDICTOR_VERSION,
        "note": "Synthetic inputs. 'remaining' maps quantile -> active seconds left; null means "
        "outside supported history. Compare numbers with relative tolerance 1e-9.",
        "cases": out,
    }
    target = Path(__file__).with_name("golden.json")
    head = {k: v for k, v in document.items() if k != "cases"}
    lines = ",\n".join("  " + json.dumps(c, separators=(",", ":")) for c in out)
    target.write_text(json.dumps(head, indent=1)[:-2] + ',\n "cases": [\n' + lines + "\n ]\n}\n")
    print(f"{len(out)} cases -> {target}")


if __name__ == "__main__":
    main()
