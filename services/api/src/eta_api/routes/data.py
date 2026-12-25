"""What is stored, taking it along, deleting it, and for how long it is kept."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from eta_api import logs
from eta_api.api_models import (
    MAX_DAYS,
    DeletedRunOut,
    RetentionIn,
    RetentionOut,
    RetentionPreview,
    SharedTrainingIn,
    SharedTrainingOut,
    StoredData,
)
from eta_api.auth import SLOW, Admin, Principal, Reader
from eta_api.config import Settings
from eta_api.db import Database, utcnow
from eta_api.deps import FeedDep, get_db, get_now, get_session, settings_dep
from eta_api.erasure import delete_run
from eta_api.export import MEDIA_TYPE, ExportBusyError, ExportResponse, ExportSlots
from eta_api.models import (
    DeletedRun,
    Event,
    Prediction,
    RetentionSettings,
    Run,
    Task,
    Workflow,
    WorkflowForecast,
)
from eta_api.permissions import (
    STATEMENT,
    STATEMENT_VERSION,
    decide,
    last_decision,
    shared_training_allowed,
)
from eta_api.retention import last_finished, preview

router = APIRouter(prefix="/v1", tags=["data"])
log = logging.getLogger("eta_api.audit")
SessionDep = Annotated[Session, Depends(get_session)]
Days = Annotated[int | None, Query(ge=1, le=MAX_DAYS)]


def _audit(principal: Principal, action: str, **fields: Any) -> None:
    """Who did it and how much it was; not which run, because its name is the user's."""
    who = {"workspace_id": principal.workspace_id, "key_id": principal.key_id}
    logs.write(log, logging.INFO, action, **who, **fields)


@router.get("/stored", response_model=StoredData)
def get_stored(
    principal: Reader, session: SessionDep, now: Annotated[datetime, Depends(get_now)]
) -> StoredData:
    """How much is stored for this workspace, and since when."""

    def count(model: Any, *conditions: Any) -> int:
        here = model.workspace_id == principal.workspace_id
        return session.scalar(select(func.count()).select_from(model).where(here, *conditions)) or 0

    return StoredData(
        workspace_id=principal.workspace_id,
        as_of=now,
        runs=count(Run),
        tasks=count(Task, Task.status != "unknown"),
        events=count(Event),
        workflows=count(Workflow),
        task_forecasts=count(Prediction),
        workflow_forecasts=count(WorkflowForecast),
        deleted_runs=count(DeletedRun),
        oldest_run_at=session.scalar(
            select(func.min(Run.updated_at)).where(Run.workspace_id == principal.workspace_id)
        ),
    )


@router.get(
    "/export",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "One JSON object per line, described in `docs/export-format.md`. The "
            "last line has `type: end`; without it the file is incomplete",
            "content": {MEDIA_TYPE: {"schema": {"type": "string"}}},
        }
    },
)
def get_export(
    principal: Admin, request: Request, db: Annotated[Database, Depends(get_db)]
) -> ExportResponse:
    """Everything stored for this workspace, as of one moment: events, runs, tasks, dependencies,
    workflows with all graph revisions, forecasts and settings. No API keys.

    The `event` of every line with `type: event` can be sent to `POST /v1/events` again, in the
    order of the file, here or in another workspace."""
    slots: ExportSlots = request.app.state.exports
    try:
        slots.take(principal.workspace_id)
    except ExportBusyError as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, str(exc), headers={"Retry-After": "10"}
        ) from exc
    _audit(principal, "export")
    return ExportResponse(db, principal.workspace_id, slots)


