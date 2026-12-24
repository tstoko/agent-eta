"""Run the predictor evaluation over an immutable snapshot and write its report."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eta_api.models import EvaluationRun, TrainingSnapshot
from eta_evaluation.predictor_eval import PREDICTOR_EVALUATOR_VERSION, evaluate_predictor
from eta_predictor import PREDICTOR_VERSION, PredictorConfig
from sqlalchemy.orm import Session

from eta_data_pipeline.evaluation_runs import load_rows
from eta_data_pipeline.rights import require_snapshot


def run_predictor_evaluation(
    session: Session,
    snapshot_id: str,
    *,
    train_fraction: float = 0.7,
    min_n: int = 30,
    max_test_rows: int = 5000,
    bootstrap: int = 1000,
) -> EvaluationRun:
    require_snapshot(session, snapshot_id)
    config = {
        "snapshot_id": snapshot_id,
        "train_fraction": train_fraction,
        "min_n": min_n,
        "max_test_rows": max_test_rows,
        "bootstrap": bootstrap,
        "predictor_version": PREDICTOR_VERSION,
        "predictor_config": asdict(PredictorConfig()),
    }
    identity = {**config, "evaluator": PREDICTOR_EVALUATOR_VERSION}
    run_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    existing = session.get(EvaluationRun, run_id)
    if existing is not None:
        return existing
    run = EvaluationRun(
        run_id=run_id,
        snapshot_id=snapshot_id,
        evaluator_version=PREDICTOR_EVALUATOR_VERSION,
        config=config,
        results=evaluate_predictor(
            load_rows(session, snapshot_id),
            train_fraction=train_fraction,
            min_n=min_n,
            max_test_rows=max_test_rows,
            bootstrap=bootstrap,
        ),
        created_at=datetime.now(UTC),
    )
    require_snapshot(session, snapshot_id)  # the calculation can take long
    session.add(run)
    session.commit()
    return run


# --- report ---------------------------------------------------------------------------------------


def _n(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.1f}" if abs(value) >= 100 else f"{value:.{digits}f}"
    return f"{value:,}" if isinstance(value, int) else str(value)


def _table(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    body = ["| " + " | ".join(_n(c) for c in row) + " |" for row in rows]
    return ["", "| " + " | ".join(header) + " |", "|" + "---|" * len(header), *body, ""]


_METHOD_HEADER = (
    "method",
    "n",
    "abstain",
    "MAE s",
    "MedAE s",
    "mean bias s",
    "median bias s",
    "pinball P50",
    "pinball P80",
    "pinball P90",
    "≤P50",
    "≤P80",
    "≤P90",
    "in P10-P90",
    "in P20-P80",
)


def _method_row(name: str, m: dict[str, Any]) -> list[Any]:
    q, i = m["quantiles"], m["intervals"]
    return [
        name,
        m["n"],
        m["abstention_rate"],
        m.get("mae_seconds"),
        m.get("median_ae_seconds"),
        m.get("mean_bias_seconds"),
        m.get("median_bias_seconds"),
        *(q.get(k, {}).get("pinball") for k in ("p50", "p80", "p90")),
        *(q.get(k, {}).get("coverage") for k in ("p50", "p80", "p90")),
        *(i.get(k, {}).get("coverage") for k in ("p10_p90", "p20_p80")),
    ]


_VERSUS_HEADER = ("n", "sessions", "predictor", "other", "difference", "95% CI", "predictor is")


def _versus_row(v: dict[str, Any] | None) -> list[Any]:
    if v is None:
        return ["-"] * len(_VERSUS_HEADER)
    low, high = v["ci95"]
    return [
        v["n"],
        v["n_groups"],
        v["predictor_pinball"],
        v["baseline_pinball"],
        v["difference"],
        f"[{_n(low)}, {_n(high)}]",
        v["verdict"],
    ]


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"`{k}` {v:,}" for k, v in counts.items()) or "none"


def _source_section(name: str, entry: dict[str, Any]) -> list[str]:
    lines = [
        "",
        f"## Source `{name}`",
        "",
        f"{entry['n_rows']:,} rows, {entry['n_completed']:,} verified completions, "
        f"{entry['n_groups']:,} sessions.",
    ]
    if "skipped" in entry:
        lines += ["", f"Not scored: {entry['skipped']}."]
        if check := entry.get("abstention_check"):
            lines.append(
                f"Given {check['n_history']:,} such rows as history, the predictor abstained on "
                f"{check['abstention_rate']:.0%} of {check['n_contexts']:,} later executions "
                f"({_counts(check['reasons'])})."
            )
        return lines
    lines += [
        f"Cutoff `{entry['cutoff']}`; train {entry['n_train']:,} completions plus "
        f"{entry['n_train_stopped']:,} failed and {entry['n_train_open']:,} unfinished rows; "
        f"test {entry['n_test']:,} rows in {entry['n_test_groups']:,} sessions, "
        f"of which {entry['n_scored_sample']:,} scored.",
        "",
        "### At task start",
    ]
    start = entry["checkpoints"]["start"]
    lines += _table(_METHOD_HEADER, (_method_row(k, m) for k, m in start["methods"].items()))
    lines += [
        f"Cohort levels: {_counts(start['cohort_levels'])}.",
        f"Abstentions: {_counts(start['abstentions'])}.",
        "",
        "Mean pinball loss (P50, P80, P90) on rows both methods forecast:",
    ]
    lines += _table(
        ("against", *_VERSUS_HEADER),
        ([k, *_versus_row(v)] for k, v in start["predictor_vs"].items()),
    )
    lines += ["### While running", ""]
    lines.append(
        "`train_pNN` checkpoints are fixed elapsed times taken from training durations. "
        "`life_NNpct` checkpoints are fractions of the realised duration, so they depend "
        "on the outcome and nominal coverage is not expected there."
    )
    rows = []
    for label, cp in entry["checkpoints"].items():
        if label == "start":
            continue
        at = cp.get("elapsed_seconds")
        where = f"{label} ({_n(at)} s)" if at is not None else label
        rows += [[where, *_method_row(k, m)] for k, m in cp["methods"].items()]
    lines += _table(("checkpoint", *_METHOD_HEADER), rows)
    lines += _table(
        ("checkpoint", "against", *_VERSUS_HEADER),
        (
            [label, k, *_versus_row(v)]
            for label, cp in entry["checkpoints"].items()
            if label != "start"
            for k, v in cp["predictor_vs"].items()
        ),
    )
    lines += [
        "### With up-to-date history",
        "",
        "The same rows, forecast from everything that had finished when they started, as in a live "
        "workspace. `without_sessions` is the same forecast without knowing which session a row "
        "belongs to; `frozen_history` is the forecast scored above; `*_visible` are plain "
        "quantiles over the same up-to-date history, given that the task outlasted the elapsed "
        "time.",
    ]
    live = entry["up_to_date"]
    lines += _table(
        ("checkpoint", *_METHOD_HEADER),
        (
            [f"{label} ({_n(cp['elapsed_seconds'])} s)", *_method_row(k, m)]
            for label, cp in live.items()
            for k, m in cp["methods"].items()
        ),
    )
    lines += _table(
        ("checkpoint", "against", *_VERSUS_HEADER),
        (
            [label, k, *_versus_row(v)]
            for label, cp in live.items()
            for k, v in cp["predictor_vs"].items()
        ),
    )
    lines += ["### Segments at task start (against `global_quantiles`)"]
    for dimension, values in entry["segments"].items():
        lines += _table(
            (
                dimension,
                "n test",
                "abstain",
                "MedAE s",
                "median bias s",
                "≤P80",
                "in P10-P90",
                "difference",
                "95% CI",
                "predictor is",
            ),
            (
                [
                    value,
                    seg["n_test"],
                    seg["predictor"]["abstention_rate"],
                    seg["predictor"].get("median_ae_seconds"),
                    seg["predictor"].get("median_bias_seconds"),
                    seg["predictor"]["quantiles"].get("p80", {}).get("coverage"),
                    seg["predictor"]["intervals"].get("p10_p90", {}).get("coverage"),
                    *_versus_row(seg["vs_global_quantiles"])[-3:],
                ]
                for value, seg in values.items()
            ),
        )
    lines += ["### Leave one model out"]
    if not entry["leave_one_model_out"]:
        return [*lines, "", "No model has enough test rows and sessions."]
    lines += _table(
        (
            "model",
            "n test",
            "train rows removed",
            "abstain",
            "in P10-P90",
            "vs global: difference",
            "95% CI",
            "predictor is",
            "vs knowing the model: difference",
            "95% CI",
            "without model is",
        ),
        (
            [
                model,
                m["n_test"],
                m["n_train_rows_of_model"] or "never seen",
                m["without_model"]["metrics"]["abstention_rate"],
                m["without_model"]["metrics"]["intervals"].get("p10_p90", {}).get("coverage"),
                *_versus_row(m["without_model_vs_global"])[-3:],
                *_versus_row(m.get("without_vs_with_model"))[-3:],
            ]
            for model, m in entry["leave_one_model_out"].items()
        ),
    )
    return lines


def render_predictor_report(run: EvaluationRun, snap: TrainingSnapshot) -> str:
    r = run.results
    target = snap.definition["target_type"]
    lines = [
        f"# Predictor evaluation: `{target}`",
        "",
        "Generated by `eta-data evaluate-predictor`; interpretation is in `../FINDINGS.md`.",
        "",
        f"- Snapshot `{snap.snapshot_id[:12]}` ({snap.record_count:,} rows); evaluator "
        f"`{r['evaluator_version']}`; predictor `{r['method']}` {r['predictor_version']} with "
        "default settings.",
        "- Same session-grouped time split as M1.5. Sources are never pooled, except in the "
        "explicit leave-one-source-out transfer test.",
        f"- At most {r['max_test_rows']:,} test rows per source, chosen by record-id hash.",
        "- `≤PNN` is the share of outcomes at or below the predicted quantile. Negative "
        "differences favour the predictor. Intervals come from a seeded bootstrap over sessions; "
        "“inconclusive” means the interval includes zero.",
        "- No accuracy target is implied; these are measured results.",
    ]
    if others := snap.card.get("unsuccessful_by_outcome"):
        lines.append(
            f"- Rows without a verified success, never durations or scored: {_counts(others)}."
        )
    for name, entry in r["by_source"].items():
        lines += _source_section(name, entry)
    lines += ["", "## Leave one source out"]
    if not r["leave_one_source_out"]:
        lines += ["", "Fewer than two sources can be scored for this target type."]
    for held, entry in r["leave_one_source_out"].items():
        lines += ["", f"### Forecasting `{held}` from the other sources only", ""]
        if "skipped" in entry:
            lines.append(f"Not run: {entry['skipped']}.")
            continue
        lines += _table(
            _METHOD_HEADER,
            [
                _method_row("other sources", entry["other_sources"]["metrics"]),
                _method_row("own source", entry["own_source"]["metrics"]),
            ],
        )
        lines += _table(
            ("comparison", *_VERSUS_HEADER[:-1], "other sources are"),
            [["other vs own", *_versus_row(entry["other_vs_own"])]],
        )
    text = "\n".join(lines) + "\n"
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text


def write_predictor_report(run: EvaluationRun, snap: TrainingSnapshot, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    document = {
        "run_id": run.run_id,
        "config": run.config,
        "snapshot": {
            "snapshot_id": snap.snapshot_id,
            "name": snap.name,
            "definition": snap.definition,
            "card": snap.card,
        },
        "results": run.results,
    }
    (out_dir / "results.json").write_text(json.dumps(document, indent=1, sort_keys=True) + "\n")
    report = out_dir / "README.md"
    report.write_text(render_predictor_report(run, snap))
    return report
