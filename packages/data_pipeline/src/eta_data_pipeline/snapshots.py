"""Immutable, content-addressed training snapshots (DATA_INGESTION.md §5.9, §8).

Only records from sources cleared for ``derived_model_training`` in the *current* catalogue,
in the public namespace, with a verified successful outcome and a measured duration, enter a
snapshot. Everything excluded is counted by reason in the snapshot card.

``include_unsuccessful`` adds executions with a measured time but no verified success (failed,
cancelled, timed out, unknown). They are history for survival estimates only: the stored outcome
keeps them apart from success labels.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Any

from eta_api.models import DatasetRecord, TrainingSnapshot, TrainingSnapshotRecord
from eta_api.permissions import shared_training_allowed
from eta_data_sources import Catalogue, Use
from sqlalchemy import select
from sqlalchemy.orm import Session

from eta_data_pipeline.rights import hold_sources, refusal, require_snapshot

SUCCESS_COMPLETIONS = ("confirmed", "observed")


def create_snapshot(
    session: Session,
    catalogue: Catalogue,
    *,
    name: str,
    target_type: str,
    sources: list[str] | None = None,
    time_semantics: list[str] | None = None,
    include_unsuccessful: bool = False,
) -> TrainingSnapshot:
    names = [s.source_id for s in catalogue.sources]
    rows = hold_sources(session, names)
    eligible_sources = {
        s for s in names if refusal(catalogue, rows.get(s), s, Use.DERIVED_MODEL_TRAINING) is None
    }
    #: Workspaces that agreed to the use of their data outside of it.
    agreed: dict[str | None, bool] = {}
    wanted = set(sources) if sources else None
    excluded: Counter[str] = Counter()
    kept: list[str] = []
    per_source: Counter[str] = Counter()
    unsuccessful: Counter[str] = Counter()
    stmt = (
        select(
            DatasetRecord.record_id,
            DatasetRecord.source_id,
            DatasetRecord.namespace,
            DatasetRecord.outcome,
            DatasetRecord.completion_verification,
            DatasetRecord.duration_seconds,
            DatasetRecord.time_semantics,
            DatasetRecord.workspace_id,
        )
        .where(DatasetRecord.target_type == target_type)
        .order_by(DatasetRecord.record_id)
    )
    for rid, src, ns, outcome, comp, dur, sem, workspace_id in session.execute(stmt):
        if wanted is not None and src not in wanted:
            continue
        if ns != "public":
            # Only public data is used in this version, with or without permission. Both are
            # counted, so that it shows if anybody begins to write such records.
            if workspace_id not in agreed:
                agreed[workspace_id] = shared_training_allowed(session, workspace_id)
            excluded[
                "not_public_namespace" if agreed[workspace_id] else "workspace_without_permission"
            ] += 1
        elif src not in eligible_sources:
            excluded[f"rights_not_cleared_for_training:{src}"] += 1
        elif time_semantics and sem not in time_semantics:
            excluded["time_semantics_not_selected"] += 1
        elif include_unsuccessful and outcome != "success" and dur is not None:
            kept.append(rid)
            per_source[src] += 1
            unsuccessful[outcome] += 1
        elif outcome != "success":
            excluded[f"outcome_{outcome}"] += 1
        elif comp not in SUCCESS_COMPLETIONS:
            excluded[f"completion_{comp}"] += 1
        elif dur is None:
            excluded["duration_missing"] += 1
        else:
            kept.append(rid)
            per_source[src] += 1

    definition: dict[str, Any] = {
        "target_type": target_type,
        "sources_requested": sorted(wanted) if wanted else "all",
        "time_semantics": sorted(time_semantics) if time_semantics else "all",
        "namespace": "public",
        "required_use": Use.DERIVED_MODEL_TRAINING.value,
        "label": "successful duration (outcome=success, completion in confirmed|observed)",
        "catalogue_version": catalogue.catalogue_version,
        "catalogue_digest": catalogue.digest(),
    }
    if include_unsuccessful:  # absent otherwise, so success-only snapshot ids do not change
        definition["unsuccessful"] = "outcome != success with measured time (never a label)"
    digest = hashlib.sha256(json.dumps(definition, sort_keys=True).encode())
    for rid in kept:
        digest.update(rid.encode())
    snapshot_id = digest.hexdigest()

    existing = session.get(TrainingSnapshot, snapshot_id)
    if existing is not None:
        return require_snapshot(session, snapshot_id, catalogue)
    card = {
        "records": len(kept),
        "records_by_source": dict(sorted(per_source.items())),
        "excluded_by_reason": dict(sorted(excluded.items())),
        **(
            {"unsuccessful_by_outcome": dict(sorted(unsuccessful.items()))}
            if include_unsuccessful
            else {}
        ),
        "sources": {
            s.source_id: {
                "licence": s.licence,
                "rights_status": s.rights_status.value,
                "attribution": s.attribution,
                "known_limitations": s.known_limitations,
            }
            for s in catalogue.sources
            if s.source_id in per_source
        },
    }
    snap = TrainingSnapshot(
        snapshot_id=snapshot_id,
        name=name,
        definition=definition,
        card=card,
        record_count=len(kept),
    )
    session.add(snap)
    session.flush()
    for i in range(0, len(kept), 1000):
        session.add_all(
            TrainingSnapshotRecord(snapshot_id=snapshot_id, record_id=rid)
            for rid in kept[i : i + 1000]
        )
        session.flush()
    session.commit()
    return snap
