from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from eta_api.models import (
    DataQualityReport,
    DatasetRecord,
    DatasetRights,
    EvaluationRun,
    Event,
    ImportBatch,
    ImportError_,
    Run,
    Task,
    TrainingSnapshotRecord,
)
from eta_data_pipeline.cache import IntegrityError, fetch, sha256_file
from eta_data_pipeline.evaluation_runs import load_rows, run_evaluation
from eta_data_pipeline.importer import (
    ImportInput,
    SimulatedCrash,
    fixture_input,
    run_import,
)
from eta_data_pipeline.predictor_runs import run_predictor_evaluation, write_predictor_report
from eta_data_pipeline.snapshots import create_snapshot
from eta_data_pipeline.validate import quarantine_reasons
from eta_data_sources import Catalogue, RightsError, RightsStatus, load_catalogue
from eta_data_sources.parsers import PARSERS, Parsed, open_lines
from eta_evaluation import time_group_split
from eta_schemas import (
    CompletionVerification,
    HistoryRecord,
    Outcome,
    TargetType,
    TimestampQuality,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

CAT = load_catalogue()
REAL = {
    "harvard_freeinference": 775,  # 19 sessions + 383 model calls + 373 tool calls
    "uw_syfi_tracelab": 435,  # 4 sessions + 216 rounds + 215 tool calls
    "agenttrace": 78,  # 25 runs + 53 tool spans
}


def count(session: Session, model: type, *where: object) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*where)) or 0


def import_fixture(session: Session, root: Path, source_id: str, **kw: object):  # type: ignore[no-untyped-def]
    return run_import(session, CAT, source_id, fixture_input(root / source_id), **kw)  # type: ignore[arg-type]


# --- import, manifests, idempotency ------------------------------------------------------


@pytest.mark.parametrize("source_id", sorted(REAL))
def test_fixture_import_manifest_and_counts(
    session: Session, fixtures_root: Path, source_id: str
) -> None:
    res = import_fixture(session, fixtures_root, source_id)
    assert res.status == "completed"
    assert res.run_new_records == REAL[source_id] and res.run_duplicate_records == 0
    m = res.manifest
    assert m is not None
    fx = json.loads((fixtures_root / source_id / "FIXTURE.json").read_text())
    assert (
        m["sha256"]
        == fx["fixture_sha256"]
        == sha256_file(fixtures_root / source_id / "sample.jsonl")
    )
    assert m["upstream_sha256"] == CAT.get(source_id).artifact(fx["upstream"]["artifact_id"]).sha256
    assert m["rows_read"] == fx["lines"]
    assert m["rows_accepted"] == REAL[source_id] and m["rows_quarantined"] == 0
    assert m["rights_status"] == "metadata_only" and m["licence"] == CAT.get(source_id).licence
    assert "REQUIRED" not in json.dumps(m)  # no placeholder values
    assert count(session, DataQualityReport, DataQualityReport.batch_id == res.batch_id) == 1
    assert count(session, DatasetRights, DatasetRights.source_id == source_id) == 1


def test_replay_is_idempotent(session: Session, fixtures_root: Path) -> None:
    first = import_fixture(session, fixtures_root, "uw_syfi_tracelab")
    again = import_fixture(session, fixtures_root, "uw_syfi_tracelab")
    assert again.already_completed and again.batch_id == first.batch_id
    replay = import_fixture(session, fixtures_root, "uw_syfi_tracelab", replay=True)
    assert (replay.run_new_records, replay.run_duplicate_records) == (0, 435)
    assert count(session, DatasetRecord) == 435
    assert count(session, ImportBatch) == 1


