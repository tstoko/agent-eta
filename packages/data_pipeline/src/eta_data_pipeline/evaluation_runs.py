"""Run the baseline evaluator over an immutable snapshot and persist the results."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eta_api.models import DatasetRecord, EvaluationRun, TrainingSnapshot, TrainingSnapshotRecord
from eta_evaluation import EVALUATOR_VERSION, EvalRow, evaluate
from sqlalchemy import select
from sqlalchemy.orm import Session


def load_rows(session: Session, snapshot_id: str) -> list[EvalRow]:
    stmt = (
        select(
            DatasetRecord.record_id,
            DatasetRecord.source_id,
            DatasetRecord.group_key,
            DatasetRecord.reference_time,
            DatasetRecord.duration_seconds,
            DatasetRecord.model_id,
            DatasetRecord.harness,
            DatasetRecord.features,
        )
        .join(TrainingSnapshotRecord, TrainingSnapshotRecord.record_id == DatasetRecord.record_id)
        .where(TrainingSnapshotRecord.snapshot_id == snapshot_id)
    )
    rows = []
    for rid, src, group, ref, dur, model, harness, feats in session.execute(stmt):
        tokens = (feats or {}).get("input_tokens")
        rows.append(
            EvalRow(
                record_id=rid,
                source_id=src,
                group_key=group,
                reference_time=ref,
                duration_seconds=float(dur),
                model_id=model,
                harness=harness,
                input_tokens=float(tokens) if isinstance(tokens, int | float) else None,
            )
        )
    rows.sort(key=lambda r: (r.reference_time, r.record_id))
    return rows


def run_evaluation(
    session: Session, snapshot_id: str, *, train_fraction: float = 0.7, min_n: int = 30
) -> EvaluationRun:
    snap = session.get(TrainingSnapshot, snapshot_id)
    if snap is None:
        raise KeyError(f"unknown snapshot {snapshot_id}")
    config = {"train_fraction": train_fraction, "min_n": min_n, "snapshot_id": snapshot_id}
    run_id = hashlib.sha256(
        json.dumps({**config, "evaluator": EVALUATOR_VERSION}, sort_keys=True).encode()
    ).hexdigest()
    existing = session.get(EvaluationRun, run_id)
    if existing is not None:
        return existing
    results = evaluate(load_rows(session, snapshot_id), train_fraction, min_n)
    run = EvaluationRun(
        run_id=run_id,
        snapshot_id=snapshot_id,
        evaluator_version=EVALUATOR_VERSION,
        config=config,
        results=results,
        created_at=datetime.now(UTC),
    )
    session.add(run)
    session.commit()
    return run


def _fmt(v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.3f}" if abs(v) < 10 else f"{v:,.1f}"
    return str(v)


def render_markdown(run: EvaluationRun, snap: TrainingSnapshot) -> str:
    r = run.results
    lines = [
        f"# Baseline evaluation — snapshot `{snap.snapshot_id[:12]}`",
        "",
        f"- Snapshot: **{snap.name}** ({snap.record_count:,} records, target "
        f"`{snap.definition['target_type']}`)",
        f"- Evaluator: `{r['evaluator_version']}`; train fraction {r['train_fraction']} "
        f"(time-ordered sessions); min cohort size {r['min_n']}",
        "- Split: sessions ordered by first record time; earliest sessions train, later sessions "
        "test; train records at/after the cutoff dropped. Sources are evaluated separately, "
        "never pooled.",
        "- Quantiles are empirical P10/P20/P50/P80/P90 of training durations per cohort. Point "
        "metrics use P50. **No accuracy target is implied; these are measured results.**",
        "- Forecasts are at task start only. Elapsed-time conditional evaluation arrives with M2.",
        "",
        "## Excluded from snapshot",
        "",
    ]
    for k, v in snap.card["excluded_by_reason"].items():
        lines.append(f"- `{k}`: {v:,}")
    if not snap.card["excluded_by_reason"]:
        lines.append(
            "None at snapshot level. (Rows rejected or quarantined at import never become "
            "records; see each import batch's quality report.)"
        )
    for source_id, entry in r["by_source"].items():
        lines += ["", f"## Source `{source_id}`", ""]
        limits = snap.card.get("sources", {}).get(source_id, {}).get("known_limitations", [])
        if limits:
            lines += ["Known limitations:", *[f"- {x}" for x in limits], ""]
        if "skipped" in entry:
            lines.append(f"Skipped: {entry['skipped']} ({entry['n_rows']} rows)")
            continue
        lines.append(
            f"{entry['n_rows']:,} records / {entry['n_groups']:,} sessions; cutoff "
            f"`{entry['cutoff']}`; train {entry['n_train']:,} ({entry['n_train_groups']} "
            f"sessions), test {entry['n_test']:,} ({entry['n_test_groups']} sessions); dropped "
            f"{entry['dropped_train_rows_after_cutoff']:,} train rows after cutoff."
        )
        lines += [
            "",
            "| baseline | n pred | abstain | MAE s | MedAE s | median bias s | pinball P50 | "
            "pinball P90 | cover P10-P90 | cover P20-P80 | width P10-P90 s |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for name, m in entry["baselines"].items():
            lines.append(
                "| "
                + " | ".join(
                    [
                        name,
                        _fmt(m.get("n_predicted")),
                        _fmt(m.get("abstain_rate")),
                        _fmt(m.get("mae_s")),
                        _fmt(m.get("median_ae_s")),
                        _fmt(m.get("median_signed_error_s")),
                        _fmt(m.get("pinball_p50")),
                        _fmt(m.get("pinball_p90")),
                        _fmt(m.get("coverage_p10_p90")),
                        _fmt(m.get("coverage_p20_p80")),
                        _fmt(m.get("mean_width_p10_p90_s")),
                    ]
                )
                + " |"
            )
        lines.append("")
        for name, m in entry["baselines"].items():
            lines.append(f"- `{name}`: {m['description']}; cohort levels {m['cohort_levels']}")
    return "\n".join(lines) + "\n"


def write_report(run: EvaluationRun, snap: TrainingSnapshot, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(
        json.dumps(
            {
                "run_id": run.run_id,
                "config": run.config,
                "snapshot": {
                    "snapshot_id": snap.snapshot_id,
                    "name": snap.name,
                    "definition": snap.definition,
                    "card": snap.card,
                },
                "results": run.results,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    md = out_dir / "README.md"
    md.write_text(render_markdown(run, snap))
    return md
