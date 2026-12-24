from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import uuid4

from eta_schemas import Identifier
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from eta_api.api_models import (
    RunOut,
    WorkflowCreate,
    WorkflowDetail,
    WorkflowForecastOut,
    WorkflowGraphOut,
    WorkflowGraphPut,
    WorkflowList,
    WorkflowOut,
)
from eta_api.auth import SLOW, Reader, Reporter
from eta_api.config import Settings
from eta_api.deps import FeedDep, get_now, get_session, settings_dep
from eta_api.erasure import hold_runs
from eta_api.forecasting import ONE_AT_A_TIME, Histories
from eta_api.graphs import (
    Graph,
    InvalidGraphError,
    StaleRevisionError,
    WorkflowGraphIn,
    create_workflow,
    load_graph,
    put_graph,
)
from eta_api.listing import list_workflows
from eta_api.models import Run
from eta_api.routes.forecasts import parse_quantiles
from eta_api.workflows import (
    build_plan,
    describe_edges,
    describe_nodes,
    find_run,
    forecast_workflow,
    latest_forecast,
    reusable_forecast,
)

router = APIRouter(prefix="/v1/workflows", tags=["workflows"])
SessionDep = Annotated[Session, Depends(get_session)]
RunQuery = Annotated[
    Identifier | None, Query(description="Run to look at; default: the run that started last")
]
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    401: {"description": "Missing or invalid API key"},
    404: {"description": "No such workflow, or no such run of it, in this workspace"},
}


def _etag(revision: int) -> str:
    return f'"{revision}"'


def _graph_fields(graph: Graph) -> dict[str, Any]:
    return {
        "workflow_id": graph.workflow_id,
        "name": graph.name,
        "revision": graph.revision,
        "created_at": graph.created_at,
        **graph.definition,
    }


def _locate(
    session: Session, workspace_id: str, workflow_id: str, run_id: str | None
) -> tuple[Graph | None, Run | None]:
    """The declared graph and the selected run; 404 unless the workflow (and run) exist here."""
    graph = load_graph(session, workspace_id, workflow_id)
    run = find_run(session, workspace_id, workflow_id, run_id)
    if run is None and run_id is not None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"run {run_id!r} of workflow {workflow_id!r} not found"
        )
    if run is None and graph is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"workflow {workflow_id!r} not found")
    return graph, run


@router.get("", response_model=WorkflowList, responses={401: NOT_FOUND[401]})
def get_workflows(
    principal: Reader,
    session: SessionDep,
    now: Annotated[datetime, Depends(get_now)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=10**9)] = 0,
) -> WorkflowList:
    """Declared workflows and those only seen in events, most recently active first, with their
    latest run and its last stored forecast. Computes nothing."""
    items, total = list_workflows(session, principal.workspace_id, limit, offset)
    return WorkflowList(items=items, limit=limit, offset=offset, total=total, as_of=now)


@router.post(
    "",
    response_model=WorkflowOut,
    status_code=status.HTTP_201_CREATED,
    responses={401: NOT_FOUND[401], 409: {"description": "The workflow already exists"}},
)
def post_workflow(
    body: WorkflowCreate, principal: Reporter, session: SessionDep, feed: FeedDep
) -> WorkflowOut:
    """Create a workflow without a graph. Optional: PUT on its graph creates it as well."""
    workflow_id = body.workflow_id or f"wf_{uuid4().hex}"
    if not create_workflow(session, principal.workspace_id, workflow_id, body.name):
        raise HTTPException(status.HTTP_409_CONFLICT, f"workflow {workflow_id!r} already exists")
    feed.announce()
    return WorkflowOut(workflow_id=workflow_id, name=body.name, revision=0)


@router.put(
    "/{workflow_id}/graph",
    response_model=WorkflowGraphPut,
    responses={
        401: NOT_FOUND[401],
        409: {"description": "Dependency cycle, or If-Match is not the current revision"},
        422: {"description": "Invalid graph: duplicate, unknown or self-dependent tasks"},
    },
)
def put_workflow_graph(
    workflow_id: Identifier,
    body: WorkflowGraphIn,
    principal: Reporter,
    session: SessionDep,
    feed: FeedDep,
    response: Response,
    if_match: Annotated[
        str | None,
        Header(
            description="Revision being replaced, as returned in ETag, or * to replace any. "
            "Required to change an existing graph."
        ),
    ] = None,
) -> WorkflowGraphPut:
    """Declare the complete graph. It applies to every unfinished run of the workflow.

    Sending the current graph again changes nothing, so it can be declared at every start.
    """
    expected = if_match.strip().strip('"') if if_match is not None else None
    try:
        graph, changed = put_graph(session, principal.workspace_id, workflow_id, body, expected)
    except InvalidGraphError as exc:
        issues = [
            {"kind": i.kind, "message": i.message, "task_keys": i.task_ids} for i in exc.issues
        ]
        detail: dict[str, Any] = {"message": str(exc), "issues": issues}
        if exc.cycle is not None and len(issues) == 1:
            raise HTTPException(status.HTTP_409_CONFLICT, detail | {"cycle": exc.cycle}) from exc
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail) from exc
    except StaleRevisionError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"message": str(exc), "current_revision": exc.current},
            headers={"ETag": _etag(exc.current)},
        ) from exc
    if changed:
        feed.announce()
    response.headers["ETag"] = _etag(graph.revision)
    return WorkflowGraphPut.model_validate({**_graph_fields(graph), "changed": changed})


