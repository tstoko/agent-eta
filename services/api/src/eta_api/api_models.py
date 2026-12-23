"""Response models for the public read/ingest API (part of the OpenAPI contract)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class IngestItem(BaseModel):
    index: int
    event_id: str
    status: Literal["accepted", "duplicate", "conflict"]
    detail: str | None = None


class IngestResponse(BaseModel):
    workspace_id: str
    accepted: int
    duplicates: int
    conflicts: int
    items: list[IngestItem]


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: str
    run_id: str
    workflow_id: str | None
    parent_task_id: str | None
    agent_id: str | None
    status: str
    attempt: int
    queued_at: datetime | None
    first_started_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    last_event_at: datetime | None
    #: Active time of the finished attempt, excluding observed waiting and blocked time.
    active_duration_seconds: float | None
    #: Completed waiting/blocked intervals of the current attempt (an open one is not included).
    waiting_seconds: float | None
    blocked_seconds: float | None
    source_type: str | None
    source_name: str | None
    provider: str | None
    model_id: str | None
    task_type: str | None
    task_category: str | None
    event_count: int
    upstream_task_ids: list[str]
    anomalies: list[str]


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: str
    workflow_id: str | None
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    last_event_at: datetime | None
    event_count: int


class DependencyOut(BaseModel):
    upstream_task_id: str
    downstream_task_id: str
    type: Literal["finish_to_start"] = "finish_to_start"


class RunDetail(RunOut):
    tasks: list[TaskOut]
    dependencies: list[DependencyOut]


class RunList(BaseModel):
    items: list[RunOut]
    limit: int
    offset: int
    total: int


class EventOut(BaseModel):
    event_id: str
    event_type: str
    occurred_at: datetime
    observed_at: datetime
    received_at: datetime
    sequence: int | None
    payload: dict[str, Any]


class EventList(BaseModel):
    items: list[EventOut]
    limit: int
    offset: int
    total: int


class TaskDetail(TaskOut):
    events: list[EventOut]


class CohortLevelOut(BaseModel):
    level: str
    n_completed: int
    n_stopped: int
    n_unfinished: int
    effective_sample_size: float
    #: Share of the pooled estimate before conditioning on elapsed time.
    share: float


class CohortOut(BaseModel):
    #: Most specific level with enough evidence by itself; null when no forecast is given.
    level: str | None
    n_completed: int
    #: Failed or cancelled executions: a competing end, never a duration.
    n_stopped: int
    #: Executions still open, used only as "lasts at least this long".
    n_unfinished: int
    levels: list[CohortLevelOut]
    nearest_models: list[str]


QuantileSeconds = dict[str, float | None]
QuantileTimes = dict[str, datetime | None]


class TaskForecastOut(BaseModel):
    """``pNN`` is the NN-th percentile: under the stated assumptions NN% of comparable
    executions finish by then. Null quantiles are outside what history supports."""

    target_id: str
    target_type: str | None
    as_of: datetime
    status: str
    attempt: int
    #: Always null for now: start times of dependent tasks need the workflow forecast (M3).
    predicted_start_at: QuantileTimes
    predicted_finish_at: QuantileTimes
    #: Wall-clock seconds until completion.
    remaining_seconds: QuantileSeconds
    #: Active execution seconds left, excluding any waiting or blocked time.
    active_remaining_seconds: QuantileSeconds
    elapsed_active_seconds: float | None
    waiting_seconds: float
    blocked_seconds: float
    #: Why ``remaining_seconds`` is null; null when a forecast is given.
    reason: Literal["insufficient_history", "unknown", "finished"] | None
    reason_detail: str | None
    actual_finished_at: datetime | None
    method: str
    predictor_version: str
    source_type: str | None
    history_scope: Literal["workspace"]
    effective_sample_size: float
    cohort: CohortOut
    confidence_label: Literal["none", "limited_history", "medium"]
    confidence_reason: str
    assumptions: list[str]
    #: Stored snapshot; null for finished tasks, which are not forecast.
    prediction_id: str | None


class QuantileScore(BaseModel):
    n: int
    #: Share of outcomes at or below the predicted quantile (nominal: the quantile itself).
    coverage: float
    pinball: float


class IntervalScore(BaseModel):
    n: int
    coverage: float
    mean_width_seconds: float


class ForecastMetrics(BaseModel):
    n: int
    mae_seconds: float
    median_ae_seconds: float
    #: Predicted P50 minus actual; positive means forecasts were too long.
    mean_bias_seconds: float
    median_bias_seconds: float
    quantiles: dict[str, QuantileScore]
    intervals: dict[str, IntervalScore]


class CalibrationExclusions(BaseModel):
    still_open: int
    not_successful: int
    superseded_by_retry: int
    generated_after_finish: int


class TargetCalibration(BaseModel):
    n_forecasts: int
    #: Share of all stored forecasts without a remaining-time estimate.
    abstention_rate: float
    n_scored: int
    excluded: CalibrationExclusions
    metrics: ForecastMetrics | None
    #: Dimension -> value -> metrics. Unknown values appear as "unknown".
    segments: dict[str, dict[str, ForecastMetrics]]


class CalibrationOut(BaseModel):
    workspace_id: str
    selection: Literal["first", "last", "all"]
    #: True when only the most recent forecasts were read.
    truncated: bool
    definitions: dict[str, str]
    #: Target types are never pooled.
    target_types: dict[str, TargetCalibration]
