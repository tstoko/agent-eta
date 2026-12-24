"""Reproducible, time-separated baseline evaluation (DATA_INGESTION.md §8).

Pure functions over plain rows: no database, no randomness. Results are reported as measured;
there is no target accuracy threshold anywhere in this package.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal

EVALUATOR_VERSION: Final = "baseline-eval-1.0.0"
QUANTILES: Final = (0.1, 0.2, 0.5, 0.8, 0.9)


@dataclass(frozen=True, slots=True)
class EvalRow:
    record_id: str
    source_id: str
    group_key: str
    reference_time: datetime
    duration_seconds: float
    model_id: str | None
    harness: str | None
    input_tokens: float | None
    #: ``completed`` | ``stopped`` (failed, cancelled, timed out) | ``open`` (unverified end).
    #: Only completed rows are durations or scored.
    outcome: Literal["completed", "stopped", "open"] = "completed"
    target_type: str = "unknown"
    provider: str | None = None
    task_category: str | None = None
    #: Known at start only.
    numeric: Mapping[str, float] = field(default_factory=dict)
    categorical: Mapping[str, str] = field(default_factory=dict)
    #: Pseudonymous person or account, where the source has one.
    actor_key: str | None = None

    @property
    def completed(self) -> bool:
        return self.outcome == "completed"


Quantiles = dict[float, float]


def quantile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolation empirical quantile (Hyndman-Fan type 7) on sorted data."""
    if not sorted_values:
        raise ValueError("quantile of empty sequence")
    pos = (len(sorted_values) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def quantiles(values: Iterable[float]) -> Quantiles:
    s = sorted(values)
    return {q: quantile(s, q) for q in QUANTILES}


def pinball(actual: float, pred: float, q: float) -> float:
    diff = actual - pred
    return max(q * diff, (q - 1) * diff)


# --- time-separated, grouped split ---------------------------------------------------------


@dataclass
class Split:
    cutoff: datetime
    train: list[EvalRow]
    test: list[EvalRow]
    dropped_train_after_cutoff: int


def time_group_split(rows: Sequence[EvalRow], train_fraction: float = 0.7) -> Split:
    """Order groups (sessions) by their first reference time; the first ``train_fraction`` of
    groups train, the rest test. Train rows at/after the cutoff are dropped so no training
    observation is later than any test group start. Groups never straddle the split."""
    if not 0 < train_fraction < 1:
        raise ValueError("train_fraction must be in (0, 1)")
    first: dict[str, datetime] = {}
    for r in rows:
        if r.group_key not in first or r.reference_time < first[r.group_key]:
            first[r.group_key] = r.reference_time
    ordered = sorted(first.items(), key=lambda kv: (kv[1], kv[0]))
    if len(ordered) < 2:
        raise ValueError("need at least two groups for a time split")
    k = min(max(1, round(len(ordered) * train_fraction)), len(ordered) - 1)
    cutoff = ordered[k][1]
    test_groups = {g for g, _ in ordered[k:]}
    train, test, dropped = [], [], 0
    for r in rows:
        if r.group_key in test_groups:
            test.append(r)
        elif r.reference_time < cutoff:
            train.append(r)
        else:
            dropped += 1
    return Split(cutoff, train, test, dropped)


# --- baselines --------------------------------------------------------------------------------


def token_bucket(tokens: float | None) -> str:
    if tokens is None:
        return "unknown"
    return f"2^{max(0, math.floor(math.log2(max(tokens, 1))))}"


@dataclass
class Prediction:
    quantiles: Quantiles | None
    level: str  # cohort level used, or "abstain"


@dataclass
class Baseline:
    name: str
    description: str
    keys: list[Callable[[EvalRow], Any]]  # most specific first; global appended automatically
    min_n: int
    _tables: list[dict[Any, Quantiles]] = field(default_factory=list)
    _global: Quantiles | None = None

    def fit(self, train: Sequence[EvalRow]) -> None:
        self._tables = []
        for key in self.keys:
            buckets: dict[Any, list[float]] = defaultdict(list)
            for r in train:
                k = key(r)
                if k is not None and "unknown" not in str(k):
                    buckets[k].append(r.duration_seconds)
            self._tables.append(
                {k: quantiles(v) for k, v in buckets.items() if len(v) >= self.min_n}
            )
        self._global = (
            quantiles(r.duration_seconds for r in train) if len(train) >= self.min_n else None
        )

    def predict(self, row: EvalRow) -> Prediction:
        for i, (key, table) in enumerate(zip(self.keys, self._tables, strict=True)):
            k = key(row)
            if k in table:
                return Prediction(table[k], f"level{i}")
        if self._global is not None:
            return Prediction(self._global, "global")
        return Prediction(None, "abstain")


def default_baselines(min_n: int = 30) -> list[Baseline]:
    return [
        Baseline("global_quantiles", "Empirical train quantiles, all records", [], min_n),
        Baseline(
            "per_model",
            "Per model_id quantiles; global fallback below min_n",
            [lambda r: r.model_id],
            min_n,
        ),
        Baseline(
            "model_x_input_bucket",
            "Per (model_id, log2 input-token bucket) -> model -> global backoff",
            [lambda r: (r.model_id, token_bucket(r.input_tokens)), lambda r: r.model_id],
            min_n,
        ),
        Baseline(
            "per_harness",
            "Per harness quantiles; global fallback below min_n",
            [lambda r: r.harness],
            min_n,
        ),
    ]


# --- metrics ----------------------------------------------------------------------------------


def score(test: Sequence[EvalRow], preds: Sequence[Prediction]) -> dict[str, Any]:
    pairs = [(r, p.quantiles) for r, p in zip(test, preds, strict=True) if p.quantiles]
    levels: dict[str, int] = defaultdict(int)
    for p in preds:
        levels[p.level] += 1
    out: dict[str, Any] = {
        "n_test": len(test),
        "n_predicted": len(pairs),
        "abstain_rate": (len(test) - len(pairs)) / len(test) if test else None,
        "cohort_levels": dict(sorted(levels.items())),
    }
    if not pairs:
        return out
    errs = [q[0.5] - r.duration_seconds for r, q in pairs]
    abs_errs = sorted(abs(e) for e in errs)
    out.update(
        {
            "mae_s": sum(abs_errs) / len(abs_errs),
            "median_ae_s": quantile(abs_errs, 0.5),
            "median_signed_error_s": quantile(sorted(errs), 0.5),
            "pinball_p50": _mean(pinball(r.duration_seconds, q[0.5], 0.5) for r, q in pairs),
            "pinball_p80": _mean(pinball(r.duration_seconds, q[0.8], 0.8) for r, q in pairs),
            "pinball_p90": _mean(pinball(r.duration_seconds, q[0.9], 0.9) for r, q in pairs),
            "coverage_p10_p90": _mean(
                float(q[0.1] <= r.duration_seconds <= q[0.9]) for r, q in pairs
            ),
            "coverage_p20_p80": _mean(
                float(q[0.2] <= r.duration_seconds <= q[0.8]) for r, q in pairs
            ),
            "mean_width_p10_p90_s": _mean(q[0.9] - q[0.1] for _, q in pairs),
            "actual_median_s": quantile(sorted(r.duration_seconds for r, _ in pairs), 0.5),
        }
    )
    return out


def forecast_metrics(
    pairs: Iterable[tuple[float, Mapping[float, float | None]]],
) -> dict[str, Any] | None:
    """Score ``(actual, quantile -> prediction)`` pairs. A null quantile is not scored; pairs
    without a median are abstentions and do not count. ``None`` when nothing can be scored."""
    scored = [(actual, q) for actual, q in pairs if q.get(0.5) is not None]
    if not scored:
        return None
    errors = [float(q[0.5] or 0.0) - actual for actual, q in scored]
    wanted = sorted({k for _, q in scored for k in q})
    per_quantile = {}
    for k in wanted:
        known = [(a, v) for a, q in scored if (v := q.get(k)) is not None]
        if known:
            per_quantile[f"p{100 * k:g}"] = {
                "n": len(known),
                "coverage": _mean(float(a <= v) for a, v in known),
                "pinball": _mean(pinball(a, v, k) for a, v in known),
            }
    intervals = {}
    for lo, hi in ((0.1, 0.9), (0.2, 0.8)):
        both = [
            (a, x, y)
            for a, q in scored
            if (x := q.get(lo)) is not None and (y := q.get(hi)) is not None
        ]
        if both:
            intervals[f"p{100 * lo:g}_p{100 * hi:g}"] = {
                "n": len(both),
                "coverage": _mean(float(x <= a <= y) for a, x, y in both),
                "mean_width_seconds": _mean(y - x for _, x, y in both),
            }
    absolute = sorted(abs(e) for e in errors)
    return {
        "n": len(scored),
        "mae_seconds": _mean(absolute),
        "median_ae_seconds": quantile(absolute, 0.5),
        "mean_bias_seconds": _mean(errors),
        "median_bias_seconds": quantile(sorted(errors), 0.5),
        "quantiles": per_quantile,
        "intervals": intervals,
    }


def _mean(values: Iterable[float]) -> float:
    vals = list(values)
    return sum(vals) / len(vals)


def evaluate(
    rows: Sequence[EvalRow], train_fraction: float = 0.7, min_n: int = 30
) -> dict[str, Any]:
    """Evaluate every baseline separately per source (sources are never pooled)."""
    by_source: dict[str, list[EvalRow]] = defaultdict(list)
    for r in rows:
        by_source[r.source_id].append(r)
    results: dict[str, Any] = {}
    for source_id, srows in sorted(by_source.items()):
        srows.sort(key=lambda r: (r.reference_time, r.record_id))
        try:
            split = time_group_split(srows, train_fraction)
        except ValueError as exc:
            results[source_id] = {"skipped": str(exc), "n_rows": len(srows)}
            continue
        entry: dict[str, Any] = {
            "n_rows": len(srows),
            "n_groups": len({r.group_key for r in srows}),
            "cutoff": split.cutoff.isoformat(),
            "n_train": len(split.train),
            "n_test": len(split.test),
            "n_train_groups": len({r.group_key for r in split.train}),
            "n_test_groups": len({r.group_key for r in split.test}),
            "dropped_train_rows_after_cutoff": split.dropped_train_after_cutoff,
            "baselines": {},
        }
        for b in default_baselines(min_n):
            b.fit(split.train)
            preds = [b.predict(r) for r in split.test]
            metrics = score(split.test, preds)
            metrics["description"] = b.description
            entry["baselines"][b.name] = metrics
        results[source_id] = entry
    return {
        "evaluator_version": EVALUATOR_VERSION,
        "train_fraction": train_fraction,
        "min_n": min_n,
        "quantiles": list(QUANTILES),
        "by_source": results,
    }
