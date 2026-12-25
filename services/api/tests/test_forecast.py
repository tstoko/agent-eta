"""GET /v1/tasks/{id}/forecast and GET /v1/metrics/calibration against a real database."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

import pytest
from alembic import command
from conftest import T0, ev, make_client
from eta_api.cli import rebuild_task_timing
from eta_api.db import Database
from eta_api.deps import get_now
from eta_api.models import (
    DatasetRecord,
    DataSourceRow,
    ImportBatch,
    Prediction,
    Task,
)
from eta_predictor import PREDICTOR_VERSION
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, text, update
from sqlalchemy.exc import DBAPIError

Headers = dict[str, str]
MakeWs = Callable[[str], Headers]
DAY = 86_400.0


class Clock:
    """Server time as seconds after T0; the live task starts one day after its history."""

    def __init__(self) -> None:
        self.at = DAY

    def __call__(self) -> datetime:
        return T0 + timedelta(seconds=self.at)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def api(db: Database, clock: Clock) -> Iterator[TestClient]:
    with make_client(db) as c:
        app = c.app
        assert isinstance(app, FastAPI)
        app.dependency_overrides[get_now] = clock
        yield c


def post(c: TestClient, h: Headers, events: list[dict[str, Any]]) -> None:
    r = c.post("/v1/events", json={"events": events}, headers=h)
    assert r.status_code == 200, r.text


KIND = {"task_type": "agent_run", "task_category": "research", "model_id": "m1", "provider": "p1"}


def history(
    n: int,
    seconds: Callable[[int], float],
    prefix: str = "h",
    end: str = "task_completed",
    **kw: Any,
) -> list[dict[str, Any]]:
    out = []
    for i in range(n):
        where = {"task_id": f"{prefix}{i}", "run_id": f"run_{prefix}{i}", **KIND, **kw}
        out.append(ev("task_started", at=60.0 * i, **where))
        if end:
            out.append(ev(end, at=60.0 * i + seconds(i), **where))
    return out


def start(at: float = DAY, task_id: str = "live", **kw: Any) -> dict[str, Any]:
    where = {"task_id": task_id, "run_id": f"run_{task_id}", **KIND, **kw}
    return ev("task_started", at=at, **where)


def get(c: TestClient, h: Headers, task: str = "live", q: str = "0.5,0.8,0.9") -> dict[str, Any]:
    r = c.get(f"/v1/tasks/{task}/forecast", params={"quantiles": q}, headers=h)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def ramp(i: int) -> float:
    return 100.0 + 10 * i


# --- forecasts ----------------------------------------------------------------------------------


def test_running_task_gets_ordered_future_quantiles(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start()])
    clock.at = DAY + 30
    f = get(api, h)
    r = f["remaining_seconds"]
    assert 0 < r["p50"] < r["p80"] < r["p90"]
    assert (f["target_id"], f["target_type"], f["status"]) == ("live", "agent_run", "running")
    assert (f["reason"], f["method"], f["source_type"]) == (
        None,
        "similarity_survival_v1",
        "sdk_instrumented",
    )
    assert f["elapsed_active_seconds"] == 30
    assert f["effective_sample_size"] == pytest.approx(20, rel=0.01)
    assert f["cohort"]["level"] == "exact_model" and f["cohort"]["n_completed"] == 20
    assert f["history_scope"] == "workspace"
    as_of = datetime.fromisoformat(f["as_of"])
    assert as_of == clock()
    finish = {k: datetime.fromisoformat(v) for k, v in f["predicted_finish_at"].items()}
    assert as_of < finish["p50"] < finish["p80"] < finish["p90"]
    assert (finish["p50"] - as_of).total_seconds() == pytest.approx(r["p50"], abs=1e-3)


def test_forecast_is_conditional_not_median_minus_elapsed(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    # 12 quick runs of ~10 s and 12 slow ones of ~1000 s.
    post(api, h, [*history(24, lambda i: 10 + i if i < 12 else 1000 + i), start()])
    clock.at = DAY + 100
    f = get(api, h)
    assert 880 < f["remaining_seconds"]["p50"] < 930


def test_insufficient_history_is_an_explicit_null(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(3, ramp), start()])
    f = get(api, h)
    assert f["remaining_seconds"] == {"p50": None, "p80": None, "p90": None}
    assert f["predicted_finish_at"] == {"p50": None, "p80": None, "p90": None}
    assert f["reason"] == "insufficient_history"
    assert f["reason_detail"] == "effective_sample_size_below_minimum"
    assert f["confidence_label"] == "none"


def test_outliving_history_abstains_instead_of_going_negative(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start()])
    clock.at = DAY + 5000
    f = get(api, h)
    assert f["remaining_seconds"]["p50"] is None
    assert f["reason_detail"] == "elapsed_exceeds_supported_history"


def test_unknown_model_and_missing_task_type(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start(model_id=None, provider=None)])
    assert get(api, h)["remaining_seconds"]["p50"] is not None
    post(api, h, [start(task_id="untyped", task_type=None)])
    f = get(api, h, "untyped")
    assert (f["reason"], f["reason_detail"]) == ("unknown", "target_type_unknown")


def test_only_completed_tasks_are_success_durations(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    clock.at = 5 * DAY  # tasks left open days ago are stale, not still running
    post(
        api,
        h,
        [
            *history(10, lambda i: 1.0, "f", "task_failed"),
            *history(10, lambda i: 1.0, "c", "task_cancelled"),
            *history(10, lambda i: 1.0, "o", ""),
            start(at=clock.at),
        ],
    )
    f = get(api, h)
    assert (f["reason"], f["reason_detail"]) == ("insufficient_history", "no_completed_history")
    post(api, h, history(10, lambda i: 500.0 + i, "ok"))
    f = get(api, h, q="0.2,0.5")
    assert (f["cohort"]["n_completed"], f["cohort"]["n_stopped"]) == (10, 20)
    assert f["cohort"]["n_unfinished"] == 0
    assert f["remaining_seconds"]["p20"] > 440


def test_tasks_still_running_lengthen_the_forecast(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start()])
    before = get(api, h)["remaining_seconds"]["p50"]
    post(api, h, [start(at=DAY - 250, task_id=f"open{i}") for i in range(8)])
    assert get(api, h)["remaining_seconds"]["p50"] > before


def test_source_types_and_target_types_stay_separate(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(api, h, history(20, ramp, "b", source_type="browser_observed"))
    post(api, h, history(20, ramp, "t", task_type="tool_call"))
    post(api, h, [start()])
    assert get(api, h)["reason_detail"] == "no_comparable_history"


def test_tool_calls_use_the_tool_name_as_category(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    kind = {"task_type": "tool_call", "task_category": None, "model_id": None, "provider": None}
    fast, slow = {"tool_name": "read"}, {"tool_name": "bash"}
    post(api, h, history(15, lambda i: 1 + i / 10, "r", attributes=fast, **kind))
    post(api, h, history(15, lambda i: 900.0 + i, "s", attributes=slow, **kind))
    post(api, h, [start(attributes=fast, **kind)])
    f = get(api, h)
    assert f["cohort"]["level"] == "task_category" and f["remaining_seconds"]["p50"] < 5


def test_history_that_finished_after_the_forecast_time_is_not_used(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start(at=50)])
    clock.at = 60.0  # nothing in history had completed yet
    f = get(api, h)
    assert f["remaining_seconds"]["p50"] is None and f["reason"] == "insufficient_history"


def test_waiting_time_is_not_presented_as_remaining_time(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    where = {"task_id": "live", "run_id": "run_live", **KIND}
    post(api, h, [*history(20, ramp), start(), ev("task_waiting", at=DAY + 20, **where)])
    clock.at = DAY + 5000
    f = get(api, h)
    assert f["elapsed_active_seconds"] == 20 and f["waiting_seconds"] == 4980
    assert f["remaining_seconds"]["p50"] is None
    assert (f["reason"], f["reason_detail"]) == ("unknown", "waiting_time_unknown")
    assert f["active_remaining_seconds"]["p50"] > 0
    post(api, h, [ev("task_started", at=DAY + 5000, **where)])
    clock.at = DAY + 5010
    f = get(api, h)
    assert f["elapsed_active_seconds"] == 30 and f["remaining_seconds"]["p50"] > 0


def test_queued_task_reports_runtime_but_no_finish_time(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    queued = ev("task_queued", task_id="live", run_id="run_live", at=DAY, **KIND)
    post(api, h, [*history(20, ramp), queued])
    f = get(api, h)
    assert (f["status"], f["reason_detail"]) == ("pending", "start_time_unknown")
    assert f["remaining_seconds"]["p50"] is None
    assert 150 < f["active_remaining_seconds"]["p50"] < 250


def test_running_without_observed_start_is_unknown(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    progress = ev("task_progress", task_id="live", run_id="run_live", at=DAY, **KIND)
    post(api, h, [*history(20, ramp), progress])
    f = get(api, h)
    assert (f["status"], f["reason"], f["reason_detail"]) == (
        "running",
        "unknown",
        "elapsed_unknown",
    )
    assert f["active_remaining_seconds"]["p50"] is None


def test_client_clock_ahead_never_gives_negative_elapsed(
    api: TestClient, workspace: MakeWs
) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start(at=DAY + 45)])
    f = get(api, h)
    assert f["elapsed_active_seconds"] == 0 and f["remaining_seconds"]["p50"] > 0
    assert any("clock" in a for a in f["assumptions"])


def test_finished_task_returns_the_outcome_and_no_new_prediction(
    api: TestClient, workspace: MakeWs, db: Database
) -> None:
    h = workspace("wk_a")
    post(api, h, history(20, ramp))
    f = get(api, h, "h3")
    assert (f["status"], f["reason"], f["prediction_id"]) == ("completed", "finished", None)
    assert f["actual_finished_at"] is not None and f["remaining_seconds"]["p50"] is None
    with db.sessionmaker() as s:
        assert s.scalar(select(func.count()).select_from(Prediction)) == 0


@pytest.mark.parametrize(
    "bad", ["", "0", "1", "abc", "0.5,nan", "0.5,-0.1", ",".join(["0.5"] * 21)]
)
def test_malformed_quantiles_are_rejected(api: TestClient, workspace: MakeWs, bad: str) -> None:
    h = workspace("wk_a")
    post(api, h, [start()])
    r = api.get("/v1/tasks/live/forecast", params={"quantiles": bad}, headers=h)
    assert r.status_code == 400


def test_repeated_forecasts_are_identical(api: TestClient, workspace: MakeWs, clock: Clock) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start()])
    clock.at = DAY + 33
    a, b = get(api, h), get(api, h)
    assert a.pop("prediction_id") != b.pop("prediction_id")
    assert a == b


# --- tenancy, public data -----------------------------------------------------------------------


def test_forecasts_never_use_or_reveal_another_workspace(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    a, b = workspace("wk_a"), workspace("wk_b")
    post(api, a, [*history(20, ramp), start()])
    post(api, b, [start()])
    clock.at = DAY + 10
    assert get(api, a)["remaining_seconds"]["p50"] is not None
    f = get(api, b)
    assert f["reason_detail"] == "no_comparable_history" and f["cohort"]["n_completed"] == 0
    assert api.get("/v1/tasks/h1/forecast", headers=b).status_code == 404
    assert api.get("/v1/tasks/live/forecast").status_code == 401


def test_public_dataset_history_never_enters_a_live_forecast(
    api: TestClient, workspace: MakeWs, db: Database
) -> None:
    h = workspace("wk_a")
    with db.sessionmaker() as s:
        s.merge(
            DataSourceRow(
                source_id="pub",
                title="t",
                licence="CC-BY-4.0",
                rights_status="approved",
                rights_digest="0" * 64,
                catalogue_version=1,
                entry={},
            )
        )
        s.flush()
        s.merge(
            ImportBatch(
                batch_id="b" * 64,
                source_id="pub",
                artifact_id="a",
                source_revision="r",
                input_sha256="0" * 64,
                upstream_sha256="0" * 64,
                input_kind="fixture",
                parser_id="p",
                parser_version="1",
                rights_digest="0" * 64,
            )
        )
        s.flush()
        for i in range(50):
            s.merge(
                DatasetRecord(
                    record_id=f"{i:064d}",
                    source_id="pub",
                    source_revision="r",
                    import_batch_id="b" * 64,
                    transform_version="1",
                    schema_version="history-1.0",
                    record_key=f"k{i}",
                    group_key="g",
                    target_type="agent_run",
                    time_semantics="x",
                    reference_time=T0,
                    duration_seconds=100.0,
                    timestamp_quality="iso_ms",
                    outcome="success",
                    completion_verification="confirmed",
                    task_category="research",
                    model_id="m1",
                    provider="p1",
                )
            )
        s.commit()
    try:
        post(api, h, [start()])
        assert get(api, h)["reason_detail"] == "no_comparable_history"
    finally:
        with db.engine.begin() as conn:
            for t in ("dataset_records", "import_batches", "data_sources"):
                conn.execute(text(f"DELETE FROM {t}"))


def test_fallback_cohorts_are_named_in_the_assumptions(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(api, h, history(20, ramp, attributes={"input_tokens": 500}))
    post(api, h, [start(task_id="cat", task_category="never-seen")])
    new_model = {"model_id": "m9", "provider": "p9", "attributes": {"input_tokens": 500}}
    post(api, h, [start(task_id="mod", **new_model), start()])
    other_category, other_model, plain = (get(api, h, t) for t in ("cat", "mod", "live"))
    assert other_category["cohort"]["level"] == "target_type"
    assert any("other task categories" in a for a in other_category["assumptions"])
    assert other_model["cohort"]["level"] == "nearest_model"
    assert any("other models" in a for a in other_model["assumptions"])
    assert not any("other" in a for a in plain["assumptions"])


def test_concurrent_forecasts_all_succeed(api: TestClient, workspace: MakeWs, db: Database) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(20, ramp), start()])
    with ThreadPoolExecutor(16) as pool:
        bodies = list(pool.map(lambda _: get(api, h), range(48)))
    assert len({b["prediction_id"] for b in bodies}) == 48
    assert len({b["remaining_seconds"]["p50"] for b in bodies}) == 1


# --- snapshots ----------------------------------------------------------------------------------


def test_every_forecast_is_stored_with_its_evidence(
    api: TestClient, workspace: MakeWs, db: Database, clock: Clock
) -> None:
    h = workspace("wk_a")
    post(
        api,
        h,
        [
            *history(20, ramp),
            start(attributes={"input_tokens": 77}),
            start(task_id="odd", task_type="user_defined"),
        ],
    )
    clock.at = DAY + 30
    f, g = get(api, h), get(api, h, "odd")
    with db.sessionmaker() as s:
        p = s.get(Prediction, f["prediction_id"])
        assert p is not None
        assert (p.workspace_id, p.task_id, p.attempt, p.status) == ("wk_a", "live", 1, "running")
        assert p.generated_at == clock() and p.elapsed_active_seconds == 30
        assert p.remaining_seconds["p50"] == pytest.approx(f["remaining_seconds"]["p50"])
        assert set(p.remaining_seconds) >= {"p10", "p20", "p50", "p80", "p90"}
        assert p.features["numeric"] == {"input_tokens": 77}
        assert p.cohort["level"] == "exact_model" and p.cohort["levels"][0]["n_completed"] == 20
        assert (p.method, p.predictor_version) == ("similarity_survival_v1", PREDICTOR_VERSION)
        assert p.config["min_effective_sample_size"] == 5
        refused = s.get(Prediction, g["prediction_id"])
        assert refused is not None and refused.reason == "insufficient_history"
        assert refused.remaining_seconds["p50"] is None


def test_a_runs_own_earlier_tasks_are_the_closest_history(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    slow_run = history(10, lambda i: 300.0 + i, prefix="s", run_id="run_slow")
    post(
        api,
        h,
        [
            *history(20, lambda i: 60.0 + i),
            *slow_run,
            start(task_id="in_slow_run", run_id="run_slow"),
            start(task_id="in_new_run", run_id="run_new"),
        ],
    )
    clock.at = DAY + 1
    same, new = get(api, h, "in_slow_run"), get(api, h, "in_new_run")
    assert same["cohort"]["level"] == "same_group"
    assert new["cohort"]["level"] == "exact_model"
    assert same["remaining_seconds"]["p50"] > new["remaining_seconds"]["p50"] + 60
    # 30 executions, but only 21 separate runs: said, because rows of one run are related.
    assert same["cohort"]["n_groups"] == new["cohort"]["n_groups"] == 21
    assert "30 comparable completed tasks from 21 runs" in new["confidence_reason"]


def test_earlier_tasks_of_the_same_workflow_count_more(
    api: TestClient, workspace: MakeWs, db: Database
) -> None:
    h = workspace("wk_a")
    post(
        api,
        h,
        [
            *history(20, lambda i: 60.0 + i, prefix="q", workflow_id="wf_quick"),
            *history(20, lambda i: 600.0 + i, prefix="s", workflow_id="wf_slow"),
            start(task_id="in_quick", workflow_id="wf_quick"),
            start(task_id="in_slow", workflow_id="wf_slow"),
            start(task_id="in_none", workflow_id=None),
        ],
    )
    quick, slow, none = (get(api, h, t) for t in ("in_quick", "in_slow", "in_none"))
    assert quick["remaining_seconds"]["p50"] < 100
    assert slow["remaining_seconds"]["p50"] > 550
    # The others still count: a workflow is a hint, not a wall.
    assert slow["cohort"]["n_groups"] == 40
    with db.sessionmaker() as s:
        p = s.get(Prediction, slow["prediction_id"])
        unknown = s.get(Prediction, none["prediction_id"])
        assert p is not None and p.features["categorical"]["workflow"] == "wf_slow"
        assert unknown is not None and "workflow" not in unknown.features["categorical"]


def test_snapshots_are_immutable(api: TestClient, workspace: MakeWs, db: Database) -> None:
    h = workspace("wk_a")
    post(api, h, [start()])
    get(api, h)
    with db.sessionmaker() as s, pytest.raises(DBAPIError, match="immutable"):
        s.execute(update(Prediction).values(reason=None))


# --- calibration --------------------------------------------------------------------------------


def calibration(c: TestClient, h: Headers, **params: Any) -> dict[str, Any]:
    r = c.get("/v1/metrics/calibration", params=params, headers=h)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def test_calibration_compares_predictions_with_realised_outcomes(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h, other = workspace("wk_a"), workspace("wk_b")
    post(api, h, [*history(20, ramp), start()])
    clock.at = DAY + 30
    p50 = get(api, h)["remaining_seconds"]["p50"]
    clock.at = DAY + 60
    get(api, h)  # a second look at the same task must not count twice
    c = calibration(api, h)["target_types"]["agent_run"]
    assert (c["n_forecasts"], c["n_scored"], c["excluded"]["still_open"]) == (2, 0, 1)
    assert c["metrics"] is None

    where = {"task_id": "live", "run_id": "run_live", **KIND}
    post(api, h, [ev("task_completed", at=DAY + 230, **where)])
    c = calibration(api, h)["target_types"]["agent_run"]
    assert c["n_scored"] == 1
    assert c["metrics"]["mae_seconds"] == pytest.approx(abs(200 - p50))
    assert c["metrics"]["mean_bias_seconds"] == pytest.approx(p50 - 200)
    assert c["segments"]["model_id"]["m1"]["n"] == 1
    assert calibration(api, h, selection="all")["target_types"]["agent_run"]["n_scored"] == 2
    assert calibration(api, other)["target_types"] == {}
    assert api.get("/v1/metrics/calibration").status_code == 401


def test_calibration_excludes_failures_retries_and_late_forecasts(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    names = ("bad", "again", "late")
    post(api, h, [*history(20, ramp), *(start(task_id=n) for n in names)])
    clock.at = DAY + 30
    for n in names:
        get(api, h, n)

    def end(kind: str, n: str, at: float) -> dict[str, Any]:
        return ev(kind, task_id=n, run_id=f"run_{n}", at=DAY + at, **KIND)

    post(
        api,
        h,
        [
            end("task_failed", "bad", 40),
            end("task_failed", "again", 40),
            end("task_retrying", "again", 41),
            end("task_completed", "late", 10),  # finished before the forecast was made
        ],
    )
    c = calibration(api, h)["target_types"]["agent_run"]
    assert c["n_scored"] == 0
    assert c["excluded"] == {
        "still_open": 0,
        "not_successful": 1,
        "superseded_by_retry": 1,
        "generated_after_finish": 1,
    }


def test_calibration_reports_abstention(api: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(api, h, [start()])
    get(api, h)
    c = calibration(api, h)["target_types"]["agent_run"]
    assert (c["n_forecasts"], c["abstention_rate"], c["metrics"]) == (1, 1.0, None)


def test_medium_confidence_needs_measured_coverage(
    api: TestClient, workspace: MakeWs, clock: Clock
) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(60, lambda i: 100.0 + (i * 37) % 60), start()])
    clock.at = DAY + 1
    assert get(api, h)["confidence_label"] == "limited_history"
    # 40 forecast tasks whose durations follow the same spread.
    for i in range(40):
        clock.at = DAY + 1000 * (i + 1)
        post(api, h, [start(at=clock.at, task_id=f"t{i}")])
        clock.at += 1
        get(api, h, f"t{i}")
        where = {"task_id": f"t{i}", "run_id": f"run_t{i}", **KIND}
        done = clock.at + 99 + (i * 37) % 60
        post(api, h, [ev("task_completed", at=done, **where)])
    clock.at = DAY + 50_000
    post(api, h, [start(at=clock.at, task_id="next")])
    f = get(api, h, "next")
    assert f["confidence_label"] == "medium", f["confidence_reason"]
    assert "40" in f["confidence_reason"]


# --- migration ----------------------------------------------------------------------------------


def test_migration_0003_down_and_up(alembic_cfg: Any, db: Database) -> None:
    command.downgrade(alembic_cfg, "0002")
    names = inspect(db.engine).get_table_names()
    columns = {c["name"] for c in inspect(db.engine).get_columns("tasks")}
    command.upgrade(alembic_cfg, "head")
    assert "predictions" not in names and "active_seconds" not in columns
    assert "predictions" in inspect(db.engine).get_table_names()
    assert "active_seconds" in {c["name"] for c in inspect(db.engine).get_columns("tasks")}


def test_timing_of_tasks_stored_before_0003_is_rebuilt(
    api: TestClient, workspace: MakeWs, db: Database
) -> None:
    h = workspace("wk_a")
    post(api, h, [*history(8, ramp), start()])
    with db.sessionmaker() as s:
        s.execute(update(Task).values(active_seconds=None, timing_version=None))
        s.commit()
    assert get(api, h)["remaining_seconds"]["p50"] is None
    with db.sessionmaker() as s:
        assert rebuild_task_timing(s) == 9
        assert rebuild_task_timing(s) == 0
    assert get(api, h)["remaining_seconds"]["p50"] is not None
