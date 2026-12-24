"""``eta-data``: source catalogue, pinned fetch, import, quality, snapshots, evaluation.

Nothing here downloads data implicitly: ``fetch`` is the only network command and it refuses
sources that are not cleared, unpinned URLs and hash mismatches.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from eta_api.config import get_settings
from eta_api.db import Database
from eta_api.models import DataQualityReport, ImportBatch, TrainingSnapshot
from eta_data_sources import RightsError, load_catalogue
from eta_evaluation.selection import SCENARIOS
from sqlalchemy import select

from eta_data_pipeline.attribution import render_attribution
from eta_data_pipeline.cache import DEFAULT_CACHE, fetch
from eta_data_pipeline.evaluation_runs import run_evaluation, write_report
from eta_data_pipeline.fixtures import make_fixture
from eta_data_pipeline.importer import (
    UnreadableSourceError,
    fixture_input,
    pinned_input,
    run_import,
    sync_all,
)
from eta_data_pipeline.predictor_runs import run_predictor_evaluation, write_predictor_report
from eta_data_pipeline.rights import as_json, ledger, reconcile, render_ledger, withdraw
from eta_data_pipeline.selection_runs import render_selection, run_selection, write_selection
from eta_data_pipeline.snapshots import create_snapshot

FIXTURES_ROOT = Path("tests/fixtures/sources")


def _print(obj: object) -> None:
    print(json.dumps(obj, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="eta-data")
    sub = p.add_subparsers(dest="cmd", required=True)

    src = sub.add_parser("sources", help="inspect or sync the source catalogue")
    src.add_argument("action", choices=["list", "show", "sync"])
    src.add_argument("source_id", nargs="?")

    f = sub.add_parser("fetch", help="download one pinned artifact of a cleared source")
    f.add_argument("source_id")
    f.add_argument("artifact_id")
    f.add_argument("--cache", type=Path, default=DEFAULT_CACHE)

    i = sub.add_parser("import", help="import a pinned artifact or a committed fixture")
    i.add_argument("source_id")
    g = i.add_mutually_exclusive_group(required=True)
    g.add_argument("--artifact")
    g.add_argument("--fixture", type=Path)
    i.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    i.add_argument("--chunk-size", type=int, default=5000)
    i.add_argument("--replay", action="store_true", help="re-read everything (idempotent)")

    sub.add_parser("batches", help="list import batches")
    q = sub.add_parser("quality", help="print the latest quality report of a batch")
    q.add_argument("batch_id")

    fx = sub.add_parser("fixture", help="build a small metadata-only fixture from a cache file")
    fx.add_argument("source_id")
    fx.add_argument("artifact_id")
    fx.add_argument("--groups", type=int, required=True)
    fx.add_argument("--group-field", required=True)
    fx.add_argument("--out", type=Path, required=True)
    fx.add_argument("--cache", type=Path, default=DEFAULT_CACHE)

    s = sub.add_parser("snapshot", help="create an immutable training snapshot")
    s.add_argument("--name", required=True)
    s.add_argument("--target-type", required=True)
    s.add_argument("--source", action="append")
    s.add_argument("--time-semantics", action="append")
    s.add_argument(
        "--include-unsuccessful",
        action="store_true",
        help="also keep failed/cancelled/unknown rows as history (never as success durations)",
    )

    e = sub.add_parser("evaluate", help="time-separated baseline evaluation of a snapshot")
    e.add_argument("snapshot_id")
    e.add_argument("--train-fraction", type=float, default=0.7)
    e.add_argument("--min-n", type=int, default=30)
    e.add_argument("--out", type=Path)

    ep = sub.add_parser(
        "evaluate-predictor", help="compare eta_predictor with the baselines on the same split"
    )
    ep.add_argument("snapshot_id")
    ep.add_argument("--train-fraction", type=float, default=0.7)
    ep.add_argument("--min-n", type=int, default=30)
    ep.add_argument(
        "--max-test-rows", type=int, default=5000, help="outcome-independent subsample per source"
    )
    ep.add_argument("--out", type=Path)

    cs = sub.add_parser(
        "compare-settings", help="compare predictor settings on the training sessions only"
    )
    cs.add_argument("snapshot_id")
    cs.add_argument("--source", default="uw_syfi_tracelab")
    cs.add_argument("--settings", type=Path, required=True, help="JSON: name -> config overrides")
    cs.add_argument("--only", help="comma-separated names from --settings; must include base")
    cs.add_argument("--scenario", action="append", choices=SCENARIOS)
    cs.add_argument("--limit", type=int, default=1000, help="rows per origin and checkpoint")
    cs.add_argument("--out", type=Path, required=True)

    a = sub.add_parser("attribution", help="write the rights/attribution manifest")
    a.add_argument("--fixtures", type=Path, default=FIXTURES_ROOT)
    a.add_argument("--out", type=Path, default=FIXTURES_ROOT / "ATTRIBUTION.md")

    w = sub.add_parser(
        "withdraw", help="stop using a source, and invalidate everything made from it"
    )
    w.add_argument("source_id")
    w.add_argument("--reason", required=True, help="recorded, at most 200 characters")
    w.add_argument("--delete-records", action="store_true", help="also delete its imported records")

    le = sub.add_parser(
        "ledger", help="rights of every source, and everything that was made from it"
    )
    le.add_argument("--json", action="store_true")

    args = p.parse_args(argv)
    catalogue = load_catalogue()

    try:
        if args.cmd == "sources":
            if args.action == "list":
                for so in catalogue.sources:
                    print(
                        f"{so.source_id:32} {so.rights_status.value:16} {so.licence:12} "
                        f"{','.join(u.value for u in so.approved_uses) or '-'}"
                    )
                return 0
            if args.action == "show":
                _print(json.loads(catalogue.get(args.source_id).model_dump_json()))
                return 0
        if args.cmd == "fetch":
            so = catalogue.get(args.source_id)
            print(fetch(so, so.artifact(args.artifact_id), args.cache))
            return 0
        if args.cmd == "fixture":
            so = catalogue.get(args.source_id)
            print(
                make_fixture(
                    so,
                    args.artifact_id,
                    args.cache,
                    args.out,
                    groups=args.groups,
                    group_field=args.group_field,
                )
            )
            return 0
        if args.cmd == "attribution":
            args.out.write_text(render_attribution(catalogue, args.fixtures))
            print(args.out)
            return 0

        db = Database(get_settings().database_url)
        with db.sessionmaker() as session:
            if args.cmd == "sources":  # sync
                sync_all(session, catalogue)
                print(f"synced {len(catalogue.sources)} sources")
            elif args.cmd == "withdraw":
                gone = withdraw(
                    session,
                    catalogue,
                    args.source_id,
                    args.reason,
                    delete_records=args.delete_records,
                )
                _print(vars(gone))
                print(
                    "This counts for this database. To make it last, change the source's "
                    "rights_status in catalogue.toml as well."
                    + (" These files still contain it: see `files`." if gone.files else ""),
                    file=sys.stderr,
                )
            elif args.cmd == "ledger":
                reconcile(session, catalogue)
                found = ledger(session, catalogue)
                print(as_json(found) if args.json else render_ledger(found), end="")
            elif args.cmd == "import":
                so = catalogue.get(args.source_id)
                inp = (
                    fixture_input(args.fixture)
                    if args.fixture
                    else pinned_input(args.cache, so, args.artifact)
                )
                res = run_import(
                    session,
                    catalogue,
                    args.source_id,
                    inp,
                    chunk_size=args.chunk_size,
                    replay=args.replay,
                )
                _print(
                    {
                        "batch_id": res.batch_id,
                        "status": res.status,
                        "already_completed": res.already_completed,
                        "this_run": {
                            "new": res.run_new_records,
                            "duplicates": res.run_duplicate_records,
                            "new_quarantined": res.run_new_quarantined,
                        },
                        "manifest": res.manifest,
                    }
                )
            elif args.cmd == "batches":
                for b in session.scalars(select(ImportBatch).order_by(ImportBatch.started_at)):
                    print(
                        f"{b.batch_id} {b.source_id:28} {b.input_kind:16} {b.status:11} "
                        f"lines={b.rows_read} records={b.records_accepted} "
                        f"quarantined={b.records_quarantined}"
                    )
            elif args.cmd == "quality":
                rep = session.scalars(
                    select(DataQualityReport)
                    .where(DataQualityReport.batch_id == args.batch_id)
                    .order_by(DataQualityReport.id.desc())
                ).first()
                if rep is None:
                    print("no report for that batch", file=sys.stderr)
                    return 1
                _print(rep.report)
            elif args.cmd == "snapshot":
                snap = create_snapshot(
                    session,
                    catalogue,
                    name=args.name,
                    target_type=args.target_type,
                    sources=args.source,
                    time_semantics=args.time_semantics,
                    include_unsuccessful=args.include_unsuccessful,
                )
                _print(
                    {
                        "snapshot_id": snap.snapshot_id,
                        "records": snap.record_count,
                        "card": snap.card,
                    }
                )
            elif args.cmd == "evaluate":
                run = run_evaluation(
                    session, args.snapshot_id, train_fraction=args.train_fraction, min_n=args.min_n
                )
                snap_row = session.get(TrainingSnapshot, args.snapshot_id)
                assert snap_row is not None
                if args.out:
                    print(write_report(run, snap_row, args.out))
                else:
                    _print(run.results)
            elif args.cmd == "evaluate-predictor":
                run = run_predictor_evaluation(
                    session,
                    args.snapshot_id,
                    train_fraction=args.train_fraction,
                    min_n=args.min_n,
                    max_test_rows=args.max_test_rows,
                )
                snap_row = session.get(TrainingSnapshot, args.snapshot_id)
                assert snap_row is not None
                if args.out:
                    print(write_predictor_report(run, snap_row, args.out))
                else:
                    _print(run.results)
            elif args.cmd == "compare-settings":
                settings = json.loads(args.settings.read_text())
                if args.only:
                    settings = {name: settings[name] for name in args.only.split(",")}
                result = run_selection(
                    session,
                    args.snapshot_id,
                    source=args.source,
                    settings=settings,
                    scenarios=args.scenario or SCENARIOS,
                    limit=args.limit,
                )
                write_selection(result, args.out)
                print(render_selection([result]))
        return 0
    except RightsError as exc:
        print(f"rights gate: {exc}", file=sys.stderr)
        return 3
    except UnreadableSourceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (KeyError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
