"""Similarity-weighted, censoring-aware duration forecasts with hierarchical shrinkage.

The exact algorithm is specified in ``docs/predictor.md``; keep both in step.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from eta_predictor.distribution import (
    DurationDistribution,
    Floats,
    Ints,
    ProductLimit,
    effective_sample_size,
    mix,
    product_limit,
)
from eta_predictor.history import UNKNOWN, History, Profile, log_magnitude
from eta_predictor.types import (
    Forecast,
    LevelEvidence,
    PredictorConfig,
    Reason,
    TaskContext,
)

_DAY = 86_400.0
#: Most recent executions summarised in a model's measured profile.
_PROFILE_ROWS = 200


@dataclass(frozen=True)
class _Cohort:
    #: Effective sample size and share are filled in by ``_pool``.
    evidence: LevelEvidence
    estimate: ProductLimit
    #: Most completions this cohort may count as when shares are computed.
    evidence_limit: float


@dataclass(frozen=True)
class PreparedForecast:
    """Everything about a task except its elapsed time: cohorts, weights and pooled estimate."""

    config: PredictorConfig
    #: The pooled estimate at elapsed time zero.
    prior: DurationDistribution | None
    #: Set when no elapsed time could make this forecastable.
    refusal: Forecast | None
    levels: tuple[LevelEvidence, ...] = ()
    n_completed: int = 0
    n_stopped: int = 0
    n_unfinished: int = 0
    n_groups: int = 0
    nearest_models: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    cohorts: tuple[_Cohort, ...] = ()

    def at(self, elapsed_active_seconds: float) -> Forecast:
        """Forecast for a task that has outlived ``elapsed_active_seconds``.

        Each cohort is conditioned before the cohorts are pooled, so what counts as evidence is
        the executions that lasted longer, not all that were ever seen.
        """
        if elapsed_active_seconds < 0:
            raise ValueError("elapsed_active_seconds must be >= 0")
        if self.prior is None:
            assert self.refusal is not None
            return self.refusal
        minimum = self.config.min_effective_sample_size
        posterior, levels = _pool(self.cohorts, elapsed_active_seconds, self.config)
        detail = None
        if self.prior.effective_sample_size < minimum - 1e-9:
            detail = "effective_sample_size_below_minimum"
        elif posterior.effective_sample_size < minimum - 1e-9:
            detail = "elapsed_exceeds_supported_history"
        elif posterior.remaining_quantile(0.5) is None:
            detail = "median_beyond_supported_history"
        supported = [e.level for e in levels if e.effective_sample_size >= minimum - 1e-9]
        return Forecast(
            distribution=None if detail else posterior,
            reason="insufficient_history" if detail else None,
            detail=detail,
            cohort_level=None if detail else (supported[0] if supported else levels[-1].level),
            levels=levels or self.levels,
            effective_sample_size=posterior.effective_sample_size,
            n_completed=self.n_completed,
            n_stopped=self.n_stopped,
            n_unfinished=self.n_unfinished,
            n_groups=self.n_groups,
            nearest_models=self.nearest_models,
            notes=self.notes,
        )


def forecast(
    context: TaskContext, history: History, config: PredictorConfig | None = None
) -> Forecast:
    """Forecast total active duration given that the task has outlived its elapsed time."""
    if context.target_type is not None and context.elapsed_active_seconds is None:
        return _abstain("unknown", "elapsed_unknown")
    return prepare(context, history, config).at(context.elapsed_active_seconds or 0.0)


def prepare(
    context: TaskContext, history: History, config: PredictorConfig | None = None
) -> PreparedForecast:
    """Build the pooled duration estimate; ``context.elapsed_active_seconds`` is not used."""
    cfg = config or PredictorConfig()
    if context.target_type is None:
        return PreparedForecast(cfg, None, _abstain("unknown", "target_type_unknown"))
    selected, nearest, notes = _select_cohorts(context, history, cfg)
    if not selected:
        refusal = _abstain("insufficient_history", "no_comparable_history", notes=notes)
        return PreparedForecast(cfg, None, refusal)

    kernel = _Kernel(context, history, cfg, scale_rows=selected[-1][1])
    cohorts: list[_Cohort] = []
    for level, rows in selected:
        estimate = product_limit(
            history.duration[rows],
            history.completed[rows],
            kernel.weights(rows),
            rows,
            history.stopped[rows],
        )
        # Neighbours picked without a measured speed are evidence about other models: they never
        # outweigh the broader history.
        unproven = level == "nearest_model" and not nearest.by_speed
        limit = cfg.shrinkage_strength if unproven else math.inf
        cohorts.append(
            _Cohort(LevelEvidence(level, **_counts(history, rows)), estimate, evidence_limit=limit)
        )

    used = np.unique(np.concatenate([rows for _, rows in selected]))
    counts = _counts(history, used)
    prior, levels = _pool(cohorts, 0.0, cfg)
    if not levels:
        refusal = _abstain(
            "insufficient_history", "no_completed_history", counts=counts, notes=notes
        )
        return PreparedForecast(cfg, None, refusal)

    groups = history.codes("group")
    assert groups is not None
    known = groups[used[history.completed[used]]]
    return PreparedForecast(
        config=cfg,
        prior=prior,
        refusal=None,
        levels=levels,
        **counts,
        n_groups=len(np.unique(known[known != UNKNOWN])),
        nearest_models=nearest.models,
        notes=notes,
        cohorts=tuple(cohorts),
    )


def _pool(
    cohorts: Sequence[_Cohort], elapsed: float, cfg: PredictorConfig
) -> tuple[DurationDistribution, tuple[LevelEvidence, ...]]:
    """Condition every cohort on ``T > elapsed``, then mix those that still have completions."""
    alive = []
    for cohort in cohorts:
        estimate = cohort.estimate.condition(elapsed)
        n_eff = effective_sample_size(estimate.weights)
        if n_eff > 0:
            alive.append((cohort, estimate, n_eff))
    shares = _shrinkage_shares(
        [min(n_eff, cohort.evidence_limit) for cohort, _, n_eff in alive], cfg.shrinkage_strength
    )
    pooled = mix(
        [(share, estimate) for share, (_, estimate, _) in zip(shares, alive, strict=True)],
        relative_floor=cfg.relative_floor,
        small_sample_floor=cfg.small_sample_floor,
        elapsed=elapsed,
    )
    return pooled, tuple(
        replace(cohort.evidence, effective_sample_size=n_eff, share=share)
        for share, (cohort, _, n_eff) in zip(shares, alive, strict=True)
    )


def _abstain(
    reason: Reason,
    detail: str,
    *,
    counts: dict[str, int] | None = None,
    notes: tuple[str, ...] = (),
) -> Forecast:
    n = counts or {"n_completed": 0, "n_stopped": 0, "n_unfinished": 0}
    return Forecast(
        distribution=None,
        reason=reason,
        detail=detail,
        cohort_level=None,
        levels=(),
        effective_sample_size=0.0,
        n_completed=n["n_completed"],
        n_stopped=n["n_stopped"],
        n_unfinished=n["n_unfinished"],
        notes=notes,
    )


def _counts(h: History, rows: Ints) -> dict[str, int]:
    completed, stopped = int(h.completed[rows].sum()), int(h.stopped[rows].sum())
    return {
        "n_completed": completed,
        "n_stopped": stopped,
        "n_unfinished": len(rows) - completed - stopped,
    }


def _shrinkage_shares(sizes: list[float], strength: float) -> list[float]:
    """Each level keeps ``n / (n + strength)`` of what more specific levels left over; the
    broadest level takes the rest. ``n`` is 0 only if it was limited to a strength of 0; half is
    then the limit of the formula."""
    shares, left = [], 1.0
    for i, n in enumerate(sizes):
        keep = 1.0 if i == len(sizes) - 1 else n / (n + strength) if n > 0 else 0.5
        shares.append(left * keep)
        left *= 1.0 - keep
    return shares


@dataclass(frozen=True)
class _Nearest:
    models: tuple[str, ...] = ()
    #: Whether this model's own measured speed took part in choosing them.
    by_speed: bool = False


def _select_cohorts(
    c: TaskContext, h: History, cfg: PredictorConfig
) -> tuple[list[tuple[str, Ints]], _Nearest, tuple[str, ...]]:
    """Cohorts from most to least specific. Every constraint requires two known, equal values."""
    assert c.target_type is not None
    visible, me = h.visible_at(c.as_of), h.position(c.exclude_id)
    notes: list[str] = []
    found: list[tuple[str, Ints]] = []
    nearest = _Nearest()
    if c.stratum is None:
        notes.append("source type unknown")
    else:
        stratum = {"target_type": c.target_type, "stratum": c.stratum}
        scope = dict(stratum)
        if c.task_category is None:
            notes.append("task category unknown; cohorts span all categories")
        else:
            scope["task_category"] = c.task_category
        if c.group is not None:
            found.append(("same_group", h.cohort(visible, me, **scope, group=c.group)))
        if c.model_id is None:
            notes.append("model unknown")
        else:
            rows = h.cohort(visible, me, **scope, model_id=c.model_id)
            providers = h.codes("provider")
            if c.provider is not None and providers is not None:
                same = h.code("provider", c.provider)
                known_other = (providers[rows] != UNKNOWN) & (
                    providers[rows] != (UNKNOWN if same is None else same)
                )
                rows = rows[~known_other]
            found.append(("exact_model", rows))
        if c.provider is not None:
            found.append(("provider_task", h.cohort(visible, me, **scope, provider=c.provider)))
        nearest = _nearest_models(c, h, cfg, scope, visible, me)
        if nearest.models:
            rows = np.concatenate(
                [h.cohort(visible, me, **scope, model_id=m) for m in nearest.models]
            )
            found.append(("nearest_model", np.sort(rows)))
        elif c.task_category is not None:
            found.append(("task_category", h.cohort(visible, me, **scope)))
        found.append(("target_type", h.cohort(visible, me, **stratum)))
    if cfg.pool_strata:
        found.append(("global", h.cohort(visible, me, target_type=c.target_type)))
        notes.append("history from other source strata was pooled")
    cohorts = [(level, rows[-cfg.max_cohort_size :]) for level, rows in found if len(rows)]
    return cohorts, nearest, tuple(notes)


def _nearest_models(
    c: TaskContext,
    h: History,
    cfg: PredictorConfig,
    scope: dict[str, str],
    visible: int,
    me: int | None,
) -> _Nearest:
    """Observed models whose measured workload (and speed, once this model has some history)
    is closest. Names are never compared; without a shared measurement there is no neighbour."""
    wanted = {k: v for k in sorted(c.numeric) if (v := log_magnitude(c.numeric[k])) == v}
    own_speed = None
    if c.model_id is not None:
        own = _profile(h, h.cohort(visible, me, **scope, model_id=c.model_id), [])
        if own is not None and own[0] >= cfg.min_model_observations:
            own_speed = own[1]
    ranked: list[tuple[float, str]] = []
    for label in h.values("model_id"):
        if label == c.model_id:
            continue
        profile = _profile(h, h.cohort(visible, me, **scope, model_id=label), list(wanted))
        if profile is None or profile[0] < cfg.min_model_observations:
            continue
        _, speed, features = profile
        gaps = [
            abs(wanted[k] - features[k]) if features[k] == features[k] else None for k in wanted
        ]
        if own_speed is not None:
            gaps.append(abs(own_speed - speed))
        if all(g is None for g in gaps):
            continue
        cap = cfg.max_numeric_distance
        ranked.append((sum(cap if g is None else min(g, cap) for g in gaps) / len(gaps), label))
    models = tuple(label for _, label in sorted(ranked)[: cfg.nearest_models])
    return _Nearest(models, by_speed=own_speed is not None)


def _profile(h: History, rows: Ints, keys: list[str]) -> Profile | None:
    """(completed count, median log duration, median log feature values) of recent rows."""
    recent = rows[-_PROFILE_ROWS:]
    if not len(recent):
        return None
    key = (recent.tobytes(), tuple(keys))
    if key not in h.profiles:
        h.profiles[key] = _measure(h, recent, keys)
    return h.profiles[key]


def _measure(h: History, recent: Ints, keys: list[str]) -> Profile | None:
    done = recent[h.completed[recent]]
    if not len(done):
        return None
    features = {}
    for key in keys:
        column = h.numeric(key)
        known = np.empty(0) if column is None else column[recent][~np.isnan(column[recent])]
        features[key] = float(np.median(known)) if len(known) else float("nan")
    return len(done), float(np.median(np.log(h.duration[done]))), features


class _Kernel:
    """``exp(-distance / temperature) * 2^(-age / half_life)``.

    Only features known for the task contribute. An unknown candidate value is as far away as
    the metric allows, so missing data can never look like a match.
    """

    def __init__(self, c: TaskContext, h: History, cfg: PredictorConfig, scale_rows: Ints) -> None:
        self._h, self._cfg = h, cfg
        self._now = c.as_of.timestamp()
        self._categorical: list[tuple[Ints | None, int | None, float]] = []
        named = [
            ("task_category", c.task_category, cfg.category_weight),
            ("model_id", c.model_id, cfg.model_weight),
            ("provider", c.provider, cfg.provider_weight),
            *(
                (f"cat:{k}", c.categorical[k], cfg.categorical_weight)
                for k in sorted(c.categorical)
            ),
        ]
        for name, value, weight in named:
            if value is not None:
                self._categorical.append((h.codes(name), h.code(name, value), weight))
        self._numeric: list[tuple[Floats | None, float, float]] = []
        for key in sorted(c.numeric):
            target = log_magnitude(c.numeric[key])
            if np.isnan(target):
                continue
            column, scale = h.numeric(key), cfg.min_numeric_scale
            if column is not None:
                known = column[scale_rows][~np.isnan(column[scale_rows])]
                scale = max(scale, float(np.std(known)) if len(known) else 0.0)
            self._numeric.append((column, target, scale))

    def weights(self, rows: Ints) -> Floats:
        cfg = self._cfg
        distance = np.zeros(len(rows))
        if self._numeric:
            squares = np.zeros(len(rows))
            for column, target, scale in self._numeric:
                gap = np.full(len(rows), cfg.max_numeric_distance)
                if column is not None:
                    raw = np.abs(column[rows] - target) / scale
                    gap = np.where(np.isnan(raw), gap, np.minimum(raw, gap))
                squares += gap * gap
            distance += cfg.numeric_weight * np.sqrt(squares / len(self._numeric))
        for codes, wanted, weight in self._categorical:
            same = (
                np.zeros(len(rows), dtype=np.bool_)
                if codes is None or wanted is None
                else codes[rows] == wanted
            )
            distance += np.where(same, 0.0, weight)
        age_days = np.maximum(self._now - self._h.available[rows], 0.0) / _DAY
        return np.asarray(
            np.exp(-distance / cfg.temperature) * 0.5 ** (age_days / cfg.recency_half_life_days),
            dtype=np.float64,
        )
