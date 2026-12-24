"""Similarity-weighted, censoring-aware duration forecasts with hierarchical shrinkage.

The exact algorithm is specified in ``docs/predictor.md``; keep both in step.
"""

from __future__ import annotations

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
class PreparedForecast:
    """Everything about a task except its elapsed time: cohorts, weights and pooled estimate."""

    config: PredictorConfig
    prior: DurationDistribution | None
    #: Set when no elapsed time could make this forecastable.
    refusal: Forecast | None
    levels: tuple[LevelEvidence, ...] = ()
    n_completed: int = 0
    n_stopped: int = 0
    n_unfinished: int = 0
    nearest_models: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    #: ``(level index, estimate, weights of its completions sorted like the estimate)``.
    parts: tuple[tuple[ProductLimit, Floats], ...] = ()
    evidence_limits: tuple[float, ...] = ()

    def _conditioned(
        self, elapsed: float
    ) -> tuple[DurationDistribution, tuple[LevelEvidence, ...]]:
        levels, sizes, kept, limits = [], [], [], []
        for evidence, (estimate, weights), limit in zip(
            self.levels, self.parts, self.evidence_limits, strict=True
        ):
            alive = estimate.durations > elapsed
            n = effective_sample_size(weights[alive])
            if n <= 0:
                continue
            mass = estimate.mass[alive]
            total = float(mass.sum()) + estimate.tail_mass
            kept.append(
                ProductLimit(
                    estimate.ids[alive],
                    estimate.durations[alive],
                    mass / total,
                    estimate.tail_mass / total,
                )
            )
            levels.append(evidence)
            sizes.append(n)
            limits.append(limit)
        assert self.prior is not None
        if not kept:
            return self.prior.condition(elapsed), self.levels
        shares = _shrinkage_shares(
            [min(n, m) for n, m in zip(sizes, limits, strict=True)], self.config.shrinkage_strength
        )
        pooled = mix(
            list(zip(shares, kept, strict=True)),
            relative_floor=self.config.relative_floor,
            small_sample_floor=self.config.small_sample_floor,
        )
        return replace(pooled, elapsed=elapsed), tuple(
            replace(e, effective_sample_size=n, share=s)
            for e, n, s in zip(levels, sizes, shares, strict=True)
        )

    def at(self, elapsed_active_seconds: float) -> Forecast:
        """Condition on the task having outlived ``elapsed_active_seconds``."""
        if elapsed_active_seconds < 0:
            raise ValueError("elapsed_active_seconds must be >= 0")
        if self.prior is None:
            assert self.refusal is not None
            return self.refusal
        minimum = self.config.min_effective_sample_size
        levels = self.levels
        if self.config.condition_first and elapsed_active_seconds > 0:
            posterior, levels = self._conditioned(elapsed_active_seconds)
        else:
            posterior = self.prior.condition(elapsed_active_seconds)
        detail = None
        if self.prior.effective_sample_size < minimum - 1e-9:
            detail = "effective_sample_size_below_minimum"
        elif posterior.effective_sample_size < minimum - 1e-9:
            detail = "elapsed_exceeds_supported_history"
        elif posterior.remaining_quantile(0.5) is None:
            detail = "median_beyond_supported_history"
        supported = [e.level for e in levels if e.effective_sample_size >= minimum]
        broadest = levels[-1].level
        return Forecast(
            distribution=None if detail else posterior,
            reason="insufficient_history" if detail else None,
            detail=detail,
            cohort_level=None if detail else (supported[0] if supported else broadest),
            levels=levels,
            effective_sample_size=posterior.effective_sample_size,
            n_completed=self.n_completed,
            n_stopped=self.n_stopped,
            n_unfinished=self.n_unfinished,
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
    cohorts, neighbours, notes = _select_cohorts(context, history, cfg)
    if not cohorts:
        refusal = _abstain("insufficient_history", "no_comparable_history", notes=notes)
        return PreparedForecast(cfg, None, refusal)

    kernel = _Kernel(context, history, cfg, scale_rows=cohorts[-1][1])
    estimates: list[tuple[str, Ints, float, ProductLimit]] = []
    parts: list[tuple[ProductLimit, Floats]] = []
    for level, rows in cohorts:
        done = history.completed[rows]
        weights = kernel.weights(rows)
        if cfg.group_balance > 0:
            _, inverse, members = np.unique(
                history.group[rows], return_inverse=True, return_counts=True
            )
            weights = weights / members[inverse] ** cfg.group_balance
        n_eff = effective_sample_size(
            weights[done], history.group[rows][done], cfg.group_correlation
        )
        if n_eff > 0:
            estimate = product_limit(
                history.duration[rows], done, weights, rows, history.stopped[rows]
            )
            estimates.append((level, rows, n_eff, estimate))
            by_id = weights[done]
            parts.append((estimate, by_id[np.searchsorted(rows[done], estimate.ids)]))

    used = np.unique(np.concatenate([rows for _, rows in cohorts]))
    counts = _counts(history, used)
    if not estimates:
        refusal = _abstain(
            "insufficient_history", "no_completed_history", counts=counts, notes=notes
        )
        return PreparedForecast(cfg, None, refusal)

    sizes = [n for _, _, n, _ in estimates]
    limits = [float("inf")] * len(sizes)
    if cfg.nearest_evidence != "rows" and not _own_speed_known(context, history, cfg):
        for i, (level, _, n, _) in enumerate(estimates):
            if level == "nearest_model":
                limit = (
                    len(neighbours) if cfg.nearest_evidence == "models" else cfg.shrinkage_strength
                )
                sizes[i], limits[i] = min(n, limit), limit
    shares = _shrinkage_shares(sizes, cfg.shrinkage_strength)
    seen_group = context.group in history.group_codes and bool(
        np.any(history.group[used] == history.group_codes[context.group])
    )
    range_correlation = (
        cfg.range_correlation
        if cfg.range_scope == "all" or (context.group is not None and not seen_group)
        else 0.0
    )
    return PreparedForecast(
        config=cfg,
        prior=mix(
            [(share, e[3]) for share, e in zip(shares, estimates, strict=True)],
            relative_floor=cfg.relative_floor,
            small_sample_floor=cfg.small_sample_floor,
            row_groups=history.group,
            group_correlation=cfg.group_correlation,
            range_correlation=range_correlation,
        ),
        refusal=None,
        levels=tuple(
            LevelEvidence(
                level=level,
                **_counts(history, rows),
                effective_sample_size=n_eff,
                share=share,
            )
            for (level, rows, n_eff, _), share in zip(estimates, shares, strict=True)
        ),
        **counts,
        nearest_models=neighbours,
        notes=notes,
        parts=tuple(parts),
        evidence_limits=tuple(limits),
    )


def _own_speed_known(c: TaskContext, h: History, cfg: PredictorConfig) -> bool:
    if c.model_id is None or c.stratum is None or c.target_type is None:
        return False
    scope = {"target_type": c.target_type, "stratum": c.stratum}
    if c.task_category is not None:
        scope["task_category"] = c.task_category
    rows = h.cohort(h.visible_at(c.as_of), h.position(c.exclude_id), **scope, model_id=c.model_id)
    own = _profile(h, rows, [])
    return own is not None and own[0] >= cfg.min_model_observations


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
    broadest level takes the rest."""
    shares, left = [], 1.0
    for i, n in enumerate(sizes):
        keep = 1.0 if i == len(sizes) - 1 else n / (n + strength)
        shares.append(left * keep)
        left *= 1.0 - keep
    return shares


def _select_cohorts(
    c: TaskContext, h: History, cfg: PredictorConfig
) -> tuple[list[tuple[str, Ints]], tuple[str, ...], tuple[str, ...]]:
    """Cohorts from most to least specific. Every constraint requires two known, equal values."""
    assert c.target_type is not None
    visible, me = h.visible_at(c.as_of), h.position(c.exclude_id)
    notes: list[str] = []
    found: list[tuple[str, Ints]] = []
    neighbours: tuple[str, ...] = ()
    if c.stratum is None:
        notes.append("source type unknown")
    else:
        stratum = {"target_type": c.target_type, "stratum": c.stratum}
        scope = dict(stratum)
        if c.task_category is None:
            notes.append("task category unknown; cohorts span all categories")
        else:
            scope["task_category"] = c.task_category
        if cfg.same_group_level and c.group in h.group_codes:
            rows = h.cohort(visible, me, **scope)
            found.append(("same_group", rows[h.group[rows] == h.group_codes[c.group]]))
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
        neighbours = _nearest_models(c, h, cfg, scope, visible, me)
        if neighbours:
            rows = np.concatenate([h.cohort(visible, me, **scope, model_id=m) for m in neighbours])
            found.append(("nearest_model", np.sort(rows)))
        elif c.task_category is not None:
            found.append(("task_category", h.cohort(visible, me, **scope)))
        found.append(("target_type", h.cohort(visible, me, **stratum)))
    if cfg.pool_strata:
        found.append(("global", h.cohort(visible, me, target_type=c.target_type)))
        notes.append("history from other source strata was pooled")
    if cfg.max_group_rows:
        found = [
            (level, rows if level == "same_group" else _limit_groups(h, rows, cfg))
            for level, rows in found
        ]
    cohorts = [(level, rows[-cfg.max_cohort_size :]) for level, rows in found if len(rows)]
    return cohorts, neighbours, tuple(notes)


def _limit_groups(h: History, rows: Ints, cfg: PredictorConfig) -> Ints:
    """The most recent rows of each group."""
    recent = rows[-20 * cfg.max_cohort_size :][::-1]
    groups = h.group[recent]
    order = np.argsort(groups, kind="stable")
    _, start = np.unique(groups[order], return_index=True)
    rank = np.arange(len(order)) - np.repeat(start, np.diff(np.append(start, len(order))))
    return np.sort(recent[order[rank < cfg.max_group_rows]])


def _nearest_models(
    c: TaskContext,
    h: History,
    cfg: PredictorConfig,
    scope: dict[str, str],
    visible: int,
    me: int | None,
) -> tuple[str, ...]:
    """Observed models whose measured workload (and speed, once this model has some history)
    is closest. Names are never compared; without a shared measurement there is no neighbour."""
    wanted = {k: v for k in sorted(c.numeric) if (v := log_magnitude(c.numeric[k])) == v}
    own_speed = None
    if c.model_id is not None:
        own = _profile(h, h.cohort(visible, me, **scope, model_id=c.model_id), [])
        if own is not None and own[0] >= cfg.min_model_observations:
            own_speed = own[1]
    if own_speed is None and cfg.nearest_needs_own_speed:
        return ()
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
    return tuple(label for _, label in sorted(ranked)[: cfg.nearest_models])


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
