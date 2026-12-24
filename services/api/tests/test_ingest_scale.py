"""Ingestion reads back as little as it can; these tests pin that the result is unchanged."""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

import pytest
from conftest import ev
from eta_api.db import Database
from eta_api.ingest import (
    canonical_payload,
    ingest_events,
    rebuild_task_timing,
    restore_event,
)
from eta_api.models import Event, Run, Task, TaskDependency, Workspace
from eta_api.reducer import reduce_run, reduce_task
from eta_schemas import CanonicalEvent, EventType
from fastapi.testclient import TestClient
from sqlalchemy import select, update

Headers = dict[str, str]
MakeWs = Callable[[str], Headers]


def test_digest_of_events_stored_before_task_key_existed_is_unchanged() -> None:
    old = {
        "schema_version": "1.0",
        "event_id": "evt_pin",
        "run_id": "r",
        "task_id": "t",
        "source_type": "sdk_instrumented",
        "event_type": "task_started",
        "occurred_at": "2026-11-16T14:00:00Z",
        "observed_at": "2026-11-16T14:00:01Z",
        "attributes": {"input_tokens": 5},
    }
    # Computed with the code before the attribute was added. A different digest would turn a
    # client's replay of an already stored event into a conflict.
    digest = "554f144692e329d688c74f646093d57965aa7aa07c1d771d272d80a38efbc06e"
    assert canonical_payload(CanonicalEvent.model_validate(old))[1] == digest
    old["attributes"] = {"input_tokens": 5, "task_key": "research"}
    payload, other = canonical_payload(CanonicalEvent.model_validate(old))
    assert payload["attributes"]["task_key"] == "research" and other != digest


def random_events(rng: random.Random, n: int) -> list[dict[str, Any]]:
    kinds = [k.value for k in EventType if not k.value.startswith("dependency")]
    out = []
    for _ in range(n):
        kind = rng.choice([*kinds, "dependency_added", "dependency_removed"])
        task = "r.run" if kind.startswith("run_") else rng.choice(["a", "b"])
        attributes: dict[str, Any] = {"custom": rng.randint(0, 5)}
        if kind.startswith("dependency"):
            attributes["upstream_task_id"] = rng.choice(["x", "y"])
        if rng.random() < 0.3:
            attributes |= {"task_key": rng.choice("kl"), "resource_pool": rng.choice("pq")}
        out.append(
            ev(
                kind,
                task,
                "r",
                rng.randint(0, 6),  # many equal times: ordering falls to the tie-breakers
                sequence=rng.choice([None, 1, 2]),
                workflow_id=rng.choice([None, "w1", "w2"]),
                status=rng.choice([None, "failed"]) if kind == "run_completed" else None,
                source_confidence=rng.choice(["instrumented", "inferred", "unknown"]),
                task_type=rng.choice([None, "agent_run"]),
                attributes=attributes,
            )
        )
    return out


def test_stored_state_equals_a_full_reduction_of_every_event(db: Database) -> None:
    rng = random.Random(4)
    for round_ in range(25):
        ws = f"wk_{round_}"
        with db.sessionmaker() as s:
            s.add(Workspace(id=ws, name=ws))
            s.commit()
        events = random_events(rng, 30)
        for i in range(0, len(events), 7):
            with db.sessionmaker() as s:
                ingest_events(s, ws, events[i : i + 7])
        valid = [CanonicalEvent.model_validate(e) for e in events]
        with db.sessionmaker() as s:
            run = s.get(Run, (ws, "r"))
            assert run is not None
            full = reduce_run("r", valid)
            for name in ("status", "workflow_id", "started_at", "finished_at"):
                assert getattr(run, name) == getattr(full, name), name
            assert (run.event_count, run.last_event_at) == (30, full.last_event_at)
            for task in s.scalars(select(Task).where(Task.workspace_id == ws)):
                mine = [e for e in valid if e.task_id == task.task_id]
                state = reduce_task(task.task_id, "r", mine)
                assert task.status == state.status.value
                for name in ("task_key", "resource_pool", "attempt", "active_seconds"):
                    assert getattr(task, name) == getattr(state, name), name
                edges = s.scalars(
                    select(TaskDependency).where(
                        TaskDependency.workspace_id == ws,
                        TaskDependency.downstream_task_id == task.task_id,
                    )
                )
                assert {d.upstream_task_id: d.provenance for d in edges} == state.upstream


def test_a_stored_event_is_restored_exactly(db: Database) -> None:
    with db.sessionmaker() as s:
        s.add(Workspace(id="wk", name="wk"))
        s.commit()
        events = random_events(random.Random(9), 60)
        ingest_events(s, "wk", events)
        for row in s.scalars(select(Event)):
            restored = restore_event(row.payload, row.occurred_at, row.observed_at)
            assert restored == CanonicalEvent.model_validate(row.payload)


