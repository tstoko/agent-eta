"""What may be used right now, withdrawing it, and the record of what was made from it.

The catalogue in the package says what was approved. A withdrawal is recorded in the database and
counts at once and against the catalogue, until that has a *new* review of the source. Everything
that reads imported records for training or evaluation goes through ``require_snapshot``.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from eta_api.db import insert_into, utcnow
from eta_api.lineage import Invalidated, invalidate, snapshots_containing, snapshots_of_source
from eta_api.models import (
    DatasetRecord,
    DatasetRights,
    DataSourceRow,
    EvaluationRun,
    ImportBatch,
    TrainingSnapshot,
    TrainingSnapshotRecord,
)
from eta_api.permissions import shared_training_allowed
from eta_data_sources import Catalogue, RightsError, Use, load_catalogue
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

TRAINING: Final = Use.DERIVED_MODEL_TRAINING
#: Status of a source that is stored here but no longer in the catalogue.
REMOVED: Final = "removed_from_catalogue"
_ROWS_PER_BATCH: Final = 2_000


def hold_sources(session: Session, source_ids: Iterable[str]) -> dict[str, DataSourceRow]:
    """Read sources and keep them from being withdrawn until this transaction ends."""
    rows = session.scalars(
        select(DataSourceRow)
        .where(DataSourceRow.source_id.in_(list(source_ids)))
        .order_by(DataSourceRow.source_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    return {row.source_id: row for row in rows}


def refusal(
    catalogue: Catalogue, row: DataSourceRow | None, source_id: str, use: Use
) -> str | None:
    """Why the source may not be used in this way; ``None`` if it may."""
    source = next((s for s in catalogue.sources if s.source_id == source_id), None)
    if source is None:
        return f"source {source_id!r} is no longer in the catalogue"
    if not source.allows(use):
        return (
            f"source {source_id!r} (rights_status={source.rights_status.value}) is not approved "
            f"for {use.value}"
        )
    if row is not None and row.withdrawn_digest == source.rights_digest():
        return f"source {source_id!r} was withdrawn; using it again needs a new rights review"
    return None


def require_rights(session: Session, catalogue: Catalogue, source_id: str, use: Use) -> None:
    row = hold_sources(session, [source_id]).get(source_id)
    if (why := refusal(catalogue, row, source_id, use)) is not None:
        raise RightsError(why)


def _sources_of(session: Session, snapshot: TrainingSnapshot) -> set[str]:
    stored = session.scalars(
        select(DatasetRecord.source_id)
        .join(TrainingSnapshotRecord, TrainingSnapshotRecord.record_id == DatasetRecord.record_id)
        .where(TrainingSnapshotRecord.snapshot_id == snapshot.snapshot_id)
        .distinct()
    )
    return set(stored) | set(snapshot.card.get("records_by_source", {}))


def require_snapshot(
    session: Session, snapshot_id: str, catalogue: Catalogue | None = None
) -> TrainingSnapshot:
    """The snapshot, if everything in it may still be used. Otherwise it is marked as invalid,
    with its evaluations, and refused."""
    snapshot = session.get(TrainingSnapshot, snapshot_id, populate_existing=True)
    if snapshot is None:
        raise KeyError(f"unknown snapshot {snapshot_id}")
    if snapshot.invalidated_at is not None:
        raise RightsError(
            f"snapshot {snapshot_id[:12]} is invalid since {snapshot.invalidated_at:%Y-%m-%d}: "
            f"{snapshot.invalidated_reason}"
        )
    catalogue = catalogue or load_catalogue()
    sources = _sources_of(session, snapshot)
    rows = hold_sources(session, sources)
    why = [refusal(catalogue, rows.get(s), s, TRAINING) for s in sorted(sources)]
    # Records of a workspace need its own permission as well. Nothing writes such records in this
    # version; one that is here all the same is not used without it.
    for workspace_id in session.scalars(
        select(DatasetRecord.workspace_id)
        .join(TrainingSnapshotRecord, TrainingSnapshotRecord.record_id == DatasetRecord.record_id)
        .where(
            TrainingSnapshotRecord.snapshot_id == snapshot_id,
            DatasetRecord.namespace != "public",
        )
        .distinct()
    ):
        if not shared_training_allowed(session, workspace_id):
            why.append("it contains records of a workspace that has not agreed to it")
    if reasons := [w for w in why if w is not None]:
        reason = "; ".join(dict.fromkeys(reasons))
        invalidate(session, [snapshot_id], reason)
        session.commit()
        raise RightsError(f"snapshot {snapshot_id[:12]} can no longer be used: {reason}")
    return snapshot


def _record_decision(session: Session, source_id: str, status: str, digest: str) -> None:
    session.execute(
        insert_into(session, DatasetRights)
        .values(
            source_id=source_id,
            rights_status=status,
            approved_uses=[],
            reviewed_by=None,
            reviewed_at=str(utcnow().date()),
            rights_digest=digest,
            recorded_at=utcnow(),
        )
        .on_conflict_do_nothing()
    )


def reconcile(session: Session, catalogue: Catalogue) -> dict[str, Invalidated]:
    """Apply the catalogue to what was made earlier: a source that lost its approval, or that is
    no longer listed, takes its snapshots and evaluations with it. Per source. Commits."""
    done: dict[str, Invalidated] = {}
    known = {s.source_id for s in catalogue.sources}
    for row in session.scalars(select(DataSourceRow).order_by(DataSourceRow.source_id)).all():
        source_id = row.source_id
        if source_id not in known and row.rights_status != REMOVED:
            row.rights_status, row.approved_uses = REMOVED, []
            digest = hashlib.sha256(f"{REMOVED}|{row.rights_digest}".encode()).hexdigest()
            _record_decision(session, source_id, REMOVED, digest)
        why = refusal(catalogue, row, source_id, TRAINING)
        if why is None:
            continue
        affected = invalidate(session, snapshots_of_source(session, source_id), why)
        if affected.snapshots or affected.evaluations:
            done[source_id] = affected
    session.commit()
    return done


@dataclass(frozen=True)
class Withdrawn:
    source_id: str
    snapshots: tuple[str, ...]
    evaluations: tuple[str, ...]
    records_deleted: int
    #: Files that still contain something of the source. They have to be dealt with by hand.
    files: tuple[str, ...]


def withdraw(
    session: Session,
    catalogue: Catalogue,
    source_id: str,
    reason: str,
    *,
    delete_records: bool = False,
    root: Path = Path(),
) -> Withdrawn:
    """Stop using a source at once: nothing more is imported from it, and every snapshot and
    evaluation that contains it becomes invalid. Commits."""
    source = catalogue.get(source_id)
    row = session.scalars(
        select(DataSourceRow).where(DataSourceRow.source_id == source_id).with_for_update()
    ).one_or_none()
    if row is None:
        from eta_data_pipeline.importer import sync_source  # local import: avoids a cycle

        sync_source(session, catalogue, source)
        row = session.get_one(DataSourceRow, source_id)
    row.withdrawn_digest = source.rights_digest()
    row.withdrawn_at, row.withdrawn_reason = utcnow(), reason[:200]
    digest = hashlib.sha256(
        f"withdrawn|{row.withdrawn_digest}|{row.withdrawn_at.isoformat()}".encode()
    ).hexdigest()
    _record_decision(session, source_id, "withdrawn", digest)
    session.flush()
    affected = invalidate(
        session, snapshots_of_source(session, source_id), f"source {source_id!r} was withdrawn"
    )
    session.commit()
    deleted = 0
    while delete_records:
        some = (
            select(DatasetRecord.record_id)
            .where(DatasetRecord.source_id == source_id)
            .limit(_ROWS_PER_BATCH)
        )
        result: Any = session.execute(
            delete(DatasetRecord)
            .where(DatasetRecord.record_id.in_(some))
            .execution_options(synchronize_session=False)
        )
        session.commit()
        deleted += result.rowcount
        if result.rowcount == 0:
            break
    return Withdrawn(
        source_id, affected.snapshots, affected.evaluations, deleted, published(source_id, root)
    )


# --- the ledger ----------------------------------------------------------------------------------


def published(source_id: str, root: Path) -> tuple[str, ...]:
    """Files of the repository, and downloads, that contain something of the source."""
    found = []
    for pattern in ("docs/evaluations/**/*.json", "tests/fixtures/sources/*/FIXTURE.json"):
        for path in root.glob(pattern):
            if f'"{source_id}"' in path.read_text(encoding="utf-8"):
                found.append(str(path.relative_to(root)))
    cache = root / ".data" / "source_cache" / source_id
    if cache.is_dir():
        found.append(str(cache.relative_to(root)))
    return tuple(sorted(found))


def _moment(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def ledger(session: Session, catalogue: Catalogue, root: Path = Path()) -> dict[str, Any]:
    """For every source: its rights now and every decision before, what was imported, and every
    snapshot, evaluation and file that contains something of it."""
    rows = {r.source_id: r for r in session.scalars(select(DataSourceRow))}
    records: Counter[str] = Counter()
    for batch_id, n in session.execute(
        select(DatasetRecord.import_batch_id, func.count()).group_by(DatasetRecord.import_batch_id)
    ):
        records[batch_id] = n
    snapshots = list(
        session.scalars(select(TrainingSnapshot).order_by(TrainingSnapshot.created_at))
    )
    evaluations = list(session.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at)))
    out = []
    for source_id in sorted({s.source_id for s in catalogue.sources} | rows.keys()):
        row = rows.get(source_id)
        source = next((s for s in catalogue.sources if s.source_id == source_id), None)
        containing = snapshots_of_source(session, source_id)
        batches = session.scalars(
            select(ImportBatch)
            .where(ImportBatch.source_id == source_id)
            .order_by(ImportBatch.started_at)
        )
        decisions = session.scalars(
            select(DatasetRights)
            .where(DatasetRights.source_id == source_id)
            .order_by(DatasetRights.id)
        )
        out.append(
            {
                "source_id": source_id,
                "title": source.title if source else row.title if row else source_id,
                "licence": source.licence if source else row.licence if row else None,
                "attribution": source.attribution if source else None,
                "rights_status": source.rights_status.value if source else REMOVED,
                "uses_now": [
                    use.value for use in Use if refusal(catalogue, row, source_id, use) is None
                ],
                "withdrawn_at": _moment(row.withdrawn_at) if row else None,
                "withdrawn_reason": row.withdrawn_reason if row else None,
                "decisions": [
                    {
                        "status": d.rights_status,
                        "uses": d.approved_uses,
                        "reviewed_by": d.reviewed_by,
                        "reviewed_at": d.reviewed_at,
                        "recorded_at": _moment(d.recorded_at),
                    }
                    for d in decisions
                ],
                "imports": [
                    {
                        "batch_id": b.batch_id,
                        "artifact": b.artifact_id,
                        "revision": b.source_revision,
                        "input_sha256": b.input_sha256,
                        "transform": f"{b.parser_id}@{b.parser_version}",
                        "status": b.status,
                        "records_accepted": b.records_accepted,
                        "records_stored_now": records[b.batch_id],
                        "quarantined": b.records_quarantined,
                    }
                    for b in batches
                ],
                "snapshots": [
                    {
                        "snapshot_id": s.snapshot_id,
                        "name": s.name,
                        "records_of_source": s.card.get("records_by_source", {}).get(source_id),
                        "invalid": s.invalidated_reason,
                    }
                    for s in snapshots
                    if s.snapshot_id in containing
                ],
                "evaluations": [
                    {
                        "run_id": e.run_id,
                        "evaluator": e.evaluator_version,
                        "snapshot_id": e.snapshot_id,
                        "invalid": e.invalidated_reason,
                    }
                    for e in evaluations
                    if e.snapshot_id in containing
                ],
                "files": list(published(source_id, root)),
            }
        )
    foreign = snapshots_containing(session, DatasetRecord.namespace != "public")
    return {
        "catalogue_version": catalogue.catalogue_version,
        "sources": out,
        #: Must be empty: no workspace data takes part in any training in this version.
        "snapshots_with_workspace_records": sorted(foreign),
    }


def render_ledger(found: dict[str, Any]) -> str:
    """The ledger to read."""
    lines = [
        "# Rights and lineage ledger",
        "",
        f"Catalogue version {found['catalogue_version']}. Snapshots with records of a workspace: "
        f"{len(found['snapshots_with_workspace_records'])}.",
    ]

    def listing(title: str, items: list[str]) -> None:
        lines.append(f"- **{title}:** " + (str(len(items)) if items else "none"))
        lines.extend(f"  - {item}" for item in items)

    def state(entry: dict[str, Any]) -> str:
        return f"INVALID: {entry['invalid']}" if entry["invalid"] else "valid"

    for s in found["sources"]:
        lines += ["", f"## `{s['source_id']}`: {s['title']}", ""]
        lines.append(f"- **Licence:** {s['licence']}")
        lines.append(f"- **May be used for:** {', '.join(s['uses_now']) or 'nothing'}")
        if s["withdrawn_at"]:
            lines.append(f"- **Withdrawn:** {s['withdrawn_at']} ({s['withdrawn_reason']})")
        listing(
            "Decisions",
            [
                f"{d['recorded_at']}: {d['status']}, {', '.join(d['uses']) or 'no use'}"
                + (f", reviewed {d['reviewed_at']} by {d['reviewed_by']}" * bool(d["reviewed_by"]))
                for d in s["decisions"]
            ],
        )
        listing(
            "Imports",
            [
                f"`{b['batch_id']}` {b['artifact']} at `{b['revision'][:12]}`, {b['transform']}: "
                f"{b['records_stored_now']} of {b['records_accepted']} records stored"
                for b in s["imports"]
            ],
        )
        listing(
            "Training snapshots",
            [f"`{x['snapshot_id'][:12]}` {x['name']}: {state(x)}" for x in s["snapshots"]],
        )
        listing(
            "Evaluations",
            [f"`{x['run_id'][:12]}` {x['evaluator']}: {state(x)}" for x in s["evaluations"]],
        )
        listing("Files", [f"`{f}`" for f in s["files"]])
    return "\n".join(lines) + "\n"


def as_json(value: Any) -> str:
    return json.dumps(value, indent=2, default=str)
