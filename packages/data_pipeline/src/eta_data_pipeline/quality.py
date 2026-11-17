"""Per-batch data-quality report: counts, missingness, distributions, suspected duplicates."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from eta_api.models import DatasetRecord, ImportBatch, ImportError_
from eta_evaluation import quantile
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, aliased


def build_report(session: Session, batch_id: str) -> dict[str, Any]:
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        raise KeyError(batch_id)
    by_target: dict[str, Any] = {}
    outcome_counts: dict[str, Counter[str]] = defaultdict(Counter)
    durations: dict[str, list[float]] = defaultdict(list)
    feature_seen: dict[str, Counter[str]] = defaultdict(Counter)
    feature_null: dict[str, Counter[str]] = defaultdict(Counter)
    totals: Counter[str] = Counter()
    ts_quality: dict[str, Counter[str]] = defaultdict(Counter)
    flags: Counter[str] = Counter()
    stmt = select(
        DatasetRecord.target_type,
        DatasetRecord.outcome,
        DatasetRecord.completion_verification,
        DatasetRecord.duration_seconds,
        DatasetRecord.features,
        DatasetRecord.timestamp_quality,
        DatasetRecord.quality_flags,
        DatasetRecord.model_id,
    ).where(DatasetRecord.import_batch_id == batch_id)
    for tt, outcome, comp, dur, feats, tq, qflags, model in session.execute(stmt):
        totals[tt] += 1
        outcome_counts[tt][f"{outcome}/{comp}"] += 1
        ts_quality[tt][tq] += 1
        flags.update(qflags or [])
        if dur is not None:
            durations[tt].append(float(dur))
        for k, v in (feats or {}).items():
            feature_seen[tt][k] += 1
            if v is None:
                feature_null[tt][k] += 1
        feature_seen[tt]["model_id"] += 1
        if model is None:
            feature_null[tt]["model_id"] += 1
    for tt, n in sorted(totals.items()):
        ds = sorted(durations[tt])
        by_target[tt] = {
            "records": n,
            "outcome_completion": dict(sorted(outcome_counts[tt].items())),
            "unverified_or_unknown_terminal": sum(
                c
                for k, c in outcome_counts[tt].items()
                if k.startswith("unknown/") or k.endswith("/unverified")
            ),
            "timestamp_quality": dict(ts_quality[tt]),
            "duration_missing": n - len(ds),
            "duration_seconds": (
                {f"p{int(q * 100)}": quantile(ds, q) for q in (0.0, 0.1, 0.5, 0.9, 0.99, 1.0)}
                if ds
                else None
            ),
            "missing_rate": {
                k: round(feature_null[tt][k] / seen, 4)
                for k, seen in sorted(feature_seen[tt].items())
            },
        }
    quarantine = dict(
        session.execute(
            select(ImportError_.reason, func.count())
            .where(ImportError_.batch_id == batch_id)
            .group_by(ImportError_.reason)
            .order_by(ImportError_.reason)
        ).all()
    )
    return {
        "batch_id": batch_id,
        "source_id": batch.source_id,
        "input_kind": batch.input_kind,
        "rows_read": batch.rows_read,
        "records_by_target_type": by_target,
        "quarantine_by_reason": quarantine,
        "quality_flags": dict(flags),
        "suspected_cross_source_duplicates": suspected_cross_source_duplicates(session, batch_id),
    }


def suspected_cross_source_duplicates(session: Session, batch_id: str) -> int:
    """Records matching another *source's* record on (target, start, duration, model).
    Reported only; never merged (DATA_INGESTION.md §5.4)."""
    other = aliased(DatasetRecord)
    q = (
        select(func.count())
        .select_from(DatasetRecord)
        .join(
            other,
            and_(
                other.source_id != DatasetRecord.source_id,
                other.target_type == DatasetRecord.target_type,
                other.started_at == DatasetRecord.started_at,
                other.duration_seconds == DatasetRecord.duration_seconds,
                other.model_id == DatasetRecord.model_id,
            ),
        )
        .where(DatasetRecord.import_batch_id == batch_id, DatasetRecord.started_at.is_not(None))
    )
    return session.scalar(q) or 0
