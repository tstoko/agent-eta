"""Compare ``eta_predictor`` with the M1.5 baselines on the M1.5 split.

Sources and target types are evaluated separately. History is the training part only; every test
row is forecast from what was known when it started. Nothing here is tuned to the results.
"""

from __future__ import annotations

import hashlib
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Protocol

import numpy as np
from eta_predictor import (
    METHOD,
    PREDICTOR_VERSION,
    History,
    Observation,
    PredictorConfig,
    PreparedForecast,
    TaskContext,
    prepare,
)

from eta_evaluation import (
    QUANTILES,
    EvalRow,
    default_baselines,
    forecast_metrics,
    pinball,
    quantile,
    score,
    time_group_split,
    token_bucket,
)

PREDICTOR_EVALUATOR_VERSION: Final = "predictor-eval-1.1.0"
#: Quantiles averaged into the single pinball number used for comparisons.
COMPARED: Final = (0.5, 0.8, 0.9)
#: Elapsed checkpoints a live forecaster could use: quantiles of *training* durations.
TRAIN_CHECKPOINTS: Final = (0.5, 0.8, 0.95)
#: Fractions of the realised duration. These depend on the outcome, so nominal coverage is not
#: expected there; they show how forecasts evolve over a task's life.
LIFE_CHECKPOINTS: Final = (0.1, 0.25, 0.5, 0.75)

Predicted = Mapping[float, float | None]


class Comparable(Protocol):
    """Anything that can be scored next to the predictor."""

    name: str

    def predict(self, row: EvalRow, elapsed: float) -> Predicted | None: ...


def _everything(_: EvalRow) -> str:
    return "all"


def to_observation(row: EvalRow, cutoff: datetime | None = None) -> Observation:
    """History as known at ``cutoff``: whatever was unfinished then is censored there."""
    seconds, outcome = row.duration_seconds, row.outcome
    known_at = row.reference_time + timedelta(seconds=seconds)
    if cutoff is not None and known_at >= cutoff:
        seconds, outcome = (cutoff - row.reference_time).total_seconds(), "open"
        known_at = cutoff
    return Observation(
        observation_id=row.record_id,
        duration_seconds=seconds,
        outcome=outcome,
        available_at=known_at,
        group=row.group_key,
        **_describe(row),
    )


def _describe(row: EvalRow) -> dict[str, Any]:
    return {
        "target_type": row.target_type,
        "stratum": row.source_id,
        "task_category": row.task_category,
        "provider": row.provider,
        "model_id": row.model_id,
        "numeric": row.numeric,
        "categorical": row.categorical,
    }


def _context(row: EvalRow) -> TaskContext:
    return TaskContext(as_of=row.reference_time, group=row.group_key, **_describe(row))


def _prepare(row: EvalRow, history: History, config: PredictorConfig) -> PreparedForecast:
    return prepare(_context(row), history, config)


# --- elapsed-aware baselines ----------------------------------------------------------------------


@dataclass
class ElapsedBaseline:
    """Empirical training quantiles by key with global fallback.

    ``conditional=False`` is the naive countdown: the task-start quantile minus elapsed time,
    stopped at zero. ``conditional=True`` takes quantiles over training rows that lasted longer.
    """

    name: str
    keys: list[Callable[[EvalRow], Any]]
    conditional: bool
    min_n: int
    _tables: list[dict[Any, list[float]]] = field(default_factory=list)

    def fit(self, train: Sequence[EvalRow]) -> None:
        self._tables = []
        for key in [*self.keys, _everything]:
            table: dict[Any, list[float]] = defaultdict(list)
            for r in train:
                k = key(r)
                if k is not None and "unknown" not in str(k):
                    table[k].append(r.duration_seconds)
            self._tables.append({k: sorted(v) for k, v in table.items() if len(v) >= self.min_n})

    def predict(self, row: EvalRow, elapsed: float) -> Predicted | None:
        for key, table in zip([*self.keys, _everything], self._tables, strict=True):
            known = table.get(key(row))
            if known is None:
                continue
            if not self.conditional:
                return {q: max(0.0, quantile(known, q) - elapsed) for q in QUANTILES}
            alive = known[bisect_right(known, elapsed) :]
            if len(alive) >= self.min_n:
                return {q: quantile(alive, q) - elapsed for q in QUANTILES}
        return None


