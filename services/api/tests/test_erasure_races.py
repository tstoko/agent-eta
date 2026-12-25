"""Deleting a run while others write about it. Only PostgreSQL has writers at the same time."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from typing import Any

import pytest
from conftest import ev, key_for, make_client
from eta_api import erasure, ingest, retention
from eta_api.db import Database, utcnow
from eta_api.erasure import delete_run
from eta_api.ingest import ingest_events
from eta_api.models import (
    Event,
    Prediction,
    RetentionSettings,
    Run,
    Task,
    WorkflowForecast,
    Workspace,
)
from sqlalchemy import func, select, text, update

pytestmark = pytest.mark.usefixtures("postgres")


@pytest.fixture
def postgres(db: Database) -> Iterator[None]:
    if db.engine.dialect.name != "postgresql":
        pytest.skip("SQLite serialises writers; row locks only matter on PostgreSQL")
    with db.sessionmaker() as s:
        s.add(Workspace(id="wk", name="wk"))
        s.commit()
    yield


def leftovers(db: Database, run_id: str) -> dict[str, int]:
    with db.sessionmaker() as s:
        return {
            m.__tablename__: n
            for m in (Event, Task, Run, WorkflowForecast)
            if (n := s.scalar(select(func.count()).where(m.run_id == run_id)))  # type: ignore[attr-defined]
        }


def test_deletion_races_with_ingestion(db: Database) -> None:
    """Whoever comes first, in the end nothing of the run is left, and no batch fails."""
    writers = 6
    for n in range(25):
        run_id = f"run_{n}"
        with db.sessionmaker() as s:
            ingest_events(s, "wk", [ev("task_started", f"{run_id}.0", run_id)])
        together = Barrier(writers + 1)

        def report(i: int, run_id: str = run_id, together: Barrier = together) -> int:
            mine = [ev("task_started", f"{run_id}.{i}", run_id, at) for at in (1, 2)]
            mine.append(ev("task_started", f"keep_{run_id}_{i}", f"keep_{run_id}"))
            with db.sessionmaker() as s:
                together.wait(10)
                done = ingest_events(s, "wk", mine)
            assert done.accepted + done.conflicts == 3 and done.accepted in (1, 3)
            return done.discarded

        def remove(run_id: str = run_id, together: Barrier = together) -> None:
            with db.sessionmaker() as s:
                together.wait(10)
                assert delete_run(s, "wk", run_id) is not None

        with ThreadPoolExecutor(writers + 1) as pool:
            jobs = [pool.submit(remove), *(pool.submit(report, i) for i in range(writers))]
            for job in jobs:
                job.result(timeout=30)
        assert leftovers(db, run_id) == {}
        with db.sessionmaker() as s:
            kept = s.get(Run, ("wk", f"keep_{run_id}"))
            assert kept is not None and kept.event_count == writers


def paused(monkeypatch: pytest.MonkeyPatch, module: Any, name: str) -> tuple[Any, Any]:
    """Stop the first caller of a function until told to go on."""
    reached, go = threading.Event(), threading.Event()
    original: Callable[..., Any] = getattr(module, name)
    first = threading.Lock()

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if first.acquire(blocking=False):
            reached.set()
            assert go.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapper)
    return reached, go


def test_a_batch_that_began_before_the_deletion_is_discarded(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The batch has looked at everything and is about to write when the run is deleted."""
    with db.sessionmaker() as s:
        ingest_events(s, "wk", [ev("task_started", "t", "r")])
    reached, go = paused(monkeypatch, ingest, "hold_runs")

    def report() -> Any:
        with db.sessionmaker() as s:
            return ingest_events(s, "wk", [ev("task_completed", "t", "r", 9)])

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(report)
        assert reached.wait(10)
        with db.sessionmaker() as s:
            assert delete_run(s, "wk", "r") is not None
        go.set()
        assert job.result(timeout=10).discarded == 1
    assert leftovers(db, "r") == {}


