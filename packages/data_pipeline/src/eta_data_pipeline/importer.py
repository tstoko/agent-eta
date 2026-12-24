"""Resumable, idempotent, rights-gated metadata-only import (DATA_INGESTION.md §5).

Flow per batch: rights gate -> input hash check -> streaming parse -> quarantine rules ->
deterministic record IDs -> chunked commits with a line checkpoint -> manifest + quality report.

* Idempotent: ``record_id = sha256(source_id | source_revision | record_key)``; replays insert
  nothing new. The batch ID is derived from (source, input hash, parser, parser version).
* Resumable: each chunk commits records, quarantine rows and ``lines_committed`` atomically. A
  re-run continues after the checkpoint; parsers re-read earlier lines to rebuild aggregate
  state but nothing at or before the checkpoint is written again.
* Quarantine rows hold a reason code and a hash reference only.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from eta_api.models import (
    DataQualityReport,
    DatasetRecord,
    DatasetRights,
    DataSourceRow,
    ImportBatch,
    ImportError_,
)
from eta_data_sources import Catalogue, Source, Use
from eta_data_sources.parsers import PARSERS, Parsed, ParseItem, Rejection, open_lines
from eta_data_sources.parsers.base import Parser, h
from eta_schemas import HISTORY_SCHEMA_VERSION
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from eta_data_pipeline.cache import artifact_path, verify
from eta_data_pipeline.rights import reconcile, require_rights
from eta_data_pipeline.validate import quarantine_reasons

log = logging.getLogger("eta_data_pipeline.import")
DEFAULT_CHUNK = 5000


class SimulatedCrash(RuntimeError):
    """Test hook: abort an import after N committed chunks."""


@dataclass(frozen=True)
class ImportInput:
    path: Path
    input_kind: Literal["pinned_artifact", "fixture"]
    input_sha256: str
    upstream_sha256: str
    artifact_id: str
    revision: str
    compression: str


@dataclass
class ImportSummary:
    batch_id: str
    source_id: str
    status: str
    already_completed: bool = False
    run_new_records: int = 0
    run_duplicate_records: int = 0
    run_new_quarantined: int = 0
    totals: dict[str, int] = field(default_factory=dict)
    manifest: dict[str, Any] | None = None


def pinned_input(cache_dir: Path, source: Source, artifact_id: str) -> ImportInput:
    a = source.artifact(artifact_id)
    return ImportInput(
        path=artifact_path(cache_dir, source, a),
        input_kind="pinned_artifact",
        input_sha256=a.sha256,
        upstream_sha256=a.sha256,
        artifact_id=a.artifact_id,
        revision=a.revision,
        compression=a.compression,
    )


def fixture_input(fixture_dir: Path) -> ImportInput:
    meta = json.loads((fixture_dir / "FIXTURE.json").read_text())
    return ImportInput(
        path=fixture_dir / meta["file"],
        input_kind="fixture",
        input_sha256=meta["fixture_sha256"],
        upstream_sha256=meta["upstream"]["sha256"],
        artifact_id=meta["upstream"]["artifact_id"],
        revision=meta["upstream"]["revision"],
        compression="none",
    )


def _insert(session: Session, model: Any) -> Any:
    name = session.get_bind().dialect.name
    return (postgresql if name == "postgresql" else sqlite).insert(model)


def sync_source(session: Session, catalogue: Catalogue, source: Source) -> None:
    """Upsert the catalogue entry and append the rights decision if it is new."""
    row = session.get(DataSourceRow, source.source_id)
    entry = json.loads(source.model_dump_json())
    if row is None:
        row = DataSourceRow(source_id=source.source_id)
        session.add(row)
    row.title = source.title
    row.licence = source.licence
    row.rights_status = source.rights_status.value
    row.approved_uses = [u.value for u in source.approved_uses]
    row.rights_digest = source.rights_digest()
    row.catalogue_version = catalogue.catalogue_version
    row.entry = entry
    row.synced_at = datetime.now(UTC)
    session.flush()
    session.execute(
        _insert(session, DatasetRights)
        .values(
            source_id=source.source_id,
            rights_status=source.rights_status.value,
            approved_uses=[u.value for u in source.approved_uses],
            reviewed_by=source.rights_reviewed_by,
            reviewed_at=str(source.rights_reviewed_at) if source.rights_reviewed_at else None,
            rights_digest=source.rights_digest(),
            recorded_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing()
    )


def sync_all(session: Session, catalogue: Catalogue) -> None:
    for s in catalogue.sources:
        sync_source(session, catalogue, s)
    session.commit()
    reconcile(session, catalogue)


def record_id(source_id: str, revision: str, record_key: str) -> str:
    return hashlib.sha256(f"{source_id}|{revision}|{record_key}".encode()).hexdigest()


class _LineCounter:
    def __init__(self, it: Iterator[tuple[int, str]]) -> None:
        self._it = it
        self.last = 0

    def __iter__(self) -> Iterator[tuple[int, str]]:
        for line_no, text in self._it:
            self.last = line_no
            yield line_no, text


class UnreadableSourceError(RuntimeError):
    """A parser met something it cannot handle. Says where, and never what."""


def _parsed(parser: Parser, lines: _LineCounter, source_id: str) -> Iterator[ParseItem]:
    try:
        yield from parser.parse(lines)
    except Exception as exc:
        # The error itself can quote the source, so it is neither shown nor kept as the cause.
        kind = type(exc).__name__
        message = f"{source_id}: {parser.parser_id} failed at line {lines.last} with {kind}"
    else:
        return
    raise UnreadableSourceError(message)


def run_import(
    session: Session,
    catalogue: Catalogue,
    source_id: str,
    inp: ImportInput,
    *,
    chunk_size: int = DEFAULT_CHUNK,
    replay: bool = False,
    fail_after_chunks: int | None = None,
) -> ImportSummary:
    source = catalogue.get(source_id)
    source.require(Use.LOCAL_RESEARCH)  # deny by default: review_required/rejected stop here
    require_rights(session, catalogue, source_id, Use.LOCAL_RESEARCH)  # or withdrawn
    session.rollback()
    if source.parser is None or source.parser not in PARSERS:
        raise ValueError(f"source {source_id!r} has no registered parser")
    parser = PARSERS[source.parser]()
    verify(inp.path, inp.input_sha256)

    sync_source(session, catalogue, source)
    batch_id = h(source_id, inp.input_sha256, parser.parser_id, parser.version, n=32)
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        batch = ImportBatch(
            batch_id=batch_id,
            source_id=source_id,
            artifact_id=inp.artifact_id,
            source_revision=inp.revision,
            input_sha256=inp.input_sha256,
            upstream_sha256=inp.upstream_sha256,
            input_kind=inp.input_kind,
            parser_id=parser.parser_id,
            parser_version=parser.version,
            extraction_mode="metadata_only",
            rights_digest=source.rights_digest(),
            status="running",
            lines_committed=0,
        )
        session.add(batch)
        session.commit()
    elif batch.status == "completed" and not replay:
        return ImportSummary(
            batch_id,
            source_id,
            "completed",
            already_completed=True,
            totals=_totals(session, batch_id),
            manifest=batch.manifest,
        )

    batch.status = "running"
    batch.rights_digest = source.rights_digest()
    session.commit()
    checkpoint = 0 if replay else batch.lines_committed
    summary = ImportSummary(batch_id, source_id, "running")
    scope = [u.value for u in source.approved_uses]
    lines = _LineCounter(open_lines(inp.path, inp.compression))

    buffer: list[ParseItem] = []
    current: int | None = None
    chunks = 0
    for item in _parsed(parser, lines, source_id):
        if item.line_no <= checkpoint:
            continue
        if current is not None and item.line_no != current and len(buffer) >= chunk_size:
            require_rights(session, catalogue, source_id, Use.LOCAL_RESEARCH)
            _flush(session, batch, inp, buffer, current, scope, summary)
            buffer = []
            chunks += 1
            if fail_after_chunks is not None and chunks >= fail_after_chunks:
                batch.status = "interrupted"
                session.commit()
                raise SimulatedCrash(f"stopped after {chunks} chunk(s)")
        buffer.append(item)
        current = item.line_no
    require_rights(session, catalogue, source_id, Use.LOCAL_RESEARCH)
    _flush(session, batch, inp, buffer, max(current or 0, lines.last), scope, summary)

    totals = _totals(session, batch_id)
    batch.rows_read = lines.last
    batch.records_accepted = totals["records"]
    batch.records_quarantined = totals["quarantined"]
    batch.records_duplicate = summary.run_duplicate_records
    batch.finished_at = datetime.now(UTC)
    batch.manifest = build_manifest(session, catalogue, source, batch, totals)

    from eta_data_pipeline.quality import build_report  # local import: avoids a cycle

    # The batch is only marked completed together with its quality report, in one commit.
    session.add(DataQualityReport(batch_id=batch_id, report=build_report(session, batch_id)))
    batch.status = "completed"
    session.commit()
    summary.status = "completed"
    summary.totals = totals
    summary.manifest = batch.manifest
    log.info(
        "import %s source=%s new=%d dup=%d quarantined=%d",
        batch_id,
        source_id,
        summary.run_new_records,
        summary.run_duplicate_records,
        summary.run_new_quarantined,
    )
    return summary


def _flush(
    session: Session,
    batch: ImportBatch,
    inp: ImportInput,
    items: list[ParseItem],
    upto_line: int,
    scope: list[str],
    summary: ImportSummary,
) -> None:
    errors: list[dict[str, Any]] = []
    rows: dict[str, dict[str, Any]] = {}
    for item in items:
        if isinstance(item, Rejection):
            errors.append({"line_no": item.line_no, "reason": item.reason, "ref": item.ref or ""})
            continue
        assert isinstance(item, Parsed)
        rec = item.record
        ref = h(rec.record_key)
        reasons = quarantine_reasons(rec)
        if reasons:
            errors.extend({"line_no": item.line_no, "reason": r, "ref": ref} for r in reasons)
            continue
        rid = record_id(batch.source_id, inp.revision, rec.record_key)
        if rid in rows:
            errors.append(
                {"line_no": item.line_no, "reason": "duplicate_record_in_source", "ref": ref}
            )
            continue
        rows[rid] = {
            "record_id": rid,
            "namespace": "public",
            "workspace_id": None,
            "source_id": batch.source_id,
            "source_revision": inp.revision,
            "import_batch_id": batch.batch_id,
            "transform_version": f"{batch.parser_id}@{batch.parser_version}",
            "schema_version": rec.schema_version,
            "record_key": rec.record_key,
            "parent_record_key": rec.parent_record_key,
            "group_key": rec.group_key,
            "actor_key": rec.actor_key,
            "target_type": rec.target_type.value,
            "time_semantics": rec.time_semantics,
            "reference_time": rec.reference_time,
            "started_at": rec.started_at,
            "ended_at": rec.ended_at,
            "duration_seconds": rec.duration_seconds,
            "timestamp_quality": rec.timestamp_quality.value,
            "outcome": rec.outcome.value,
            "completion_verification": rec.completion_verification.value,
            "provider": rec.provider,
            "model_id": rec.model_id,
            "harness": rec.harness,
            "task_category": rec.task_category,
            "features": rec.features,
            "post_hoc": rec.post_hoc,
            "missing": rec.missing,
            "quality_flags": rec.quality_flags,
            "data_rights_scope": scope,
            "created_at": datetime.now(UTC),
        }

    if rows:
        existing: dict[str, str] = {}
        ids = list(rows)
        for i in range(0, len(ids), 900):
            for rid, bid in session.execute(
                select(DatasetRecord.record_id, DatasetRecord.import_batch_id).where(
                    DatasetRecord.record_id.in_(ids[i : i + 900])
                )
            ):
                existing[rid] = bid
        new_rows = [r for rid, r in rows.items() if rid not in existing]
        summary.run_duplicate_records += len(rows) - len(new_rows)
        summary.run_new_records += len(new_rows)
        for i in range(0, len(new_rows), 500):
            session.execute(
                _insert(session, DatasetRecord)
                .values(new_rows[i : i + 500])
                .on_conflict_do_nothing(index_elements=["record_id"])
            )
    if errors:
        before = (
            session.scalar(
                select(func.count())
                .select_from(ImportError_)
                .where(ImportError_.batch_id == batch.batch_id)
            )
            or 0
        )
        for i in range(0, len(errors), 500):
            session.execute(
                _insert(session, ImportError_)
                .values(
                    [
                        {**e, "batch_id": batch.batch_id, "created_at": datetime.now(UTC)}
                        for e in errors[i : i + 500]
                    ]
                )
                .on_conflict_do_nothing()
            )
        after = (
            session.scalar(
                select(func.count())
                .select_from(ImportError_)
                .where(ImportError_.batch_id == batch.batch_id)
            )
            or 0
        )
        summary.run_new_quarantined += after - before
    batch.lines_committed = max(batch.lines_committed, upto_line)
    batch.updated_at = datetime.now(UTC)
    session.commit()


def _totals(session: Session, batch_id: str) -> dict[str, int]:
    records = (
        session.scalar(
            select(func.count())
            .select_from(DatasetRecord)
            .where(DatasetRecord.import_batch_id == batch_id)
        )
        or 0
    )
    quarantined = (
        session.scalar(
            select(func.count()).select_from(ImportError_).where(ImportError_.batch_id == batch_id)
        )
        or 0
    )
    return {"records": records, "quarantined": quarantined}


def build_manifest(
    session: Session,
    catalogue: Catalogue,
    source: Source,
    batch: ImportBatch,
    totals: dict[str, int],
) -> dict[str, Any]:
    """Raw-import manifest (DATA_INGESTION.md §4) filled only with measured values."""
    reasons = dict(
        session.execute(
            select(ImportError_.reason, func.count())
            .where(ImportError_.batch_id == batch.batch_id)
            .group_by(ImportError_.reason)
            .order_by(ImportError_.reason)
        ).all()
    )
    semantics = Counter(
        dict(
            session.execute(
                select(DatasetRecord.time_semantics, func.count())
                .where(DatasetRecord.import_batch_id == batch.batch_id)
                .group_by(DatasetRecord.time_semantics)
            ).all()
        )
    )
    artifact = next((a for a in source.artifacts if a.artifact_id == batch.artifact_id), None)
    return {
        "source_id": source.source_id,
        "source_kind": source.source_kind,
        "source_uri": source.source_uri,
        "artifact_id": batch.artifact_id,
        "artifact_uri": artifact.uri if artifact else None,
        "source_revision": batch.source_revision,
        "licence": source.licence,
        "rights_status": source.rights_status.value,
        "approved_uses": [u.value for u in source.approved_uses],
        "rights_digest": batch.rights_digest,
        "accessed_at": batch.started_at.isoformat(),
        "completed_at": (batch.finished_at or datetime.now(UTC)).isoformat(),
        "dataset_version": HISTORY_SCHEMA_VERSION,
        "input_kind": batch.input_kind,
        "sha256": batch.input_sha256,
        "upstream_sha256": batch.upstream_sha256,
        "transform_version": f"{batch.parser_id}@{batch.parser_version}",
        "extraction_mode": batch.extraction_mode,
        "time_semantics": dict(sorted(semantics.items())),
        "count_units": "rows_read = upstream lines; rows_accepted/rows_quarantined = canonical "
        "records (one upstream line can yield many records)",
        "rows_read": batch.rows_read,
        "rows_accepted": totals["records"],
        "rows_quarantined": totals["quarantined"],
        "quarantine_by_reason": reasons,
        "catalogue_version": catalogue.catalogue_version,
        "known_limitations": source.known_limitations,
    }