def _elapsed_baselines(min_n: int, by_category: bool) -> list[ElapsedBaseline]:
    label = "per_category" if by_category else "per_model"

    def group(r: EvalRow) -> str | None:
        return r.task_category if by_category else r.model_id

    return [
        ElapsedBaseline("global_naive", [], False, min_n),
        ElapsedBaseline(f"{label}_naive", [group], False, min_n),
        ElapsedBaseline("global_conditional", [], True, min_n),
        ElapsedBaseline(f"{label}_conditional", [group], True, min_n),
    ]


def _start_baselines(min_n: int, by_category: bool) -> list[ElapsedBaseline]:
    """The four M1.5 baselines, plus per-category where the rows have categories."""
    chains: dict[str, list[Callable[[EvalRow], Any]]] = {
        "global_quantiles": [],
        "per_model": [lambda r: r.model_id],
        "model_x_input_bucket": [
            lambda r: (r.model_id, token_bucket(r.input_tokens)),
            lambda r: r.model_id,
        ],
        "per_harness": [lambda r: r.harness],
    }
    if by_category:
        chains["per_category"] = [lambda r: r.task_category]
    return [ElapsedBaseline(name, keys, False, min_n) for name, keys in chains.items()]


def visible_quantiles(
    history: History, context: TaskContext, elapsed: float, by_key: bool, min_n: int = 30
) -> dict[float, float] | None:
    """Plain quantiles of total duration over every completed execution visible to the forecast
    that outlasted ``elapsed``: of the same tool or model if ``min_n`` did, else of all, else
    ``None`` below five."""
    if context.target_type is None or context.stratum is None:
        return None
    visible = history.visible_at(context.as_of)
    equal = {"target_type": context.target_type, "stratum": context.stratum}
    scopes = [(equal, 5)]
    if by_key and context.task_category is not None:
        scopes.insert(0, ({**equal, "task_category": context.task_category}, min_n))
    elif by_key and context.model_id is not None:
        scopes.insert(0, ({**equal, "model_id": context.model_id}, min_n))
    for scope, needed in scopes:
        rows = history.cohort(visible, None, **scope)
        alive = history.duration[rows][history.completed[rows]]
        alive = alive[alive > elapsed]
        if len(alive) >= needed:
            values = np.quantile(alive, QUANTILES)
            return dict(zip(QUANTILES, (float(v) for v in values), strict=True))
    return None


@dataclass
class _VisibleQuantiles:
    name: str
    history: History
    by_key: bool

    def predict(self, row: EvalRow, elapsed: float) -> Predicted | None:
        found = visible_quantiles(self.history, _context(row), elapsed, self.by_key)
        return None if found is None else {q: v - elapsed for q, v in found.items()}


@dataclass
class _OtherForecast:
    """The predictor itself under different conditions."""

    name: str
    prepared: Mapping[str, PreparedForecast]

    def predict(self, row: EvalRow, elapsed: float) -> Predicted | None:
        f = self.prepared[row.record_id].at(elapsed)
        return None if f.distribution is None else f.remaining(QUANTILES)


# --- scoring --------------------------------------------------------------------------------------


def _summary(actual: Sequence[float], predicted: Sequence[Predicted | None]) -> dict[str, Any]:
    pairs = [(a, p) for a, p in zip(actual, predicted, strict=True) if p is not None]
    without = sum(p is None or p.get(0.5) is None for p in predicted)
    metrics = forecast_metrics(pairs) or {"n": 0, "quantiles": {}, "intervals": {}}
    return {"abstention_rate": without / len(actual) if actual else None, **metrics}


def _loss(actual: float, predicted: Predicted | None) -> float | None:
    if predicted is None:
        return None
    values = [(q, predicted.get(q)) for q in COMPARED]
    losses = [pinball(actual, v, q) for q, v in values if v is not None]
    return sum(losses) / len(losses) if len(losses) == len(COMPARED) else None


