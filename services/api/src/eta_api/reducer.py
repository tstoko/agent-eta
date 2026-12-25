"""Pure task/run lifecycle reducers.

State is always recomputed from the full, stably ordered event history of a task, so late,
duplicated or out-of-order arrivals converge to the same result regardless of arrival order.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from eta_schemas import (
    DEPENDENCY_EVENTS,
    RUN_LEVEL_EVENTS,
    TERMINAL_STATUSES,
    CanonicalEvent,
    EventType,
    SourceConfidence,
    SourceType,
    TaskStatus,
)

_STATUS_FOR_EVENT: dict[EventType, TaskStatus] = {
    EventType.TASK_STARTED: TaskStatus.RUNNING,
    EventType.TASK_WAITING: TaskStatus.WAITING,
    EventType.TASK_BLOCKED: TaskStatus.BLOCKED,
    EventType.TASK_COMPLETED: TaskStatus.COMPLETED,
    EventType.TASK_FAILED: TaskStatus.FAILED,
    EventType.TASK_CANCELLED: TaskStatus.CANCELLED,
}
_ACTIVITY_EVENTS = frozenset(
    {EventType.TASK_PROGRESS, EventType.TOOL_STARTED, EventType.TOOL_FINISHED}
)
_IDLE = frozenset({TaskStatus.WAITING, TaskStatus.BLOCKED})
#: Events whose attributes describe what was known when an attempt started.
_START_EVENTS = frozenset({EventType.TASK_QUEUED, EventType.TASK_RETRYING, EventType.TASK_STARTED})
#: Attributes usable as forecast features. Anything first reported later is ignored.
_START_FEATURES = ("input_tokens", "input_bytes", "tool_name", "complexity_bucket")
#: Bump when a derived task column is added or computed differently; ``eta-api migrate`` then
#: rebuilds every stored task.
TIMING_VERSION: Final = 3
_NOT_YET_RUNNING = frozenset({TaskStatus.UNKNOWN, TaskStatus.PENDING, TaskStatus.RETRYING})

#: Provenance of a dependency edge (DATA_INGESTION.md §7). Only ``DECLARED`` constrains schedules.
DECLARED: Final = "declared"
FRAMEWORK_TRACE: Final = "framework_trace"
INFERRED: Final = "inferred_low_confidence"
_STATING_SOURCES = frozenset(
    {SourceType.SDK_INSTRUMENTED, SourceType.MANUAL, SourceType.BENCHMARK_RUN}
)
_STATED = frozenset({SourceConfidence.INSTRUMENTED, SourceConfidence.USER_SUPPLIED})


def edge_provenance(ev: CanonicalEvent) -> str:
    """Whether a dependency was stated by the instrumented code or a user, or only derived."""
    if ev.source_confidence is SourceConfidence.INFERRED:
        return INFERRED
    if ev.source_confidence in _STATED:
        return DECLARED
    if ev.source_type in _STATING_SOURCES and (
        ev.source_confidence is not SourceConfidence.OBSERVED
    ):
        return DECLARED
    return FRAMEWORK_TRACE


@dataclass
class TaskState:
    task_id: str
    run_id: str
    status: TaskStatus = TaskStatus.UNKNOWN
    attempt: int = 1
    queued_at: datetime | None = None
    first_started_at: datetime | None = None
    #: Start of the current attempt, only if a task_started event was actually observed.
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_event_at: datetime | None = None
    workflow_id: str | None = None
    parent_task_id: str | None = None
    agent_id: str | None = None
    source_type: str | None = None
    source_name: str | None = None
    provider: str | None = None
    model_id: str | None = None
    task_type: str | None = None
    task_category: str | None = None
    event_count: int = 0
    #: Closed running intervals of the current attempt; ``None`` if it has not (observably)
    #: started or a resume was not observed, so that active time is unknown.
    active_seconds: float | None = None
    waiting_seconds: float = 0.0
    blocked_seconds: float = 0.0
    #: Start of the interval that is still open: running, or waiting/blocked.
    active_since: datetime | None = None
    idle_since: datetime | None = None
    start_features: dict[str, Any] = field(default_factory=dict)
    #: Upstream task id -> provenance of the edge.
    upstream: dict[str, str] = field(default_factory=dict)
    task_key: str | None = None
    resource_pool: str | None = None
    #: Why the end could not be verified, while that is the last thing reported about the task.
    end_reason: str | None = None
    anomalies: list[str] = field(default_factory=list)

    @property
    def upstream_task_ids(self) -> set[str]:
        return set(self.upstream)

    @property
    def active_duration_seconds(self) -> float | None:
        """Active time of the finished attempt, excluding observed waiting and blocked time."""
        return None if self.finished_at is None else self.active_seconds

    def close_interval(self, at: datetime) -> None:
        if self.active_since is not None and self.active_seconds is not None:
            self.active_seconds += (at - self.active_since).total_seconds()
        if self.idle_since is not None:
            idle = (at - self.idle_since).total_seconds()
            if self.status is TaskStatus.WAITING:
                self.waiting_seconds += idle
            else:
                self.blocked_seconds += idle
        self.active_since = self.idle_since = None


def sort_events(events: Iterable[CanonicalEvent]) -> list[CanonicalEvent]:
    return sorted(events, key=lambda e: e.order_key())


def _take_metadata(state: TaskState, ev: CanonicalEvent) -> None:
    # Latest non-null observation wins; absent fields never overwrite known ones.
    for name in (
        "workflow_id",
        "parent_task_id",
        "agent_id",
        "source_name",
        "provider",
        "model_id",
        "task_category",
    ):
        value = getattr(ev, name)
        if value is not None:
            setattr(state, name, value)
    if ev.task_type is not None:
        state.task_type = ev.task_type.value
    for name in ("task_key", "resource_pool"):
        value = getattr(ev.attributes, name)
        if value is not None:
            setattr(state, name, value)
    state.source_type = ev.source_type.value


def _unverified_end(ev: CanonicalEvent) -> str | None:
    """The schema has no event for an unknown ending. A source that lost sight of a task says so
    with ``status: unknown`` and ``attributes.end_reason`` (see docs/extension.md)."""
    if ev.event_type is not EventType.TASK_PROGRESS or ev.status is not TaskStatus.UNKNOWN:
        return None
    reason = getattr(ev.attributes, "end_reason", None)
    return reason[:100] if isinstance(reason, str) and reason else None


def reduce_task(task_id: str, run_id: str, events: Iterable[CanonicalEvent]) -> TaskState:
    state = TaskState(task_id=task_id, run_id=run_id)
    unobserved_resume: str | None = None
    for ev in sort_events(events):
        state.event_count += 1
        state.last_event_at = ev.occurred_at
        _take_metadata(state, ev)
        et = ev.event_type
        explicit_attempt = ev.attributes.attempt

        if et in RUN_LEVEL_EVENTS:
            continue

        if et in DEPENDENCY_EVENTS:
            upstream = ev.attributes.upstream_task_id
            assert upstream is not None  # guaranteed by schema validation
            if et is EventType.DEPENDENCY_ADDED:
                provenance = edge_provenance(ev)
                if state.upstream.get(upstream) != DECLARED:  # a statement is not weakened
                    state.upstream[upstream] = provenance
                if state.status is TaskStatus.UNKNOWN:
                    state.status = TaskStatus.PENDING
            else:
                state.upstream.pop(upstream, None)
            continue

        is_new_attempt = et is EventType.TASK_RETRYING or (
            explicit_attempt is not None and explicit_attempt > state.attempt
        )

        if state.status in TERMINAL_STATUSES and not is_new_attempt:
            state.anomalies.append(
                f"ignored {et.value} ({ev.event_id}) after terminal status "
                f"{state.status.value} on attempt {state.attempt}"
            )
            continue

        state.end_reason = _unverified_end(ev)
        if is_new_attempt:
            if explicit_attempt is not None and explicit_attempt > state.attempt:
                state.attempt = explicit_attempt
            elif et is EventType.TASK_RETRYING:
                state.attempt += 1
            state.started_at = None
            state.finished_at = None
            state.active_seconds = state.active_since = state.idle_since = None
            state.waiting_seconds = state.blocked_seconds = 0.0
            unobserved_resume = None

        if et in _START_EVENTS and state.started_at is None:
            for name in _START_FEATURES:
                if (value := getattr(ev.attributes, name)) is not None:
                    state.start_features[name] = value

        if et is EventType.TASK_RETRYING:
            state.status = TaskStatus.RETRYING
            continue

        if et is EventType.TASK_QUEUED:
            state.queued_at = state.queued_at or ev.occurred_at
            if state.status in _NOT_YET_RUNNING:
                state.status = TaskStatus.PENDING
            continue

        if et in _ACTIVITY_EVENTS:
            # Activity implies the task is running, but we do not invent a start time.
            if state.status in _NOT_YET_RUNNING:
                state.status = TaskStatus.RUNNING
            elif state.status in _IDLE and state.started_at is not None:
                unobserved_resume = unobserved_resume or ev.event_id
            continue

        new_status = _STATUS_FOR_EVENT[et]
        if et is EventType.TASK_COMPLETED and state.status in _IDLE and state.started_at:
            unobserved_resume = unobserved_resume or ev.event_id
        if new_status is not state.status:
            state.close_interval(ev.occurred_at)
            if new_status in _IDLE:
                state.idle_since = ev.occurred_at
        if et is EventType.TASK_STARTED:
            if state.started_at is None:
                state.started_at = ev.occurred_at
                state.active_seconds = 0.0
            state.active_since = state.active_since or ev.occurred_at
            if state.first_started_at is None:
                state.first_started_at = ev.occurred_at
        if new_status in TERMINAL_STATUSES:
            state.finished_at = ev.occurred_at
        state.status = new_status
    if unobserved_resume is not None:
        state.active_seconds = state.active_since = None
        state.anomalies.append(
            f"active time unknown: {unobserved_resume} shows activity after waiting/blocked "
            "without a task_started event marking the resume"
        )
    return state


@dataclass
class RunState:
    run_id: str
    status: str = "unknown"
    workflow_id: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_event_at: datetime | None = None
    event_count: int = 0


_RUN_TERMINAL = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}


def reduce_run(run_id: str, events: Iterable[CanonicalEvent]) -> RunState:
    """Status and times depend only on run events, so ingestion passes just those and takes the
    counts from the database (see ``ingest._run_state``)."""
    state = RunState(run_id=run_id)
    for ev in sort_events(events):
        state.event_count += 1
        state.last_event_at = ev.occurred_at
        if ev.workflow_id is not None:
            state.workflow_id = ev.workflow_id
        if ev.event_type is EventType.RUN_STARTED:
            state.started_at = state.started_at or ev.occurred_at
        if ev.event_type is EventType.RUN_COMPLETED:
            state.finished_at = ev.occurred_at
            final = ev.status if ev.status in _RUN_TERMINAL else TaskStatus.COMPLETED
            assert final is not None
            state.status = final.value
        elif state.finished_at is None:
            state.status = "running"
    return state
