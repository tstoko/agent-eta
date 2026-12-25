"""What training snapshots and evaluations were made from, and what happens to them when a part of
that may no longer be used.

A snapshot is content-addressed, so nothing can be taken out of it. Instead it becomes invalid as a
whole, together with every evaluation of it. The rows stay as a record of what was once used; no
function of the pipeline accepts them any more.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from eta_api.db import utcnow
from eta_api.models import (
    DatasetRecord,
    EvaluationRun,
    TrainingSnapshot,
    TrainingSnapshotRecord,
)


@dataclass(frozen=True)
class Invalidated:
    snapshots: tuple[str, ...]
    evaluations: tuple[str, ...]


def snapshots_containing(session: Session, *records: Any) -> set[str]:
    """Snapshots with at least one of the records described by the conditions."""
    return set(
        session.scalars(
            select(TrainingSnapshotRecord.snapshot_id)
            .join(DatasetRecord, DatasetRecord.record_id == TrainingSnapshotRecord.record_id)
            .where(*records)
            .distinct()
        )
    )


def snapshots_of_source(session: Session, source_id: str) -> set[str]:
    """Also those whose records were deleted meanwhile: their card still names the source."""
    by_card = {
        snapshot_id
        for snapshot_id, card in session.execute(
            select(TrainingSnapshot.snapshot_id, TrainingSnapshot.card)
        )
        if source_id in card.get("records_by_source", {})
    }
    return by_card | snapshots_containing(session, DatasetRecord.source_id == source_id)


def invalidate(session: Session, snapshot_ids: Collection[str], reason: str) -> Invalidated:
    """Mark snapshots and all evaluations of them as invalid. Those that already are keep their
    first reason. The caller commits."""
    if not snapshot_ids:
        return Invalidated((), ())
    values = {"invalidated_at": utcnow(), "invalidated_reason": reason[:300]}

    def mark(model: Any, key: Any) -> tuple[str, ...]:
        found = session.scalars(
            update(model)
            .where(model.snapshot_id.in_(snapshot_ids), model.invalidated_at.is_(None))
            .values(**values)
            .returning(key)
            .execution_options(synchronize_session=False)
        )
        return tuple(sorted(found))

    return Invalidated(
        mark(TrainingSnapshot, TrainingSnapshot.snapshot_id),
        mark(EvaluationRun, EvaluationRun.run_id),
    )


def forget_workspace_records(session: Session, workspace_id: str, reason: str) -> Invalidated:
    """Remove a workspace's records from the training data. The caller commits.

    Nothing writes such records in this version. This is here so that nothing can start to do so
    without deletion and withdrawal reaching them.
    """
    of_workspace = DatasetRecord.workspace_id == workspace_id
    done = invalidate(session, snapshots_containing(session, of_workspace), reason)
    session.execute(
        delete(DatasetRecord).where(of_workspace).execution_options(synchronize_session=False)
    )
    return done