def _versus(
    groups: Sequence[str],
    actual: Sequence[float],
    ours: Sequence[Predicted | None],
    theirs: Sequence[Predicted | None],
    resamples: int,
) -> dict[str, Any] | None:
    """Mean pinball on rows both methods forecast, with a session-level bootstrap interval."""
    per_group: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for g, a, x, y in zip(groups, actual, ours, theirs, strict=True):
        mine, other = _loss(a, x), _loss(a, y)
        if mine is None or other is None:
            continue
        total = per_group[g]
        total[0] += mine
        total[1] += other
        total[2] += 1
    if len(per_group) < 2:
        return None
    table = np.array([per_group[g] for g in sorted(per_group)])
    predictor, baseline, n = table.sum(axis=0)
    rng = np.random.default_rng(0)
    picks = rng.integers(0, len(table), size=(resamples, len(table)))
    sums = table[picks].sum(axis=1)
    differences = (sums[:, 0] - sums[:, 1]) / sums[:, 2]
    low, high = (float(v) for v in np.quantile(differences, (0.025, 0.975)))
    return {
        "n": int(n),
        "n_groups": len(table),
        "predictor_pinball": float(predictor / n),
        "baseline_pinball": float(baseline / n),
        "difference": float((predictor - baseline) / n),
        "ci95": [low, high],
        "verdict": "better" if high < 0 else "worse" if low > 0 else "inconclusive",
    }


def _sample(rows: Sequence[EvalRow], limit: int | None) -> list[EvalRow]:
    """Deterministic subsample, independent of any outcome."""
    if limit is None or len(rows) <= limit:
        return list(rows)
    keyed = sorted(rows, key=lambda r: hashlib.sha256(r.record_id.encode()).digest())
    return sorted(keyed[:limit], key=lambda r: (r.reference_time, r.record_id))


def _checkpoint(
    rows: Sequence[EvalRow],
    prepared: Sequence[PreparedForecast],
    elapsed: Sequence[float],
    baselines: Sequence[Comparable],
    resamples: int,
) -> dict[str, Any]:
    running = [
        (r, p, e) for r, p, e in zip(rows, prepared, elapsed, strict=True) if r.duration_seconds > e
    ]
    actual = [r.duration_seconds - e for r, _, e in running]
    groups = [r.group_key for r, _, _ in running]
    forecasts = [p.at(e) for _, p, e in running]
    ours = [None if f.distribution is None else f.remaining(QUANTILES) for f in forecasts]
    out: dict[str, Any] = {
        "n_running": len(running),
        "methods": {"predictor": _summary(actual, ours)},
        "cohort_levels": dict(
            sorted(Counter(f.cohort_level for f in forecasts if f.cohort_level).items())
        ),
        "abstentions": dict(sorted(Counter(f.detail for f in forecasts if f.detail).items())),
        "predictor_vs": {},
    }
    for b in baselines:
        theirs = [b.predict(r, e) for r, _, e in running]
        out["methods"][b.name] = _summary(actual, theirs)
        out["predictor_vs"][b.name] = _versus(groups, actual, ours, theirs, resamples)
    return out


def _segments(
    rows: Sequence[EvalRow],
    prepared: Sequence[PreparedForecast],
    baseline: ElapsedBaseline,
    resamples: int,
    limit: int = 12,
) -> dict[str, Any]:
    """Task-start results by model, harness, category and realised-duration decile."""
    forecasts = [p.at(0.0) for p in prepared]
    ours = [None if f.distribution is None else f.remaining(QUANTILES) for f in forecasts]
    edges = [quantile(sorted(r.duration_seconds for r in rows), i / 10) for i in range(1, 10)]
    dimensions: dict[str, Callable[[EvalRow], str]] = {
        "model_id": lambda r: r.model_id or "unknown",
        "harness": lambda r: r.harness or "unknown",
        "task_category": lambda r: r.task_category or "unknown",
        "duration_decile": lambda r: f"d{bisect_right(edges, r.duration_seconds) + 1:02d}",
    }
    out: dict[str, Any] = {}
    for name, key in dimensions.items():
        members: dict[str, list[int]] = defaultdict(list)
        for i, r in enumerate(rows):
            members[key(r)].append(i)
        if set(members) == {"unknown"}:
            continue
        largest = sorted(members, key=lambda k: (-len(members[k]), k))[:limit]
        out[name] = {}
        for value in sorted(largest):
            at = members[value]
            actual = [rows[i].duration_seconds for i in at]
            out[name][value] = {
                "n_test": len(at),
                "predictor": _summary(actual, [ours[i] for i in at]),
                "vs_global_quantiles": _versus(
                    [rows[i].group_key for i in at],
                    actual,
                    [ours[i] for i in at],
                    [baseline.predict(rows[i], 0.0) for i in at],
                    resamples,
                ),
            }
    return out


