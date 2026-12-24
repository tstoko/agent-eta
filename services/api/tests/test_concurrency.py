"""Several agents reporting into one run at the same time (row locking, PostgreSQL only)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from conftest import ev
from eta_api.db import Database
from eta_api.ingest import ingest_events
from eta_api.models import Run, Task, Workspace
from sqlalchemy import select

AGENTS = 8
ROUNDS = 12


def test_concurrent_agents_in_one_run_lose_no_updates(db: Database) -> None:
    if db.engine.dialect.name != "postgresql":
        pytest.skip("SQLite serialises writers; row locks only matter on PostgreSQL")
    with db.sessionmaker() as s:
        s.add(Workspace(id="wk", name="wk"))
        s.commit()

    for n in range(ROUNDS):
        run_id = f"run_{n}"
        with db.sessionmaker() as s:
            ingest_events(s, "wk", [ev("run_started", f"{run_id}.run", run_id)])
        together = Barrier(AGENTS)

        def report(agent: int, run_id: str = run_id, together: Barrier = together) -> None:
            task_id = f"{run_id}.t{agent}"
            batch = [
                ev("task_started", task_id, run_id, 1),
                ev("task_completed", task_id, run_id, 2),
            ]
            if agent == 0:
                batch.append(ev("run_completed", f"{run_id}.run", run_id, 3, status="completed"))
            with db.sessionmaker() as s:
                together.wait(timeout=10)
                ingest_events(s, "wk", batch)

        with ThreadPoolExecutor(AGENTS) as pool:
            for done in [pool.submit(report, a) for a in range(AGENTS)]:
                done.result(timeout=30)

        with db.sessionmaker() as s:
            run = s.get(Run, ("wk", run_id))
            assert run is not None
            assert (run.status, run.event_count) == ("completed", 1 + 2 * AGENTS + 1)
            finished = s.scalars(select(Task).where(Task.run_id == run_id, Task.attempt == 1)).all()
            assert sum(t.status == "completed" for t in finished) == AGENTS
