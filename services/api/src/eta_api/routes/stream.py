"""Live changes: a stream, and the same as a plain request for clients that cannot keep one."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import exists, select
from sqlalchemy.orm import Session
from starlette.types import Receive, Send
from starlette.types import Scope as AsgiScope

from eta_api.auth import PrincipalDep
from eta_api.changes import (
    ChangesOut,
    Scope,
    StreamRefusedError,
    Subscription,
    current_seq,
    read_changes,
)
from eta_api.db import Database, utcnow
from eta_api.deps import FeedDep, get_db, get_session
from eta_api.models import Run, Task, Workflow

router = APIRouter(prefix="/v1", tags=["live"])
DbDep = Annotated[Database, Depends(get_db)]
WorkflowQuery = Annotated[str | None, Query(description="Only this workflow: its runs and graph")]
RunQuery = Annotated[str | None, Query(description="Only this run and its tasks")]
TaskQuery = Annotated[str | None, Query(description="Only this task, not what it depends on")]

NOT_FOUND: dict[int | str, dict[str, Any]] = {
    401: {"description": "Missing or invalid API key"},
    404: {"description": "No such workflow, run or task in this workspace"},
}


def _scope(
    db: Database,
    workspace_id: str,
    workflow_id: str | None,
    run_id: str | None,
    task_id: str | None,
) -> Scope:
    """What to follow; 404 unless it exists in the authenticated workspace."""

    def missing(kind: str, ident: str) -> HTTPException:
        return HTTPException(status.HTTP_404_NOT_FOUND, f"{kind} {ident!r} not found")

    with db.sessionmaker() as session:
        if task_id is not None:
            task = session.get(Task, (workspace_id, task_id))
            if task is None or run_id not in (None, task.run_id):
                raise missing("task", task_id)
            run_id = task.run_id
        if run_id is not None:
            run = session.get(Run, (workspace_id, run_id))
            if run is None or workflow_id not in (None, run.workflow_id):
                raise missing("run", run_id)
            workflow_id = run.workflow_id
        elif workflow_id is not None:
            declared = exists().where(
                Workflow.workspace_id == workspace_id, Workflow.workflow_id == workflow_id
            )
            seen = exists().where(Run.workspace_id == workspace_id, Run.workflow_id == workflow_id)
            if not session.scalar(select(declared | seen)):
                raise missing("workflow", workflow_id)
    return Scope(workspace_id, workflow_id, run_id, task_id)


class EventStream(StreamingResponse):
    """Gives its subscription back however it ends, even if it never began to send."""

    media_type = "text/event-stream"

    def __init__(self, subscription: Subscription) -> None:
        super().__init__(
            subscription.messages(),
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )
        self.subscription = subscription

    async def __call__(self, scope: AsgiScope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.subscription.release()


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={
        **NOT_FOUND,
        200: {
            "description": "Server-sent events: `ready` first, then `change` (data: the schema "
            "of `GET /v1/changes`), `heartbeat`, and `closing` with a reason",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        503: {"description": "Too many open streams, or the server is shutting down"},
    },
)
async def get_stream(
    principal: PrincipalDep,
    db: DbDep,
    feed: FeedDep,
    workflow_id: WorkflowQuery = None,
    run_id: RunQuery = None,
    task_id: TaskQuery = None,
    last_event_id: Annotated[
        str | None, Header(description="Resume after this message; its `id`")
    ] = None,
) -> EventStream:
    """Follow changes in the workspace, one workflow, one run or one task.

    A message says what changed and its present state, not every step in between: what happens
    within a short interval is combined. Load what you show after `ready`, and again when a
    `change` names it. With `Last-Event-ID`, `ready` has `resumed: true` and everything that
    changed in the meantime follows in one message.
    """
    scope = await run_in_threadpool(
        _scope, db, principal.workspace_id, workflow_id, run_id, task_id
    )
    since = int(last_event_id) if last_event_id and last_event_id.isdecimal() else None
    try:
        return EventStream(await feed.subscribe(scope, principal.key_id, since))
    except StreamRefusedError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, str(exc), headers={"Retry-After": "10"}
        ) from exc


@router.get("/changes", response_model=ChangesOut, responses=NOT_FOUND)
def get_changes(
    principal: PrincipalDep,
    session: Annotated[Session, Depends(get_session)],
    db: DbDep,
    since: Annotated[
        int | None,
        Query(ge=0, description="`seq` of the previous answer. Without it only `seq` is returned"),
    ] = None,
    workflow_id: WorkflowQuery = None,
    run_id: RunQuery = None,
    task_id: TaskQuery = None,
) -> ChangesOut:
    """What changed since a number: the fallback for clients that cannot keep a stream open.

    If `seq` comes back lower than `since`, or `truncated` is true, load everything again.
    """
    scope = _scope(db, principal.workspace_id, workflow_id, run_id, task_id)
    seq = current_seq(session, principal.workspace_id)
    if since is None or since > seq:  # a higher number is not from this database
        return ChangesOut(seq=seq, as_of=utcnow(), truncated=since is not None)
    changes = read_changes(session, principal.workspace_id, since)
    return scope.select(changes) or ChangesOut(seq=changes.seq, as_of=changes.as_of)