def _at_start(
    rows: Sequence[EvalRow], history: History, config: PredictorConfig
) -> tuple[list[Predicted | None], dict[str, Any]]:
    forecasts = [_prepare(r, history, config).at(0.0) for r in rows]
    predicted: list[Predicted | None] = [
        None if f.distribution is None else f.remaining(QUANTILES) for f in forecasts
    ]
    return predicted, {
        "metrics": _summary([r.duration_seconds for r in rows], predicted),
        "cohort_levels": dict(
            sorted(Counter(f.cohort_level for f in forecasts if f.cohort_level).items())
        ),
    }


def _up_to_date(
    members: Sequence[EvalRow],
    sample: Sequence[EvalRow],
    frozen: Sequence[PreparedForecast],
    cfg: PredictorConfig,
    resamples: int,
    durations: Sequence[float],
) -> dict[str, Any]:
    """The same rows as a live workspace would forecast them: from everything that had finished
    when they started, including earlier executions of their own session."""
    history = History(to_observation(r) for r in members)
    contexts = [_context(r) for r in sample]
    prepared = [prepare(c, history, cfg) for c in contexts]
    alone = [prepare(replace(c, group=None), history, cfg) for c in contexts]
    ids = [r.record_id for r in sample]
    others: list[Comparable] = [
        _OtherForecast("without_sessions", dict(zip(ids, alone, strict=True))),
        _OtherForecast("frozen_history", dict(zip(ids, frozen, strict=True))),
        _VisibleQuantiles("all_visible", history, by_key=False),
        _VisibleQuantiles("per_tool_or_model_visible", history, by_key=True),
    ]
    out = {}
    for label, e in [
        ("start", 0.0),
        *((f"train_p{100 * q:g}", quantile(durations, q)) for q in TRAIN_CHECKPOINTS),
    ]:
        out[label] = {
            "elapsed_seconds": e,
            **_checkpoint(sample, prepared, [e] * len(sample), others, resamples),
        }
    return out


# --- transfer -------------------------------------------------------------------------------------


@dataclass
class _Source:
    rows: list[EvalRow]
    train: list[EvalRow]
    test: list[EvalRow]
    cutoff: datetime
    observations: list[Observation]


def _leave_one_model_out(
    s: _Source,
    cfg: PredictorConfig,
    full: History,
    *,
    min_n: int,
    min_test: int,
    limit: int,
    resamples: int,
) -> dict[str, Any]:
    trained = Counter(r.model_id for r in s.train if r.model_id and r.completed)
    tested: dict[str, list[EvalRow]] = defaultdict(list)
    for r in s.test:
        if r.model_id:
            tested[r.model_id].append(r)
    out: dict[str, Any] = {}
    for model, rows in sorted(tested.items()):
        n_groups = len({r.group_key for r in rows})
        if len(rows) < min_test or n_groups < 5 or len(trained) - (model in trained) < 1:
            continue
        chosen = _sample(rows, limit)
        actual = [r.duration_seconds for r in chosen]
        groups = [r.group_key for r in chosen]
        naturally_unseen = trained[model] == 0
        without = (
            full if naturally_unseen else History(o for o in s.observations if o.model_id != model)
        )
        blind, entry = _at_start(chosen, without, cfg)
        baseline = ElapsedBaseline("global_quantiles", [], False, min_n)
        baseline.fit([r for r in s.train if r.completed and r.model_id != model])
        plain = [baseline.predict(r, 0.0) for r in chosen]
        out[model] = {
            "n_test": len(chosen),
            "n_test_groups": len(set(groups)),
            "n_train_rows_of_model": trained[model],
            "naturally_unseen": naturally_unseen,
            "without_model": entry,
            "global_without_model": _summary(actual, plain),
            "without_model_vs_global": _versus(groups, actual, blind, plain, resamples),
        }
        if not naturally_unseen:
            seen, entry = _at_start(chosen, full, cfg)
            out[model]["with_model"] = entry
            out[model]["without_vs_with_model"] = _versus(groups, actual, blind, seen, resamples)
    return out