def test_resume_after_interruption(session: Session, fixtures_root: Path) -> None:
    with pytest.raises(SimulatedCrash):
        import_fixture(
            session, fixtures_root, "uw_syfi_tracelab", chunk_size=20, fail_after_chunks=3
        )
    batch = session.scalars(select(ImportBatch)).one()
    assert batch.status == "interrupted"
    partial = count(session, DatasetRecord)
    assert 0 < partial < 435 and 0 < batch.lines_committed < 216

    res = import_fixture(session, fixtures_root, "uw_syfi_tracelab", chunk_size=20)
    assert res.status == "completed"
    assert res.run_duplicate_records == 0  # nothing before the checkpoint was re-written
    assert count(session, DatasetRecord) == 435
    # identical to an uninterrupted parse
    parser = PARSERS["syfi_rounds_v1"]()
    expected = {
        hashlib.sha256(f"uw_syfi_tracelab|v0.0.1|{i.record.record_key}".encode()).hexdigest()
        for i in parser.parse(open_lines(fixtures_root / "uw_syfi_tracelab" / "sample.jsonl"))
        if isinstance(i, Parsed)
    }
    assert set(session.scalars(select(DatasetRecord.record_id))) == expected


def test_import_never_touches_workspace_tables(session: Session, fixtures_root: Path) -> None:
    import_fixture(session, fixtures_root, "agenttrace")
    for model in (Event, Run, Task):
        assert count(session, model) == 0
    assert set(session.scalars(select(DatasetRecord.namespace))) == {"public"}
    assert set(session.scalars(select(DatasetRecord.workspace_id))) == {None}


# --- rights gate ----------------------------------------------------------------------------


def test_review_required_sources_cannot_be_imported(session: Session, fixtures_root: Path) -> None:
    path = fixtures_root / "exgentic_synthetic" / "sample.jsonl"
    inp = ImportInput(
        path=path,
        input_kind="fixture",
        input_sha256=sha256_file(path),
        upstream_sha256="0" * 64,
        artifact_id="synthetic",
        revision="synthetic",
        compression="none",
    )
    for sid in ("exgentic_agent_llm_traces_v2", "trace_commons_agent_traces"):
        with pytest.raises(RightsError):
            run_import(session, CAT, sid, inp)
    assert count(session, DatasetRecord) == 0 and count(session, ImportBatch) == 0


def test_tampered_input_is_refused(session: Session, fixtures_root: Path, tmp_path: Path) -> None:
    fx = fixtures_root / "agenttrace"
    tampered = tmp_path / "agenttrace"
    tampered.mkdir()
    (tampered / "FIXTURE.json").write_text((fx / "FIXTURE.json").read_text())
    (tampered / "sample.jsonl").write_text((fx / "sample.jsonl").read_text() + "\n{}\n")
    with pytest.raises(IntegrityError):
        run_import(session, CAT, "agenttrace", fixture_input(tampered))


def test_fetch_guards(tmp_path: Path) -> None:
    src = CAT.get("agenttrace")
    blob = tmp_path / "upstream.jsonl"
    blob.write_text("{}\n")
    wrong = src.artifacts[0].model_copy(update={"uri": blob.as_uri(), "bytes": 3})
    with pytest.raises(IntegrityError):
        fetch(src, wrong, tmp_path / "cache")
    assert not list((tmp_path / "cache").rglob("*.jsonl"))  # failed download not kept
    latest = wrong.model_copy(update={"uri": "https://example.invalid/releases/latest/x"})
    with pytest.raises(IntegrityError):
        fetch(src, latest, tmp_path / "cache")
    blocked = CAT.get("exgentic_agent_llm_traces_v2")
    with pytest.raises(RightsError):
        fetch(blocked, wrong, tmp_path / "cache")


# --- quarantine and redaction ------------------------------------------------------------


def _rec(**kw: object) -> HistoryRecord:
    base: dict[str, object] = dict(
        record_key="k",
        group_key="0" * 24,
        target_type=TargetType.MODEL_CALL,
        time_semantics="t",
        reference_time=datetime(2026, 1, 1, tzinfo=UTC),
        timestamp_quality=TimestampQuality.ISO_MS,
        outcome=Outcome.SUCCESS,
        completion_verification=CompletionVerification.OBSERVED,
        duration_seconds=1.0,
    )
    base.update(kw)
    return HistoryRecord.model_validate(base)


