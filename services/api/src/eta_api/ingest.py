"""Idempotent, atomic event ingestion.

A batch is validated as a whole: if any event is invalid nothing is written (422). Duplicate
``(workspace_id, event_id)`` pairs with identical content are acknowledged without state change;
a reused ``event_id`` with *different* content is reported as a conflict and not stored.
Task and run state is recomputed from the full stored history of every touched task.

Events of a run that somebody deleted are answered as a conflict too, one by one, and the rest of
the batch is stored. A refused batch would be sent again and again by clients with a queue, and an
answer they do not know would stop them.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from eta_schemas import (
    RUN_LEVEL_EVENTS,
    CanonicalEvent,
    EventAttributes,
    EventType,
    Identifier,
    SourceConfidence,
    SourceType,
    TaskStatus,
    TaskType,
)
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from eta_api.changes import record_change
from eta_api.db import utcnow
from eta_api.erasure import deleted_among, hold_runs
from eta_api.models import Event, Run, Task, TaskDependency
from eta_api.reducer import TIMING_VERSION, RunState, reduce_run, reduce_task

ItemStatus = Literal["accepted", "duplicate", "conflict"]
RUN_DELETED = "the run was deleted; the event was not stored"


@dataclass
class ItemResult:
    index: int
    event_id: str
    status: ItemStatus
    detail: str | None = None


@dataclass
class IngestResult:
    accepted: int = 0
    duplicates: int = 0
    conflicts: int = 0
    #: Those of the conflicts whose run was deleted.
    discarded: int = 0
    items: list[ItemResult] = field(default_factory=list)


class BatchValidationError(Exception):
    def __init__(self, errors: list[dict[str, Any]]) -> None:
        super().__init__(f"{len(errors)} invalid event(s)")
        self.errors = errors


class WorkspaceMismatchError(Exception):
    def __init__(self, indices: list[int]) -> None:
        super().__init__("event workspace_id does not match the authenticated workspace")
        self.indices = indices


class _MovedOnError(Exception):
    """A run was deleted, or a task reported in another run, since this batch was compared with
    what is stored. Doing it again gives the right answer."""


class TaskRunConflictError(Exception):
    def __init__(self, details: list[str]) -> None:
        super().__init__("task_id already belongs to a different run")
        self.details = details


_IDENTIFIER: TypeAdapter[str] = TypeAdapter(Identifier)


def insert_into(session: Session, model: Any) -> Any:
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        return postgresql.insert(model)
    if dialect == "sqlite":
        return sqlite.insert(model)
    raise RuntimeError(f"unsupported database dialect {dialect!r}")


def canonical_payload(ev: CanonicalEvent) -> tuple[dict[str, Any], str]:
    payload = ev.model_dump(mode="json")
    if payload["attributes"]["task_key"] is None:
        # Added after events were first stored: leaving it out keeps their digests, so that a
        # replay is still recognised as a duplicate.
        del payload["attributes"]["task_key"]
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return payload, digest


def _known_id(raw: dict[str, Any]) -> str | None:
    """The event's id for an error message, unless it is something else in the wrong place."""
    try:
        return _IDENTIFIER.validate_python(raw.get("event_id"))
    except ValidationError:
        return None


