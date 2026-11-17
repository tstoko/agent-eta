from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from alembic import command
from conftest import T0, ev, make_client
from eta_api.db import Database
from eta_api.models import Event, Task
from fastapi.testclient import TestClient
from sqlalchemy import func, select

Headers = dict[str, str]
MakeWs = Callable[[str], Headers]


def post(client: TestClient, headers: Headers, events: list[dict[str, Any]]) -> Any:
    return client.post("/v1/events", json={"events": events}, headers=headers)


def count_events(db: Database) -> int:
    with db.sessionmaker() as s:
        return s.scalar(select(func.count()).select_from(Event)) or 0


# --- health -------------------------------------------------------------------------------


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/readyz").json() == {"status": "ready"}


def test_openapi_exposes_v1_routes(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for p in ("/v1/events", "/v1/runs", "/v1/runs/{run_id}", "/v1/tasks/{task_id}"):
        assert p in paths


# --- auth & tenancy -------------------------------------------------------------------------


def test_missing_and_invalid_auth(client: TestClient) -> None:
    assert post(client, {}, [ev("task_started")]).status_code == 401
    bad = {"Authorization": "Bearer eta_not_a_real_key"}
    assert post(client, bad, [ev("task_started")]).status_code == 401
    assert client.get("/v1/runs", headers=bad).status_code == 401


def test_no_cross_tenant_reads(client: TestClient, workspace: MakeWs) -> None:
    a, b = workspace("wk_a"), workspace("wk_b")
    assert post(client, a, [ev("task_started", event_id="shared_evt")]).status_code == 200
    # Same event_id in another workspace is a different event, not a duplicate.
    r = post(
        client, b, [ev("task_started", event_id="shared_evt", run_id="run_b", task_id="task_b")]
    )
    assert r.json()["accepted"] == 1

    assert client.get("/v1/runs/run_01", headers=a).status_code == 200
    assert client.get("/v1/runs/run_01", headers=b).status_code == 404
    assert client.get("/v1/tasks/task_A", headers=b).status_code == 404
    assert client.get("/v1/runs/run_01/events", headers=b).status_code == 404
    assert [r["run_id"] for r in client.get("/v1/runs", headers=b).json()["items"]] == ["run_b"]


def test_client_workspace_id_is_not_authority(client: TestClient, workspace: MakeWs) -> None:
    a = workspace("wk_a")
    workspace("wk_b")
    r = post(client, a, [ev("task_started", workspace_id="wk_b")])
    assert r.status_code == 403
    r = post(client, a, [ev("task_started", workspace_id="wk_a")])
    assert r.status_code == 200 and r.json()["workspace_id"] == "wk_a"


def test_local_mode_is_loopback_only(db: Database) -> None:
    with make_client(db, auth_mode="local", host="127.0.0.1") as c:
        r = post(c, {}, [ev("task_started")])
        assert r.status_code == 200 and r.json()["workspace_id"] == "wk_local"
    with make_client(db, auth_mode="local", host="10.0.0.8") as c:
        assert post(c, {}, [ev("task_started")]).status_code == 403


# --- ingestion ------------------------------------------------------------------------------


def test_ingest_1000_events(client: TestClient, workspace: MakeWs, db: Database) -> None:
    h = workspace("wk_a")
    batch = []
    for i in range(250):  # 250 tasks x 4 events
        t = f"task_{i:04d}"
        batch += [
            ev("task_queued", task_id=t, at=i),
            ev("task_started", task_id=t, at=i + 1),
            ev("task_progress", task_id=t, at=i + 2),
            ev("task_completed", task_id=t, at=i + 10),
        ]
    r = post(client, h, batch)
    assert r.status_code == 200, r.text
    assert r.json()["accepted"] == 1000
    assert count_events(db) == 1000
    run = client.get("/v1/runs/run_01", headers=h).json()
    assert len(run["tasks"]) == 250
    assert {t["status"] for t in run["tasks"]} == {"completed"}
    assert {t["active_duration_seconds"] for t in run["tasks"]} == {9.0}


def test_batch_over_limit_rejected(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    assert post(client, h, [ev("task_progress") for _ in range(1001)]).status_code == 422


def test_duplicates_do_not_change_state(
    client: TestClient, workspace: MakeWs, db: Database
) -> None:
    h = workspace("wk_a")
    batch = [ev("task_started", at=0), ev("task_completed", at=30)]
    assert post(client, h, batch).json()["accepted"] == 2
    before = client.get("/v1/tasks/task_A", headers=h).json()

    r = post(client, h, batch).json()
    assert (r["accepted"], r["duplicates"]) == (0, 2)
    # duplicate inside a single batch
    dup = ev("task_progress", at=10)
    r = post(client, h, [dup, dup]).json()
    assert (r["accepted"], r["duplicates"]) == (1, 1)

    after = client.get("/v1/tasks/task_A", headers=h).json()
    assert count_events(db) == 3
    assert after["status"] == before["status"] == "completed"
    assert after["finished_at"] == before["finished_at"]


def test_reused_event_id_with_different_content_is_conflict(
    client: TestClient, workspace: MakeWs
) -> None:
    h = workspace("wk_a")
    post(client, h, [ev("task_started", event_id="evt_x", at=0)])
    r = post(client, h, [ev("task_failed", event_id="evt_x", at=5)]).json()
    assert r["conflicts"] == 1 and r["items"][0]["status"] == "conflict"
    assert client.get("/v1/tasks/task_A", headers=h).json()["status"] == "running"


def test_out_of_order_across_batches(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(client, h, [ev("task_completed", at=60)])
    t = client.get("/v1/tasks/task_A", headers=h).json()
    assert t["status"] == "completed" and t["started_at"] is None
    assert t["active_duration_seconds"] is None  # no start observed: no duration invented

    post(client, h, [ev("task_queued", at=0), ev("task_started", at=10)])
    t = client.get("/v1/tasks/task_A", headers=h).json()
    assert t["status"] == "completed"
    assert t["active_duration_seconds"] == 50
    assert t["anomalies"] == []
    assert [e["event_type"] for e in t["events"]] == [
        "task_queued",
        "task_started",
        "task_completed",
    ]


def test_failure_retry_and_terminal_guard(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(
        client,
        h,
        [
            ev("task_started", at=0, attributes={"attempt": 1}),
            ev("task_failed", at=10, attributes={"attempt": 1}),
        ],
    )
    assert client.get("/v1/tasks/task_A", headers=h).json()["status"] == "failed"
    post(client, h, [ev("task_progress", at=11)])  # stale activity after terminal
    t = client.get("/v1/tasks/task_A", headers=h).json()
    assert t["status"] == "failed" and len(t["anomalies"]) == 1

    post(
        client,
        h,
        [
            ev("task_retrying", at=12, attributes={"attempt": 2}),
            ev("task_started", at=13, attributes={"attempt": 2}),
            ev("task_completed", at=33, attributes={"attempt": 2}),
        ],
    )
    t = client.get("/v1/tasks/task_A", headers=h).json()
    assert (t["status"], t["attempt"], t["active_duration_seconds"]) == ("completed", 2, 20.0)


def test_schema_rejection_is_atomic(client: TestClient, workspace: MakeWs, db: Database) -> None:
    h = workspace("wk_a")
    good = ev("task_started")
    bad = ev("task_started", occurred_at="2026-11-16T14:00:00")  # naive
    content = ev("task_progress", attributes={"prompt": "user text"})
    r = post(client, h, [good, bad, content])
    assert r.status_code == 422
    invalid = r.json()["detail"]["invalid"]
    assert [i["index"] for i in invalid] == [1, 2]
    assert count_events(db) == 0


def test_task_cannot_move_between_runs(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(client, h, [ev("task_started", run_id="run_01")])
    assert post(client, h, [ev("task_completed", run_id="run_02")]).status_code == 409
    mixed = [
        ev("task_started", task_id="t9", run_id="r1"),
        ev("task_completed", task_id="t9", run_id="r2"),
    ]
    assert post(client, h, mixed).status_code == 409


def test_observed_and_occurred_timestamps_preserved(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(client, h, [ev("task_started", at=0, observed_delay=42.5)])
    e = client.get("/v1/tasks/task_A", headers=h).json()["events"][0]
    occurred = datetime.fromisoformat(e["occurred_at"])
    observed = datetime.fromisoformat(e["observed_at"])
    received = datetime.fromisoformat(e["received_at"])
    assert occurred == T0
    assert observed - occurred == timedelta(seconds=42.5)
    assert received.tzinfo is not None and received.utcoffset() == timedelta(0)
    assert received != observed
    assert e["payload"]["workspace_id"] == "wk_a"


def test_dependencies_and_run_view(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(
        client,
        h,
        [
            ev("run_started", task_id="root", at=0, workflow_id="wf_1"),
            ev("task_started", task_id="A", at=1, workflow_id="wf_1", agent_id="researcher"),
            ev("task_started", task_id="B", at=1, workflow_id="wf_1"),
            ev(
                "dependency_added",
                task_id="C",
                at=0,
                workflow_id="wf_1",
                attributes={"upstream_task_id": "A"},
            ),
            ev(
                "dependency_added",
                task_id="C",
                at=0,
                workflow_id="wf_1",
                attributes={"upstream_task_id": "B"},
            ),
            ev("task_completed", task_id="A", at=5),
        ],
    )
    run = client.get("/v1/runs/run_01", headers=h).json()
    assert run["status"] == "running" and run["workflow_id"] == "wf_1"
    statuses = {t["task_id"]: t["status"] for t in run["tasks"]}
    assert statuses == {"root": "unknown", "A": "completed", "B": "running", "C": "pending"}
    assert {(d["upstream_task_id"], d["downstream_task_id"]) for d in run["dependencies"]} == {
        ("A", "C"),
        ("B", "C"),
    }
    c = client.get("/v1/tasks/C", headers=h).json()
    assert c["upstream_task_ids"] == ["A", "B"]

    post(client, h, [ev("run_completed", task_id="root", at=100)])
    assert client.get("/v1/runs/run_01", headers=h).json()["status"] == "completed"


def test_run_listing_pagination_and_filters(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    for i in range(5):
        post(
            client,
            h,
            [
                ev(
                    "task_started",
                    task_id=f"t{i}",
                    run_id=f"r{i}",
                    at=i,
                    workflow_id="wf_even" if i % 2 == 0 else "wf_odd",
                )
            ],
        )
    page = client.get("/v1/runs?limit=2&offset=0", headers=h).json()
    assert page["total"] == 5 and [r["run_id"] for r in page["items"]] == ["r4", "r3"]
    page = client.get("/v1/runs?limit=2&offset=4", headers=h).json()
    assert [r["run_id"] for r in page["items"]] == ["r0"]
    even = client.get("/v1/runs?workflow_id=wf_even", headers=h).json()
    assert even["total"] == 3
    evs = client.get("/v1/runs/r1/events?limit=1", headers=h).json()
    assert evs["total"] == 1 and evs["items"][0]["event_type"] == "task_started"


def test_timestamps_are_utc_in_responses(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(client, h, [ev("task_started", occurred_at="2026-11-16T16:00:00+02:00")])
    t = client.get("/v1/tasks/task_A", headers=h).json()
    started = datetime.fromisoformat(t["started_at"])
    assert started == datetime(2026, 11, 16, 14, 0, tzinfo=UTC)
    assert started.utcoffset() == timedelta(0)


def test_ingest_persists_derived_rows(client: TestClient, workspace: MakeWs, db: Database) -> None:
    h = workspace("wk_a")
    post(client, h, [ev("task_started", model_id=None)])
    with db.sessionmaker() as s:
        task = s.get(Task, ("wk_a", "task_A"))
        assert task is not None and task.status == "running" and task.model_id is None


def test_migrations_downgrade_and_upgrade(alembic_cfg: Any, db: Database) -> None:
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")


def test_sample_task_flow_fixture(client: TestClient, workspace: MakeWs) -> None:
    import json
    import random
    from pathlib import Path

    fixture = Path(__file__).resolve().parents[3] / "tests/fixtures/events/sample_task_flow.json"
    events = json.loads(fixture.read_text())["events"]
    h = workspace("wk_a")
    random.Random(1).shuffle(events)
    for i in range(0, len(events), 5):
        assert post(client, h, events[i : i + 5]).status_code == 200
    run = client.get("/v1/runs/run_demo_001", headers=h).json()
    tasks = {t["task_id"]: t for t in run["tasks"]}
    assert run["status"] == "running" and run["event_count"] == len(events)
    assert tasks["research"]["active_duration_seconds"] == 240
    assert (tasks["test"]["status"], tasks["test"]["attempt"]) == ("completed", 2)
    assert tasks["test"]["active_duration_seconds"] == 175
    assert tasks["review"]["status"] == "waiting"
    assert tasks["review"]["upstream_task_ids"] == ["draft", "test"]