def test_quarantine_rules() -> None:
    t = datetime(2026, 1, 1, tzinfo=UTC)
    assert quarantine_reasons(_rec()) == []
    assert "negative_duration" in quarantine_reasons(_rec(duration_seconds=-1.0))
    assert "zero_duration" in quarantine_reasons(_rec(duration_seconds=0.0))
    assert quarantine_reasons(_rec(target_type=TargetType.TOOL_CALL, duration_seconds=0.0)) == []
    assert "implausible_duration" in quarantine_reasons(_rec(duration_seconds=40 * 86400.0))
    assert "end_before_start" in quarantine_reasons(
        _rec(started_at=t, ended_at=t - timedelta(seconds=1))
    )
    assert "impossible_timestamp:reference_time" in quarantine_reasons(
        _rec(reference_time=datetime(1970, 1, 1, tzinfo=UTC))
    )
    assert "impossible_timestamp:reference_time" in quarantine_reasons(
        _rec(reference_time=datetime.now(UTC) + timedelta(days=30))
    )
    for secret in (
        "sk-live0123456789abcdef",
        "ghp_0123456789abcdefghij0123",
        "alice@example.com",
        "/Users/alice",
    ):
        assert quarantine_reasons(_rec(features={"tool_name": secret})) == [
            "suspected_sensitive_value"
        ]


