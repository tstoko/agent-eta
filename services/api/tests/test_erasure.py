"""Deleting runs and workspaces: nothing stays, nothing comes back, nobody else is affected."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import T0, ev, key_for, make_client
from eta_api.db import Database
from eta_api.erasure import erase_runs
from eta_api.models import Base, DatasetRecord, Run, Workspace
from fastapi.testclient import TestClient
from sqlalchemy import Table, func, select, text

Headers = dict[str, str]
MakeWs = Callable[[str], Headers]
NOW = T0 + timedelta(seconds=30)

#: Everything a workspace can have, so that a table added later is covered as well.
WORKSPACE_TABLES = [t for t in Base.metadata.sorted_tables if "workspace_id" in t.columns]


@pytest.fixture
def client(db: Database) -> Any:
    with make_client(db, now=NOW) as c:
        yield c


def send(client: TestClient, headers: Headers, *events: dict[str, Any]) -> dict[str, Any]:
    r = client.post("/v1/events", json={"events": list(events)}, headers=headers)
    assert r.status_code == 200, r.text
    result: dict[str, Any] = r.json()
    return result


def rows(db: Database, table: Table, workspace_id: str) -> int:
    with db.sessionmaker() as s:
        query = select(func.count()).select_from(table).where(table.c.workspace_id == workspace_id)
        return s.scalar(query) or 0


def contents(db: Database, workspace_id: str) -> dict[str, list[str]]:
    """All rows of a workspace, except for its keys: those note when they are used."""
    with db.sessionmaker() as s:
        return {
            t.name: sorted(
                repr(tuple(r)) for r in s.execute(select(t).where(t.c.workspace_id == workspace_id))
            )
            for t in WORKSPACE_TABLES
            if t.name != "api_keys"
        }


def everything(db: Database, workspace_id: str) -> str:
    return repr(contents(db, workspace_id))


def finished(task: str, run: str, seconds: float = 10, **extra: Any) -> list[dict[str, Any]]:
    kind = {"task_type": "agent_run", **extra}
    return [
        ev("task_started", task, run, 0, **kind),
        ev("task_completed", task, run, seconds, **kind),
    ]


def fill(client: TestClient, h: Headers) -> None:
    """Two runs of a workflow with a graph, forecasts of both kinds, and history."""
    for i in range(6):
        send(client, h, *finished(f"past{i}", f"past_run{i}", 40 + i))
    steps = [{"key": "a", "task_type": "agent_run"}, {"key": "b", "task_type": "agent_run"}]
    graph = {"tasks": steps, "dependencies": [{"upstream": "a", "downstream": "b"}]}
    assert client.put("/v1/workflows/wf/graph", json=graph, headers=h).status_code == 200
    for run in ("secretrun", "other"):
        send(
            client,
            h,
            ev("run_started", f"{run}.run", run, 0, workflow_id="wf"),
            ev(
                "task_started",
                f"{run}.a",
                run,
                1,
                workflow_id="wf",
                task_type="agent_run",
                attributes={"task_key": "a"},
            ),
            ev(
                "task_queued",
                f"{run}.b",
                run,
                1,
                workflow_id="wf",
                task_type="agent_run",
                attributes={"task_key": "b"},
            ),
        )
        assert client.get(f"/v1/tasks/{run}.a/forecast", headers=h).status_code == 200
        r = client.get("/v1/workflows/wf/forecast", params={"run_id": run}, headers=h)
        assert r.status_code == 200 and r.json()["forecast_id"]


def test_deleting_a_run_leaves_no_trace_of_it(client: TestClient, db: Database) -> None:
    h, other = key_for(db, "wk"), key_for(db, "wk_other")
    fill(client, h)
    fill(client, other)
    before = everything(db, "wk_other")
    assert "secretrun" in everything(db, "wk")
    done = client.delete("/v1/runs/secretrun", headers=h)
    assert done.status_code == 200
    assert done.json() == {
        "run_id": "secretrun",
        "runs": 1,
        "tasks": 3,
        "events": 3,
        "task_forecasts": 1,
        "workflow_forecasts": 1,
        "forecasts_of_other_runs": 0,
        "runs_still_naming_it": 0,
    }
    assert "secretrun" not in everything(db, "wk")
    assert everything(db, "wk_other") == before
    for path in ("/v1/runs/secretrun", "/v1/tasks/secretrun.a", "/v1/runs/secretrun/events"):
        assert client.get(path, headers=h).status_code == 404
    assert client.get("/v1/runs/other", headers=h).status_code == 200
    # The declared graph describes all runs, so it stays.
    assert client.get("/v1/workflows/wf/graph", headers=h).status_code == 200
    assert client.delete("/v1/runs/secretrun", headers=h).status_code == 404


def test_later_forecasts_do_not_use_a_deleted_run(client: TestClient, db: Database) -> None:
    h = key_for(db, "wk")
    for i in range(8):
        send(client, h, *finished(f"old{i}", f"old_run{i}", 20))
    send(client, h, ev("task_started", "now", "now_run", 0, task_type="agent_run"))
    path = "/v1/tasks/now/forecast"
    assert client.get(path, headers=h).json()["cohort"]["n_completed"] == 8
    body = {"task_ids": ["now"], "max_age_seconds": 3600}
    refresh = lambda: client.post("/v1/tasks/forecasts", json=body, headers=h).json()  # noqa: E731
    assert refresh()["computed"] == 0  # the stored one still holds
    assert client.delete("/v1/runs/old_run0", headers=h).status_code == 200
    listed = client.get("/v1/tasks", params={"state": "open"}, headers=h).json()["items"]
    assert listed[0]["forecast"]["up_to_date"] is False
    again = refresh()
    assert again["computed"] == 1
    assert again["forecasts"]["now"]["cohort"]["n_completed"] == 7
    for i in range(1, 8):
        client.delete(f"/v1/runs/old_run{i}", headers=h)
    assert client.get(path, headers=h).json()["reason"] == "insufficient_history"


def test_forecasts_of_other_runs_that_name_it_go_too(client: TestClient, db: Database) -> None:
    """Possible when a dependency is reported before the task it names turns up in another run."""
    h = key_for(db, "wk")
    for i in range(6):
        send(client, h, *finished(f"past{i}", f"past_run{i}"))
    kind = {"task_type": "agent_run", "workflow_id": "wf"}
    needs = {"attributes": {"upstream_task_id": "gone.x"}}
    send(client, h, ev("dependency_added", "waits", "mine", 0, **kind, **needs))
    send(client, h, ev("task_started", "alone", "mine", 0, **kind))
    send(client, h, ev("task_started", "gone.x", "gone", 0, **kind))
    assert client.get("/v1/tasks/waits/forecast", headers=h).status_code == 200
    assert client.get("/v1/tasks/alone/forecast", headers=h).status_code == 200
    params = {"run_id": "mine"}
    assert client.get("/v1/workflows/wf/forecast", params=params, headers=h).status_code == 200

    done = client.delete("/v1/runs/gone", headers=h).json()
    assert (done["forecasts_of_other_runs"], done["runs_still_naming_it"]) == (2, 1)
    with db.sessionmaker() as s:
        kept = s.execute(text("SELECT task_id FROM predictions")).scalars().all()
        assert kept == ["alone"]
        assert s.execute(text("SELECT count(*) FROM workflow_forecasts")).scalar() == 0
    # What the other run itself reported is its own data.
    assert client.get("/v1/tasks/waits", headers=h).json()["upstream_task_ids"] == ["gone.x"]


def test_any_number_of_references(client: TestClient, db: Database) -> None:
    """Agents can name parents that nobody ever reports, one for every task."""
    h = key_for(db, "wk")
    send(client, h, *finished("t", "r"))
    unreported = {f"parent_{i}": {"other"} for i in range(70_000)}
    with db.sessionmaker() as s:
        done = erase_runs(s, "wk", ["r"], {**unreported, "t": {"other", "r"}})
        s.commit()
    assert (done.events, done.runs_still_naming_it) == (2, 1)


def test_late_events_of_a_deleted_run_are_refused_and_nothing_else(
    client: TestClient, db: Database
) -> None:
    h, other = key_for(db, "wk"), key_for(db, "wk_other")
    first = ev("task_started", "t", "r", event_id="evt_first")
    send(client, h, first)
    client.delete("/v1/runs/r", headers=h)
    late, fine = ev("task_completed", "t", "r", 5), ev("task_started", "u", "s")
    answer = send(client, h, first, late, fine)
    assert (answer["accepted"], answer["conflicts"], answer["discarded"]) == (1, 2, 2)
    # Known to every client since M1, so a queue drops the event instead of sending it for ever.
    assert [i["status"] for i in answer["items"]] == ["conflict", "conflict", "accepted"]
    assert "deleted" in answer["items"][0]["detail"]
    assert client.get("/v1/runs/r", headers=h).status_code == 404
    # Its task ids are free again, and another workspace is not concerned.
    assert send(client, h, ev("task_started", "t", "new_run"))["accepted"] == 1
    assert send(client, other, late)["accepted"] == 1


def test_a_deletion_reaches_clients_that_resume(client: TestClient, db: Database) -> None:
    h = key_for(db, "wk")
    send(client, h, ev("task_started", "t", "r"), ev("task_started", "u", "s"))
    since = client.get("/v1/changes", headers=h).json()["seq"]
    client.delete("/v1/runs/r", headers=h)
    send(client, h, ev("task_progress", "u", "s", 3))
    for scope in ({}, {"run_id": "s"}):
        params = {"since": since, **scope}
        change = client.get("/v1/changes", params=params, headers=h).json()
        assert change["truncated"] is True and change["tasks"] == []
    later = client.get("/v1/changes", params={"since": change["seq"]}, headers=h).json()
    assert later["truncated"] is False
    gone = client.get("/v1/changes", params={"since": since, "run_id": "r"}, headers=h)
    assert gone.status_code == 404


def test_deleted_data_is_overwritten_in_the_sqlite_file(client: TestClient, db: Database) -> None:
    if db.engine.dialect.name != "sqlite":
        pytest.skip("on PostgreSQL this is the work of VACUUM")
    h = key_for(db, "wk")
    send(client, h, ev("task_started", "t_unmistakable", "r_unmistakable"))
    client.delete("/v1/runs/r_unmistakable", headers=h)
    with db.engine.connect() as c:
        c.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
    path = Path(str(db.engine.url.database))
    for file in (path, path.with_name(path.name + "-wal")):
        assert not file.exists() or b"unmistakable" not in file.read_bytes()


# --- workspaces ----------------------------------------------------------------------------------


def test_deleting_a_workspace_removes_everything_of_it(
    client: TestClient, db: Database, run_cli: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    h, other = key_for(db, "wk"), key_for(db, "wk_other")
    for headers in (h, other):
        fill(client, headers)
        client.delete("/v1/runs/other", headers=headers)
        periods = {"run_days": 30, "forecast_days": None}
        client.put("/v1/settings/retention", json=periods, headers=headers)
        allowed = {"allowed": True, "statement_version": "1"}
        r = client.put("/v1/settings/shared-training", json=allowed, headers=headers)
        assert r.status_code == 200
    # Otherwise the test would not notice a table that is forgotten.
    empty = {t.name for t in WORKSPACE_TABLES if rows(db, t, "wk") == 0}
    assert empty == {DatasetRecord.__tablename__, "task_dependencies"}
    before = everything(db, "wk_other")

    assert run_cli("workspace", "delete", "wk") == 1  # nobody there to confirm
    assert rows(db, Run.__table__, "wk") > 0  # type: ignore[arg-type]
    capsys.readouterr()
    assert run_cli("workspace", "delete", "wk", "--yes") == 0
    done = json.loads(capsys.readouterr().out)["deleted"]
    assert done["runs"] == 7
    assert {t.name: rows(db, t, "wk") for t in WORKSPACE_TABLES if rows(db, t, "wk")} == {}
    with db.sessionmaker() as s:
        assert s.get(Workspace, "wk") is None
    assert everything(db, "wk_other") == before
    assert client.get("/v1/runs", headers=h).status_code == 401
    assert client.get("/v1/runs", headers=other).status_code == 200
    assert run_cli("workspace", "delete", "wk", "--yes") == 1


def test_a_workspace_is_only_deleted_after_its_name_was_typed(
    db: Database, run_cli: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_for(db, "wk")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    for typed, code in (("yes", 1), ("", 1), ("wk", 0)):
        monkeypatch.setattr("builtins.input", lambda _prompt, typed=typed: typed)
        assert run_cli("workspace", "delete", "wk") == code
