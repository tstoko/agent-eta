"""Deleting runs and workspaces, and keeping what was deleted from coming back.

A run takes its events, tasks, dependencies and forecasts with it. Everything that writes about a
run first holds its row (``hold_runs``), and a deletion locks that row completely, so the two never
overlap: a batch of events or a forecast is either finished before the run is deleted, and deleted
with it, or it finds the run gone.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, fields
from typing import Any, Final

from eta_schemas import DEPENDENCY_EVENTS
from sqlalchemy import Text, cast, delete, exists, func, or_, select, union
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, aliased

from eta_api.changes import record_change
from eta_api.db import Database, insert_into, utcnow
from eta_api.lineage import forget_workspace_records
from eta_api.models import (
    ApiKey,
    DeletedRun,
    Event,
    Prediction,
    Run,
    Task,
    WorkflowForecast,
    Workspace,
)

#: One transaction deletes at most this many runs, and stops adding runs at this many events.
MAX_RUNS: Final = 50
MAX_EVENTS: Final = 5_000

#: Task id -> the runs whose own events name it although it is not one of theirs.
References = Mapping[str, Collection[str]]


@dataclass
class Erased:
    runs: int = 0
    tasks: int = 0
    events: int = 0
    task_forecasts: int = 0
    workflow_forecasts: int = 0
    #: Snapshots of other runs that named a deleted task.
    forecasts_of_other_runs: int = 0
    #: Runs that still name a deleted task, in events they reported themselves.
    runs_still_naming_it: int = 0

    def add(self, other: Erased) -> None:
        for f in fields(self):
            setattr(self, f.name, getattr(self, f.name) + getattr(other, f.name))


def run_digest(workspace_id: str, run_id: str) -> str:
    return hashlib.sha256(f"{workspace_id}\0{run_id}".encode()).hexdigest()


def deleted_among(session: Session, workspace_id: str, run_ids: Iterable[str]) -> set[str]:
    """Those of the runs that somebody deleted."""
    by_digest = {run_digest(workspace_id, r): r for r in run_ids}
    found = session.scalars(
        select(DeletedRun.run_digest).where(
            DeletedRun.workspace_id == workspace_id, DeletedRun.run_digest.in_(by_digest)
        )
    )
    return {by_digest[d] for d in found}


def hold_runs(session: Session, workspace_id: str, run_ids: Collection[str]) -> set[str]:
    """Keep the runs from being deleted until this transaction ends. Returns those that exist.

    The weakest lock there is: it gets in the way of nothing but a deletion. SQLite has no row
    locks; there it only looks, and a write that comes too late fails on its foreign key.
    """
    return set(
        session.scalars(
            select(Run.run_id)
            .where(Run.workspace_id == workspace_id, Run.run_id.in_(run_ids))
            .order_by(Run.run_id)
            .with_for_update(read=True, key_share=True)
        )
    )


def foreign_references(session: Session, workspace_id: str) -> dict[str, set[str]]:
    """Task ids that events name as parent or dependency without their own run having the task.

    Rare: a task cannot depend on one known to be in another run, but it can be reported first.
    Reads all events of the workspace once.
    """
    own = aliased(Task)

    def named_by(name: Any, *conditions: Any) -> Any:
        in_own_run = exists().where(
            own.workspace_id == workspace_id, own.task_id == name, own.run_id == Event.run_id
        )
        return select(name.label("task_id"), Event.run_id).where(
            Event.workspace_id == workspace_id, name.is_not(None), ~in_own_run, *conditions
        )

    dependencies = Event.event_type.in_([e.value for e in DEPENDENCY_EVENTS])
    found: dict[str, set[str]] = defaultdict(set)
    for task_id, run_id in session.execute(
        union(
            named_by(Event.payload["parent_task_id"].as_string()),
            named_by(Event.payload[("attributes", "upstream_task_id")].as_string(), dependencies),
        )
    ):
        found[task_id].add(run_id)
    return found


def _count(session: Session, model: Any, *conditions: Any) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def _erase_foreign_snapshots(
    session: Session, workspace_id: str, named: dict[str, Collection[str]]
) -> int:
    """Delete forecasts of other runs in which one of the task ids occurs."""
    removed = 0
    for task_id, run_ids in named.items():

        def mentions(column: Any, task_id: str = task_id) -> Any:
            return cast(column, Text).contains(task_id, autoescape=True)

        others = select(Task.task_id).where(
            Task.workspace_id == workspace_id, Task.run_id.in_(run_ids)
        )
        for statement in (
            delete(Prediction).where(
                Prediction.workspace_id == workspace_id,
                Prediction.task_id.in_(others),
                or_(mentions(Prediction.waiting_for), mentions(Prediction.limited_by)),
            ),
            delete(WorkflowForecast).where(
                WorkflowForecast.workspace_id == workspace_id,
                WorkflowForecast.run_id.in_(run_ids),
                or_(mentions(WorkflowForecast.result), mentions(WorkflowForecast.inputs)),
            ),
        ):
            result: Any = session.execute(statement.execution_options(synchronize_session=False))
            removed += result.rowcount
    return removed


def erase_runs(
    session: Session, workspace_id: str, run_ids: Collection[str], references: References
) -> Erased:
    """Delete runs whose rows the caller has locked, with everything derived from them."""
    tasks = (Task.workspace_id == workspace_id, Task.run_id.in_(run_ids))
    events = (Event.workspace_id == workspace_id, Event.run_id.in_(run_ids))
    whole = (WorkflowForecast.workspace_id == workspace_id, WorkflowForecast.run_id.in_(run_ids))
    own = (
        Prediction.workspace_id == workspace_id,
        Prediction.task_id.in_(select(Task.task_id).where(*tasks)),
    )
    named: dict[str, Collection[str]] = {}
    if references:
        # Compared here: there can be more references than a statement takes parameters.
        ids = session.scalars(select(Task.task_id).where(*tasks))
        named = {t: set(references[t]) - set(run_ids) for t in ids if t in references}
        named = {t: runs for t, runs in named.items() if runs}
    done = Erased(
        runs=len(run_ids),
        tasks=_count(session, Task, *tasks),
        events=_count(session, Event, *events),
        task_forecasts=_count(session, Prediction, *own),
        workflow_forecasts=_count(session, WorkflowForecast, *whole),
        forecasts_of_other_runs=_erase_foreign_snapshots(session, workspace_id, named),
        runs_still_naming_it=len({run for runs in named.values() for run in runs}),
    )
    session.execute(delete(Event).where(*events).execution_options(synchronize_session=False))
    # The database deletes tasks, dependencies and forecasts along with the run.
    session.execute(
        delete(Run)
        .where(Run.workspace_id == workspace_id, Run.run_id.in_(run_ids))
        .execution_options(synchronize_session=False)
    )
    return done


def delete_run(session: Session, workspace_id: str, run_id: str) -> Erased | None:
    """Delete one run for good; ``None`` if there is none. Commits.

    Events that arrive for it later are refused (see ``ingest_events``). Otherwise a client with
    a queue would bring half of it back a moment after somebody deleted it.
    """
    this = (Run.workspace_id == workspace_id, Run.run_id == run_id)
    if session.scalar(select(Run.run_id).where(*this)) is None:
        session.rollback()
        return None
    # First of all no new events. Agents that report all the time would otherwise share their
    # weak locks among each other and never let the deletion have its turn.
    session.execute(
        insert_into(session, DeletedRun)
        .values(
            workspace_id=workspace_id,
            run_digest=run_digest(workspace_id, run_id),
            deleted_at=utcnow(),
        )
        .on_conflict_do_nothing()
    )
    session.commit()
    if session.scalar(select(Run.run_id).where(*this).with_for_update()) is None:
        session.rollback()
        return None  # somebody else was faster
    done = erase_runs(session, workspace_id, [run_id], foreign_references(session, workspace_id))
    record_change(session, workspace_id, deletion=True)
    session.commit()
    return done


def one_batch(runs: Iterable[tuple[str, int]]) -> list[str]:
    """As many of the runs, given with their event counts, as one transaction should delete."""
    chosen: list[str] = []
    events = 0
    for run_id, count in runs:
        chosen.append(run_id)
        events += count
        if events >= MAX_EVENTS:
            break
    return chosen


def delete_workspace(db: Database, workspace_id: str) -> Erased | None:
    """Delete a workspace and everything in it; ``None`` if there is none.

    In several transactions, so that a large one does not hold up others. The workspace itself
    goes last: after an interruption the same call finishes the rest.
    """
    total = Erased()
    with db.sessionmaker() as session:
        if session.get(Workspace, workspace_id) is None:
            return None
        # First of all nobody can get in any more.
        session.execute(delete(ApiKey).where(ApiKey.workspace_id == workspace_id))
        session.commit()
        # Once through all runs. Requests that were let in before can still add some; those go
        # with the workspace. Asking again until there are none might never end.
        last = ""
        while True:
            runs = session.execute(
                select(Run.run_id, Run.event_count)
                .where(Run.workspace_id == workspace_id, Run.run_id > last)
                .order_by(Run.run_id)
                .limit(MAX_RUNS)
                .with_for_update()
            )
            batch = one_batch((run_id, count) for run_id, count in runs)
            if not batch:
                break
            last = batch[-1]
            total.add(erase_runs(session, workspace_id, batch, {}))
            session.commit()
        for attempts_left in reversed(range(5)):
            try:
                forget_workspace_records(session, workspace_id, "a workspace was deleted")
                session.execute(delete(Workspace).where(Workspace.id == workspace_id))
                session.commit()
                break
            except OperationalError:  # a last batch of events and this waited for each other
                session.rollback()
                if not attempts_left:
                    raise
    return total
