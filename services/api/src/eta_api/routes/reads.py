from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from eta_api.api_models import (
    DependencyOut,
    EventList,
    EventOut,
    RunDetail,
    RunList,
    RunOut,
    TaskDetail,
    TaskOut,
)
from eta_api.auth import PrincipalDep
from eta_api.deps import get_session
from eta_api.models import Event, Run, Task, TaskDependency

router = APIRouter(prefix="/v1", tags=["reads"])
SessionDep = Annotated[Session, Depends(get_session)]


def _task_out(task: Task, upstream: list[str]) -> TaskOut:
    duration = None
    if task.started_at is not None and task.finished_at is not None:
        duration = (task.finished_at - task.started_at).total_seconds()
    return TaskOut.model_validate(
        {
            **{c: getattr(task, c) for c in TaskOut.model_fields if hasattr(task, c)},
            "active_duration_seconds": duration,
            "upstream_task_ids": upstream,
            "anomalies": list(task.anomalies or []),
        }
    )


def _event_out(e: Event) -> EventOut:
    return EventOut(
        event_id=e.event_id,
        event_type=e.event_type,
        occurred_at=e.occurred_at,
        observed_at=e.observed_at,
        received_at=e.received_at,
        sequence=e.sequence,
        payload=e.payload,
    )


def _ordered_events(workspace_id: str):  # type: ignore[no-untyped-def]
    return (
        select(Event)
        .where(Event.workspace_id == workspace_id)
        .order_by(Event.occurred_at, Event.sequence, Event.observed_at, Event.event_id)
    )


def _not_found(kind: str, ident: str) -> HTTPException:
    # Identical response whether the object is absent or belongs to another workspace.
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{kind} {ident!r} not found")


@router.get("/runs", response_model=RunList)
def list_runs(
    principal: PrincipalDep,
    session: SessionDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    workflow_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunList:
    q = select(Run).where(Run.workspace_id == principal.workspace_id)
    if status_filter:
        q = q.where(Run.status == status_filter)
    if workflow_id:
        q = q.where(Run.workflow_id == workflow_id)
    total = session.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = session.scalars(
        q.order_by(Run.last_event_at.desc(), Run.run_id).limit(limit).offset(offset)
    )
    return RunList(
        items=[RunOut.model_validate(r) for r in rows], limit=limit, offset=offset, total=total
    )


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: str, principal: PrincipalDep, session: SessionDep) -> RunDetail:
    ws = principal.workspace_id
    run = session.get(Run, (ws, run_id))
    if run is None:
        raise _not_found("run", run_id)
    tasks = list(
        session.scalars(
            select(Task)
            .where(Task.workspace_id == ws, Task.run_id == run_id)
            .order_by(Task.first_started_at.is_(None), Task.first_started_at, Task.task_id)
        )
    )
    deps = list(
        session.scalars(
            select(TaskDependency)
            .where(TaskDependency.workspace_id == ws, TaskDependency.run_id == run_id)
            .order_by(TaskDependency.downstream_task_id, TaskDependency.upstream_task_id)
        )
    )
    upstream: dict[str, list[str]] = {}
    for d in deps:
        upstream.setdefault(d.downstream_task_id, []).append(d.upstream_task_id)
    return RunDetail(
        **RunOut.model_validate(run).model_dump(),
        tasks=[_task_out(t, upstream.get(t.task_id, [])) for t in tasks],
        dependencies=[
            DependencyOut(
                upstream_task_id=d.upstream_task_id, downstream_task_id=d.downstream_task_id
            )
            for d in deps
        ],
    )


@router.get("/runs/{run_id}/events", response_model=EventList)
def get_run_events(
    run_id: str,
    principal: PrincipalDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EventList:
    ws = principal.workspace_id
    if session.get(Run, (ws, run_id)) is None:
        raise _not_found("run", run_id)
    q = _ordered_events(ws).where(Event.run_id == run_id)
    total = (
        session.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.workspace_id == ws, Event.run_id == run_id)
        )
        or 0
    )
    rows = session.scalars(q.limit(limit).offset(offset))
    return EventList(items=[_event_out(e) for e in rows], limit=limit, offset=offset, total=total)


@router.get("/tasks/{task_id}", response_model=TaskDetail)
def get_task(task_id: str, principal: PrincipalDep, session: SessionDep) -> TaskDetail:
    ws = principal.workspace_id
    task = session.get(Task, (ws, task_id))
    if task is None:
        raise _not_found("task", task_id)
    upstream = list(
        session.scalars(
            select(TaskDependency.upstream_task_id)
            .where(TaskDependency.workspace_id == ws, TaskDependency.downstream_task_id == task_id)
            .order_by(TaskDependency.upstream_task_id)
        )
    )
    events = session.scalars(_ordered_events(ws).where(Event.task_id == task_id).limit(1000))
    return TaskDetail(
        **_task_out(task, upstream).model_dump(), events=[_event_out(e) for e in events]
    )