def _leave_one_source_out(
    sources: Mapping[str, _Source],
    cfg: PredictorConfig,
    histories: Mapping[str, History],
    *,
    min_n: int,
    min_test: int,
    limit: int,
    resamples: int,
) -> dict[str, Any]:
    """Forecast a source's test rows from the other sources only, using real availability."""
    out: dict[str, Any] = {}
    if len(sources) < 2:
        return out
    pooled = replace(cfg, pool_strata=True)
    for held, s in sorted(sources.items()):
        others = [to_observation(r) for name, o in sources.items() if name != held for r in o.rows]
        finished = sorted(o.available_at for o in others if o.outcome == "completed")
        entry: dict[str, Any] = {"n_other_completed": len(finished)}
        out[held] = entry
        rows = (
            [r for r in s.test if r.reference_time >= finished[min_n - 1]]
            if len(finished) >= min_n
            else []
        )
        if len(rows) < min_test:
            entry["skipped"] = (
                f"{len(rows)} test rows start after the other sources have {min_n} completions; "
                f"{min_test} needed"
            )
            continue
        chosen = _sample(rows, limit)
        groups, actual = [r.group_key for r in chosen], [r.duration_seconds for r in chosen]
        foreign, entry["other_sources"] = _at_start(chosen, History(others), pooled)
        own, entry["own_source"] = _at_start(chosen, histories[held], cfg)
        entry |= {
            "n_test": len(chosen),
            "n_test_groups": len(set(groups)),
            "other_vs_own": _versus(groups, actual, foreign, own, resamples),
        }
    return out


# --- entry point ----------------------------------------------------------------------------------


def _split(rows: list[EvalRow], train_fraction: float) -> tuple[_Source, int]:
    """The M1.5 split of the completed rows; other rows join history on the same terms."""
    split = time_group_split([r for r in rows if r.completed], train_fraction)
    tested = {r.group_key for r in split.test}
    extra = [
        r
        for r in rows
        if not r.completed and r.group_key not in tested and r.reference_time < split.cutoff
    ]
    train = [*split.train, *extra]
    observations = [to_observation(r, split.cutoff) for r in train]
    return (
        _Source(rows, train, split.test, split.cutoff, observations),
        split.dropped_train_after_cutoff,
    )


def _abstention_check(rows: list[EvalRow], cfg: PredictorConfig, fraction: float) -> dict[str, Any]:
    """A source without verified completions cannot be scored: show that it is refused."""
    as_labels = [replace(r, outcome="completed") for r in rows]
    split = time_group_split(as_labels, fraction)
    known = {r.record_id for r in split.train}
    history = History(to_observation(r, split.cutoff) for r in rows if r.record_id in known)
    forecasts = [_prepare(r, history, cfg).at(0.0) for r in _sample(split.test, 500)]
    return {
        "n_history": len(history),
        "n_contexts": len(forecasts),
        "abstention_rate": sum(f.distribution is None for f in forecasts) / len(forecasts),
        "reasons": dict(sorted(Counter(f.detail for f in forecasts if f.detail).items())),
    }


