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
    active_duration_seconds: float | None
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
