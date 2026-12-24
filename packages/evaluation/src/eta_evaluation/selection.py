"""Compare predictor settings inside the training period only.

Implements ``docs/evaluations/predictor_quality/PROTOCOL.md``. The held-out sessions of
``predictor_eval`` are cut off first and never reach any function below. Every variant forecasts
exactly the same rows from the same history.
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any, Final

import numpy as np
from eta_predictor import (
    PREDICTOR_VERSION,
    History,
    Observation,
    PredictorConfig,
    TaskContext,
    prepare,
)
from numpy.typing import NDArray

from eta_evaluation import QUANTILES, EvalRow, quantile
from eta_evaluation.predictor_eval import _describe, _split, to_observation

SELECTION_VERSION: Final = "predictor-selection-1.0.0"
#: Start of each test block and end of the last, as fractions of the training sessions.
ORIGINS: Final = (0.40, 0.55, 0.70, 0.85, 1.0)
CHECKPOINTS: Final = (("p50", 0.5), ("p80", 0.8), ("p95", 0.95))
SMALL_SIZES: Final = (5, 10, 20, 50, 100)
OWN_ROWS: Final = (0, 5, 20)
SCENARIOS: Final = ("corpus", "team", "workspace", "small", "unseen", "synthetic")
#: Quantiles of the loss in seconds, as in the M2 report.
_SECONDS_Q: Final = (0.5, 0.8, 0.9)
#: Smallest difference, relative to the baseline loss, that can count as harm.
HARM: Final = 0.01

Array = NDArray[np.float64]


@dataclass(frozen=True)
class Case:
    """One forecast to make: a history, a context, and what happened."""

    scenario: str
    #: Comparable cases, e.g. an origin or a history size.
    block: str
    checkpoint: str
    #: Unit resampled by the bootstrap.
    cluster: str
    #: Free label for reports (tool, model).
    label: str
    context: TaskContext
    elapsed: float
    actual: float


@dataclass
class Results:
    """Predicted *total* durations, NaN where there is none: ``[variant][case, quantile]``."""

    target: str
    variants: Mapping[str, PredictorConfig]
    cases: list[Case] = field(default_factory=list)
    predicted: dict[str, list[list[float]]] = field(default_factory=dict)
    n_eff: dict[str, list[float]] = field(default_factory=dict)

    def run(self, history: History, cases: Iterable[Case]) -> None:
        for case in cases:
            self.cases.append(case)
            for name, config in self.variants.items():
                f = prepare(case.context, history, config).at(case.elapsed)
                values = [math.nan] * len(QUANTILES)
                if f.distribution is not None:
                    left = f.distribution.remaining_quantiles(QUANTILES)
                    values = [math.nan if v is None else case.elapsed + v for v in left]
                self.predicted.setdefault(name, []).append(values)
                self.n_eff.setdefault(name, []).append(f.effective_sample_size)
            for name, by_key in (("ref_all", False), ("ref_key", True)):
                self.predicted.setdefault(name, []).append(_reference(history, case, by_key))


def _reference(history: History, case: Case, by_key: bool, min_n: int = 30) -> list[float]:
    """Plain quantiles of every visible completed execution that outlasted the elapsed time: of
    the same tool or model if at least ``min_n`` did, else of all, else none below five."""
    c = case.context
    assert c.target_type is not None and c.stratum is not None
    visible = history.visible_at(c.as_of)
    equal = {"target_type": c.target_type, "stratum": c.stratum}
    scopes = [(equal, 5)]
    if by_key and (c.task_category or c.model_id):
        own = {"task_category": c.task_category} if c.task_category else {"model_id": c.model_id}
        scopes.insert(0, ({**equal, **own}, min_n))  # type: ignore[dict-item]
    for scope, needed in scopes:
        rows = history.cohort(visible, None, **scope)
        alive = history.duration[rows][history.completed[rows]]
        alive = alive[alive > case.elapsed]
        if len(alive) >= needed:
            return [float(v) for v in np.quantile(alive, QUANTILES)]
    return [math.nan] * len(QUANTILES)


# --- cases ----------------------------------------------------------------------------------------


@dataclass
class Inner:
    """The training part of the M2 split."""

    observations: list[Observation]
    #: Completed rows known before the held-out cutoff, by start time.
    rows: list[EvalRow]
    #: ``(name, start, end, rows of sessions that start in between)``.
    blocks: list[tuple[str, datetime, list[EvalRow]]]


def training_part(
    rows: Sequence[EvalRow], train_fraction: float = 0.7
) -> tuple[list[EvalRow], datetime]:
    """History of the M2 evaluation and its cutoff; the held-out sessions are dropped here."""
    source, _ = _split(sorted(rows, key=lambda r: (r.reference_time, r.record_id)), train_fraction)
    return source.train, source.cutoff


def inner_split(train: Sequence[EvalRow], cutoff: datetime) -> Inner:
    ordered_rows = sorted(train, key=lambda r: (r.reference_time, r.record_id))
    known = [
        r
        for r in ordered_rows
        if r.completed and r.reference_time + timedelta(seconds=r.duration_seconds) < cutoff
    ]
    first: dict[str, datetime] = {}
    for r in known:
        first[r.group_key] = min(first.get(r.group_key, r.reference_time), r.reference_time)
    ordered = sorted(first, key=lambda g: (first[g], g))
    marks = [round(len(ordered) * f) for f in ORIGINS]
    block_of = {g: b for b, (lo, hi) in enumerate(pairwise(marks)) for g in ordered[lo:hi]}
    members: dict[int, list[EvalRow]] = defaultdict(list)
    for r in known:
        if r.group_key in block_of:
            members[block_of[r.group_key]].append(r)
    blocks = [
        (f"origin{b + 1}", first[ordered[marks[b]]], members[b]) for b in range(len(marks) - 1)
    ]
    return Inner([to_observation(r, cutoff) for r in ordered_rows], known, blocks)


def _pick(rows: Sequence[EvalRow], limit: int) -> list[EvalRow]:
    keyed = sorted(rows, key=lambda r: hashlib.sha256(r.record_id.encode()).digest())
    return keyed[:limit]


def _context(row: EvalRow, as_of: datetime, **changes: Any) -> TaskContext:
    return TaskContext(as_of=as_of, group=row.group_key, **{**_describe(row), **changes})


def _label(row: EvalRow) -> str:
    return row.task_category or row.model_id or "unknown"


def _selected(
    inner: Inner, limit: int
) -> Iterable[tuple[str, datetime, str, float, list[EvalRow]]]:
    """Scored rows of each block at the start and at each fixed elapsed time."""
    for name, origin, rows in inner.blocks:
        before = sorted(
            o.duration_seconds
            for o in inner.observations
            if o.outcome == "completed" and o.available_at <= origin
        )
        yield name, origin, "start", 0.0, _pick([r for r in rows if r.duration_seconds > 0], limit)
        for label, q in CHECKPOINTS:
            e = quantile(before, q)
            running = [r for r in rows if r.duration_seconds > e]
            yield name, origin, label, e, _pick(running, limit // 2)


def corpus(inner: Inner, results: Results, limit: int) -> None:
    results.run(
        History(inner.observations),
        (
            Case("corpus", b, c, r.group_key, _label(r), _context(r, origin), e, r.duration_seconds)
            for b, origin, c, e, rows in _selected(inner, limit)
            for r in rows
        ),
    )


def team(inner: Inner, results: Results, limit: int) -> None:
    """Everyone in one workspace, with history up to the moment of the forecast."""
    results.run(
        History(inner.observations),
        (
            Case(
                "team",
                b,
                c,
                r.group_key,
                _label(r),
                _context(r, r.reference_time),
                e,
                r.duration_seconds,
            )
            for b, _, c, e, rows in _selected(inner, limit)
            for r in rows
        ),
    )


def _by_developer(rows: Iterable[EvalRow]) -> dict[str, str]:
    return {r.record_id: r.actor_key or "unknown" for r in rows}


def workspace(inner: Inner, results: Results, limit: int, rows: Sequence[EvalRow]) -> None:
    """Every developer as a separate workspace: the stratum keeps their histories apart."""
    who = _by_developer(rows)
    history = History(replace(o, stratum=who[o.observation_id]) for o in inner.observations)
    results.run(
        history,
        (
            Case(
                "workspace",
                b,
                c,
                who[r.record_id],
                _label(r),
                _context(r, r.reference_time, stratum=who[r.record_id]),
                e,
                r.duration_seconds,
            )
            for b, _, c, e, chosen in _selected(inner, limit)
            for r in chosen
        ),
    )


def small(inner: Inner, results: Results, rows: Sequence[EvalRow], anchors: int = 12) -> None:
    """The last ``k`` executions of one developer, then what followed: the next three rows, and
    the first three of the next session that history has not seen."""
    who = _by_developer(rows)
    past: dict[str, list[Observation]] = defaultdict(list)
    future: dict[str, list[EvalRow]] = defaultdict(list)
    for o in sorted(inner.observations, key=lambda o: (o.available_at, o.observation_id)):
        past[who[o.observation_id]].append(o)
    for r in inner.rows:
        future[who[r.record_id]].append(r)
    session_of = {r.record_id: r.group_key for r in rows}
    for person in sorted(future):
        own = future[person]
        for a in range(1, anchors + 1):
            anchor = own[len(own) * a // (anchors + 1)].reference_time
            seen = [o for o in past[person] if o.available_at <= anchor][-max(SMALL_SIZES) :]
            if len(seen) < min(SMALL_SIZES):
                continue
            sessions = {session_of[o.observation_id] for o in seen}
            later = [r for r in own if r.reference_time >= anchor]
            same = [r for r in later if r.group_key in sessions][:3]
            fresh = next((r.group_key for r in later if r.group_key not in sessions), None)
            new = [r for r in later if r.group_key == fresh][:3]
            for k in SMALL_SIZES:
                if len(seen) < k:
                    continue
                history = History(seen[-k:])
                done = sorted(o.duration_seconds for o in seen[-k:] if o.outcome == "completed")
                checks = [("start", 0.0)] + ([("median", quantile(done, 0.5))] if done else [])
                results.run(
                    history,
                    (
                        Case(
                            "small",
                            f"k{k:03d}",
                            c,
                            person,
                            kind,
                            _context(r, r.reference_time),
                            e,
                            r.duration_seconds,
                        )
                        for kind, group in (("same session", same), ("new session", new))
                        for r in group
                        for c, e in checks
                        if r.duration_seconds > e
                    ),
                )


def unseen(inner: Inner, results: Results, limit: int, min_rows: int = 100) -> None:
    """Remove one model from history, then give back its last few rows."""
    for name, origin, rows in inner.blocks:
        visible = [o for o in inner.observations if o.available_at <= origin]
        by_model: dict[str, list[EvalRow]] = defaultdict(list)
        for r in rows:
            if r.model_id is not None and r.duration_seconds > 0:
                by_model[r.model_id].append(r)
        for model, members in sorted(by_model.items()):
            if len(members) < min_rows or len({r.group_key for r in members}) < 5:
                continue
            others = [o for o in visible if o.model_id != model]
            own = [o for o in visible if o.model_id == model]
            chosen = _pick(members, limit)
            for k in OWN_ROWS:
                if len(own) < k:
                    continue
                results.run(
                    History([*others, *own[len(own) - k :]]),
                    (
                        Case(
                            "unseen",
                            f"own{k:02d}",
                            name,
                            r.group_key,
                            model,
                            _context(r, origin),
                            0.0,
                            r.duration_seconds,
                        )
                        for r in chosen
                    ),
                )


def synthetic(results: Results, replicates: int = 150) -> None:
    """Lognormal durations with a known truth. ``related``: half of the variance is shared by a
    session, history has few sessions, and the task to forecast belongs to a new one."""
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for kind, per_session, shared in (("independent", 1, 0.0), ("related", 10, 0.5)):
        for k in SMALL_SIZES:
            rng = np.random.default_rng([k, per_session])
            for rep in range(replicates):
                n_sessions = max(2, math.ceil(k / per_session))
                level = rng.normal(0.0, math.sqrt(shared), n_sessions + 1)
                noise = rng.normal(0.0, math.sqrt(1 - shared), k + 5)
                session = np.arange(k) * n_sessions // k
                history = History(
                    _synthetic_row(
                        i,
                        60 * math.exp(level[session[i]] + noise[i]),
                        start + timedelta(minutes=10 * i),
                        f"s{session[i]}",
                    )
                    for i in range(k)
                )
                now = start + timedelta(minutes=10 * k)
                ctx = TaskContext(
                    "model_call", now, stratum="synthetic", model_id="m", provider="p", group="new"
                )
                actual = [60 * math.exp(level[-1] + noise[k + j]) for j in range(5)]
                results.run(
                    history,
                    (
                        Case("synthetic", f"{kind} k{k:03d}", c, f"{kind}{rep}", kind, ctx, e, t)
                        for t in actual
                        for c, e in (("start", 0.0), ("median", 60.0))
                        if t > e
                    ),
                )


def _synthetic_row(i: int, seconds: float, at: datetime, group: str) -> Observation:
    extra = {"group": group} if "group" in Observation.__dataclass_fields__ else {}
    return Observation(
        observation_id=f"o{i:03d}",
        target_type="model_call",
        duration_seconds=seconds,
        outcome="completed",
        available_at=at,
        stratum="synthetic",
        model_id="m",
        provider="p",
        **extra,  # type: ignore[arg-type]
    )


# --- comparison -----------------------------------------------------------------------------------


def losses(results: Results, name: str) -> tuple[Array, Array]:
    """Pinball loss per case and quantile: of log total duration, and of seconds."""
    predicted = np.array(results.predicted[name], dtype=np.float64)
    actual = np.array([[c.actual] for c in results.cases], dtype=np.float64)
    q = np.array(QUANTILES)

    def pinball(diff: Array) -> Array:
        return np.maximum(q * diff, (q - 1) * diff)

    return pinball(np.log(actual) - np.log(predicted)), pinball(actual - predicted)


def _shared_mean(ours: Array, theirs: Array) -> tuple[Array, Array]:
    """Row means over the quantiles both variants give; NaN if there is none."""
    both = ~np.isnan(ours) & ~np.isnan(theirs)
    n = both.sum(axis=1)
    out = []
    for values in (ours, theirs):
        total = np.where(both, values, 0.0).sum(axis=1)
        out.append(np.where(n > 0, total / np.maximum(n, 1), np.nan))
    return out[0], out[1]


def paired(ours: Array, theirs: Array, clusters: Sequence[str], resamples: int) -> dict[str, Any]:
    """Relative difference of mean losses with a cluster-bootstrap interval."""
    ok = ~np.isnan(ours) & ~np.isnan(theirs)
    names, index = np.unique(np.asarray(clusters)[ok], return_inverse=True)
    if len(names) < 2:
        return {"n": int(ok.sum()), "clusters": len(names)}
    table = np.stack([np.bincount(index, w, len(names)) for w in (ours[ok], theirs[ok])], axis=1)
    picks = np.random.default_rng(0).integers(0, len(names), size=(resamples, len(names)))
    sums = table[picks].sum(axis=1)
    low, high = np.quantile(sums[:, 0] / sums[:, 1] - 1.0, (0.025, 0.975))
    a, b = table.sum(axis=0)
    return {
        "n": int(ok.sum()),
        "clusters": len(names),
        "loss": float(a / ok.sum()),
        "baseline_loss": float(b / ok.sum()),
        "change": float(a / b - 1.0),
        "ci95": [float(low), float(high)],
    }


def describe(results: Results, name: str, at: NDArray[np.int64]) -> dict[str, Any]:
    predicted = np.array(results.predicted[name], dtype=np.float64)[at]
    actual = np.array([results.cases[i].actual for i in at])
    given = ~np.isnan(predicted[:, 2])
    both = ~np.isnan(predicted[:, 0]) & ~np.isnan(predicted[:, 4])
    inside = (actual >= predicted[:, 0]) & (actual <= predicted[:, 4])
    below = [
        float(np.mean(actual[k] <= predicted[k, j]))
        if (k := ~np.isnan(predicted[:, j])).any()
        else None
        for j in range(len(QUANTILES))
    ]
    errors = np.abs(actual - predicted[:, 2])[given]
    return {
        "abstained": float(1 - given.mean()),
        "range_missing": float(1 - both.mean()),
        "in_p10_p90": float(inside[both].mean()) if both.any() else None,
        "at_or_below": below,
        "median_abs_error": float(np.median(errors)) if len(errors) else None,
        "median_n_eff": float(np.median(np.array(results.n_eff[name])[at]))
        if name in results.n_eff
        else None,
    }


def _groups(results: Results) -> dict[tuple[str, str, str], list[int]]:
    """Blocks of the protocol: (scenario, phase, part)."""
    out: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for i, c in enumerate(results.cases):
        phase = "start" if c.checkpoint == "start" or c.scenario == "unseen" else "running"
        out[c.scenario, phase, "all"].append(i)
        out[c.scenario, phase, c.block].append(i)
        if c.scenario in ("corpus", "team", "workspace") and phase == "running":
            out[c.scenario, phase, c.checkpoint].append(i)
        elif c.scenario == "unseen":
            out[c.scenario, phase, f"{c.block} {c.checkpoint}"].append(i)
            out[c.scenario, phase, f"{c.block} {c.label}"].append(i)
        elif c.scenario in ("small", "synthetic"):
            out[c.scenario, phase, c.label].append(i)
    return dict(sorted(out.items()))


def summarise(results: Results, baseline: str, resamples: int = 1000) -> dict[str, Any]:
    base_log, base_seconds = losses(results, baseline)
    wanted = [QUANTILES.index(q) for q in _SECONDS_Q]
    groups = {k: np.array(v, dtype=np.int64) for k, v in _groups(results).items()}
    clusters = np.array([c.cluster for c in results.cases])
    out: dict[str, Any] = {}
    for name in results.predicted:
        log, seconds = losses(results, name)
        pairs = {
            "log": _shared_mean(log, base_log),
            "seconds": _shared_mean(seconds[:, wanted], base_seconds[:, wanted]),
        }
        out[name] = {}
        for key, at in groups.items():
            entry = describe(results, name, at)
            if name != baseline:
                for kind, (ours, theirs) in pairs.items():
                    entry[kind] = paired(ours[at], theirs[at], clusters[at].tolist(), resamples)
                    entry[kind]["harm"] = (
                        "ci95" in entry[kind]
                        and entry[kind]["ci95"][0] > 0
                        and entry[kind]["change"] > HARM
                    )
            else:
                for kind, (_, mine) in pairs.items():
                    scored = mine[at][~np.isnan(mine[at])]
                    entry[f"{kind}_loss"] = float(scored.mean()) if len(scored) else None
            out[name][" / ".join(key)] = entry
    return out


# --- why ranges miss ------------------------------------------------------------------------------


def intraclass_correlation(values: Array, groups: Sequence[str]) -> float | None:
    """Share of the variance that lies between groups (one-way ANOVA, unequal sizes)."""
    names, index = np.unique(np.asarray(groups), return_inverse=True)
    n, k = len(values), len(names)
    if k < 2 or n <= k:
        return None
    sizes = np.bincount(index)
    means = np.bincount(index, values) / sizes
    between = float(np.sum(sizes * (means - values.mean()) ** 2)) / (k - 1)
    within = float(np.sum((values - means[index]) ** 2)) / (n - k)
    size = (n - float(np.sum(sizes**2)) / n) / (k - 1)
    total = between + (size - 1) * within
    return (between - within) / total if total > 0 else None


def spread(inner: Inner, top: int = 6, recent: int = 2000) -> list[dict[str, Any]]:
    """Per origin and tool or model: how related durations are, and what share of later sessions
    falls between plain P10 and P90 of the ``recent`` newest rows or of all earlier rows."""
    out = []
    for name, origin, members in inner.blocks:
        past: dict[str, list[EvalRow]] = defaultdict(list)
        for r in inner.rows:
            if r.duration_seconds > 0 and (
                r.reference_time + timedelta(seconds=r.duration_seconds) <= origin
            ):
                past[_label(r)].append(r)
        later: dict[str, list[EvalRow]] = defaultdict(list)
        for r in members:
            if r.duration_seconds > 0:
                later[_label(r)].append(r)
        for label in sorted(later, key=lambda k: (-len(later[k]), k))[:top]:
            old, new = past[label], later[label]
            if len(old) < 50:
                continue
            actual = np.log([r.duration_seconds for r in new])
            entry: dict[str, Any] = {"origin": name, "label": label, "n_later": len(new)}
            for kind, rows in (("recent", old[-recent:]), ("all", old)):
                logs = np.log([r.duration_seconds for r in rows])
                low, high = np.quantile(logs, (0.1, 0.9))
                inside = (actual >= low) & (actual <= high)
                people = {r.actor_key for r in rows}
                known = np.array([r.actor_key in people for r in new])
                entry[kind] = {
                    "rows": len(rows),
                    "sessions": len({r.group_key for r in rows}),
                    "developers": len(people),
                    "in_p10_p90": float(inside.mean()),
                    "later_rows_of_new_developers": float(1 - known.mean()),
                    "in_p10_p90_new_developers": float(inside[~known].mean())
                    if not known.all()
                    else None,
                }
            logs = np.log([r.duration_seconds for r in old])
            entry["correlation_within_session"] = intraclass_correlation(
                logs, [r.group_key for r in old]
            )
            entry["correlation_within_developer"] = intraclass_correlation(
                logs, [r.actor_key or "unknown" for r in old]
            )
            out.append(entry)
    return out


def compare_settings(
    train: Sequence[EvalRow],
    cutoff: datetime,
    variants: Mapping[str, PredictorConfig],
    *,
    scenarios: Sequence[str] = SCENARIOS,
    limit: int = 1000,
) -> Results:
    """Forecast every case of the chosen scenarios with every variant."""
    if len({(r.target_type, r.source_id) for r in train}) != 1:
        raise ValueError("one source and one target type at a time")
    inner = inner_split(train, cutoff)
    results = Results(train[0].target_type, variants)
    if "corpus" in scenarios:
        corpus(inner, results, limit)
    if "team" in scenarios:
        team(inner, results, limit)
    if "workspace" in scenarios:
        workspace(inner, results, limit, train)
    if "small" in scenarios:
        small(inner, results, train)
    if "unseen" in scenarios:
        unseen(inner, results, limit // 4)
    if "synthetic" in scenarios:
        synthetic(results)
    return results


__all__ = [
    "PREDICTOR_VERSION",
    "SCENARIOS",
    "SELECTION_VERSION",
    "Case",
    "Results",
    "compare_settings",
    "inner_split",
    "paired",
    "spread",
    "summarise",
    "training_part",
]
