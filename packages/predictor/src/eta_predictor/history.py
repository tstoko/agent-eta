"""Columnar, time-ordered history with cached cohort lookups."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Iterable
from datetime import datetime

import numpy as np

from eta_predictor.distribution import Floats, Ints
from eta_predictor.types import Observation, is_usable

#: Code of an unknown value; no lookup ever selects it.
UNKNOWN = -1

#: (completed count, median log duration, median log feature values).
Profile = tuple[int, float, dict[str, float]]

_COLUMNS = ("target_type", "stratum", "task_category", "provider", "model_id")


def _seconds(moment: datetime) -> float:
    if moment.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return moment.timestamp()


class History:
    """Immutable set of observations, ordered by ``(available_at, observation_id)``.

    A forecast at time ``t`` only ever sees the prefix with ``available_at <= t``.
    """

    def __init__(self, observations: Iterable[Observation]) -> None:
        given = list(observations)
        self._rows = sorted(
            (o for o in given if is_usable(o)),
            key=lambda o: (_seconds(o.available_at), o.observation_id),
        )
        self.n_unusable = len(given) - len(self._rows)
        self._position = {o.observation_id: i for i, o in enumerate(self._rows)}
        if len(self._position) != len(self._rows):
            raise ValueError("observation_id must be unique")
        self._available = [_seconds(o.available_at) for o in self._rows]
        self.available: Floats = np.array(self._available, dtype=np.float64)
        self.duration: Floats = np.array([o.duration_seconds for o in self._rows], dtype=np.float64)
        self.completed = np.array([o.outcome == "completed" for o in self._rows], dtype=np.bool_)
        self.stopped = np.array([o.outcome == "stopped" for o in self._rows], dtype=np.bool_)
        self._codes: dict[str, dict[str, int]] = {}
        self._coded: dict[str, Ints] = {}
        for name in _COLUMNS:
            self._encode(name, [getattr(o, name) for o in self._rows])
        for key in sorted({k for o in self._rows for k in o.categorical}):
            self._encode(f"cat:{key}", [o.categorical.get(key) for o in self._rows])
        self._numeric: dict[str, Floats] = {
            key: np.array([log_magnitude(o.numeric.get(key)) for o in self._rows])
            for key in sorted({k for o in self._rows for k in o.numeric})
        }
        labels: dict[str, int] = {}
        #: Same number for related rows; a row without a group is its own group.
        self.group_codes = labels
        self.group: Ints = np.array(
            [
                -1 - i if o.group is None else labels.setdefault(o.group, len(labels))
                for i, o in enumerate(self._rows)
            ],
            dtype=np.int64,
        )
        self._cohorts: dict[tuple[tuple[str, int], ...], Ints] = {}
        #: Memo of measured model profiles, keyed by the rows they summarise.
        self.profiles: dict[tuple[bytes, tuple[str, ...]], Profile | None] = {}

    def __len__(self) -> int:
        return len(self._rows)

    def __getitem__(self, i: int) -> Observation:
        return self._rows[i]

    def _encode(self, name: str, values: list[str | None]) -> None:
        codes = {v: i for i, v in enumerate(sorted({v for v in values if v is not None}))}
        self._codes[name] = codes
        self._coded[name] = np.array(
            [UNKNOWN if v is None else codes[v] for v in values], dtype=np.int64
        )

    def visible_at(self, moment: datetime) -> int:
        """Number of leading rows known at ``moment``."""
        return bisect_right(self._available, _seconds(moment))

    def position(self, observation_id: str | None) -> int | None:
        return None if observation_id is None else self._position.get(observation_id)

    def codes(self, name: str) -> Ints | None:
        return self._coded.get(name)

    def code(self, name: str, value: str) -> int | None:
        return self._codes.get(name, {}).get(value)

    def values(self, name: str) -> list[str]:
        """Distinct known values of a column, sorted."""
        return list(self._codes.get(name, {}))

    def numeric(self, key: str) -> Floats | None:
        """Log magnitudes with NaN for unknown, or ``None`` if never observed."""
        return self._numeric.get(key)

    def cohort(self, visible: int, exclude: int | None = None, **equal: str) -> Ints:
        """Rows in the visible prefix whose columns equal the given *known* values."""
        key: list[tuple[str, int]] = []
        for name, value in sorted(equal.items()):
            code = self.code(name, value)
            if code is None:
                return np.empty(0, dtype=np.int64)
            key.append((name, code))
        cached = self._cohorts.get(tuple(key))
        if cached is None:
            mask = np.ones(len(self._rows), dtype=np.bool_)
            for name, code in key:
                mask &= self._coded[name] == code
            cached = np.flatnonzero(mask).astype(np.int64)
            self._cohorts[tuple(key)] = cached
        rows = cached[: int(np.searchsorted(cached, visible))]
        return rows if exclude is None else rows[rows != exclude]


def log_magnitude(value: float | None) -> float:
    if value is None or not math.isfinite(value) or value < 0:
        return math.nan
    return math.log1p(value)
