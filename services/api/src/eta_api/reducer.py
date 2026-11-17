"""Pure task/run lifecycle reducers.

State is always recomputed from the full, stably ordered event history of a task, so late,
duplicated or out-of-order arrivals converge to the same result regardless of arrival order.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from eta_schemas import (
    DEPENDENCY_EVENTS,
    RUN_LEVEL_EVENTS,
    TERMINAL_STATUSES,
    CanonicalEvent,
    EventType,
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
_NOT_YET_RUNNING = frozenset({TaskStatus.UNKNOWN, TaskStatus.PENDING, TaskStatus.RETRYING})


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
    upstream_task_ids: set[str] = field(default_factory=set)
    anomalies: list[str] = field(default_factory=list)

    @property
    def active_duration_seconds(self) -> float | None:
        """Duration of the current attempt, only when both endpoints were observed."""
        if self.started_at is None or self.finished_at is None:
            return None
        return (self.finished_at - self.started_at).total_seconds()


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
    state.source_type = ev.source_type.value


def reduce_task(task_id: str, run_id: str, events: Iterable[CanonicalEvent]) -> TaskState:
    state = TaskState(task_id=task_id, run_id=run_id)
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
                state.upstream_task_ids.add(upstream)
                if state.status is TaskStatus.UNKNOWN:
                    state.status = TaskStatus.PENDING
            else:
                state.upstream_task_ids.discard(upstream)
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

        if is_new_attempt:
            if explicit_attempt is not None and explicit_attempt > state.attempt:
                state.attempt = explicit_attempt
            elif et is EventType.TASK_RETRYING:
                state.attempt += 1
            state.started_at = None
            state.finished_at = None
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
            continue

        new_status = _STATUS_FOR_EVENT[et]
        if et is EventType.TASK_STARTED:
            if state.started_at is None:
                state.started_at = ev.occurred_at
            if state.first_started_at is None:
                state.first_started_at = ev.occurred_at
        if new_status in TERMINAL_STATUSES:
            state.finished_at = ev.occurred_at
        state.status = new_status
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