def test_a_deletion_waits_for_the_batch_that_was_first(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    with db.sessionmaker() as s:
        ingest_events(s, "wk", [ev("task_started", "t", "r")])
    reached, go = paused(monkeypatch, ingest, "_recompute")

    def report() -> Any:
        with db.sessionmaker() as s:
            return ingest_events(s, "wk", [ev("task_started", "u", "r", 9)])

    def remove() -> Any:
        with db.sessionmaker() as s:
            return delete_run(s, "wk", "r")

    with ThreadPoolExecutor(2) as pool:
        batch = pool.submit(report)
        assert reached.wait(10)
        deletion = pool.submit(remove)
        time.sleep(0.3)
        assert not deletion.done()
        go.set()
        assert batch.result(timeout=10).accepted == 1
        done = deletion.result(timeout=10)
        assert done is not None and done.events == 2
    assert leftovers(db, "r") == {}


@pytest.mark.parametrize("path", ["/v1/tasks/t/forecast", "/v1/workflows/wf/forecast?run_id=r"])
def test_deletion_races_with_forecasting(
    db: Database, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """A forecast that is being computed is stored and then deleted, or answered with 404."""
    h = key_for(db, "wk")
    started = {"task_type": "agent_run", "workflow_id": "wf"}
    with make_client(db) as client:
        for i in range(12):
            with db.sessionmaker() as s:
                s.execute(text("DELETE FROM deleted_runs"))
                s.commit()
                ingest_events(s, "wk", [ev("task_started", "t", "r", **started)])
            together = Barrier(2)

            def ask(together: Barrier = together) -> int:
                together.wait(10)
                return int(client.get(path, headers=h).status_code)

            def remove(together: Barrier = together, i: int = i) -> None:
                together.wait(10)
                time.sleep(0.002 * i)
                assert client.delete("/v1/runs/r", headers=h).status_code == 200

            with ThreadPoolExecutor(2) as pool:
                answer, deletion = pool.submit(ask), pool.submit(remove)
                deletion.result(timeout=20)
                assert answer.result(timeout=20) in (200, 404)
            assert leftovers(db, "r") == {}
            with db.sessionmaker() as s:
                assert s.scalar(select(func.count()).select_from(Prediction)) == 0


def test_retention_does_not_delete_a_run_that_is_receiving_events(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    long_ago = utcnow() - timedelta(days=100)
    with db.sessionmaker() as s:
        s.add(RetentionSettings(workspace_id="wk", run_days=30))
        for run in ("quiet", "busy"):
            ingest_events(s, "wk", [ev("task_completed", f"{run}.t", run)])
        s.execute(update(Run).values(updated_at=long_ago))
        s.commit()
    reached, go = paused(monkeypatch, ingest, "_recompute")

    def report() -> None:
        with db.sessionmaker() as s:
            ingest_events(s, "wk", [ev("task_progress", "busy.t", "busy", 9)])

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(report)
        assert reached.wait(10)
        # Several passes at once, as from several processes.
        with ThreadPoolExecutor(3) as passes:
            found = [p.result(20) for p in [passes.submit(retention.apply, db) for _ in range(3)]]
        go.set()
        job.result(timeout=10)
    assert sum(r.deleted.runs for reports in found for r in reports) == 1
    assert leftovers(db, "quiet") == {}
    assert leftovers(db, "busy") == {"events": 2, "tasks": 1, "runs": 1}


def test_a_run_can_be_deleted_while_agents_report_all_the_time(db: Database) -> None:
    """Their weak locks overlap without a gap, so waiting for a gap would take for ever."""
    stop = threading.Event()

    def report(i: int) -> None:
        for n in range(10_000):
            if stop.is_set():
                return
            with db.sessionmaker() as s:
                ingest_events(s, "wk", [ev("task_started", f"t{i}_{n}", "r")])

    with ThreadPoolExecutor(6) as pool:
        jobs = [pool.submit(report, i) for i in range(6)]
        time.sleep(0.3)
        begun = time.monotonic()
        with db.sessionmaker() as s:
            assert delete_run(s, "wk", "r") is not None
        took = time.monotonic() - begun
        stop.set()
        for job in jobs:
            job.result(timeout=10)
    assert took < 5
    assert leftovers(db, "r") == {}


def test_a_workspace_is_deleted_while_it_receives_events(db: Database) -> None:
    h = key_for(db, "wk")
    with make_client(db, rate_limit_per_minute=0) as client:

        def report(i: int) -> set[int]:
            answers = set()
            for n in range(10_000):
                body = {"events": [ev("task_started", f"t{i}_{n}", f"r{i}_{n % 7}")]}
                answers.add(client.post("/v1/events", json=body, headers=h).status_code)
                if 401 in answers:
                    break
            return answers

        with ThreadPoolExecutor(4) as pool:
            jobs = [pool.submit(report, i) for i in range(4)]
            time.sleep(0.3)
            assert erasure.delete_workspace(db, "wk") is not None
            for job in jobs:
                # 503: let in just before, and too late to store anything.
                assert {200, 401} <= job.result(timeout=20) <= {200, 401, 503}
    assert [leftovers(db, f"r{i}_{n}") for i in range(4) for n in range(7)] == [{}] * 28
