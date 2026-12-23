"""Weighted product-limit durations, mixtures and exact conditioning on ``T > elapsed``.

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


def effective_sample_size(weights: Floats) -> float:
    """``sum(w)^2 / sum(w^2)``; 0 when there is no weight."""
    square = float(np.sum(weights * weights))
    return float(np.sum(weights)) ** 2 / square if square > 0 else 0.0


@dataclass(frozen=True)
class ProductLimit:
    """Weighted Kaplan-Meier estimate: mass per completed observation plus unresolved tail."""

    ids: Ints
    durations: Floats
    mass: Floats
    tail_mass: float


def product_limit(durations: Floats, completed: Bools, weights: Floats, ids: Ints) -> ProductLimit:
    """Censored observations leave the risk set at their duration and never become events.

    At equal durations events precede censorings (the usual product-limit convention).
    """
    order = np.lexsort((ids, ~completed, durations))
    d, done, w, i = durations[order], completed[order], weights[order], ids[order]
    at_risk = np.cumsum(w[::-1])[::-1]
    hazard = np.where(done, w / at_risk, 0.0)
    survival = np.cumprod(1.0 - hazard)
    before = np.concatenate(([1.0], survival[:-1]))
    tail = float(survival[-1]) if len(survival) else 1.0
    return ProductLimit(i[done], d[done], (before * hazard)[done], tail)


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
            effective_sample_size=effective_sample_size(mass),
        )

    def _positions(self) -> Floats:
        """Plotting positions; equal weights give ``k / (n + 1)``, so that a future duration
        falls below the k-th smallest of n with exactly that expected probability."""
        n = self.effective_sample_size
        centre = np.cumsum(self.mass) - self.mass / 2
        return np.asarray((centre * n + 0.5) / (n + 1), dtype=np.float64)

    def _raw_remaining(self, q: float, positions: Floats) -> float | None:
        if (
            self.support.size == 0
            or q < positions[0] - _EDGE
            or q > positions[-1] + _EDGE
            or not 0 < q < 1
        ):
            return None
        return float(np.interp(q, positions, self.support)) - self.elapsed

    def _floored(self, q: Floats, raw: Floats, median: float) -> Floats:
        """Widen around the median; never narrows, never crosses it, keeps monotonicity."""
        n = max(self.effective_sample_size, 1.0)
        sigma = max(self.relative_floor, self.small_sample_floor / math.sqrt(n))
        z = np.log(q / (1 - q)) / _LOGISTIC
        upper = median + (median + self.elapsed) * np.expm1(sigma * z)
        lower = median * np.exp(sigma * z)
        return np.where(q >= 0.5, np.maximum(raw, upper), np.minimum(raw, lower))

    def remaining_quantile(self, q: float) -> float | None:
        """``q``-quantile of ``T - elapsed`` in seconds, or ``None`` outside supported history."""
        positions = self._positions()
        raw, median = self._raw_remaining(q, positions), self._raw_remaining(0.5, positions)
        if raw is None or median is None:
            return raw
        return float(self._floored(np.array([q]), np.array([raw]), median)[0])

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
        out = np.interp(u, positions, self.support) - self.elapsed
        median = self._raw_remaining(0.5, positions)
        if median is not None:
            out = self._floored(u, out, median)
        out[u > positions[-1] + _EDGE] = np.inf
        return np.asarray(out, dtype=np.float64)


def mix(
    components: Sequence[tuple[float, ProductLimit]],
    *,
    relative_floor: float,
    small_sample_floor: float,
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
    return DurationDistribution(
        support=support[order],
        mass=merged[order],
        tail_mass=float(sum(share * c.tail_mass for share, c in components)),
        elapsed=0.0,
        effective_sample_size=effective_sample_size(merged),
        relative_floor=relative_floor,
        small_sample_floor=small_sample_floor,
    )