def evaluate_predictor(
    rows: Sequence[EvalRow],
    *,
    train_fraction: float = 0.7,
    min_n: int = 30,
    max_test_rows: int | None = 5000,
    transfer_test_rows: int = 500,
    transfer_min_test: int = 100,
    bootstrap: int = 1000,
    config: PredictorConfig | None = None,
) -> dict[str, Any]:
    """Full comparison for one target type. Deterministic for given rows and arguments."""
    cfg = config or PredictorConfig()
    if len({r.target_type for r in rows}) > 1:
        raise ValueError("target types must be evaluated separately")
    by_source: dict[str, list[EvalRow]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r.reference_time, r.record_id)):
        by_source[r.source_id].append(r)

    sources: dict[str, _Source] = {}
    histories: dict[str, History] = {}
    results: dict[str, Any] = {}
    for name, members in sorted(by_source.items()):
        entry: dict[str, Any] = {
            "n_rows": len(members),
            "n_completed": sum(r.completed for r in members),
            "n_groups": len({r.group_key for r in members}),
        }
        results[name] = entry
        if not entry["n_completed"]:
            entry |= {"n_test": 0, "skipped": "no verified completion to score against"}
            if entry["n_groups"] > 1:
                entry["abstention_check"] = _abstention_check(members, cfg, train_fraction)
            continue
        try:
            s, dropped = _split(members, train_fraction)
        except ValueError as exc:
            entry |= {"n_test": 0, "skipped": str(exc)}
            continue
        history = History(s.observations)
        sources[name], histories[name] = s, history
        labels = [r for r in s.train if r.completed]
        by_category = any(r.task_category for r in members)
        sample = _sample(s.test, max_test_rows)
        prepared = [_prepare(r, history, cfg) for r in sample]
        starts = _start_baselines(min_n, by_category)
        elapsed = _elapsed_baselines(min_n, by_category)
        for b in [*starts, *elapsed]:
            b.fit(labels)
        durations = sorted(r.duration_seconds for r in labels)

        checkpoints = {
            "start": {
                "elapsed_seconds": 0.0,
                **_checkpoint(sample, prepared, [0.0] * len(sample), starts, bootstrap),
            }
        }
        for q in TRAIN_CHECKPOINTS:
            e = quantile(durations, q)
            checkpoints[f"train_p{100 * q:g}"] = {
                "elapsed_seconds": e,
                **_checkpoint(sample, prepared, [e] * len(sample), elapsed, bootstrap),
            }
        for fraction in LIFE_CHECKPOINTS:
            checkpoints[f"life_{100 * fraction:g}pct"] = {
                "fraction_of_actual_duration": fraction,
                **_checkpoint(
                    sample,
                    prepared,
                    [fraction * r.duration_seconds for r in sample],
                    elapsed,
                    bootstrap,
                ),
            }

        live = _up_to_date(members, sample, prepared, cfg, bootstrap, durations)

        full_test: dict[str, Any] = {}
        for baseline in default_baselines(min_n):
            baseline.fit(labels)
            full_test[baseline.name] = score(s.test, [baseline.predict(r) for r in s.test])
        entry |= {
            "cutoff": s.cutoff.isoformat(),
            "n_train": len(labels),
            "n_train_stopped": sum(o.outcome == "stopped" for o in s.observations),
            "n_train_open": sum(o.outcome == "open" for o in s.observations),
            "n_history_unusable": history.n_unusable,
            "n_test": len(s.test),
            "n_test_groups": len({r.group_key for r in s.test}),
            "n_scored_sample": len(sample),
            "dropped_train_rows_after_cutoff": dropped,
            "baselines_on_full_test": full_test,
            "checkpoints": checkpoints,
            "up_to_date": live,
            "segments": _segments(sample, prepared, starts[0], bootstrap),
            "leave_one_model_out": _leave_one_model_out(
                s,
                cfg,
                history,
                min_n=min_n,
                min_test=transfer_min_test,
                limit=transfer_test_rows,
                resamples=bootstrap,
            ),
        }
    return {
        "evaluator_version": PREDICTOR_EVALUATOR_VERSION,
        "method": METHOD,
        "predictor_version": PREDICTOR_VERSION,
        "predictor_config": asdict(cfg),
        "train_fraction": train_fraction,
        "min_n": min_n,
        "max_test_rows": max_test_rows,
        "bootstrap": bootstrap,
        "compared_quantiles": list(COMPARED),
        "by_source": results,
        "leave_one_source_out": _leave_one_source_out(
            sources,
            cfg,
            histories,
            min_n=min_n,
            min_test=transfer_min_test,
            limit=transfer_test_rows,
            resamples=bootstrap,
        ),
    }