@router.delete(
    "/runs/{run_id}",
    dependencies=SLOW,
    response_model=DeletedRunOut,
    responses={404: {"description": "Run not found in this workspace"}},
)
def remove_run(run_id: str, principal: Admin, session: SessionDep, feed: FeedDep) -> DeletedRunOut:
    """Delete a run for good, with its events, tasks, dependencies and forecasts, and forecasts of
    other runs that name one of its tasks. Later forecasts do not use it as history.

    Events that arrive for it later are not stored. A declared workflow stays: it describes all of
    its runs. Copies in backups and exports are not affected."""
    done = delete_run(session, principal.workspace_id, run_id)
    if done is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"run {run_id!r} not found")
    feed.announce()
    _audit(principal, "run deleted", events=done.events, tasks=done.tasks)
    return DeletedRunOut(run_id=run_id, **vars(done))


def _retention(session: Session, workspace_id: str, settings: Settings) -> RetentionOut:
    row = session.get(RetentionSettings, workspace_id)
    interval = settings.retention_interval_seconds
    return RetentionOut(
        run_days=row.run_days if row else None,
        forecast_days=row.forecast_days if row else None,
        updated_at=row.updated_at if row else None,
        checked_every_seconds=interval or None,
        last_checked_at=last_finished(session),
    )


SettingsDep = Annotated[Settings, Depends(settings_dep)]


@router.get("/settings/retention", response_model=RetentionOut)
def get_retention(principal: Admin, session: SessionDep, settings: SettingsDep) -> RetentionOut:
    """How long this workspace keeps its data. `null`: until somebody deletes it, which is the
    default."""
    return _retention(session, principal.workspace_id, settings)


@router.put("/settings/retention", response_model=RetentionOut)
def put_retention(
    body: RetentionIn, principal: Admin, session: SessionDep, settings: SettingsDep
) -> RetentionOut:
    """Set both periods; `null` keeps for ever. What is already older is deleted at the next check,
    without asking again: `GET /v1/settings/retention/preview` says how much that is.

    Runs count from the last event received, forecasts from when they were made. A forecast is
    deleted with its run in any case. Runs that are still open are never deleted."""
    row = session.get(RetentionSettings, principal.workspace_id)
    if row is None:
        row = RetentionSettings(workspace_id=principal.workspace_id)
        session.add(row)
    row.run_days, row.forecast_days, row.updated_at = body.run_days, body.forecast_days, utcnow()
    session.commit()
    _audit(principal, "retention set", run_days=body.run_days, forecast_days=body.forecast_days)
    return _retention(session, principal.workspace_id, settings)


@router.get("/settings/retention/preview", response_model=RetentionPreview)
def preview_retention(
    principal: Admin, session: SessionDep, run_days: Days = None, forecast_days: Days = None
) -> RetentionPreview:
    """What the given periods would delete now. Changes nothing."""
    found = preview(session, principal.workspace_id, run_days, forecast_days)
    return RetentionPreview(**vars(found))


def _shared_training(session: Session, workspace_id: str) -> SharedTrainingOut:
    last = last_decision(session, workspace_id)
    return SharedTrainingOut(
        allowed=shared_training_allowed(session, workspace_id),
        decided_at=last.decided_at if last else None,
        statement=STATEMENT,
        statement_version=STATEMENT_VERSION,
        in_use=False,
    )


@router.get("/settings/shared-training", response_model=SharedTrainingOut)
def get_shared_training(principal: Admin, session: SessionDep) -> SharedTrainingOut:
    """Whether this workspace agreed that its timing data may be used outside of it. The default is
    no, and nothing in this version does so in any case."""
    return _shared_training(session, principal.workspace_id)


@router.put(
    "/settings/shared-training",
    response_model=SharedTrainingOut,
    responses={409: {"description": "The statement has changed; read it again"}},
)
def put_shared_training(
    body: SharedTrainingIn, principal: Admin, session: SessionDep
) -> SharedTrainingOut:
    """Record the decision. Agreeing needs the version of the statement that was read."""
    if body.allowed and body.statement_version != STATEMENT_VERSION:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"agreeing needs statement_version {STATEMENT_VERSION!r}, the present text",
        )
    decide(session, principal.workspace_id, body.allowed, "api")
    session.commit()
    _audit(principal, "shared training decided", allowed=body.allowed)
    return _shared_training(session, principal.workspace_id)
