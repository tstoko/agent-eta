from __future__ import annotations

from typing import Annotated

from eta_schemas import EventBatch
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from eta_api.api_models import IngestItem, IngestResponse
from eta_api.auth import Reporter
from eta_api.deps import FeedDep, get_session
from eta_api.ingest import (
    BatchValidationError,
    TaskRunConflictError,
    WorkspaceMismatchError,
    ingest_events,
)

router = APIRouter(prefix="/v1", tags=["events"])


@router.post(
    "/events",
    response_model=IngestResponse,
    responses={
        401: {"description": "Missing or invalid API key"},
        403: {
            "description": "The key lacks the scope `ingest`, or an event's workspace_id is not "
            "the authenticated workspace"
        },
        409: {"description": "task_id already belongs to another run"},
        422: {"description": "One or more events failed validation; nothing was stored"},
    },
)
def post_events(
    batch: EventBatch,
    principal: Reporter,
    session: Annotated[Session, Depends(get_session)],
    feed: FeedDep,
) -> IngestResponse:
    """Ingest a batch of canonical events (max 1000). Atomic and idempotent.

    Events of a run that was deleted are not stored: they are answered with `conflict`, and the
    others of the batch are stored as usual."""
    try:
        res = ingest_events(session, principal.workspace_id, batch.events)
    except WorkspaceMismatchError as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {"message": str(exc), "indices": exc.indices},
        ) from exc
    except BatchValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"message": "invalid events; nothing stored", "invalid": exc.errors},
        ) from exc
    except TaskRunConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"message": str(exc), "details": exc.details}
        ) from exc
    if res.accepted:
        feed.announce()
    return IngestResponse(
        workspace_id=principal.workspace_id,
        accepted=res.accepted,
        duplicates=res.duplicates,
        conflicts=res.conflicts,
        discarded=res.discarded,
        items=[IngestItem(**vars(i)) for i in res.items],
    )