def validate_batch(raw_events: list[dict[str, Any]], workspace_id: str) -> list[CanonicalEvent]:
    events: list[CanonicalEvent] = []
    errors: list[dict[str, Any]] = []
    mismatched: list[int] = []
    for i, raw in enumerate(raw_events):
        try:
            ev = CanonicalEvent.model_validate(raw)
        except ValidationError as exc:
            errors.append(
                {
                    "index": i,
                    "event_id": _known_id(raw),
                    "errors": [
                        {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
                        for e in exc.errors(include_url=False, include_input=False)
                    ],
                }
            )
            continue
        if ev.workspace_id is not None and ev.workspace_id != workspace_id:
            mismatched.append(i)
            continue
        events.append(ev.model_copy(update={"workspace_id": workspace_id}))
    if mismatched:
        raise WorkspaceMismatchError(mismatched)
    if errors:
        raise BatchValidationError(errors)
    return events


def ingest_events(
    session: Session, workspace_id: str, raw_events: list[dict[str, Any]]
) -> IngestResult:
    events = validate_batch(raw_events, workspace_id)
    for _ in range(4):
        try:
            return _store(session, workspace_id, events)
        except _MovedOnError:
            session.rollback()
    return _store(session, workspace_id, events)


def _store(session: Session, workspace_id: str, events: list[CanonicalEvent]) -> IngestResult:
    result = IngestResult()
    deleted = deleted_among(session, workspace_id, {ev.run_id for ev in events})

    # --- task -> run consistency (task_id is unique per workspace) -------------------------
    batch_task_run: dict[str, str] = {}
    problems: list[str] = []
    for ev in events:
        if ev.run_id in deleted:
            continue
        prev = batch_task_run.setdefault(ev.task_id, ev.run_id)
        if prev != ev.run_id:
            problems.append(f"task {ev.task_id!r} appears with more than one run")
    existing_tasks = _runs_of(session, workspace_id, batch_task_run)
    for task_id, run_id in batch_task_run.items():
        if task_id in existing_tasks and existing_tasks[task_id] != run_id:
            problems.append(f"task {task_id!r} already belongs to another run than {run_id!r}")
    if problems:
        raise TaskRunConflictError(problems)

    # --- dedupe against stored events and within the batch ---------------------------------
    ids = [ev.event_id for ev in events]
    stored_hash: dict[str, str] = {
        event_id: digest
        for event_id, digest in session.execute(
            select(Event.event_id, Event.payload_sha256).where(
                Event.workspace_id == workspace_id, Event.event_id.in_(ids)
            )
        )
    }
    to_insert: list[dict[str, Any]] = []
    touched_tasks: dict[str, str] = {}
    now = utcnow()
    for i, ev in enumerate(events):
        if ev.run_id in deleted:
            result.conflicts += 1
            result.discarded += 1
            result.items.append(ItemResult(i, ev.event_id, "conflict", RUN_DELETED))
            continue
        payload, digest = canonical_payload(ev)
        if ev.event_id in stored_hash:
            if stored_hash[ev.event_id] == digest:
                result.duplicates += 1
                result.items.append(ItemResult(i, ev.event_id, "duplicate"))
            else:
                result.conflicts += 1
                result.items.append(
                    ItemResult(
                        i,
                        ev.event_id,
                        "conflict",
                        "event_id already stored with different content; original kept",
                    )
                )
            continue
        stored_hash[ev.event_id] = digest
        result.accepted += 1
        result.items.append(ItemResult(i, ev.event_id, "accepted"))
        touched_tasks[ev.task_id] = ev.run_id
        to_insert.append(
            {
                "workspace_id": workspace_id,
                "event_id": ev.event_id,
                "schema_version": ev.schema_version,
                "run_id": ev.run_id,
                "task_id": ev.task_id,
                "workflow_id": ev.workflow_id,
                "event_type": ev.event_type.value,
                "source_type": ev.source_type.value,
                "occurred_at": ev.occurred_at,
                "observed_at": ev.observed_at,
                "received_at": now,
                "sequence": ev.sequence,
                "payload_sha256": digest,
                "payload": payload,
            }
        )

    if not to_insert:
        session.commit()
        return result
    accepted = {item.index for item in result.items if item.status == "accepted"}
    _check_dependencies(session, workspace_id, events, accepted)

    # --- ensure parent rows, insert events -------------------------------------------------
    run_ids = sorted(set(touched_tasks.values()))
    session.execute(
        insert_into(session, Run)
        .values([{"workspace_id": workspace_id, "run_id": r} for r in run_ids])
        .on_conflict_do_nothing()
    )
    # From here on nobody can delete them. What was deleted up to now shows here.
    if len(hold_runs(session, workspace_id, run_ids)) < len(run_ids) or deleted_among(
        session, workspace_id, run_ids
    ):
        raise _MovedOnError
    session.execute(
        insert_into(session, Task)
        .values(
            [
                {"workspace_id": workspace_id, "task_id": t, "run_id": r, "anomalies": []}
                for t, r in sorted(touched_tasks.items())
            ]
        )
        .on_conflict_do_nothing()
    )
    if _runs_of(session, workspace_id, touched_tasks) != touched_tasks:
        raise _MovedOnError  # reported in another run at the same time
    for chunk_start in range(0, len(to_insert), 500):
        session.execute(
            insert_into(session, Event)
            .values(to_insert[chunk_start : chunk_start + 500])
            .on_conflict_do_nothing(index_elements=["workspace_id", "event_id"])
        )

    _recompute(session, workspace_id, sorted(touched_tasks), run_ids)
    record_change(session, workspace_id, run_ids=run_ids, task_ids=sorted(touched_tasks))
    session.commit()
    return result


def _runs_of(session: Session, workspace_id: str, task_ids: Iterable[str]) -> dict[str, str]:
    rows = session.execute(
        select(Task.task_id, Task.run_id).where(
            Task.workspace_id == workspace_id, Task.task_id.in_(list(task_ids))
        )
    )
    return {task_id: run_id for task_id, run_id in rows}


def _check_dependencies(
    session: Session, workspace_id: str, events: list[CanonicalEvent], new: set[int]
) -> None:
    """Both ends of a dependency must belong to the same run and workflow.

    An upstream task that is not known yet is accepted, because events may arrive in any order;
    until it is reported in the same run, forecasts name it as missing.
    """
    added = [
        (i, ev, upstream)
        for i, ev in enumerate(events)
        if i in new
        and ev.event_type is EventType.DEPENDENCY_ADDED
        and (upstream := ev.attributes.upstream_task_id) is not None
    ]
    if not added:
        return
    known: dict[str, tuple[str, str | None]] = {
        task_id: (run_id, workflow_id)
        for task_id, run_id, workflow_id in session.execute(
            select(Task.task_id, Task.run_id, Task.workflow_id).where(
                Task.workspace_id == workspace_id, Task.task_id.in_({u for _, _, u in added})
            )
        )
    }
    for ev in events:
        run_id, workflow_id = known.get(ev.task_id, (ev.run_id, None))
        known[ev.task_id] = (run_id, workflow_id or ev.workflow_id)
    errors: list[dict[str, Any]] = []
    for i, ev, upstream in added:
        run_id, workflow_id = known.get(upstream, (ev.run_id, None))
        problem = None
        if run_id != ev.run_id:
            problem = f"upstream task {upstream!r} belongs to another run than {ev.run_id!r}"
        elif None not in (workflow_id, ev.workflow_id) and workflow_id != ev.workflow_id:
            problem = (
                f"upstream task {upstream!r} belongs to another workflow than {ev.workflow_id!r}"
            )
        if problem:
            where = ["attributes", "upstream_task_id"]
            detail = {"loc": where, "msg": problem, "type": "dependency_scope"}
            errors.append({"index": i, "event_id": ev.event_id, "errors": [detail]})
    if errors:
        raise BatchValidationError(errors)


def rebuild_task_timing(session: Session, chunk: int = 500) -> int:
    """Re-derive tasks stored by an older reducer. Returns the number rebuilt."""
    done = 0
    while True:
        rows = session.execute(
            select(Task.workspace_id, Task.task_id, Task.run_id)
            .where(or_(Task.timing_version.is_(None), Task.timing_version < TIMING_VERSION))
            .order_by(Task.workspace_id, Task.task_id)
            .limit(chunk)
        ).all()
        if not rows:
            return done
        by_workspace: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for workspace_id, task_id, run_id in rows:
            by_workspace[workspace_id].append((task_id, run_id))
        for workspace_id, found in by_workspace.items():
            _recompute(session, workspace_id, [t for t, _ in found], sorted({r for _, r in found}))
        session.commit()
        done += len(rows)


_ENUMS = {
    "event_type": EventType,
    "source_type": SourceType,
    "source_confidence": SourceConfidence,
    "status": TaskStatus,
    "task_type": TaskType,
}


def restore_event(payload: dict[str, Any], occurred_at: Any, observed_at: Any) -> CanonicalEvent:
    """Rebuild a stored event without validating it again.

    Every payload passed validation when it was accepted, and a long task is read back on every
    batch, where validation took most of the time.
    """
    fields = dict(payload)
    for name, enum in _ENUMS.items():
        if (value := fields.get(name)) is not None:
            fields[name] = enum(value)
    fields["occurred_at"], fields["observed_at"] = occurred_at, observed_at
    fields["attributes"] = EventAttributes.model_construct(**fields["attributes"])
    return CanonicalEvent.model_construct(**fields)


def _load_events(
    session: Session, workspace_id: str, column: Any, keys: list[str], *conditions: Any
) -> dict[str, list[CanonicalEvent]]:
    grouped: dict[str, list[CanonicalEvent]] = defaultdict(list)
    rows = session.execute(
        select(column, Event.payload, Event.occurred_at, Event.observed_at).where(
            Event.workspace_id == workspace_id, column.in_(keys), *conditions
        )
    )
    for key, payload, occurred_at, observed_at in rows:
        grouped[key].append(restore_event(payload, occurred_at, observed_at))
    return grouped


def _run_state(
    session: Session, workspace_id: str, run_id: str, run_events: list[CanonicalEvent]
) -> RunState:
    """The same state as reducing every event of the run, read with one aggregate instead.

    A run can hold many thousands of events and is touched by every batch of every agent, while
    its row is locked.
    """
    state = reduce_run(run_id, run_events)
    here = (Event.workspace_id == workspace_id, Event.run_id == run_id)
    state.event_count, state.last_event_at = session.execute(
        select(func.count(), func.max(Event.occurred_at)).where(*here)
    ).one()
    if state.finished_at is None and state.event_count:
        state.status = "running"
    named = (*here, Event.workflow_id.is_not(None))
    names = list(session.scalars(select(Event.workflow_id).where(*named).distinct()))
    if len(names) > 1:  # the latest one wins, in the stable event order
        rows = session.execute(
            select(
                Event.occurred_at,
                Event.sequence,
                Event.observed_at,
                Event.event_id,
                Event.workflow_id,
            ).where(*named)
        )
        names = [max((at, seq or 0, seen, eid, name) for at, seq, seen, eid, name in rows)[4]]
    state.workflow_id = names[0] if names else None
    return state


def _recompute(
    session: Session, workspace_id: str, task_ids: list[str], run_ids: list[str]
) -> None:
    now = utcnow()
    # Lock touched task rows (no-op on SQLite, which serialises writers) so concurrent batches
    # for the same task recompute one after another from the full committed history.
    tasks = {
        t.task_id: t
        for t in session.scalars(
            select(Task)
            .where(Task.workspace_id == workspace_id, Task.task_id.in_(task_ids))
            .order_by(Task.task_id)
            .with_for_update(key_share=True)
        )
    }
    by_task = _load_events(session, workspace_id, Event.task_id, task_ids)
    for task_id in task_ids:
        row = tasks[task_id]
        st = reduce_task(task_id, row.run_id, by_task[task_id])
        for name in (
            "workflow_id",
            "parent_task_id",
            "agent_id",
            "attempt",
            "queued_at",
            "first_started_at",
            "started_at",
            "finished_at",
            "last_event_at",
            "source_type",
            "source_name",
            "provider",
            "model_id",
            "task_type",
            "task_category",
            "event_count",
            "active_seconds",
            "waiting_seconds",
            "blocked_seconds",
            "active_since",
            "idle_since",
            "start_features",
            "task_key",
            "resource_pool",
            "end_reason",
        ):
            setattr(row, name, getattr(st, name))
        row.timing_version = TIMING_VERSION
        row.status = st.status.value
        row.anomalies = list(st.anomalies)
        row.updated_at = now

        session.execute(
            delete(TaskDependency).where(
                TaskDependency.workspace_id == workspace_id,
                TaskDependency.downstream_task_id == task_id,
            )
        )
        for upstream, provenance in sorted(st.upstream.items()):
            session.add(
                TaskDependency(
                    workspace_id=workspace_id,
                    downstream_task_id=task_id,
                    upstream_task_id=upstream,
                    run_id=row.run_id,
                    provenance=provenance,
                )
            )

    # Lock runs before reading their events: a batch that waited here must see what the other
    # one committed. FOR NO KEY UPDATE, because inserting tasks holds a key-share lock on the run
    # and two batches adding tasks to one run would deadlock on a full FOR UPDATE.
    runs = {
        r.run_id: r
        for r in session.scalars(
            select(Run)
            .where(Run.workspace_id == workspace_id, Run.run_id.in_(run_ids))
            .order_by(Run.run_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    }
    run_level = Event.event_type.in_([e.value for e in RUN_LEVEL_EVENTS])
    by_run = _load_events(session, workspace_id, Event.run_id, run_ids, run_level)
    for run_id in run_ids:
        run = runs[run_id]
        rs = _run_state(session, workspace_id, run_id, by_run[run_id])
        run.workflow_id = rs.workflow_id
        run.status = rs.status
        run.started_at = rs.started_at
        run.finished_at = rs.finished_at
        run.last_event_at = rs.last_event_at
        run.event_count = rs.event_count
        run.updated_at = now
    session.flush()
