from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from eta_api import __version__
from eta_api.api_models import (
    DependencyOut,
    EventList,
    EventOut,
    RunDetail,
    RunList,
    RunOut,
    SessionOut,
    TaskDetail,
    TaskFilterValues,
    TaskList,
    TaskListItem,
    TaskOut,
)
from eta_api.auth import AnyKey, Reader, scope_names
from eta_api.deps import get_now, get_session
from eta_api.listing import (
    IS_TASK,
    RunsOf,
    TaskStateFilter,
    blockers,
    filter_values,
    latest_task_forecasts,
    state_condition,
    workflow_names,
)
from eta_api.models import Event, Run, Task, TaskDependency, Workspace

router = APIRouter(prefix="/v1", tags=["reads"])
SessionDep = Annotated[Session, Depends(get_session)]


def _task_out(task: Task, upstream: list[str]) -> TaskOut:
    duration = None if task.finished_at is None else task.active_seconds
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


Order = Annotated[
    Literal["asc", "desc"], Query(description="Oldest first (the stable event order) or newest")
]


def _ordered_events(workspace_id: str, order: str = "asc") -> Select[Event]:
    # A missing sequence counts as 0, as in the reducer; databases disagree on where nulls go.
    columns: tuple[Any, ...] = (
        Event.occurred_at,
        func.coalesce(Event.sequence, 0),
        Event.observed_at,
        Event.event_id,
    )
    if order == "desc":
        columns = tuple(c.desc() for c in columns)
    return select(Event).where(Event.workspace_id == workspace_id).order_by(*columns)


def _event_page(
    session: Session, workspace_id: str, condition: Any, limit: int, offset: int, order: str
) -> EventList:
    total = session.scalar(
        select(func.count()).select_from(Event).where(Event.workspace_id == workspace_id, condition)
    )
    rows = session.scalars(
        _ordered_events(workspace_id, order).where(condition).limit(limit).offset(offset)
    )
    return EventList(
        items=[_event_out(e) for e in rows], limit=limit, offset=offset, total=total or 0
    )


def _not_found(kind: str, ident: str) -> HTTPException:
    # Identical response whether the object is absent or belongs to another workspace.
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{kind} {ident!r} not found")


@router.get("/runs", response_model=RunList)
def list_runs(
    principal: Reader,
    session: SessionDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    workflow_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=10**9)] = 0,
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
def get_run(run_id: str, principal: Reader, session: SessionDep) -> RunDetail:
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
    principal: Reader,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0, le=10**9)] = 0,
    order: Order = "asc",
) -> EventList:
    ws = principal.workspace_id
    if session.get(Run, (ws, run_id)) is None:
        raise _not_found("run", run_id)
    return _event_page(session, ws, Event.run_id == run_id, limit, offset, order)


@router.get("/tasks", response_model=TaskList)
def list_tasks(
    principal: Reader,
    session: SessionDep,
    now: Annotated[datetime, Depends(get_now)],
    state: Annotated[
        TaskStateFilter | None,
        Query(
            description="open: not known to have ended. waiting: not running yet or not at the "
            "moment. unsuccessful: failed or cancelled. unverified: the source lost sight of it "
            "and its end is unknown; not part of open."
        ),
    ] = None,
    source_type: str | None = None,
    provider: str | None = None,
    model_id: str | None = None,
    task_type: str | None = None,
    workflow_id: str | None = None,
    run_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10**9)] = 0,
) -> TaskList:
    """Tasks of all runs, latest activity first, with what each one is waiting for now and the
    last stored forecast of the open ones. Computes nothing: ``POST /v1/tasks/forecasts`` does."""
    ws = principal.workspace_id
    conditions = [Task.workspace_id == ws, IS_TASK]
    if state is not None:
        conditions.append(state_condition(state))
    wanted = {
        Task.source_type: source_type,
        Task.provider: provider,
        Task.model_id: model_id,
        Task.task_type: task_type,
        Task.workflow_id: workflow_id,
        Task.run_id: run_id,
    }
    conditions += [column == value for column, value in wanted.items() if value]
    total = session.scalar(select(func.count()).select_from(Task).where(*conditions)) or 0
    tasks = list(
        session.scalars(
            select(Task)
            .where(*conditions)
            .order_by(Task.last_event_at.desc(), Task.task_id)
            .limit(limit)
            .offset(offset)
        )
    )
    upstream = _upstream(session, ws, [t.task_id for t in tasks])
    runs = RunsOf(session, ws, tasks)
    waiting_for = blockers(session, tasks, runs)
    forecasts = latest_task_forecasts(session, ws, tasks, runs)
    names = workflow_names(session, ws, tasks)
    return TaskList(
        items=[
            TaskListItem(
                **_task_out(t, upstream[t.task_id]).model_dump(),
                workflow_name=names.get(t.workflow_id or ""),
                waiting_for=waiting_for.get(t.task_id, []),
                forecast=forecasts.get(t.task_id),
            )
            for t in tasks
        ],
        limit=limit,
        offset=offset,
        total=total,
        as_of=now,
    )


@router.get("/task-filters", response_model=TaskFilterValues)
def get_task_filters(principal: Reader, session: SessionDep) -> TaskFilterValues:
    """Values that a list of tasks can be filtered by."""
    return filter_values(session, principal.workspace_id)


@router.get("/tasks/{task_id}", response_model=TaskDetail)
def get_task(
    task_id: str,
    principal: Reader,
    session: SessionDep,
    include_events: Annotated[
        bool, Query(description="Without them, the history of a long task is not read")
    ] = True,
) -> TaskDetail:
    ws = principal.workspace_id
    task = session.get(Task, (ws, task_id))
    if task is None:
        raise _not_found("task", task_id)
    first = _ordered_events(ws).where(Event.task_id == task_id).limit(1000)
    events = session.scalars(first) if include_events else ()
    return TaskDetail(
        **_task_out(task, _upstream(session, ws, [task_id])[task_id]).model_dump(),
        events=[_event_out(e) for e in events],
    )


@router.get("/tasks/{task_id}/events", response_model=EventList)
def get_task_events(
    task_id: str,
    principal: Reader,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0, le=10**9)] = 0,
    order: Order = "asc",
) -> EventList:
    ws = principal.workspace_id
    if session.get(Task, (ws, task_id)) is None:
        raise _not_found("task", task_id)
    return _event_page(session, ws, Event.task_id == task_id, limit, offset, order)


def _upstream(session: Session, workspace_id: str, task_ids: list[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {t: [] for t in task_ids}
    for downstream, upstream in session.execute(
        select(TaskDependency.downstream_task_id, TaskDependency.upstream_task_id)
        .where(
            TaskDependency.workspace_id == workspace_id,
            TaskDependency.downstream_task_id.in_(task_ids),
        )
        .order_by(TaskDependency.downstream_task_id, TaskDependency.upstream_task_id)
    ):
        found[downstream].append(upstream)
    return found


@router.get("/session", response_model=SessionOut)
def get_session_info(
    principal: AnyKey, session: SessionDep, now: Annotated[datetime, Depends(get_now)]
) -> SessionOut:
    """Which workspace the caller's key belongs to and what it may do. Works with every valid
    key, so a client can check one with this."""
    workspace = session.get(Workspace, principal.workspace_id)
    return SessionOut.model_validate(
        {
            "workspace_id": principal.workspace_id,
            "workspace_name": workspace.name if workspace else principal.workspace_id,
            "auth_mode": principal.auth_mode,
            "scopes": scope_names(principal.scopes),
            "server_version": __version__,
            "as_of": now,
        }
    )
