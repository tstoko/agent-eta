"""Compare predictor settings on the training sessions of a snapshot and write the tables."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from eta_api.models import TrainingSnapshot
from eta_evaluation.selection import (
    SCENARIOS,
    SELECTION_VERSION,
    compare_settings,
    inner_split,
    spread,
    summarise,
    training_part,
)
from eta_predictor import PREDICTOR_VERSION, PredictorConfig
from sqlalchemy.orm import Session

from eta_data_pipeline.evaluation_runs import load_rows

BASELINE = "base"


def run_selection(
    session: Session,
    snapshot_id: str,
    *,
    source: str,
    settings: Mapping[str, Mapping[str, Any]],
    scenarios: Sequence[str] = SCENARIOS,
    limit: int = 1000,
) -> dict[str, Any]:
    """``settings`` maps a name to ``PredictorConfig`` overrides; ``base`` is what the others are
    compared with."""
    snap = session.get(TrainingSnapshot, snapshot_id)
    if snap is None:
        raise KeyError(f"unknown snapshot {snapshot_id}")
    if BASELINE not in settings:
        raise ValueError(f"settings need a {BASELINE!r} entry to compare with")
    train, cutoff = training_part(
        [r for r in load_rows(session, snapshot_id) if r.source_id == source]
    )
    results = compare_settings(
        train,
        cutoff,
        {name: PredictorConfig(**values) for name, values in settings.items()},
        scenarios=scenarios,
        limit=limit,
    )
    return {
        "selection_version": SELECTION_VERSION,
        "predictor_version": PREDICTOR_VERSION,
        "snapshot_id": snapshot_id,
        "target_type": snap.definition["target_type"],
        "source": source,
        "held_out_from": cutoff.isoformat(),
        "limit": limit,
        "n_cases": len(results.cases),
        "settings": {name: dict(values) for name, values in settings.items()},
        "comparison": summarise(results, BASELINE),
        "spread": spread(inner_split(train, cutoff)),
    }


def write_selection(result: Mapping[str, Any], out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(_rounded(result), indent=1, sort_keys=True) + "\n")
    return out


def _rounded(value: Any) -> Any:
    if isinstance(value, float):
        return float(f"{value:.5g}") if value == value else None
    if isinstance(value, Mapping):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_rounded(v) for v in value]
    return value


# --- tables ---------------------------------------------------------------------------------------


def _change(entry: Mapping[str, Any]) -> str:
    if "change" not in entry:
        return "-"
    low, high = entry["ci95"]
    mark = " **harm**" if entry["harm"] else ""
    return f"{100 * entry['change']:+.1f} [{100 * low:+.1f}, {100 * high:+.1f}]{mark}"


def _share(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def render_selection(results: Sequence[Mapping[str, Any]]) -> str:
    """One table per result file: changes in percent of the baseline loss, negative is better."""
    lines = [
        "| target | scenario | variant | log loss, % | seconds loss, % | in P10-P90 | abstained |"
        " median abs. error, s | log loss by origin, % |",
        "|" + "---|" * 9,
    ]
    for result in results:
        comparison = result["comparison"]
        base = comparison[BASELINE]
        for key, b in base.items():
            scenario, phase, part = key.split(" / ")
            if part != "all":
                continue
            where = f"{result['target_type']} | {scenario}, {phase}"
            lines.append(
                f"| {where} | {BASELINE} | {_share(b['log_loss'])} (value) | "
                f"{_share(b['seconds_loss'])} s (value) | {_share(b['in_p10_p90'])} | "
                f"{_share(b['abstained'])} | {_share(b['median_abs_error'])} | |"
            )
            for name, groups in comparison.items():
                if name == BASELINE or key not in groups:
                    continue
                e = groups[key]
                origins = [
                    groups.get(f"{scenario} / {phase} / origin{i}", {}).get("log", {}).get("change")
                    for i in range(1, 5)
                ]
                by_origin = " ".join("-" if o is None else f"{100 * o:+.1f}" for o in origins)
                lines.append(
                    f"| {where} | {name} | {_change(e['log'])} | {_change(e['seconds'])} | "
                    f"{_share(e['in_p10_p90'])} | {_share(e['abstained'])} | "
                    f"{_share(e['median_abs_error'])} | "
                    f"{by_origin if any(o is not None for o in origins) else ''} |"
                )
    return "\n".join(lines) + "\n"
