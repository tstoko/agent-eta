"""Withdrawing a source or a permission reaches everything that was made from the data."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from eta_api.config import get_settings
from eta_api.db import Database
from eta_api.models import (
    DatasetRecord,
    DatasetRights,
    DataSourceRow,
    EvaluationRun,
    TrainingSnapshot,
    TrainingSnapshotRecord,
    Workspace,
)
from eta_api.permissions import decide
from eta_data_pipeline import cli
from eta_data_pipeline.evaluation_runs import load_rows, run_evaluation
from eta_data_pipeline.importer import (
    UnreadableSourceError,
    fixture_input,
    run_import,
    sync_all,
)
from eta_data_pipeline.predictor_runs import run_predictor_evaluation
from eta_data_pipeline.rights import ledger, reconcile, render_ledger, require_snapshot, withdraw
from eta_data_pipeline.selection_runs import run_selection
from eta_data_pipeline.snapshots import create_snapshot
from eta_data_sources import Catalogue, RightsError, RightsStatus, load_catalogue
from eta_data_sources.parsers import PARSERS
from sqlalchemy import func, select
from sqlalchemy.orm import Session

CAT = load_catalogue()
REPOSITORY = Path(__file__).resolve().parents[3]
SYFI, FREE, TRACE = "uw_syfi_tracelab", "harvard_freeinference", "agenttrace"


def load(session: Session, fixtures_root: Path, *sources: str) -> None:
    for source in sources:
        run_import(session, CAT, source, fixture_input(fixtures_root / source))


def changed(source_id: str, **values: Any) -> Catalogue:
    other = CAT.model_copy(deep=True)
    for name, value in values.items():
        setattr(other.get(source_id), name, value)
    return other


def validity(session: Session) -> dict[str, bool]:
    session.expire_all()
    found = {s.name: s.invalidated_at is None for s in session.scalars(select(TrainingSnapshot))}
    for e in session.scalars(select(EvaluationRun)):
        name = session.get_one(TrainingSnapshot, e.snapshot_id).name
        found[f"evaluation of {name}"] = e.invalidated_at is None
    return found


def made(session: Session, fixtures_root: Path) -> dict[str, str]:
    """A mixed snapshot and one of each source, all evaluated."""
    load(session, fixtures_root, SYFI, FREE)
    ids = {}
    for name, sources in {"mixed": None, "syfi": [SYFI], "free": [FREE]}.items():
        snapshot = create_snapshot(
            session, CAT, name=name, target_type="model_call", sources=sources
        )
        run_evaluation(session, snapshot.snapshot_id, min_n=10)
        ids[name] = snapshot.snapshot_id
    assert set(validity(session).values()) == {True}
    return ids


AFTER = {
    "mixed": False,
    "evaluation of mixed": False,
    "syfi": False,
    "evaluation of syfi": False,
    "free": True,
    "evaluation of free": True,
}


@pytest.mark.parametrize("delete_records", [False, True])
def test_withdrawing_a_source(session: Session, fixtures_root: Path, delete_records: bool) -> None:
    ids = made(session, fixtures_root)
    done = withdraw(session, CAT, SYFI, "asked by its owner", delete_records=delete_records)
    assert (len(done.snapshots), len(done.evaluations)) == (2, 2)
    assert validity(session) == AFTER
    left = session.scalar(
        select(func.count()).select_from(DatasetRecord).where(DatasetRecord.source_id == SYFI)
    )
    assert (left, done.records_deleted) == ((0, 435) if delete_records else (435, 0))

    # No function of the pipeline accepts them any more, whichever way they are reached.
    settings: dict[str, dict[str, Any]] = {"base": {}}
    for use in (
        lambda i: load_rows(session, i),
        lambda i: run_evaluation(session, i, min_n=10),
        lambda i: run_evaluation(session, i, min_n=11),
        lambda i: run_predictor_evaluation(session, i),
        lambda i: run_selection(session, i, source=FREE, settings=settings),
        lambda i: require_snapshot(session, i),
    ):
        for name in ("mixed", "syfi"):
            with pytest.raises(RightsError, match="invalid"):
                use(ids[name])
    assert load_rows(session, ids["free"])
    # Nothing new is made from it either, although the catalogue still says it is approved.
    fresh = create_snapshot(session, CAT, name="fresh", target_type="tool_call")
    assert SYFI not in fresh.card["records_by_source"]
    with pytest.raises(RightsError, match="withdrawn"):
        load(session, fixtures_root, SYFI)
    sync_all(session, CAT)
    assert validity(session)["mixed"] is False

    # Only another review of the source opens it again. What was invalid stays invalid.
    from datetime import date

    renewed = changed(SYFI, rights_reviewed_at=date(2030, 1, 1))
    again = run_import(session, renewed, SYFI, fixture_input(fixtures_root / SYFI), replay=True)
    assert again.status == "completed"
    assert validity(session) == {**AFTER, "fresh": True}


@pytest.mark.parametrize("how", ["status", "use", "removed"])
def test_rights_that_change_in_the_catalogue(
    session: Session, fixtures_root: Path, how: str
) -> None:
    made(session, fixtures_root)
    if how == "status":
        new = changed(SYFI, rights_status=RightsStatus.REJECTED, approved_uses=[])
    elif how == "use":
        uses = [u for u in CAT.get(SYFI).approved_uses if u.value != "derived_model_training"]
        new = changed(SYFI, approved_uses=uses)
    else:
        new = CAT.model_copy(update={"sources": [s for s in CAT.sources if s.source_id != SYFI]})
    sync_all(session, new)
    assert validity(session) == AFTER
    reasons = {
        s.invalidated_reason for s in session.scalars(select(TrainingSnapshot)) if s.name != "free"
    }
    assert len(reasons) == 1 and SYFI in str(reasons.pop())
    if how == "removed":
        assert session.get_one(DataSourceRow, SYFI).rights_status == "removed_from_catalogue"
    assert reconcile(session, new) == {}  # once is enough


def test_an_outdated_mark_is_not_relied_on(session: Session, fixtures_root: Path) -> None:
    """Even if nobody ran a sync, use is refused as soon as the rights are gone."""
    ids = made(session, fixtures_root)
    gone = changed(SYFI, rights_status=RightsStatus.REVIEW_REQUIRED, approved_uses=[])
    with pytest.raises(RightsError, match="no longer"):
        require_snapshot(session, ids["mixed"], gone)
    assert validity(session)["evaluation of mixed"] is False
    with pytest.raises(KeyError):
        require_snapshot(session, "nothing")


def tenant_record(session: Session, workspace_id: str) -> str:
    """A record as only a later version could write it."""
    if session.get(Workspace, workspace_id) is None:
        session.add(Workspace(id=workspace_id, name=workspace_id))
    base = session.scalars(
        select(DatasetRecord).where(
            DatasetRecord.target_type == "tool_call", DatasetRecord.outcome == "success"
        )
    ).first()
    assert base is not None
    record = {c.name: getattr(base, c.name) for c in DatasetRecord.__table__.columns}
    record |= {
        "record_id": (workspace_id * 64)[:64],
        "namespace": "workspace",
        "workspace_id": workspace_id,
        "record_key": f"tenant/{workspace_id}",
    }
    session.add(DatasetRecord(**record))
    session.commit()
    return str(record["record_id"])


def test_workspace_records_are_never_pooled(session: Session, fixtures_root: Path) -> None:
    load(session, fixtures_root, TRACE)
    mine, other = tenant_record(session, "wk_a"), tenant_record(session, "wk_b")
    decide(session, "wk_b", True, "cli")
    session.commit()
    snapshot = create_snapshot(session, CAT, name="x", target_type="tool_call")
    members = set(session.scalars(select(TrainingSnapshotRecord.record_id)))
    assert members and not members & {mine, other}
    excluded = snapshot.card["excluded_by_reason"]
    assert excluded["workspace_without_permission"] == 1
    assert excluded["not_public_namespace"] == 1  # permission alone does not start anything

    # If one got in all the same, the snapshot is refused without the workspace's permission.
    session.add(TrainingSnapshotRecord(snapshot_id=snapshot.snapshot_id, record_id=other))
    session.commit()
    assert load_rows(session, snapshot.snapshot_id)
    assert ledger(session, CAT)["snapshots_with_workspace_records"] == [snapshot.snapshot_id]
    decide(session, "wk_b", False, "cli")
    session.commit()
    assert session.get(DatasetRecord, other, populate_existing=True) is None
    assert validity(session)["x"] is False

    second = create_snapshot(session, CAT, name="y", target_type="tool_call", sources=[TRACE])
    session.add(TrainingSnapshotRecord(snapshot_id=second.snapshot_id, record_id=mine))
    session.commit()
    with pytest.raises(RightsError, match="has not agreed"):
        load_rows(session, second.snapshot_id)


def test_deleting_a_workspace_reaches_training_data(
    session: Session, fixtures_root: Path, pipeline_db_url: str
) -> None:
    from eta_api.erasure import delete_workspace

    load(session, fixtures_root, TRACE)
    record = tenant_record(session, "wk_a")
    snapshot = create_snapshot(session, CAT, name="x", target_type="tool_call")
    session.add(TrainingSnapshotRecord(snapshot_id=snapshot.snapshot_id, record_id=record))
    session.commit()
    db = Database(pipeline_db_url)
    assert delete_workspace(db, "wk_a") is not None
    db.engine.dispose()
    assert validity(session)["x"] is False
    assert session.get(DatasetRecord, record, populate_existing=True) is None


def test_ledger(session: Session, fixtures_root: Path) -> None:
    ids = made(session, fixtures_root)
    withdraw(session, CAT, SYFI, "asked by its owner")
    found = ledger(session, CAT, REPOSITORY)
    entries = {s["source_id"]: s for s in found["sources"]}
    assert entries.keys() == {s.source_id for s in CAT.sources}
    syfi, free = entries[SYFI], entries[FREE]
    assert (syfi["uses_now"], syfi["withdrawn_reason"]) == ([], "asked by its owner")
    assert [d["status"] for d in syfi["decisions"]] == ["metadata_only", "withdrawn"]
    assert {s["snapshot_id"] for s in syfi["snapshots"]} == {ids["mixed"], ids["syfi"]}
    assert all(s["invalid"] for s in syfi["snapshots"] + syfi["evaluations"])
    assert len(syfi["evaluations"]) == 2 and not free["withdrawn_at"]
    assert [bool(s["invalid"]) for s in free["snapshots"]] == [True, False]
    assert syfi["imports"][0]["records_stored_now"] == 435
    assert f"tests/fixtures/sources/{SYFI}/FIXTURE.json" in syfi["files"]
    assert any(f.startswith("docs/evaluations/") for f in syfi["files"])
    text = render_ledger(json.loads(json.dumps(found)))
    assert "INVALID: source 'uw_syfi_tracelab' was withdrawn" in text
    assert text.count("## `") == len(CAT.sources)


def test_commands(
    session: Session,
    fixtures_root: Path,
    pipeline_db_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    made(session, fixtures_root)
    monkeypatch.setenv("ETA_DATABASE_URL", pipeline_db_url)
    monkeypatch.chdir(REPOSITORY)
    get_settings.cache_clear()
    try:
        assert cli.main(["withdraw", SYFI, "--reason", "test"]) == 0
        out = capsys.readouterr()
        assert len(json.loads(out.out)["snapshots"]) == 2 and "catalogue.toml" in out.err
        assert cli.main(["ledger", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["sources"]
        assert cli.main(["ledger"]) == 0
        assert "INVALID" in capsys.readouterr().out
        assert cli.main(["import", SYFI, "--fixture", str(fixtures_root / SYFI)]) == 3
        assert cli.main(["withdraw", "nothing", "--reason", "test"]) == 2
    finally:
        get_settings.cache_clear()


def test_a_parser_that_fails_does_not_quote_the_source(
    session: Session, fixtures_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import traceback

    secret = "maria.example@mail.example"

    def broken(self: Any, lines: Any) -> Any:
        next(iter(lines))
        raise ValueError(f"cannot read {secret}")
        yield

    monkeypatch.setattr(PARSERS["syfi_rounds_v1"], "parse", broken)
    with pytest.raises(UnreadableSourceError, match="line 1 with ValueError") as caught:
        load(session, fixtures_root, SYFI)
    assert secret not in "".join(traceback.format_exception(caught.value))


def test_withdrawal_during_an_import(session: Session, fixtures_root: Path) -> None:
    """The import stops with its next chunk instead of bringing the records back."""
    from eta_data_pipeline import importer

    original, calls = importer._flush, 0

    def flush(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        original(*args, **kwargs)
        if calls == 2:
            other = Database(str(session.get_bind().engine.url.render_as_string(False)))
            with other.sessionmaker() as s:
                withdraw(s, CAT, SYFI, "meanwhile", delete_records=True)
            other.engine.dispose()

    with pytest.MonkeyPatch.context() as patch, pytest.raises(RightsError, match="withdrawn"):
        patch.setattr(importer, "_flush", flush)
        run_import(session, CAT, SYFI, fixture_input(fixtures_root / SYFI), chunk_size=20)
    session.rollback()
    assert calls == 2
    assert session.scalar(select(func.count()).select_from(DatasetRecord)) == 0
    assert "withdrawn" in set(session.scalars(select(DatasetRights.rights_status)))
    assert os.environ.get("ETA_DATABASE_URL") is None
