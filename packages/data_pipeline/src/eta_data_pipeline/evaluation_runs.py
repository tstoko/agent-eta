"""Run the baseline evaluator over an immutable snapshot and persist the results."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from eta_api.models import DatasetRecord, EvaluationRun, TrainingSnapshot, TrainingSnapshotRecord
from eta_evaluation import EVALUATOR_VERSION, EvalRow, evaluate
from sqlalchemy import select
from sqlalchemy.orm import Session

from eta_data_pipeline.rights import require_snapshot

_OUTCOMES: dict[str, Literal["completed", "stopped", "open"]] = {
    "success": "completed",
    "failure": "stopped",
    "cancelled": "stopped",
    "timeout": "stopped",
}
#: Start-time features offered to the predictor, fixed before any evaluation was run.
NUMERIC_FEATURES = ("input_tokens", "newly_append_tokens", "input_chars", "n_messages")
CATEGORICAL_FEATURES = ("first_input_event_type", "step_trigger")


def load_rows(session: Session, snapshot_id: str) -> list[EvalRow]:
    """The records of a snapshot. The only way in which any of them reaches an evaluation, so this
    is where it is checked that all of them may still be used."""
    require_snapshot(session, snapshot_id)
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
            DatasetRecord.target_type,
            DatasetRecord.provider,
            DatasetRecord.task_category,
            DatasetRecord.outcome,
            DatasetRecord.actor_key,
        )
        .join(TrainingSnapshotRecord, TrainingSnapshotRecord.record_id == DatasetRecord.record_id)
        .where(TrainingSnapshotRecord.snapshot_id == snapshot_id)
    )
    rows = []
    shared: dict[Any, Any] = {}  # one object per distinct value: most columns repeat endlessly
    for (
        rid,
        src,
        group,
        ref,
        dur,
        model,
        harness,
        features,
        target,
        provider,
        category,
        outcome,
        actor,
    ) in session.execute(stmt):
        feats = features or {}
        tokens = feats.get("input_tokens")
        if target == "tool_call" and category is None:
            category = feats.get("tool_name")  # same rule as live tool-call forecasts
        categorical = {k: str(feats[k]) for k in CATEGORICAL_FEATURES if feats.get(k) is not None}
        if harness is not None:
            categorical["harness"] = harness
        rows.append(
            EvalRow(
                record_id=rid,
                source_id=src,
                group_key=shared.setdefault(group, group),
                reference_time=ref,
                duration_seconds=float(dur),
                model_id=model,
                harness=harness,
                input_tokens=float(tokens) if isinstance(tokens, int | float) else None,
                outcome=_OUTCOMES.get(outcome, "open"),
                target_type=target,
                provider=provider,
                task_category=category,
                numeric={
                    k: float(v)
                    for k in NUMERIC_FEATURES
                    if isinstance(v := feats.get(k), int | float) and v >= 0
                },
                categorical=shared.setdefault(tuple(categorical.items()), categorical),
                actor_key=shared.setdefault(actor, actor),
            )
        )
    rows.sort(key=lambda r: (r.reference_time, r.record_id))
    # The calculation that follows can take minutes; a withdrawal must not wait for it.
    session.rollback()
    return rows


def run_evaluation(
    session: Session, snapshot_id: str, *, train_fraction: float = 0.7, min_n: int = 30
) -> EvaluationRun:
    require_snapshot(session, snapshot_id)
    config = {"train_fraction": train_fraction, "min_n": min_n, "snapshot_id": snapshot_id}
    run_id = hashlib.sha256(
        json.dumps({**config, "evaluator": EVALUATOR_VERSION}, sort_keys=True).encode()
    ).hexdigest()
    existing = session.get(EvaluationRun, run_id)
    if existing is not None:
        return existing
    rows = [r for r in load_rows(session, snapshot_id) if r.completed]
    results = evaluate(rows, train_fraction, min_n)
    run = EvaluationRun(
        run_id=run_id,
        snapshot_id=snapshot_id,
        evaluator_version=EVALUATOR_VERSION,
        config=config,
        results=results,
        created_at=datetime.now(UTC),
    )
    require_snapshot(session, snapshot_id)  # the calculation can take long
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