@router.get("/{workflow_id}/graph", response_model=WorkflowGraphOut, responses=NOT_FOUND)
def get_workflow_graph(
    workflow_id: str, principal: Reader, session: SessionDep, response: Response
) -> WorkflowGraphOut:
    """The declared graph; its revision is also the ETag."""
    graph = load_graph(session, principal.workspace_id, workflow_id)
    if graph is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"workflow {workflow_id!r} has no declared graph"
        )
    response.headers["ETag"] = _etag(graph.revision)
    return WorkflowGraphOut.model_validate(_graph_fields(graph))


@router.get("/{workflow_id}", response_model=WorkflowDetail, responses=NOT_FOUND)
def get_workflow(
    workflow_id: str, principal: Reader, session: SessionDep, run_id: RunQuery = None
) -> WorkflowDetail:
    """Declared graph, task states of one run and that run's last stored forecast."""
    graph, run = _locate(session, principal.workspace_id, workflow_id, run_id)
    plan = build_plan(session, run, graph) if run else None
    stored = latest_forecast(session, run) if run else None
    return WorkflowDetail(
        workflow_id=workflow_id,
        name=graph.name if graph else workflow_id,
        graph=WorkflowGraphOut.model_validate(_graph_fields(graph)) if graph else None,
        run=RunOut.model_validate(run) if run else None,
        tasks=describe_nodes(plan) if plan else [],
        dependencies=describe_edges(plan) if plan else [],
        omitted_finished_tasks=plan.omitted if plan else 0,
        latest_forecast=WorkflowForecastOut.model_validate(stored.result) if stored else None,
    )


@router.get(
    "/{workflow_id}/forecast",
    dependencies=SLOW,
    response_model=WorkflowForecastOut,
    responses={**NOT_FOUND, 400: {"description": "Malformed quantiles"}},
)
def get_workflow_forecast(
    workflow_id: str,
    principal: Reader,
    session: SessionDep,
    settings: Annotated[Settings, Depends(settings_dep)],
    quantiles: Annotated[list[float], Depends(parse_quantiles)],
    now: Annotated[datetime, Depends(get_now)],
    run_id: RunQuery = None,
    max_age_seconds: Annotated[
        float | None,
        Query(
            ge=0,
            le=3600,
            description="Accept the last stored forecast if it is at most this old and nothing "
            "was reported since. Without it a new one is always computed.",
        ),
    ] = None,
) -> WorkflowForecastOut:
    """Forecast the rest of one run: start and finish of every task, completion, bottlenecks,
    and why the forecast changed. Computed from the current state and stored as a snapshot.

    A view that is kept up to date should pass ``max_age_seconds``: clients watching the same run
    then share one snapshot per change instead of storing one each."""

    def reusable(graph: Graph | None, run: Run | None) -> WorkflowForecastOut | None:
        if max_age_seconds is None:
            return None
        return reusable_forecast(session, run, graph, quantiles, now, max_age_seconds)

    if max_age_seconds is not None:
        if stored := reusable(*_locate(session, principal.workspace_id, workflow_id, run_id)):
            return stored
        # Nothing is held while waiting for the turn: the pool has few connections.
        session.rollback()
        session.expunge_all()
    with ONE_AT_A_TIME:  # read the state only once it is this request's turn
        histories = Histories(session, principal.workspace_id, now, settings)
        graph, run = _locate(session, principal.workspace_id, workflow_id, run_id)
        if (stored := reusable(graph, run)) is not None:
            return stored
        if run is not None and not hold_runs(session, principal.workspace_id, [run.run_id]):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"run {run.run_id!r} was deleted")
        return forecast_workflow(session, workflow_id, run, graph, quantiles, now, histories)
