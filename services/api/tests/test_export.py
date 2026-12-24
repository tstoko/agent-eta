"""The export is complete, can be sent back, and holds nothing that gives access."""

from __future__ import annotations

import json
import threading
import tracemalloc
from collections import Counter
from collections.abc import Iterator
from typing import Any

import pytest
from conftest import ev, key_for, make_client
from eta_api.db import Database
from eta_api.export import LEFT_OUT, NOT_EXPORTED, ExportBusyError, ExportSlots, export_lines
from eta_api.ingest import ingest_events
from eta_api.models import ApiKey, Base, Event, Run
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_erasure import NOW, fill, send

Headers = dict[str, str]


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    with make_client(db, now=NOW) as c:
        yield c


def export(client: TestClient, headers: Headers) -> list[dict[str, Any]]:
    r = client.get("/v1/export", headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert r.headers["content-disposition"].startswith('attachment; filename="agent-eta-export-')
    assert r.headers["cache-control"] == "no-store"
    return [json.loads(line) for line in r.text.splitlines()]


def state(client: TestClient, headers: Headers) -> Any:
    """What a workspace shows, without what depends on when and where it was stored."""
    runs = sorted(r["run_id"] for r in client.get("/v1/runs", headers=headers).json()["items"])
    return [client.get(f"/v1/runs/{r}", headers=headers).json() for r in runs]


def test_exported_events_give_the_same_state_elsewhere(client: TestClient, db: Database) -> None:
    h, there = key_for(db, "wk"), key_for(db, "wk_there")
    fill(client, h)
    needs = {"attributes": {"upstream_task_id": "later", "attempt": 2, "mine": {"n": [1, 2.5]}}}
    send(client, h, ev("dependency_added", "d", "r_deps", 3, **needs))
    send(client, h, ev("task_failed", "later", "r_deps", 2, sequence=7, observed_delay=40))
    send(client, h, ev("task_retrying", "later", "r_deps", 1.123456))
    lines = export(client, h)
    events = [line["event"] for line in lines if line["type"] == "event"]
    assert len(events) == client.get("/v1/stored", headers=h).json()["events"]
    for i in range(0, len(events), 7):
        answer = send(client, there, *events[i : i + 7])
        assert answer["accepted"] == len(events[i : i + 7])
    assert state(client, there) == state(client, h)
    # The same digests: sent back to where they came from, they are all known.
    assert send(client, h, *events)["duplicates"] == len(events)
    again = [line["event"] for line in export(client, there) if line["type"] == "event"]
    assert again == events


def test_everything_is_there_once(client: TestClient, db: Database) -> None:
    h, other = key_for(db, "wk"), key_for(db, "wk_foreign")
    fill(client, h)
    send(client, other, ev("task_started", "foreign_task", "foreign_run"))
    client.delete("/v1/runs/other", headers=h)
    client.put("/v1/settings/retention", json={"run_days": 90, "forecast_days": 7}, headers=h)
    client.put("/v1/settings/shared-training", json={"allowed": False}, headers=h)
    lines = export(client, h)
    first, last = lines[0], lines[-1]
    assert (first["type"], first["format"], first["version"]) == ("export", "agent-eta-export", 1)
    assert first["workspace_id"] == "wk"
    counts = Counter(line["type"] for line in lines[1:-1])
    assert last == {"type": "end", "lines": {**last["lines"], **counts}}
    assert {k: v for k, v in last["lines"].items() if v} == {
        "retention": 1,
        "shared_training_decision": 1,
        "deleted_run": 1,
        "workflow": 1,
        "workflow_graph": 1,
        "event": 15,
        "run": 7,
        "task": 9,
        "task_forecast": 1,
        "workflow_forecast": 1,
    }
    by = {line["type"]: line for line in lines}
    assert (by["retention"]["run_days"], by["retention"]["forecast_days"]) == (90, 7)
    assert by["shared_training_decision"]["allowed"] is False
    assert by["workflow_graph"]["definition"]["dependencies"]
    assert by["workflow_forecast"]["result"]["tasks"]
    text = json.dumps(lines)
    assert "foreign" not in text


def test_every_table_and_column_is_exported_or_left_out_on_purpose(db: Database) -> None:
    from eta_api.export import _CONTENTS

    exported = {model.__tablename__ for _, model, _ in _CONTENTS}
    of_workspace = {t.name for t in Base.metadata.sorted_tables if "workspace_id" in t.columns}
    assert exported | NOT_EXPORTED.keys() == of_workspace
    assert not exported & NOT_EXPORTED.keys()
    assert not [c for c in LEFT_OUT if "key" in c]


def test_no_key_material(client: TestClient, db: Database) -> None:
    h = key_for(db, "wk")
    fill(client, h)
    text = client.get("/v1/export", headers=h).text
    with db.sessionmaker() as s:
        [digest] = s.scalars(select(ApiKey.key_hash))
    for secret in (h["Authorization"].split()[1], digest, "key_hash", "eta_"):
        assert secret not in text


def test_needs_admin(client: TestClient, db: Database) -> None:
    assert client.get("/v1/export", headers=key_for(db, "wk", "read ingest")).status_code == 403


def test_numbers_json_does_not_know_become_null(client: TestClient, db: Database) -> None:
    """A server before M6 stored them, on SQLite, and then could not answer any more."""
    if db.engine.dialect.name != "sqlite":
        pytest.skip("PostgreSQL never stored them")
    h = key_for(db, "wk")
    send(client, h, ev("task_started", attributes={"x": 1.5}))
    with db.sessionmaker() as s:
        payload = s.scalars(select(Event.payload)).one()
        payload["attributes"]["x"] = float("nan")
        s.execute(update(Event).values(payload=payload))
        s.commit()
    [event] = [line["event"] for line in export(client, h) if line["type"] == "event"]
    assert event["attributes"]["x"] is None


def test_one_moment_and_bounded_memory(db: Database) -> None:
    key_for(db, "wk")
    padding = {"attributes": {"pad": "x" * 400}}
    with db.sessionmaker() as s:
        for r in range(10):
            batch = [ev("task_progress", f"t{r}", f"r{r}", i, **padding) for i in range(800)]
            ingest_events(s, "wk", batch)
    for lines in (export_lines(db, "wk"), export_lines(db, "wk")):
        tracemalloc.start()
        size = len(next(lines))
        assert size < 100_000
        # Written meanwhile: not a part of it, and not held up by it either.
        with db.sessionmaker() as s:
            ingest_events(s, "wk", [ev("task_started", "late", "late_run")])
            s.execute(update(Run).values(status="changed"))
            s.commit()
        text = b""
        for piece in lines:
            size += len(piece)
            text = (text + piece)[-400:]
            assert b"late_run" not in piece and b"changed" not in piece
            with db.sessionmaker() as s:
                s.rollback()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert size > 6_000_000 and peak < size / 2
        assert json.loads(text.splitlines()[-1])["lines"]["event"] in (8000, 8001)
        with db.sessionmaker() as s:
            from sqlalchemy import delete

            s.execute(update(Run).values(status="running"))
            s.execute(delete(Event).where(Event.run_id == "late_run"))
            s.execute(delete(Run).where(Run.run_id == "late_run"))
            s.commit()


def test_one_export_at_a_time_and_none_left_behind(client: TestClient, db: Database) -> None:
    slots = ExportSlots(at_once=2)
    slots.take("a")
    for busy in ("a", "a"):
        with pytest.raises(ExportBusyError):
            slots.take(busy)
    slots.take("b")
    with pytest.raises(ExportBusyError):
        slots.take("c")
    slots.give_back("a")
    slots.take("c")

    h = key_for(db, "wk")
    exports = client.app.state.exports  # type: ignore[attr-defined]
    exports.take("wk")
    r = client.get("/v1/export", headers=h)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    exports.give_back("wk")
    for _ in range(4):
        export(client, h)
    assert db.engine.pool.checkedout() == 0  # type: ignore[attr-defined]
    assert threading.active_count() < 100