def test_a_batch_does_not_read_back_other_tasks_of_a_long_run(db: Database) -> None:
    with db.sessionmaker() as s:
        s.add(Workspace(id="wk", name="wk"))
        s.commit()

    def rows_read(tasks: range) -> int:
        batch = [
            ev(k, f"t{i}", at=i, task_type="agent_run")
            for i in tasks
            for k in ("task_started", "task_completed")
        ]
        fetched = 0

        with db.sessionmaker() as s:
            original = s.execute

            def execute(*args: Any, **kwargs: Any) -> Any:
                nonlocal fetched
                result = original(*args, **kwargs)
                if "events.payload" in str(args[0]) and "INSERT" not in str(args[0]):
                    rows = result.all()
                    fetched += len(rows)
                    return rows
                return result

            s.execute = execute  # type: ignore[method-assign]
            ingest_events(s, "wk", batch)
        return fetched

    assert rows_read(range(0, 200)) == 400
    assert rows_read(range(200, 205)) == 10


def test_upgrade_derives_the_new_columns_of_stored_tasks(db: Database) -> None:
    with db.sessionmaker() as s:
        s.add(Workspace(id="wk", name="wk"))
        s.commit()
        ingest_events(s, "wk", [ev("task_started", "a", attributes={"resource_pool": "gpu"})])
        s.execute(update(Task).values(resource_pool=None, timing_version=1))
        s.commit()
        assert rebuild_task_timing(s) == 1 and rebuild_task_timing(s) == 0
    with db.sessionmaker() as s:
        assert s.scalars(select(Task.resource_pool)).one() == "gpu"


# --- dependency scope ---------------------------------------------------------------------------


def dependency(task: str, upstream: str, run: str = "r1", **kw: Any) -> dict[str, Any]:
    return ev("dependency_added", task, run, attributes={"upstream_task_id": upstream}, **kw)


def post(c: TestClient, h: Headers, *events: dict[str, Any]) -> Any:
    return c.post("/v1/events", json={"events": list(events)}, headers=h)


def test_dependency_on_a_task_of_another_run_is_rejected_by_index(
    client: TestClient, workspace: MakeWs
) -> None:
    h = workspace("wk_a")
    assert post(client, h, ev("task_started", "a", "r1")).status_code == 200
    r = post(client, h, ev("task_queued", "b", "r2"), dependency("b", "a", "r2"))
    assert r.status_code == 422
    [bad] = r.json()["detail"]["invalid"]
    assert bad["index"] == 1 and "belongs to another run than" in bad["errors"][0]["msg"]
    assert client.get("/v1/tasks/b", headers=h).status_code == 404  # nothing was stored
    # Both tasks in one batch are checked as well.
    r = post(client, h, ev("task_queued", "c", "r3"), dependency("d", "c", "r4"))
    assert r.status_code == 422


def test_dependency_across_workflows_is_rejected(client: TestClient, workspace: MakeWs) -> None:
    h = workspace("wk_a")
    post(client, h, ev("task_started", "a", "r1", workflow_id="w1"))
    r = post(client, h, dependency("b", "a", workflow_id="w2"))
    assert r.status_code == 422 and "another workflow" in r.text
    assert post(client, h, dependency("b", "a", workflow_id="w1")).status_code == 200
    assert post(client, h, dependency("c", "a")).status_code == 200


def test_dependency_may_arrive_before_its_upstream_and_replays_stay_duplicates(
    client: TestClient, workspace: MakeWs
) -> None:
    h = workspace("wk_a")
    early = dependency("b", "a")
    assert post(client, h, early).status_code == 200
    post(client, h, ev("task_started", "a", "r_other"))  # turns out to be another run's task
    assert post(client, h, early).json()["duplicates"] == 1


def test_another_workspace_with_the_same_ids_does_not_matter(
    client: TestClient, workspace: MakeWs
) -> None:
    a, b = workspace("wk_a"), workspace("wk_b")
    post(client, a, ev("task_started", "a", "r_other"))
    assert post(client, b, dependency("b", "a")).status_code == 200


@pytest.mark.parametrize(
    ("source_type", "confidence", "provenance"),
    [
        ("sdk_instrumented", "instrumented", "declared"),
        ("sdk_instrumented", "unknown", "declared"),
        ("manual", "user_supplied", "declared"),
        ("otel_imported", "instrumented", "declared"),
        ("otel_imported", "observed", "framework_trace"),
        ("browser_observed", "unknown", "framework_trace"),
        ("sdk_instrumented", "inferred", "inferred_low_confidence"),
    ],
)
def test_edge_provenance(db: Database, source_type: str, confidence: str, provenance: str) -> None:
    with db.sessionmaker() as s:
        s.add(Workspace(id="wk", name="wk"))
        s.commit()
        edge = dependency("b", "a", source_type=source_type, source_confidence=confidence)
        ingest_events(s, "wk", [edge])
        assert s.scalars(select(TaskDependency.provenance)).one() == provenance
