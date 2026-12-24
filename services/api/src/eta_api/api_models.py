"""Response models for the public read/ingest API (part of the OpenAPI contract)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from eta_schemas import Identifier, StorableText
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from eta_api.graphs import GraphDependency, GraphPool, GraphTask


class IngestItem(BaseModel):
    index: int
    event_id: str
    status: Literal["accepted", "duplicate", "conflict"]
    detail: str | None = None


class IngestResponse(BaseModel):
    workspace_id: str
    accepted: int
    duplicates: int
    #: Not stored: the ``event_id`` was used for something else, or the run was deleted.
    conflicts: int
    #: Those of the conflicts whose run was deleted. They must not be sent again.
    discarded: int = 0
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
    #: Step of the declared graph it carries out, and the resource pool it runs in.
    task_key: str | None
    resource_pool: str | None
    #: Active seconds before ``active_since``; together they give the elapsed time at any moment.
    active_seconds: float | None
    active_since: datetime | None
    #: Start of the waiting or blocked interval that is still open.
    idle_since: datetime | None
    #: Set while the source has lost sight of the task: it may have ended, and ``status`` is only
    #: what was last known.
    end_reason: str | None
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
    #: The first 1,000 events, oldest first. ``GET /v1/tasks/{id}/events`` has all of them.
    events: list[EventOut]


class SessionOut(BaseModel):
    """Who the caller is, according to the server."""

    workspace_id: str
    workspace_name: str
    auth_mode: Literal["local", "api_key"]
    #: What the key may do. In local mode everything.
    scopes: list[Literal["ingest", "read", "admin"]]
    server_version: str
    as_of: datetime


class CohortLevelOut(BaseModel):
    level: str
    n_completed: int
    n_stopped: int
    n_unfinished: int
    effective_sample_size: float
    #: Share of the pooled estimate at the elapsed time of this forecast.
    share: float


class CohortOut(BaseModel):
    #: Most specific level with enough evidence by itself; null when no forecast is given.
    level: str | None
    n_completed: int
    #: Failed or cancelled executions: a competing end, never a duration.
    n_stopped: int
    #: Executions still open, used only as "lasts at least this long".
    n_unfinished: int
    #: Distinct runs the completed executions come from. Those of one run are related, which the
    #: effective sample size does not discount.
    n_groups: int
    levels: list[CohortLevelOut]
    nearest_models: list[str]


QuantileSeconds = dict[str, float | None]
QuantileTimes = dict[str, datetime | None]


Reason = Literal["insufficient_history", "unknown", "blocked", "finished"]


class TaskRef(BaseModel):
    """A task of the run, a declared step that has not been reported yet (``task_id`` null), or
    a task that belongs to no declared step (``task_key`` null)."""

    task_id: str | None = None
    task_key: str | None = None


class UpstreamOut(TaskRef):
    status: str
    predicted_finish_at: QuantileTimes


class LimitOut(TaskRef):
    """A task because of which some or all quantiles are null."""

    reason: Literal["insufficient_history", "unknown", "blocked"]
    reason_detail: str
    #: Share of simulated schedules without a known time because of it.
    share: float


class TaskForecastOut(BaseModel):
    """``pNN`` is the NN-th percentile: under the stated assumptions NN% of comparable
    executions finish by then. Null quantiles are outside what history supports."""

    target_id: str
    target_type: str | None
    as_of: datetime
    status: str
    attempt: int
    #: When execution (re)starts, for a task whose workflow graph determines it. Null for a
    #: running task.
    predicted_start_at: QuantileTimes
    predicted_finish_at: QuantileTimes
    #: Wall-clock seconds until completion, including any time spent waiting to start.
    remaining_seconds: QuantileSeconds
    #: Active execution seconds left, excluding any waiting or blocked time.
    active_remaining_seconds: QuantileSeconds
    elapsed_active_seconds: float | None
    waiting_seconds: float
    blocked_seconds: float
    #: Why ``remaining_seconds`` is null; null when a forecast is given.
    reason: Reason | None
    reason_detail: str | None
    #: Unfinished tasks it depends on, and when each is expected to finish.
    waiting_for: list[UpstreamOut]
    #: Origins of null quantiles in a workflow-based forecast.
    limited_by: list[LimitOut]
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


class WorkflowTaskState(TaskRef):
    #: Declared in the graph, but not reported in this run so far.
    planned: bool
    target_type: str | None
    status: str
    attempt: int
    agent_id: str | None
    parent_task_id: str | None
    resource_pool: str | None
    started_at: datetime | None
    finished_at: datetime | None
    #: False for work nested in an open task, cancelled tasks and overtaken steps.
    counts_towards_completion: bool
    #: What is known about where its data comes from; null in older snapshots.
    source_type: str | None = None
    source_name: str | None = None
    provider: str | None = None
    model_id: str | None = None
    #: See ``TaskOut.end_reason``.
    end_reason: str | None = None


class WorkflowTaskForecast(WorkflowTaskState):
    predicted_start_at: QuantileTimes
    predicted_finish_at: QuantileTimes
    #: Wall-clock seconds until it finishes, including any wait to start.
    remaining_seconds: QuantileSeconds
    waiting_for: list[UpstreamOut] = []
    #: Share of schedules in which it waits for a slot after its dependencies have finished.
    slot_wait_share: float = 0.0
    #: Share of schedules in which it is on a path that delays the workflow, including delays
    #: passed on by a resource slot.
    criticality: float = 0.0
    #: Mean seconds it contributes to that path.
    critical_seconds: float = 0.0
    #: Share of schedules in which its finish is known.
    support: float = 0.0
    reason: Reason | None = None
    reason_detail: str | None = None
    limited_by: list[LimitOut] = []
    effective_sample_size: float = 0.0
    cohort_level: str | None = None


class WorkflowDependencyOut(BaseModel):
    upstream: TaskRef
    downstream: TaskRef
    type: Literal["finish_to_start"] = "finish_to_start"
    #: Declared for the workflow, or reported by events of this run.
    source: Literal["graph", "event"]
    provenance: Literal["declared", "framework_trace", "inferred_low_confidence"]
    #: Only declared dependencies constrain the schedule.
    constrains: bool


class BottleneckOut(TaskRef):
    criticality: float
    critical_seconds: float


class CriticalPathOut(BaseModel):
    """The most frequent set of delaying tasks, in starting order."""

    tasks: list[TaskRef] = []
    share: float = 0.0


class ForecastChange(TaskRef):
    kind: Literal[
        "first_forecast",
        "time_elapsed",
        "task_added",
        "task_removed",
        "task_reported",
        "task_status",
        "task_overtaken",
        "pool_changed",
        "dependency_added",
        "dependency_removed",
        "capacity_changed",
        "graph_revised",
        "history_changed",
        "version_changed",
    ]
    detail: str


class PreviousForecast(BaseModel):
    forecast_id: str
    as_of: datetime
    predicted_finish_at: QuantileTimes


class WorkflowForecastOut(BaseModel):
    """When one run of a workflow completes, from simulated schedules of its remaining tasks.

    ``pNN`` is the NN-th percentile of the simulated completion, not a sum of per-task
    percentiles. A quantile is null when it falls among schedules without a known time; without a
    known median all are null and ``reason`` says why.
    """

    #: Stored snapshot; null when there was nothing to forecast.
    forecast_id: str | None = None
    target_type: Literal["workflow"] = "workflow"
    workflow_id: str
    #: The one run this forecast is about; null if the workflow has none.
    run_id: str | None
    #: Status of the run.
    status: str | None
    as_of: datetime
    #: Declared graph used; 0 if there is none.
    graph_revision: int
    predicted_finish_at: QuantileTimes
    remaining_seconds: QuantileSeconds
    #: Share of simulated schedules with a known completion.
    support: float = 0.0
    reason: Reason | None = None
    reason_detail: str | None = None
    limited_by: list[LimitOut] = []
    actual_finished_at: datetime | None = None
    tasks: list[WorkflowTaskForecast] = []
    dependencies: list[WorkflowDependencyOut] = []
    #: Finished tasks outside the graph that are not listed.
    omitted_finished_tasks: int = 0
    #: Tasks most likely to delay the completion, first by criticality, then by contributed time.
    bottlenecks: list[BottleneckOut] = []
    critical_path: CriticalPathOut = CriticalPathOut()
    #: Why this forecast differs from the previous one of the same run.
    changes: list[ForecastChange] = []
    #: Unfinished tasks whose own forecast those changes can have moved.
    affected_tasks: list[TaskRef] = []
    previous: PreviousForecast | None = None
    #: Movement of the predicted P50 finish time since then; positive is later.
    p50_shift_seconds: float | None = None
    confidence_label: Literal["none", "limited_history"] = "none"
    confidence_reason: str
    assumptions: list[str] = []
    simulated_runs: int = 0
    seed: int | None = None
    method: str
    #: How each task's own duration was estimated.
    duration_method: str
    simulator_version: str
    predictor_version: str


class WorkflowCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Generated when left out.
    workflow_id: Identifier | None = None
    name: Annotated[StorableText, StringConstraints(min_length=1, max_length=200)]


class WorkflowOut(BaseModel):
    workflow_id: str
    name: str
    #: Current graph revision; 0 while no graph is declared.
    revision: int


class WorkflowGraphOut(WorkflowOut):
    tasks: list[GraphTask]
    dependencies: list[GraphDependency]
    pools: list[GraphPool]
    created_at: datetime | None


class WorkflowGraphPut(WorkflowGraphOut):
    #: False when the graph was identical to the current revision and nothing was stored.
    changed: bool


class WorkflowDetail(BaseModel):
    workflow_id: str
    name: str
    #: The declared graph; null if this workflow is only known from events.
    graph: WorkflowGraphOut | None
    #: The selected run (default: the one that started last); null if there is none.
    run: RunOut | None
    tasks: list[WorkflowTaskState]
    dependencies: list[WorkflowDependencyOut]
    omitted_finished_tasks: int
    #: Last stored forecast of this run. Reading it does not compute a new one.
    latest_forecast: WorkflowForecastOut | None


# --- stored forecasts and lists ------------------------------------------------------------------


class StoredTaskForecast(BaseModel):
    """A forecast of one task as it was stored, with all stored quantiles (p10, p20, p50, p80 and
    p90; fewer in snapshots made before migration 0005)."""

    forecast_id: str
    #: ``task``: made for this task. ``workflow``: its part of a forecast of the whole run.
    basis: Literal["task", "workflow"]
    as_of: datetime
    attempt: int
    #: Of the task when the forecast was made.
    status: str
    predicted_start_at: QuantileTimes
    predicted_finish_at: QuantileTimes
    remaining_seconds: QuantileSeconds
    #: Active execution seconds left; only in forecasts made for this task.
    active_remaining_seconds: QuantileSeconds | None = None
    elapsed_active_seconds: float | None = None
    waiting_for: list[UpstreamOut] = []
    limited_by: list[LimitOut] = []
    reason: Reason | None
    reason_detail: str | None
    confidence_label: Literal["none", "limited_history", "medium"]
    confidence_reason: str | None = None
    assumptions: list[str] = []
    effective_sample_size: float
    cohort_level: str | None
    #: Evidence by cohort level; only in forecasts made for this task.
    cohort: CohortOut | None = None
    method: str
    predictor_version: str


class CurrentTaskForecast(StoredTaskForecast):
    #: False: something was reported since that this forecast does not know about.
    up_to_date: bool


class BlockerOut(TaskRef):
    """An unfinished task that another one depends on, as of now."""

    status: str


class TaskListItem(TaskOut):
    workflow_name: str | None
    #: Unfinished tasks it depends on. Empty for tasks that are running or have ended.
    waiting_for: list[BlockerOut]
    #: The last stored forecast of an open task. Reading it does not make a new one.
    forecast: CurrentTaskForecast | None


class TaskList(BaseModel):
    items: list[TaskListItem]
    limit: int
    offset: int
    total: int
    #: Server time, for elapsed times.
    as_of: datetime


class TaskFilterValues(BaseModel):
    """Values that occur in this workspace, at most 200 of each."""

    source_types: list[str]
    providers: list[str]
    model_ids: list[str]
    task_types: list[str]


class TaskForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_ids: Annotated[list[Identifier], Field(min_length=1, max_length=100)]
    #: A stored forecast is reused when it is at most this old and nothing was reported since.
    max_age_seconds: Annotated[float, Field(ge=0, le=3600)] = 60.0


class TaskForecastBatch(BaseModel):
    as_of: datetime
    #: Per task id. Tasks that have ended, or whose end was not observed, are left out.
    forecasts: dict[str, CurrentTaskForecast]
    #: New snapshots stored by this request.
    computed: int


class TaskForecastHistory(BaseModel):
    """Stored forecasts of one task, oldest first, and what actually happened."""

    items: list[StoredTaskForecast]
    #: Snapshots made while the task was open. A snapshot of the whole run in which the task did
    #: not occur yet has no item.
    total: int
    status: str
    attempt: int
    #: When the current attempt ended; null while it is open.
    actual_finished_at: datetime | None


class WorkflowForecastSummary(BaseModel):
    forecast_id: str
    run_id: str
    as_of: datetime
    graph_revision: int
    remaining_seconds: QuantileSeconds
    predicted_finish_at: QuantileTimes
    reason: Reason | None
    reason_detail: str | None


class CurrentWorkflowForecast(WorkflowForecastSummary):
    #: False: something was reported since that this forecast does not know about.
    up_to_date: bool


class RunForecast(WorkflowForecastSummary):
    #: Why it differs from the one before.
    changes: list[ForecastChange]
    p50_shift_seconds: float | None


class RunForecastHistory(BaseModel):
    """Stored forecasts of one run, oldest first, and what actually happened."""

    items: list[RunForecast]
    total: int
    status: str
    actual_finished_at: datetime | None


class WorkflowListItem(BaseModel):
    workflow_id: str
    #: Null if the workflow was never declared and is only known from events.
    name: str | None
    #: Current graph revision; 0 while no graph is declared.
    revision: int
    runs: int
    open_runs: int
    last_event_at: datetime | None
    #: The run that started last.
    latest_run: RunOut | None
    #: The last stored forecast of that run, if it is open.
    forecast: CurrentWorkflowForecast | None


class WorkflowList(BaseModel):
    items: list[WorkflowListItem]
    limit: int
    offset: int
    total: int
    as_of: datetime


# --- M6: data control ----------------------------------------------------------------------------

#: Ten years.
MAX_DAYS = 3650


class StoredData(BaseModel):
    workspace_id: str
    as_of: datetime
    runs: int
    tasks: int
    events: int
    #: Declared workflows.
    workflows: int
    task_forecasts: int
    workflow_forecasts: int
    #: Digests of runs that were deleted by hand, kept so that they do not come back.
    deleted_runs: int
    #: When the run that has been quiet for longest last received an event.
    oldest_run_at: datetime | None


class DeletedRunOut(BaseModel):
    """What was deleted."""

    run_id: str
    runs: int
    tasks: int
    events: int
    task_forecasts: int
    workflow_forecasts: int
    #: Forecasts of other runs that named one of its tasks.
    forecasts_of_other_runs: int
    #: Other runs whose own events name one of its tasks. Those events belong to them and stay.
    runs_still_naming_it: int


class RetentionIn(BaseModel):
    """Both periods, in days. ``null``: keep until somebody deletes it."""

    model_config = ConfigDict(extra="forbid")

    run_days: Annotated[int, Field(ge=1, le=MAX_DAYS)] | None
    forecast_days: Annotated[int, Field(ge=1, le=MAX_DAYS)] | None


class RetentionOut(BaseModel):
    #: Runs with their events, tasks and forecasts, since the last event received.
    run_days: int | None
    #: Forecasts, since they were made.
    forecast_days: int | None
    #: ``null`` if nobody has set anything.
    updated_at: datetime | None
    #: ``null``: this server does not check by itself.
    checked_every_seconds: float | None
    last_checked_at: datetime | None


class RetentionPreview(BaseModel):
    runs: int
    events: int
    #: Forecasts past their own period; those deleted with a run are not counted.
    forecasts: int
    #: Runs past the period that are kept because no end was reported.
    open_runs_kept: int


class SharedTrainingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool
    #: The version that was read. Needed to agree, not to withdraw.
    statement_version: Annotated[str, StringConstraints(max_length=32)] | None = None


class SharedTrainingOut(BaseModel):
    allowed: bool
    decided_at: datetime | None
    #: What agreeing would mean.
    statement: str
    statement_version: str
    #: Whether this version of the server uses the permission for anything.
    in_use: Literal[False]
