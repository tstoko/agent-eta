"""Canonical event schema v1 (see TECHNICAL_SPEC.md §4).

Adapters (browser, SDK, OTEL, importers) map their observations into ``CanonicalEvent``.
Nothing here is provider-specific. Optional fields stay ``None`` when unknown: never fill in
model identity, token counts or phases that were not actually observed.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

SCHEMA_VERSION: Final = "1.0"
SUPPORTED_SCHEMA_VERSIONS: Final = frozenset({SCHEMA_VERSION})

#: Upper bound on the serialized size of ``attributes`` for one event.
MAX_ATTRIBUTES_BYTES: Final = 16 * 1024

#: Attribute keys that would carry prompt/response content. Content capture requires explicit
#: opt-in (AGENTS.md rule 7), which does not exist in v1, so these keys are rejected outright.
CONTENT_ATTRIBUTE_KEYS: Final = frozenset(
    {
        "prompt",
        "prompts",
        "completion",
        "response",
        "response_text",
        "output_text",
        "input_text",
        "content",
        "messages",
        "message",
        "reasoning",
        "tool_input",
        "tool_output",
        "system_prompt",
    }
)

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}$")]


def _require_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone offset (UTC recommended)")
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_require_utc)]


class SourceType(StrEnum):
    BROWSER_OBSERVED = "browser_observed"
    SDK_INSTRUMENTED = "sdk_instrumented"
    OTEL_IMPORTED = "otel_imported"
    MANUAL = "manual"
    PUBLIC_DATASET = "public_dataset"
    CUSTOMER_IMPORT = "customer_import"
    BENCHMARK_RUN = "benchmark_run"


class SourceConfidence(StrEnum):
    INSTRUMENTED = "instrumented"
    OBSERVED = "observed"
    INFERRED = "inferred"
    USER_SUPPLIED = "user_supplied"
    UNKNOWN = "unknown"


class TaskType(StrEnum):
    MODEL_CALL = "model_call"
    AGENT_RUN = "agent_run"
    TOOL_CALL = "tool_call"
    USER_DEFINED = "user_defined"


class EventType(StrEnum):
    RUN_STARTED = "run_started"
    TASK_QUEUED = "task_queued"
    TASK_STARTED = "task_started"
    TASK_PROGRESS = "task_progress"
    TOOL_STARTED = "tool_started"
    TOOL_FINISHED = "tool_finished"
    TASK_WAITING = "task_waiting"
    TASK_BLOCKED = "task_blocked"
    TASK_RETRYING = "task_retrying"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    TASK_CANCELLED = "task_cancelled"
    DEPENDENCY_ADDED = "dependency_added"
    DEPENDENCY_REMOVED = "dependency_removed"
    RUN_COMPLETED = "run_completed"


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"
    BLOCKED = "blocked"
    RETRYING = "retrying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


TERMINAL_STATUSES: Final = frozenset(
    {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
)

#: Event types that describe a run rather than a task.
RUN_LEVEL_EVENTS: Final = frozenset({EventType.RUN_STARTED, EventType.RUN_COMPLETED})
DEPENDENCY_EVENTS: Final = frozenset({EventType.DEPENDENCY_ADDED, EventType.DEPENDENCY_REMOVED})


class EventAttributes(BaseModel):
    """Known optional attributes. Unknown extra keys are preserved (minus content keys)."""

    model_config = ConfigDict(extra="allow")

    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None
    input_bytes: Annotated[int, Field(ge=0)] | None = None
    tool_name: Annotated[str, StringConstraints(max_length=200)] | None = None
    attempt: Annotated[int, Field(ge=1, le=1000)] | None = None
    resource_pool: Annotated[str, StringConstraints(max_length=200)] | None = None
    complexity_bucket: Literal["small", "medium", "large", "xlarge"] | None = None
    #: Stable name of this step in its workflow's declared graph; the same in every run.
    task_key: Identifier | None = None
    #: For dependency_added/removed: the upstream task that must finish first.
    upstream_task_id: Identifier | None = None

    @model_validator(mode="after")
    def _no_content_and_bounded(self) -> EventAttributes:
        extra = self.model_extra or {}
        blocked = sorted(k for k in extra if k.lower() in CONTENT_ATTRIBUTE_KEYS)
        if blocked:
            raise ValueError(
                "attributes contain content fields "
                f"{blocked}; prompt/response content is not collected (metadata only)"
            )
        size = len(json.dumps(self.model_dump(mode="json"), default=str))
        if size > MAX_ATTRIBUTES_BYTES:
            raise ValueError(f"attributes too large ({size} bytes > {MAX_ATTRIBUTES_BYTES})")
        return self


class CanonicalEvent(BaseModel):
    """One immutable, idempotent lifecycle observation."""

    model_config = ConfigDict(extra="forbid", use_enum_values=False)

    schema_version: Literal["1.0"]
    event_id: Identifier
    #: Optional on the wire. The server derives the authoritative workspace from auth and
    #: rejects a conflicting value; it is never trusted as authority.
    workspace_id: Identifier | None = None
    run_id: Identifier
    workflow_id: Identifier | None = None
    task_id: Identifier
    parent_task_id: Identifier | None = None
    agent_id: Identifier | None = None
    source_type: SourceType
    source_name: Annotated[str, StringConstraints(min_length=1, max_length=100)] | None = None
    source_confidence: SourceConfidence = SourceConfidence.UNKNOWN
    provider: Annotated[str, StringConstraints(max_length=100)] | None = None
    model_id: Annotated[str, StringConstraints(max_length=200)] | None = None
    task_type: TaskType | None = None
    task_category: Annotated[str, StringConstraints(max_length=100)] | None = None
    event_type: EventType
    #: Informational only; status is derived from event_type by the lifecycle reducer.
    status: TaskStatus | None = None
    occurred_at: UtcDatetime
    observed_at: UtcDatetime
    sequence: Annotated[int, Field(ge=0)] | None = None
    attributes: EventAttributes = Field(default_factory=EventAttributes)

    @model_validator(mode="after")
    def _semantic_checks(self) -> CanonicalEvent:
        if self.event_type in DEPENDENCY_EVENTS:
            upstream = self.attributes.upstream_task_id
            if upstream is None:
                raise ValueError(f"{self.event_type} requires attributes.upstream_task_id")
            if upstream == self.task_id:
                raise ValueError("a task cannot depend on itself")
        if self.parent_task_id is not None and self.parent_task_id == self.task_id:
            raise ValueError("parent_task_id cannot equal task_id")
        return self

    def order_key(self) -> tuple[datetime, int, datetime, str]:
        """Stable ordering: (occurred_at, sequence, observed_at, event_id)."""
        return (self.occurred_at, self.sequence or 0, self.observed_at, self.event_id)


class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=1000)]
