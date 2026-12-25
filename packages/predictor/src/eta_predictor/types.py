"""Inputs and outputs of the engine. Plain values only: no provider, database or UI types."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal

from eta_predictor.distribution import DurationDistribution

PREDICTOR_VERSION: Final = "0.2.1"
METHOD: Final = "similarity_survival_v1"

Outcome = Literal["completed", "stopped", "open"]
Reason = Literal["insufficient_history", "unknown"]


@dataclass(frozen=True, slots=True)
class Observation:
    """One historical execution, described only by what was known when it started.

    ``outcome`` says what happened after ``duration_seconds`` of active time:

    - ``completed``: verified successful finish. Only these are durations.
    - ``stopped``: ended without success (failed, cancelled). It will never complete.
    - ``open``: not known to have ended. It lasted *at least* this long (right-censored).
    """

    observation_id: str
    target_type: str
    duration_seconds: float
    outcome: Outcome
    #: When this information became known. Invisible to forecasts made earlier.
    available_at: datetime
    #: Source stratum (e.g. source type). Different strata are not pooled by default.
    stratum: str | None = None
    task_category: str | None = None
    provider: str | None = None
    model_id: str | None = None
    #: Non-negative magnitudes known at start (tokens, bytes); compared on a log scale.
    numeric: Mapping[str, float] = field(default_factory=dict)
    categorical: Mapping[str, str] = field(default_factory=dict)
    #: Run or session this execution belongs to. Executions of one group are related: they share
    #: a machine, a project and a moment.
    group: str | None = None


@dataclass(frozen=True, slots=True)
class TaskContext:
    """The task being forecast. ``None`` always means unknown and never matches anything."""

    target_type: str | None
    as_of: datetime
    #: Active seconds already spent; 0 before the start, ``None`` when it cannot be known.
    elapsed_active_seconds: float | None = 0.0
    stratum: str | None = None
    task_category: str | None = None
    provider: str | None = None
    model_id: str | None = None
    numeric: Mapping[str, float] = field(default_factory=dict)
    categorical: Mapping[str, str] = field(default_factory=dict)
    #: Observation to ignore (the task itself).
    exclude_id: str | None = None
    #: Run or session of this task; the most specific cohort is its own earlier executions.
    group: str | None = None


@dataclass(frozen=True)
class PredictorConfig:
    #: Kernel temperature: weight = exp(-distance / temperature).
    temperature: float = 1.0
    recency_half_life_days: float = 30.0
    #: Pseudo-observations given to broader cohorts when shrinking a specific one.
    shrinkage_strength: float = 10.0
    min_effective_sample_size: float = 5.0
    #: Each cohort uses at most this many of its most recent observations.
    max_cohort_size: int = 5000
    nearest_models: int = 3
    #: Completed executions a model needs before it can act as a measured neighbour.
    min_model_observations: int = 5
    relative_floor: float = 0.05
    small_sample_floor: float = 0.25
    numeric_weight: float = 1.0
    category_weight: float = 2.0
    model_weight: float = 1.0
    provider_weight: float = 0.5
    #: Weight of every other categorical feature.
    categorical_weight: float = 0.5
    #: Standardised distance cap; also the distance of an unknown value.
    max_numeric_distance: float = 3.0
    min_numeric_scale: float = 0.25
    #: Enables the cross-source ``global`` level. Off: strata stay separate.
    pool_strata: bool = False

    def __post_init__(self) -> None:
        if self.max_cohort_size < 1:
            raise ValueError("max_cohort_size must be at least 1")


@dataclass(frozen=True)
class LevelEvidence:
    level: str
    n_completed: int
    n_stopped: int
    n_unfinished: int
    #: Of the completions that outlasted the elapsed time. Rows of one group are related, which
    #: this does not discount; see ``Forecast.n_groups``.
    effective_sample_size: float = 0.0
    #: Share of the pooled estimate at this elapsed time.
    share: float = 0.0


@dataclass(frozen=True)
class Forecast:
    """Either a distribution, or ``None`` with a machine-readable reason. Never both."""

    distribution: DurationDistribution | None
    reason: Reason | None
    detail: str | None
    #: Most specific level that meets the minimum effective sample size by itself.
    cohort_level: str | None
    levels: tuple[LevelEvidence, ...]
    effective_sample_size: float
    n_completed: int
    n_stopped: int
    n_unfinished: int
    #: Distinct known groups among the completions used; 0 when no group is known.
    n_groups: int = 0
    nearest_models: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    method: str = METHOD
    predictor_version: str = PREDICTOR_VERSION

    def remaining(self, quantiles: Sequence[float]) -> dict[float, float | None]:
        """Quantiles of remaining active seconds; every value is ``None`` after abstaining."""
        if self.distribution is None:
            return dict.fromkeys(quantiles)
        return dict(zip(quantiles, self.distribution.remaining_quantiles(quantiles), strict=True))


def is_usable(o: Observation) -> bool:
    return math.isfinite(o.duration_seconds) and o.duration_seconds > 0
