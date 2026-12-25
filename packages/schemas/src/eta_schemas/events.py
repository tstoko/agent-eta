"""Canonical event schema v1 (see TECHNICAL_SPEC.md §4).

Adapters (browser, SDK, OTEL, importers) map their observations into ``CanonicalEvent``.
Nothing here is provider-specific. Optional fields stay ``None`` when unknown: never fill in
model identity, token counts or phases that were not actually observed.
"""

from __future__ import annotations

import json
import math
import re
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
        "prompt_text",
        "completion_text",
        "input_messages",
        "output_messages",
        "system_instructions",
        "tool_arguments",
        "chain_of_thought",
        "transcript",
    }
)
#: Longest text in an attribute this schema does not know. More is not a label but content.
MAX_ATTRIBUTE_TEXT: Final = 1_000
#: Deepest nesting of such an attribute.
MAX_ATTRIBUTE_DEPTH: Final = 8
#: Largest whole number: every JSON reader and every database column can hold it exactly.
MAX_INTEGER: Final = 2**53 - 1
EARLIEST: Final = datetime(1970, 1, 1, tzinfo=UTC)
LATEST: Final = datetime(2200, 1, 1, tzinfo=UTC)

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}$")]


def _require_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone offset (UTC recommended)")
    return value.astimezone(UTC)


def _within_reason(value: datetime) -> datetime:
    """Databases and languages disagree about times far away, and nobody means them."""
    try:
        value = _require_utc(value)
    except OverflowError:
        raise ValueError("timestamp out of range") from None
    if not EARLIEST <= value < LATEST:
        raise ValueError("timestamp out of range: must be from 1970 to 2199")
    return value


def _storable(value: str) -> str:
    """PostgreSQL cannot store a NUL character, and nothing can write half of a surrogate pair."""
    if "\0" in value or any("\ud800" <= c <= "\udfff" for c in value):
        raise ValueError("text contains a character that cannot be stored")
    return value


UtcDatetime = Annotated[datetime, AfterValidator(_require_utc)]
EventDatetime = Annotated[datetime, AfterValidator(_within_reason)]
#: For free text of any kind: names, labels, categories.
StorableText = Annotated[str, AfterValidator(_storable)]
Count = Annotated[int, Field(ge=0, le=MAX_INTEGER)]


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


def _content_name(key: str) -> str | None:
    """The forbidden name a key amounts to: ``promptText`` and ``gen_ai.prompt`` do as well."""
    last = re.split(r"[.:/]", key)[-1]
    for name in (key, last):
        snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace("-", "_").lower()
        if snake in CONTENT_ATTRIBUTE_KEYS:
            return snake
    return None


def _check_extra(value: Any, blocked: set[str], depth: int = 0) -> None:
    """Attributes this schema does not know, at every level."""
    if depth > MAX_ATTRIBUTE_DEPTH:
        raise ValueError(f"attributes nested deeper than {MAX_ATTRIBUTE_DEPTH} levels")
    if isinstance(value, str):
        _storable(value)
        if len(value) > MAX_ATTRIBUTE_TEXT:
            raise ValueError(
                f"text in attributes longer than {MAX_ATTRIBUTE_TEXT} characters; "
                "prompt/response content is not collected (metadata only)"
            )
    elif isinstance(value, dict):
        for key, inner in value.items():
            _storable(key)
            if (name := _content_name(key)) is not None:
                blocked.add(name)
            _check_extra(inner, blocked, depth + 1)
    elif isinstance(value, list):
        for inner in value:
            _check_extra(inner, blocked, depth + 1)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("attributes contain a number that JSON does not have")
    elif isinstance(value, int) and abs(value) > MAX_INTEGER:
        raise ValueError("attributes contain a number that is too large")


class EventAttributes(BaseModel):
    """Known optional attributes. Unknown extra keys are preserved (minus content keys)."""

    model_config = ConfigDict(extra="allow")

    input_tokens: Count | None = None
    output_tokens: Count | None = None
    input_bytes: Count | None = None
    tool_name: Annotated[StorableText, StringConstraints(max_length=200)] | None = None
    attempt: Annotated[int, Field(ge=1, le=1000)] | None = None
    resource_pool: Annotated[StorableText, StringConstraints(max_length=200)] | None = None
    complexity_bucket: Literal["small", "medium", "large", "xlarge"] | None = None
    #: Stable name of this step in its workflow's declared graph; the same in every run.
    task_key: Identifier | None = None
    #: For dependency_added/removed: the upstream task that must finish first.
    upstream_task_id: Identifier | None = None

    @model_validator(mode="after")
    def _no_content_and_bounded(self) -> EventAttributes:
        blocked: set[str] = set()
        _check_extra(self.model_extra or {}, blocked)
        if blocked:
            raise ValueError(
                "attributes contain content fields "
                f"{sorted(blocked)}; prompt/response content is not collected (metadata only)"
            )
        size = len(json.dumps(self.model_dump(mode="json"), default=str))
        if size > MAX_ATTRIBUTES_BYTES:
            raise ValueError(f"attributes too large ({size} bytes > {MAX_ATTRIBUTES_BYTES})")
        return self


SourceName = Annotated[StorableText, StringConstraints(min_length=1, max_length=100)]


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
    source_name: Annotated[StorableText, StringConstraints(min_length=1, max_length=100)] | None = (
        None
    )
    source_confidence: SourceConfidence = SourceConfidence.UNKNOWN
    provider: Annotated[StorableText, StringConstraints(max_length=100)] | None = None
    model_id: Annotated[StorableText, StringConstraints(max_length=200)] | None = None
    task_type: TaskType | None = None
    task_category: Annotated[StorableText, StringConstraints(max_length=100)] | None = None
    event_type: EventType
    #: Informational only; status is derived from event_type by the lifecycle reducer.
    status: TaskStatus | None = None
    occurred_at: EventDatetime
    observed_at: EventDatetime
    sequence: Count | None = None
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
