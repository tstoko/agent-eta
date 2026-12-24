from __future__ import annotations

import math
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from eta_api.api_models import (
    CalibrationOut,
    RunForecastHistory,
    TaskForecastBatch,
    TaskForecastHistory,
    TaskForecastOut,
    TaskForecastRequest,
)
from eta_api.auth import PrincipalDep
from eta_api.config import Settings
from eta_api.deps import get_now, get_session, settings_dep
from eta_api.forecasting import (
    ONE_AT_A_TIME,
    Histories,
    Selection,
    calibration,
    forecast_task,
)
from eta_api.graphs import load_graph
from eta_api.listing import refresh_task_forecasts, run_forecast_history, task_forecast_history
from eta_api.models import Run, Task
from eta_api.workflows import schedule_task, state_seq

router = APIRouter(prefix="/v1", tags=["forecasts"])
SessionDep = Annotated[Session, Depends(get_session)]
SpreadQuery = Annotated[
    bool,
    Query(
        description="Instead of a page, `limit` forecasts evenly spread over the whole time, "
        "including the first and the last"
    ),
]
MAX_QUANTILES = 20


def parse_quantiles(
    quantiles: Annotated[
        str, Query(description="Comma-separated probabilities between 0 and 1, at most 20")
    ] = "0.5,0.8,0.9",
) -> list[float]:
    try:
        values = sorted({float(part) for part in quantiles.split(",")})
    except ValueError:
        values = []
    valid = all(math.isfinite(q) and 0 < q < 1 for q in values)
    if not values or not valid or quantiles.count(",") >= MAX_QUANTILES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"quantiles must be 1 to {MAX_QUANTILES} comma-separated numbers strictly between "
            "0 and 1, for example 0.5,0.8,0.9",
        )
    return values


@router.get(
    "/tasks/{task_id}/forecast",
    response_model=TaskForecastOut,
    responses={
        400: {"description": "Malformed quantiles"},
        401: {"description": "Missing or invalid API key"},
        404: {"description": "Task not found in this workspace"},
    },
)
def get_task_forecast(
    task_id: str,
    principal: PrincipalDep,
    session: SessionDep,
    settings: Annotated[Settings, Depends(settings_dep)],
    quantiles: Annotated[list[float], Depends(parse_quantiles)],
    now: Annotated[datetime, Depends(get_now)],
) -> TaskForecastOut:
    """Remaining time from this workspace's own comparable history. Stores a snapshot.

    A task that has not started, or is waiting, gets a start and finish time when its workflow
    graph determines them; ``waiting_for`` names the unfinished tasks it depends on.
    """
    with ONE_AT_A_TIME:  # read the state only once it is this request's turn
        task = session.get(Task, (principal.workspace_id, task_id))
        if task is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"task {task_id!r} not found")
        histories = Histories(session, principal.workspace_id, now, settings)
        run = session.get(Run, (task.workspace_id, task.run_id), populate_existing=True)
        assert run is not None
        seq = state_seq(run, load_graph(session, task.workspace_id, run.workflow_id))
        schedule = schedule_task(session, task, quantiles, now, histories)
        result = forecast_task(session, task, quantiles, now, histories, schedule, seq)
        session.commit()
    return TaskForecastOut.model_validate(result)


@router.post(
    "/tasks/forecasts",
    response_model=TaskForecastBatch,
    responses={401: {"description": "Missing or invalid API key"}},
)
def refresh_forecasts(
    body: TaskForecastRequest,
    principal: PrincipalDep,
    session: SessionDep,
    settings: Annotated[Settings, Depends(settings_dep)],
    now: Annotated[datetime, Depends(get_now)],
) -> TaskForecastBatch:
    """The current forecasts of several open tasks, for a view that is kept up to date.

    A stored forecast is reused if it is at most ``max_age_seconds`` old and nothing was reported
    since that could change it; otherwise a new one is computed and stored. Clients watching the
    same tasks therefore share snapshots. Unknown tasks are left out.
    """
    forecasts, computed = refresh_task_forecasts(
        session, principal.workspace_id, set(body.task_ids), body.max_age_seconds, now, settings
    )
    return TaskForecastBatch(as_of=now, forecasts=forecasts, computed=computed)


@router.get(
    "/tasks/{task_id}/forecasts",
    response_model=TaskForecastHistory,
    responses={
        401: {"description": "Missing or invalid API key"},
        404: {"description": "Task not found in this workspace"},
    },
)
def get_task_forecasts(
    task_id: str,
    principal: PrincipalDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    spread: SpreadQuery = False,
) -> TaskForecastHistory:
    """Forecasts stored for this task while it was open, made for itself or as part of its
    workflow, and its actual finish. Computes and stores nothing."""
    task = session.get(Task, (principal.workspace_id, task_id))
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"task {task_id!r} not found")
    return task_forecast_history(session, task, limit, offset, spread)


@router.get(
    "/runs/{run_id}/forecasts",
    response_model=RunForecastHistory,
    responses={
        401: {"description": "Missing or invalid API key"},
        404: {"description": "Run not found in this workspace"},
    },
)
def get_run_forecasts(
    run_id: str,
    principal: PrincipalDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    spread: SpreadQuery = False,
) -> RunForecastHistory:
    """Workflow forecasts stored for this run, why each differs from the one before, and the
    run's actual finish. Computes and stores nothing."""
    run = session.get(Run, (principal.workspace_id, run_id))
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"run {run_id!r} not found")
    return run_forecast_history(session, run, limit, offset, spread)


@router.get("/metrics/calibration", response_model=CalibrationOut)
def get_calibration(
    principal: PrincipalDep,
    session: SessionDep,
    target_type: str | None = None,
    source_type: str | None = None,
    selection: Selection = "first",
) -> CalibrationOut:
    """Stored forecasts compared with what actually happened, for this workspace only."""
    return CalibrationOut.model_validate(
        calibration(
            session,
            principal.workspace_id,
            target_type=target_type,
            source_type=source_type,
            selection=selection,
        )
    )
