"""Retention: what is deleted, what is not, and one pass at a time with several servers."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from conftest import ev, key_for, make_client
from eta_api import retention
from eta_api.db import Database, utcnow
from eta_api.models import Prediction, RetentionSettings, Run, WorkflowForecast
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from test_erasure import NOW, fill, finished, send

URL = "/v1/settings/retention"


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    with make_client(db, now=NOW) as c:
        yield c


def age(db: Database, days: float, *run_ids: str) -> None:
    """Make runs as old as if their last event had been received then."""
    with db.sessionmaker() as s:
        s.execute(
            update(Run)
            .where(Run.run_id.in_(run_ids))
            .values(updated_at=utcnow() - timedelta(days=days))
        )
        s.commit()


def runs(db: Database, workspace_id: str = "wk") -> set[str]:
    with db.sessionmaker() as s:
        return set(s.scalars(select(Run.run_id).where(Run.workspace_id == workspace_id)))


def keep(db: Database, run_days: int | None, forecast_days: int | None, ws: str = "wk") -> None:
    with db.sessionmaker() as s:
        s.merge(RetentionSettings(workspace_id=ws, run_days=run_days, forecast_days=forecast_days))
        s.commit()


def test_the_default_is_to_keep(client: TestClient, db: Database) -> None:
    h = key_for(db, "wk")
    assert client.get(URL, headers=h).json() == {
        "run_days": None,
        "forecast_days": None,
        "updated_at": None,
        "checked_every_seconds": 3600.0,
        "last_checked_at": None,
    }
    send(client, h, *finished("t", "ancient"))
    age(db, 5000, "ancient")
    assert retention.apply(db) == []
    assert runs(db) == {"ancient"}


def test_settings_are_validated_and_replaced(client: TestClient, db: Database) -> None:
    h = key_for(db, "wk")
    wrong: list[Any] = [
        {},
        {"run_days": 30},
        {"run_days": 0, "forecast_days": None},
        {"run_days": -1, "forecast_days": None},
        {"run_days": 3651, "forecast_days": None},
        {"run_days": 1.5, "forecast_days": None},
        {"run_days": 30, "forecast_days": 7, "surprise": 1},
    ]
    for body in wrong:
        assert client.put(URL, json=body, headers=h).status_code == 422, body
    assert client.get(URL, headers=h).json()["updated_at"] is None
    for body in ({"run_days": 30, "forecast_days": 7}, {"run_days": None, "forecast_days": 1}):
        answer = client.put(URL, json=body, headers=h).json()
        assert answer == client.get(URL, headers=h).json()
        assert {k: answer[k] for k in body} == body and answer["updated_at"]
    # Another workspace has its own.
    assert client.get(URL, headers=key_for(db, "wk2")).json()["run_days"] is None


def test_open_runs_are_never_deleted(client: TestClient, db: Database) -> None:
    h = key_for(db, "wk")
    browser = {"source_type": "browser_observed", "task_type": "model_call"}
    lost = {"status": "unknown", "attributes": {"end_reason": "tab_closed"}}
    cases: dict[str, tuple[list[dict[str, Any]], bool]] = {
        "ended": (
            [
                ev("run_started", "ended.run", "ended"),
                *finished("e1", "ended"),
                ev("run_completed", "ended.run", "ended", 20),
            ],
            True,
        ),
        # It said that it began, and nothing says that it ended.
        "started": ([ev("run_started", "s.run", "started"), *finished("s1", "started")], False),
        "running": ([ev("task_started", "r1", "running")], False),
        "waiting": ([ev("task_queued", "w1", "waiting")], False),
        # A browser conversation reports no end of its own.
        "chat": (finished("c1", "chat", **browser), True),
        "chat_lost": (
            [
                ev("task_started", "l1", "chat_lost", **browser),
                ev("task_progress", "l1", "chat_lost", 5, **browser, **lost),
            ],
            True,
        ),
        "failed": (
            [ev("task_started", "f1", "failed"), ev("task_failed", "f1", "failed", 3)],
            True,
        ),
    }
    for events, _ in cases.values():
        send(client, h, *events)
    age(db, 40, *cases)
    send(client, h, *finished("fresh1", "fresh"))
    preview = client.get(f"{URL}/preview", params={"run_days": 30}, headers=h).json()
    assert preview == {"runs": 4, "events": 10, "forecasts": 0, "open_runs_kept": 3}
    assert runs(db) == {*cases, "fresh"}
    keep(db, 30, None)
    [report] = retention.apply(db)
    assert (report.deleted.runs, report.deleted.events, report.open_runs_kept) == (4, 10, 3)
    assert runs(db) == {name for name, (_, gone) in cases.items() if not gone} | {"fresh"}
    assert retention.apply(db)[0].deleted.runs == 0


def test_the_servers_clock_counts_not_the_clients(client: TestClient, db: Database) -> None:
    h = key_for(db, "wk")
    past = {"occurred_at": "2001-01-01T00:00:00Z", "observed_at": "2001-01-01T00:00:01Z"}
    future = {"occurred_at": "2090-01-01T00:00:00Z", "observed_at": "2090-01-01T00:00:01Z"}
    send(client, h, ev("task_completed", "p", "imported_today") | past)
    send(client, h, ev("task_completed", "f", "wrong_clock") | future)
    age(db, 31, "wrong_clock")
    keep(db, 30, None)
    retention.apply(db)
    assert runs(db) == {"imported_today"}


def test_forecasts_have_a_period_of_their_own(client: TestClient, db: Database) -> None:
    h, other = key_for(db, "wk"), key_for(db, "wk2")
    fill(client, h)
    fill(client, other)

    def snapshots(ws: str) -> int:
        with db.sessionmaker() as s:
            return sum(
                s.scalar(select(func.count()).where(m.workspace_id == ws)) or 0
                for m in (Prediction, WorkflowForecast)
            )

    assert snapshots("wk") == 4
    keep(db, None, 36_00)
    assert retention.apply(db)[0].old_forecasts == 0
    keep(db, None, 1)  # they were made at a fixed time in the past
    if utcnow() - NOW < timedelta(days=1):
        pytest.skip("the fixed time of the tests is not in the past")
    assert retention.apply(db)[0].old_forecasts == 4
    assert (snapshots("wk"), snapshots("wk2")) == (0, 4)
    assert len(runs(db)) == 8


def test_a_run_that_goes_on_after_it_expired_is_reported_again(
    client: TestClient, db: Database
) -> None:
    h = key_for(db, "wk")
    send(client, h, *finished("t", "chat"))
    age(db, 31, "chat")
    keep(db, 30, None)
    since = client.get("/v1/changes", headers=h).json()["seq"]
    assert retention.apply(db)[0].deleted.runs == 1
    assert client.get("/v1/changes", params={"since": since}, headers=h).json()["truncated"]
    assert send(client, h, ev("task_started", "t2", "chat"))["accepted"] == 1


def test_small_batches(client: TestClient, db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    h = key_for(db, "wk")
    monkeypatch.setattr("eta_api.erasure.MAX_EVENTS", 5)
    names = [f"r{i}" for i in range(12)]
    for name in names:
        send(client, h, *finished(f"t_{name}", name))
    age(db, 31, *names)
    keep(db, 30, None)
    sizes: list[int] = []
    original = retention.erase_runs

    def counted(session: Any, ws: str, batch: list[str], refs: Any) -> Any:
        sizes.append(len(batch))
        return original(session, ws, batch, refs)

    monkeypatch.setattr(retention, "erase_runs", counted)
    # Asked to stop, it does so between two batches.
    left = iter([True, True])
    assert retention.apply(db, keep_going=lambda: next(left, False))[0].deleted.runs == 6
    assert retention.apply(db)[0].deleted.runs == 6
    assert sizes == [3, 3, 3, 3]


def test_one_server_process_at_a_time(client: TestClient, db: Database) -> None:
    keep_from = key_for(db, "wk")
    send(client, keep_from, *finished("t", "old"))
    age(db, 31, "old")
    keep(db, 30, None)
    another, hour = Database(db.url), timedelta(hours=1)
    inside: list[Any] = []

    def going() -> bool:
        inside.append(retention.run_if_due(another, hour))
        return True

    first = retention.run_if_due(db, hour, going)
    assert first is not None and first[0].deleted.runs == 1
    assert inside and set(inside) == {None}  # the other one did not start meanwhile
    assert retention.run_if_due(another, hour) is None  # nor right afterwards
    assert retention.run_if_due(another, timedelta(0)) is not None
    finished_at = client.get(URL, headers=keep_from).json()["last_checked_at"]
    assert abs(datetime.fromisoformat(finished_at) - utcnow()) < timedelta(minutes=1)

    # A process that died holds the job for a few minutes only.
    with db.sessionmaker() as s:
        s.execute(text("UPDATE maintenance_leases SET last_finished_at = NULL"))
        s.commit()
        assert retention._take_lease(s, hour) and not retention._take_lease(s, hour)
        from eta_api.models import MaintenanceLease

        s.execute(update(MaintenanceLease).values(leased_until=utcnow() - timedelta(seconds=1)))
        s.commit()
        assert retention._take_lease(s, hour)
    another.engine.dispose()


def test_the_server_does_it_by_itself(db: Database) -> None:
    import time

    h = key_for(db, "wk")
    with make_client(db, retention_interval_seconds=0.2) as client:
        send(client, h, *finished("t", "old"))
        age(db, 31, "old")
        keep(db, 30, None)
        deadline = time.monotonic() + 5
        while runs(db) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert runs(db) == set()


def test_command(
    client: TestClient, db: Database, run_cli: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    for ws in ("wk", "wk2"):
        send(client, key_for(db, ws), *finished("t", "old"))
        keep(db, 30, None, ws)
    age(db, 31, "old")
    assert run_cli("retention", "run", "--dry-run") == 0
    planned = json.loads(capsys.readouterr().out)
    assert [(p["workspace_id"], p["would_delete"]["runs"]) for p in planned] == [
        ("wk", 1),
        ("wk2", 1),
    ]
    assert run_cli("retention", "run", "--workspace", "wk") == 0
    [done] = json.loads(capsys.readouterr().out)
    assert done["deleted"]["runs"] == 1
    assert (runs(db), runs(db, "wk2")) == (set(), {"old"})
    assert run_cli("retention", "run", "--workspace", "nobody") == 1
