"""Weighted durations given completion, mixtures and exact conditioning on ``T > elapsed``.

A ``DurationDistribution`` is the reusable output of the engine: point forecasts, conditional
forecasts and simulation samples are all read from the same object, so they cannot disagree.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

Floats = NDArray[np.float64]
Bools = NDArray[np.bool_]
Ints = NDArray[np.int64]

#: Tolerance when comparing a requested quantile with the supported probability range.
_EDGE = 1e-9
#: Scale that makes the logistic quantile function approximate the standard normal one.
_LOGISTIC = 1.702


def effective_sample_size(
    weights: Floats, groups: Ints | None = None, correlation: float = 0.0
) -> float:
    """``sum(w)^2 / sum(w^2)``; 0 when there is no weight. With a positive ``correlation``
    between rows of the same group, the variance of the weighted mean replaces ``sum(w^2)``."""
    square = float(np.sum(weights * weights))
    if groups is not None and correlation > 0 and len(weights):
        _, inverse = np.unique(groups, return_inverse=True)
        totals = np.bincount(inverse, weights=weights)
        square = (1 - correlation) * square + correlation * float(np.sum(totals * totals))
    return float(np.sum(weights)) ** 2 / square if square > 0 else 0.0


@dataclass(frozen=True)
class ProductLimit:
    """Duration given eventual completion: mass per completion plus the unresolved tail."""

    ids: Ints
    durations: Floats
    mass: Floats
    tail_mass: float


def product_limit(
    durations: Floats,
    completed: Bools,
    weights: Floats,
    ids: Ints,
    stopped: Bools | None = None,
) -> ProductLimit:
    """Weighted Aalen-Johansen estimate of completion times, conditional on completing.

    ``stopped`` executions ended without success (failed, cancelled): a competing end, so they
    use up survival but add no duration. Everything neither completed nor stopped was still open
    and is right-censored: it leaves the risk set without an event. Mass is normalised over
    completions and the still-unresolved tail. Without ``stopped`` this is Kaplan-Meier; without
    open executions it is the plain weighted distribution of completed durations.

    At equal durations completions come first, then stops, then censorings.
    """
    if stopped is None:
        stopped = np.zeros(len(durations), dtype=np.bool_)
    kind = np.where(completed, 0, np.where(stopped, 1, 2))
    order = np.lexsort((ids, kind, durations))
    d, k, w, i = durations[order], kind[order], weights[order], ids[order]
    at_risk = np.cumsum(w[::-1])[::-1]
    hazard = np.where(k < 2, w / at_risk, 0.0)
    survival = np.cumprod(1.0 - hazard)
    before = np.concatenate(([1.0], survival[:-1]))
    done = k == 0
    mass = (before * hazard)[done]
    tail = float(survival[-1]) if len(survival) else 1.0
    total = float(mass.sum()) + tail
    if total <= 0:  # every execution was stopped: nothing is known about completion times
        return ProductLimit(i[done], d[done], mass, 1.0)
    return ProductLimit(i[done], d[done], mass / total, tail / total)


@dataclass(frozen=True)
class DurationDistribution:
    """Total active duration ``T`` given ``T > elapsed``.

    ``support``/``mass`` hold one entry per completed historical observation, sorted by
    duration. ``tail_mass`` is the probability of outlasting every completed observation: its
    duration is unknown, so quantiles that fall into it are ``None``.
    """

    support: Floats
    mass: Floats
    tail_mass: float
    elapsed: float
    effective_sample_size: float
    relative_floor: float
    small_sample_floor: float
    #: Group of each support point, and the assumed correlation within a group.
    groups: Ints | None = None
    group_correlation: float = 0.0
    range_correlation: float = 0.0

    def _range_n(self) -> float:
        if self.range_correlation > 0:
            return effective_sample_size(self.mass, self.groups, self.range_correlation)
        return self.effective_sample_size

    def condition(self, elapsed: float) -> DurationDistribution:
        """The same distribution given that the task is still running after ``elapsed``."""
        if elapsed < self.elapsed:
            raise ValueError("cannot condition on less elapsed time than already applied")
        keep = self.support > elapsed
        mass = self.mass[keep]
        total = float(mass.sum()) + self.tail_mass
        return replace(
            self,
            support=self.support[keep],
            mass=mass / total if total > 0 else mass,
            tail_mass=self.tail_mass / total if total > 0 else 0.0,
            elapsed=elapsed,
            effective_sample_size=effective_sample_size(
                mass,
                None if self.groups is None else self.groups[keep],
                self.group_correlation,
            ),
            groups=None if self.groups is None else self.groups[keep],
        )

    def _positions(self) -> Floats:
        """Plotting positions; equal weights give ``k / (n + 1)``, so that a future duration
        falls below the k-th smallest of n with exactly that expected probability."""
        n = self._range_n()
        centre = np.cumsum(self.mass) - self.mass / 2
        return np.asarray((centre * n + 0.5) / (n + 1), dtype=np.float64)

    def _supported(self, q: Floats, positions: Floats) -> Bools:
        if self.support.size == 0:
            return np.zeros(len(q), dtype=np.bool_)
        return np.asarray(
            (q >= positions[0] - _EDGE) & (q <= positions[-1] + _EDGE) & (q > 0) & (q < 1)
        )

    def _floored(self, q: Floats, raw: Floats, median: float) -> Floats:
        """Widen around the median; never narrows, never crosses it, keeps monotonicity."""
        n = max(self._range_n(), 1.0)
        sigma = max(self.relative_floor, self.small_sample_floor / math.sqrt(n))
        z = np.log(q / (1 - q)) / _LOGISTIC
        upper = median + (median + self.elapsed) * np.expm1(sigma * z)
        lower = median * np.exp(sigma * z)
        return np.where(q >= 0.5, np.maximum(raw, upper), np.minimum(raw, lower))

    def _interpolate(self, q: Floats, positions: Floats) -> Floats:
        """Interpolated and floored ``T - elapsed``; ends are clamped, not extrapolated."""
        raw = np.interp(q, positions, self.support) - self.elapsed
        half = np.array([0.5])
        if self._supported(half, positions)[0]:
            median = float(np.interp(half, positions, self.support)[0]) - self.elapsed
            raw = self._floored(q, raw, median)
        return np.asarray(raw, dtype=np.float64)

    def remaining_quantiles(self, quantiles: Sequence[float]) -> list[float | None]:
        """Quantiles of ``T - elapsed`` in seconds; ``None`` outside supported history."""
        q, positions = np.array(quantiles, dtype=np.float64), self._positions()
        ok = self._supported(q, positions)
        out: list[float | None] = [None] * len(q)
        if ok.any():
            values = self._interpolate(q[ok], positions)
            for slot, value in zip(np.flatnonzero(ok).tolist(), values.tolist(), strict=True):
                out[slot] = value
        return out

    def remaining_quantile(self, q: float) -> float | None:
        return self.remaining_quantiles([q])[0]

    def quantile(self, q: float) -> float | None:
        """``q``-quantile of the total duration ``T`` given ``T > elapsed``."""
        remaining = self.remaining_quantile(q)
        return None if remaining is None else self.elapsed + remaining

    def sample_remaining(self, size: int, rng: np.random.Generator) -> Floats:
        """Draws of ``T - elapsed`` consistent with ``remaining_quantile``.

        Draws beyond supported history are ``inf`` ("later than anything observed"), so a
        simulation can report them as unpredictable instead of inheriting an invented duration.
        """
        if self.support.size == 0:
            return np.full(size, np.inf)
        u = np.clip(rng.random(size), 1e-12, 1 - 1e-12)
        positions = self._positions()
        out = self._interpolate(u, positions)
        out[u > positions[-1] + _EDGE] = np.inf
        return out


def mix(
    components: Sequence[tuple[float, ProductLimit]],
    *,
    relative_floor: float,
    small_sample_floor: float,
    row_groups: Ints | None = None,
    group_correlation: float = 0.0,
    range_correlation: float = 0.0,
) -> DurationDistribution:
    """Pool cohort estimates. Observations shared by nested cohorts are merged by id, so the
    effective sample size counts each execution once."""
    ids = np.concatenate([c.ids for _, c in components])
    durations = np.concatenate([c.durations for _, c in components])
    mass = np.concatenate([share * c.mass for share, c in components])
    _, first, inverse = np.unique(ids, return_index=True, return_inverse=True)
    merged = np.bincount(inverse, weights=mass, minlength=len(first)).astype(np.float64)
    support = durations[first]
    order = np.lexsort((ids[first], support))
    groups = None if row_groups is None else row_groups[ids[first]]
    return DurationDistribution(
        support=support[order],
        mass=merged[order],
        tail_mass=float(sum(share * c.tail_mass for share, c in components)),
        elapsed=0.0,
        effective_sample_size=effective_sample_size(merged, groups, group_correlation),
        relative_floor=relative_floor,
        small_sample_floor=small_sample_floor,
        groups=None if groups is None else groups[order],
        group_correlation=group_correlation,
        range_correlation=range_correlation,
    )
