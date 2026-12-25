"""Permission to use a workspace's data outside of that workspace.

Nothing in this version does. The decision is recorded all the same, and asked for at every place
that could combine data of several workspaces, so that a later version cannot begin to do so for
anybody who was never asked. No record means no.
"""

from __future__ import annotations

from typing import Final, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from eta_api.db import utcnow
from eta_api.lineage import Invalidated, forget_workspace_records
from eta_api.models import TrainingPermission

#: Change the version together with the text: an old answer does not count for a new question.
STATEMENT_VERSION: Final = "1"
STATEMENT: Final = (
    "The operator of this server may use timing data of this workspace (durations, outcomes, task "
    "types, model names and token counts, but no identifiers, prompts or outputs) together with "
    "that of other workspaces to improve forecasts for everybody. This can be withdrawn at any "
    "time. Everything built from the data before is then marked invalid and no longer used."
)


def last_decision(session: Session, workspace_id: str) -> TrainingPermission | None:
    return session.scalars(
        select(TrainingPermission)
        .where(TrainingPermission.workspace_id == workspace_id)
        .order_by(TrainingPermission.id.desc())
        .limit(1)
    ).first()


def shared_training_allowed(session: Session, workspace_id: str | None) -> bool:
    """Whether the workspace agreed, to the present text, and has not withdrawn."""
    if workspace_id is None:
        return False
    last = last_decision(session, workspace_id)
    return last is not None and last.allowed and last.statement_version == STATEMENT_VERSION


def decide(
    session: Session, workspace_id: str, allowed: bool, via: Literal["api", "cli"]
) -> Invalidated:
    """Record a decision. Withdrawing also takes back what was already used. The caller commits."""
    session.add(
        TrainingPermission(
            workspace_id=workspace_id,
            allowed=allowed,
            statement_version=STATEMENT_VERSION,
            decided_at=utcnow(),
            recorded_via=via,
        )
    )
    session.flush()
    if allowed:
        return Invalidated((), ())
    return forget_workspace_records(session, workspace_id, "permission was withdrawn")