def test_quarantined_secret_never_reaches_tables_or_logs(
    session: Session, fixtures_root: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "sk-live0123456789abcdefSECRET"
    rows = [
        {
            "session_id": "s",
            "round_index": 0,
            "model": "m",
            "provider": "codex",
            "timing_events": [
                {"event_type": "user_message", "timestamp": "2026-01-01T00:00:00Z"},
                {"event_type": "tool_call", "timestamp": "2026-01-01T00:00:03Z"},
            ],
            "tools": [
                {
                    "tool_index": 0,
                    "tool_name": secret,
                    "emitted_at": "2026-01-01T00:00:03Z",
                    "result_at": "2026-01-01T00:00:04Z",
                    "is_error": False,
                }
            ],
        },
        {
            "session_id": "s",
            "round_index": 1,
            "model": "m",
            "provider": "codex",
            "timing_events": [
                {"event_type": "tool_result", "timestamp": "2026-01-01T00:00:05Z"},
                {"event_type": "text", "timestamp": "2026-01-01T00:00:05Z"},
            ],
            "tools": [],
        },
        "{corrupt",
    ]
    d = tmp_path / "uw_syfi_tracelab"
    d.mkdir()
    sample = d / "sample.jsonl"
    sample.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n")
    meta = json.loads((fixtures_root / "uw_syfi_tracelab" / "FIXTURE.json").read_text())
    meta["fixture_sha256"] = sha256_file(sample)
    (d / "FIXTURE.json").write_text(json.dumps(meta))
    with caplog.at_level(logging.DEBUG):
        res = run_import(session, CAT, "uw_syfi_tracelab", fixture_input(d))
    reasons = dict(
        session.execute(
            select(ImportError_.reason, func.count()).group_by(ImportError_.reason)
        ).all()
    )
    assert reasons == {"corrupt_json": 1, "suspected_sensitive_value": 1, "zero_duration": 1}
    assert res.manifest is not None and res.manifest["quarantine_by_reason"] == reasons
    dump = json.dumps(
        [
            list(r)
            for r in session.execute(
                select(DatasetRecord.features, DatasetRecord.post_hoc, DatasetRecord.record_key)
            )
        ]
        + [list(r) for r in session.execute(select(ImportError_.reason, ImportError_.ref))]
    )
    assert secret not in dump and secret not in caplog.text
    report = session.scalars(select(DataQualityReport)).one().report
    assert secret not in json.dumps(report)


# --- snapshots ------------------------------------------------------------------------------


def test_snapshot_excludes_censored_failed_and_unknown(
    session: Session, fixtures_root: Path
) -> None:
    for sid in REAL:
        import_fixture(session, fixtures_root, sid)
    sessions_snap = create_snapshot(session, CAT, name="s", target_type="agent_session")
    # every session in these sources has an unknown/unverified outcome: none is a success label
    assert sessions_snap.record_count == 0
    assert sessions_snap.card["excluded_by_reason"] == {"outcome_unknown": 48}

    tools = create_snapshot(session, CAT, name="t", target_type="tool_call")
    assert tools.card["excluded_by_reason"] == {"outcome_failure": 51, "outcome_unknown": 2}
    assert tools.record_count == 370 + 188 + 30
    members = set(
        session.scalars(
            select(TrainingSnapshotRecord.record_id).where(
                TrainingSnapshotRecord.snapshot_id == tools.snapshot_id
            )
        )
    )
    outcomes = set(
        session.scalars(select(DatasetRecord.outcome).where(DatasetRecord.record_id.in_(members)))
    )
    assert outcomes == {"success"}

    calls = create_snapshot(session, CAT, name="m", target_type="model_call")
    assert calls.record_count == 383 + 216
    assert calls.card["records_by_source"] == {
        "harvard_freeinference": 383,
        "uw_syfi_tracelab": 216,
    }


def test_snapshot_is_content_addressed_and_rights_aware(
    session: Session, fixtures_root: Path
) -> None:
    import_fixture(session, fixtures_root, "uw_syfi_tracelab")
    import_fixture(session, fixtures_root, "agenttrace")
    a = create_snapshot(session, CAT, name="a", target_type="tool_call")
    b = create_snapshot(session, CAT, name="b", target_type="tool_call")
    assert a.snapshot_id == b.snapshot_id

    # Revoke training rights for one source: it disappears from new snapshots.
    revoked = CAT.model_copy(deep=True)
    src = revoked.get("agenttrace")
    src.rights_status = RightsStatus.REVIEW_REQUIRED
    src.approved_uses = []
    c = create_snapshot(session, revoked, name="c", target_type="tool_call")
    assert c.snapshot_id != a.snapshot_id
    assert c.card["records_by_source"] == {"uw_syfi_tracelab": 188}
    assert c.card["excluded_by_reason"]["rights_not_cleared_for_training:agenttrace"] == 53


def test_snapshot_excludes_workspace_namespace_and_inferred(
    session: Session, fixtures_root: Path
) -> None:
    res = import_fixture(session, fixtures_root, "agenttrace")
    base = session.scalars(
        select(DatasetRecord).where(
            DatasetRecord.target_type == "tool_call", DatasetRecord.outcome == "success"
        )
    ).first()
    assert base is not None
    cols = {c.name: getattr(base, c.name) for c in DatasetRecord.__table__.columns}
    session.add(
        DatasetRecord(
            **{
                **cols,
                "record_id": "a" * 64,
                "namespace": "workspace",
                "workspace_id": "wk_a",
                "record_key": "tenant/1",
            }
        )
    )
    session.add(
        DatasetRecord(
            **{
                **cols,
                "record_id": "b" * 64,
                "record_key": "inferred/1",
                "completion_verification": "inferred",
            }
        )
    )
    session.commit()
    snap = create_snapshot(session, CAT, name="x", target_type="tool_call")
    assert snap.card["excluded_by_reason"]["workspace_without_permission"] == 1
    assert snap.card["excluded_by_reason"]["completion_inferred"] == 1
    assert snap.card["excluded_by_reason"]["outcome_failure"] == 23
    assert snap.record_count == 30
    assert res.batch_id


# --- evaluation -----------------------------------------------------------------------------


def test_evaluation_is_reproducible_and_leak_free(session: Session, fixtures_root: Path) -> None:
    import_fixture(session, fixtures_root, "harvard_freeinference")
    import_fixture(session, fixtures_root, "uw_syfi_tracelab")
    snap = create_snapshot(session, CAT, name="calls", target_type="model_call")
    rows = load_rows(session, snap.snapshot_id)
    for sid in ("harvard_freeinference", "uw_syfi_tracelab"):
        split = time_group_split([r for r in rows if r.source_id == sid])
        assert {r.group_key for r in split.train}.isdisjoint({r.group_key for r in split.test})
        assert max(r.reference_time for r in split.train) < split.cutoff
        assert min(r.reference_time for r in split.test) >= split.cutoff
    run = run_evaluation(session, snap.snapshot_id, min_n=10)
    again = run_evaluation(session, snap.snapshot_id, min_n=10)
    assert run.run_id == again.run_id and count(session, EvaluationRun) == 1
    res = run.results["by_source"]
    assert set(res) == {"harvard_freeinference", "uw_syfi_tracelab"}  # never pooled
    for entry in res.values():
        if "skipped" in entry:
            continue
        g = entry["baselines"]["global_quantiles"]
        assert g["n_test"] == entry["n_test"]
        assert 0.0 <= g["coverage_p10_p90"] <= 1.0
    fresh = __import__("eta_evaluation").evaluate(rows, 0.7, 10)
    assert fresh == run.results


# --- M2: censored history and predictor evaluation ----------------------------------------------


def _import_fixtures(session: Session, fixtures_root: Path) -> Catalogue:
    catalogue = load_catalogue()
    for source in ("harvard_freeinference", "uw_syfi_tracelab", "agenttrace"):
        run_import(session, catalogue, source, fixture_input(fixtures_root / source))
    return catalogue


def test_unsuccessful_snapshot_is_separate_and_labelled(
    session: Session, fixtures_root: Path
) -> None:
    catalogue = _import_fixtures(session, fixtures_root)
    plain = create_snapshot(session, catalogue, name="p", target_type="tool_call")
    broad = create_snapshot(
        session, catalogue, name="c", target_type="tool_call", include_unsuccessful=True
    )
    assert plain.snapshot_id != broad.snapshot_id
    assert "unsuccessful" not in plain.definition  # M1.5 snapshot ids stay reproducible
    assert all(r.completed for r in load_rows(session, plain.snapshot_id))
    rows = load_rows(session, broad.snapshot_id)
    failed = [r for r in rows if not r.completed]
    assert failed and len(rows) - len(failed) == plain.record_count
    assert sum(broad.card["unsuccessful_by_outcome"].values()) == len(failed)
    assert {r.target_type for r in rows} == {"tool_call"}
    assert all(r.task_category for r in rows)  # tool calls are categorised by tool


def test_unsuccessful_snapshot_respects_the_rights_gate(
    session: Session, fixtures_root: Path
) -> None:
    catalogue = _import_fixtures(session, fixtures_root)
    blocked = catalogue.model_copy(
        update={
            "sources": [
                s.model_copy(
                    update={"rights_status": RightsStatus.REVIEW_REQUIRED, "approved_uses": []}
                )
                for s in catalogue.sources
            ]
        }
    )
    snap = create_snapshot(
        session, blocked, name="x", target_type="tool_call", include_unsuccessful=True
    )
    assert snap.record_count == 0


def test_predictor_evaluation_end_to_end(
    session: Session, fixtures_root: Path, tmp_path: Path
) -> None:
    catalogue = _import_fixtures(session, fixtures_root)
    snap = create_snapshot(
        session, catalogue, name="m", target_type="model_call", include_unsuccessful=True
    )
    run = run_predictor_evaluation(session, snap.snapshot_id, min_n=10, bootstrap=50)
    again = run_predictor_evaluation(session, snap.snapshot_id, min_n=10, bootstrap=50)
    assert run.run_id == again.run_id
    entry = run.results["by_source"]["uw_syfi_tracelab"]
    assert entry["checkpoints"]["start"]["methods"]["predictor"]["n"] > 0
    text = write_predictor_report(run, snap, tmp_path).read_text()
    assert "never pooled" in text and "uw_syfi_tracelab" in text
    assert "No accuracy target" in text


def test_sessions_without_verified_outcome_are_refused(
    session: Session, fixtures_root: Path
) -> None:
    catalogue = _import_fixtures(session, fixtures_root)
    snap = create_snapshot(
        session, catalogue, name="s", target_type="agent_session", include_unsuccessful=True
    )
    run = run_predictor_evaluation(session, snap.snapshot_id, min_n=5, bootstrap=50)
    check = run.results["by_source"]["harvard_freeinference"]["abstention_check"]
    assert check["abstention_rate"] == 1.0
