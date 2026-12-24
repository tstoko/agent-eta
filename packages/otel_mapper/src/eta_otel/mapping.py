"""OpenTelemetry GenAI spans to canonical events v1. Pure and versioned; no OpenTelemetry import.

Mapped against the GenAI semantic conventions release named below. Only named attributes are
ever read, so prompts, completions, tool arguments and results cannot be copied by accident.
Span names, status descriptions and exception messages are never read either.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

MAPPING_VERSION: Final = "1.0.0"
#: open-telemetry/semantic-conventions-genai, release v0.1.0 (2026-11-21).
SEMCONV_VERSION: Final = "0.1.0"
SEMCONV_COMMIT: Final = "d0e74ba6c48bcc4ded473b1828a8212f06b23753"
SEMCONV_SCHEMA_URL: Final = "https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev"

SOURCE_TYPE: Final = "otel_imported"
SOURCE_NAME: Final = "otel-mapper"

#: ``gen_ai.operation.name`` values that are work, and what kind of task each one is.
_OPERATIONS: Final = {
    "chat": "model_call",
    "generate_content": "model_call",
    "text_completion": "model_call",
    "embeddings": "model_call",
    "invoke_agent": "agent_run",
    "execute_tool": "tool_call",
}
#: ``invoke_workflow`` and ``invoke_{framework_entrypoint}``: kept apart from agent history.
_ENTRYPOINT = re.compile(r"invoke_[a-z0-9_]{1,40}")

#: Error types and exception classes that mean the work was called off rather than failed.
_CANCELLED: Final = frozenset({"cancelled", "canceled", "cancellederror", "keyboardinterrupt"})

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}")
_NOT_IDENTIFIER_CHAR = re.compile(r"[^A-Za-z0-9_.:\-]")
#: A short value without spaces or line breaks: an enum, a version or an id, never prose.
_TOKEN = re.compile(r"[A-Za-z0-9_.:\-/@+]{1,128}")
_ERROR_TYPE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:$\-]{0,199}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
#: Attribute names that hold, or look like they hold, content. They cannot be listed for copying.
_CONTENT_NAME = re.compile(
    r"prompt|message|content|completion|instruction|argument|result|quer|document|record"
    r"|description|definition|reasoning|body|input\.value|output\.value|stacktrace"
    # Refused by the server as well (``eta_schemas.CONTENT_ATTRIBUTE_KEYS``).
    r"|response(_text)?$|(in|out)put_text|tool_(in|out)put|transcript|chain_of_thought",
    re.IGNORECASE,
)


def _token(value: object) -> str | None:
    return value if isinstance(value, str) and _TOKEN.fullmatch(value) else None


def _tokens(value: object) -> list[str] | None:
    if not isinstance(value, list | tuple):
        return None
    return [t for t in map(_token, value[:20]) if t is not None] or None


def _int(value: object) -> int | None:
    ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**63
    return value if ok else None  # type: ignore[return-value]


def _number(value: object) -> float | None:
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    return value if math.isfinite(value) else None


def _bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


#: Attributes of the pinned conventions that carry no content, copied under ``otel``.
_SAFE_ATTRIBUTES: Final = {
    "gen_ai.operation.name": _token,
    "gen_ai.response.model": _token,
    "gen_ai.response.finish_reasons": _tokens,
    "gen_ai.response.status": _token,
    "gen_ai.response.time_to_first_chunk": _number,
    "gen_ai.request.stream": _bool,
    "gen_ai.request.max_tokens": _int,
    "gen_ai.request.temperature": _number,
    "gen_ai.request.top_p": _number,
    "gen_ai.request.reasoning.level": _token,
    "gen_ai.output.type": _token,
    "gen_ai.usage.cache_read.input_tokens": _int,
    "gen_ai.usage.cache_write.input_tokens": _int,
    "gen_ai.usage.reasoning.output_tokens": _int,
    "gen_ai.tool.type": _token,
    "gen_ai.agent.id": _token,
    "gen_ai.agent.version": _token,
}


def _plain(value: object) -> object:
    """A listed attribute of the host's own: a number, a flag or a short token."""
    if isinstance(value, bool):
        return value
    number = _number(value)
    return number if number is not None else _token(value)


def _label(value: object, max_length: int) -> str | None:
    """A name the developer chose (agent, tool). One line, cut to length."""
    if not isinstance(value, str):
        return None
    return _CONTROL.sub(" ", value[:max_length]).strip() or None


def _exact(value: object, max_length: int) -> str | None:
    """An identity (model, provider): one line, and never shortened into another name."""
    if not isinstance(value, str) or not 0 < len(value) <= max_length:
        return None
    return None if _CONTROL.search(value) else value


def _slug(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = _NOT_IDENTIFIER_CHAR.sub("_", value[:1000]).lstrip("_.:-").rstrip("_")
    return cleaned[:128] or None


# --- input ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Link:
    trace_id: str
    span_id: str
    attributes: Mapping[str, Any]


@dataclass(frozen=True)
class SpanRecord:
    """One span, as much of it as the mapping reads. Ids are lowercase hex."""

    trace_id: str
    span_id: str
    parent_span_id: str | None
    start_ns: int
    #: ``None`` while the span has not ended.
    end_ns: int | None
    attributes: Mapping[str, Any]
    #: Span status is ``ERROR``.
    error: bool = False
    #: ``exception.type`` of the recorded exception events; their messages are not read.
    exception_types: tuple[str, ...] = ()
    links: tuple[Link, ...] = ()

    @property
    def key(self) -> tuple[str, str]:
        return self.trace_id, self.span_id


@dataclass(frozen=True)
class MappingConfig:
    #: Further attributes of your own to keep, under ``otel``. Only numbers, flags and short
    #: values without spaces are copied.
    extra_attributes: tuple[str, ...] = ()
    #: Workflow of spans that do not name one.
    workflow_id: str | None = None

    def __post_init__(self) -> None:
        refused = sorted(k for k in self.extra_attributes if _CONTENT_NAME.search(k))
        if refused:
            raise ValueError(f"attributes that can hold content are never copied: {refused}")


# --- classification ------------------------------------------------------------------------------


def task_type_of(attributes: Mapping[str, Any]) -> str | None:
    """The task type of a span that is GenAI work, or ``None`` for any other span."""
    operation = attributes.get("gen_ai.operation.name")
    if not isinstance(operation, str):
        return None
    if operation in _OPERATIONS:
        return _OPERATIONS[operation]
    return "user_defined" if _ENTRYPOINT.fullmatch(operation) else None


def workflow_of(attributes: Mapping[str, Any]) -> str | None:
    """The workflow a span names for itself and what is nested in it."""
    named = _slug(attributes.get("eta.workflow_id"))
    if named:
        return named
    if attributes.get("gen_ai.operation.name") == "invoke_workflow":
        return _slug(attributes.get("gen_ai.agent.name"))
    return None


def _error_type(span: SpanRecord) -> str | None:
    for value in (span.attributes.get("error.type"), *span.exception_types[-1:]):
        if isinstance(value, str) and _ERROR_TYPE.fullmatch(value):
            return value
    return None


def outcome_of(span: SpanRecord) -> str:
    """``completed``, ``failed`` or ``cancelled``, from what the finished span recorded."""
    reported = span.attributes.get("error.type")
    names = [reported, *span.exception_types]
    if any(isinstance(n, str) and n.rsplit(".", 1)[-1].lower() in _CANCELLED for n in names):
        return "cancelled"
    return "failed" if span.error or reported is not None else "completed"


# --- events --------------------------------------------------------------------------------------


def run_id_of(trace_id: str) -> str:
    return f"otel-{trace_id}"


def task_id_of(trace_id: str, span_id: str) -> str:
    return f"otel-{trace_id}-{span_id}"


def _event_id(span: SpanRecord, event_type: str, extra: str = "") -> str:
    """The same span always gives the same id, so sending a trace twice changes nothing.

    A task ends once, so its end has one id whatever the outcome: a second report that differs
    (a file cannot show a cancellation that live capture saw) is refused as a conflict.
    """
    ending = event_type in ("task_completed", "task_failed", "task_cancelled")
    key = "|".join((span.trace_id, span.span_id, "task_end" if ending else event_type, extra))
    return "otel-" + hashlib.sha256(key.encode()).hexdigest()[:40]


def _iso(ns: int) -> str:
    return (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=ns // 1000)).isoformat()


def _event(
    span: SpanRecord,
    event_type: str,
    at_ns: int,
    task_id: str,
    sequence: int,
    extra_key: str = "",
    **fields: Any,
) -> dict[str, Any]:
    at = _iso(at_ns)
    return {
        "schema_version": "1.0",
        "event_id": _event_id(span, event_type, extra_key),
        "run_id": run_id_of(span.trace_id),
        "task_id": task_id,
        "source_type": SOURCE_TYPE,
        "source_name": SOURCE_NAME,
        "source_confidence": "instrumented",
        "event_type": event_type,
        "occurred_at": at,
        # A span does not say when it was observed. The server stamps ``received_at`` itself,
        # which keeps the arrival time. This machine's clock here would make every re-import
        # differ from the stored event: a conflict instead of a duplicate.
        "observed_at": at,
        "sequence": sequence,
        **{k: v for k, v in fields.items() if v is not None},
    }


def _task_fields(
    span: SpanRecord, parent_task_id: str | None, workflow_id: str | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    a = span.attributes
    task_type = task_type_of(a)
    operation = _token(a.get("gen_ai.operation.name"))
    agent = _label(a.get("gen_ai.agent.name"), 100)
    tool = _label(a.get("gen_ai.tool.name"), 200)
    own = tool if task_type == "tool_call" else agent if task_type != "model_call" else None
    category = _label(a.get("eta.task_category"), 100) or (own or operation or "")[:100]
    complexity = a.get("eta.complexity_bucket")
    fields = {
        "workflow_id": workflow_id,
        "parent_task_id": parent_task_id,
        "agent_id": _slug(agent) or _slug(a.get("gen_ai.agent.id")),
        "provider": _exact(a.get("gen_ai.provider.name"), 100),
        "model_id": _exact(a.get("gen_ai.request.model"), 200),
        "task_type": task_type,
        "task_category": category,
    }
    attributes = {
        "tool_name": tool,
        "task_key": _slug(a.get("eta.task_key")) or _slug(category),
        "resource_pool": _exact(a.get("eta.resource_pool"), 200),
        "complexity_bucket": complexity
        if complexity in ("small", "medium", "large", "xlarge")
        else None,
        "otel_mapping_version": MAPPING_VERSION,
        "otel_semconv_version": SEMCONV_VERSION,
    }
    return fields, {k: v for k, v in attributes.items() if v is not None}


def start_events(
    span: SpanRecord,
    parent_task_id: str | None,
    workflow_id: str | None,
    dependencies: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """What is known when a GenAI span begins. ``dependencies`` are upstream task ids."""
    task_id = task_id_of(*span.key)
    fields, attributes = _task_fields(span, parent_task_id, workflow_id)
    events = [
        _event(
            span,
            "dependency_added",
            span.start_ns,
            task_id,
            0,
            upstream,
            attributes={**attributes, "upstream_task_id": upstream},
            **fields,
        )
        for upstream in sorted(set(dependencies))
    ]
    events.append(
        _event(span, "task_started", span.start_ns, task_id, 1, attributes=attributes, **fields)
    )
    return events


def end_event(
    span: SpanRecord,
    parent_task_id: str | None,
    workflow_id: str | None,
    config: MappingConfig,
    outcome: str | None = None,
) -> dict[str, Any] | None:
    """How a finished GenAI span ended, or ``None`` if its end cannot be trusted."""
    if span.end_ns is None or span.end_ns < span.start_ns:
        return None
    a = span.attributes
    outcome = outcome or outcome_of(span)
    fields, attributes = _task_fields(span, parent_task_id, workflow_id)
    fields["model_id"] = fields["model_id"] or _exact(a.get("gen_ai.response.model"), 200)
    kept: dict[str, Any] = {}
    for name, clean in _SAFE_ATTRIBUTES.items():
        if (value := clean(a.get(name))) is not None:
            kept[name] = value
    for name in config.extra_attributes:
        if (own := _plain(a.get(name))) is not None:
            kept[name] = own
    attributes |= {
        k: v
        for k, v in (
            ("input_tokens", _int(a.get("gen_ai.usage.input_tokens"))),
            ("output_tokens", _int(a.get("gen_ai.usage.output_tokens"))),
            ("error_type", None if outcome == "completed" else _error_type(span)),
            ("otel", kept or None),
        )
        if v is not None
    }
    return _event(
        span,
        f"task_{outcome}",
        span.end_ns,
        task_id_of(*span.key),
        2,
        attributes=attributes,
        **fields,
    )


def run_started_event(root: SpanRecord, workflow_id: str | None) -> dict[str, Any]:
    run = run_id_of(root.trace_id)
    return _event(root, "run_started", root.start_ns, f"{run}.run", 0, workflow_id=workflow_id)


def run_completed_event(
    root: SpanRecord, workflow_id: str | None, outcome: str | None = None
) -> dict[str, Any] | None:
    if root.end_ns is None or root.end_ns < root.start_ns:
        return None
    run = run_id_of(root.trace_id)
    return _event(
        root,
        "run_completed",
        root.end_ns,
        f"{run}.run",
        3,
        workflow_id=workflow_id,
        status=outcome or outcome_of(root),
    )


def declared_links(span: SpanRecord) -> list[tuple[str, str]]:
    """Spans this one says it depends on: links within the trace marked ``eta.dependency``.

    A link alone means "related", and nesting means "inside": neither orders any work.
    """
    return [
        (link.trace_id, link.span_id)
        for link in span.links
        if link.attributes.get("eta.dependency") is True
        and link.trace_id == span.trace_id
        and link.span_id != span.span_id
    ]


# --- a whole set of spans ------------------------------------------------------------------------


@dataclass
class MappingResult:
    events: list[dict[str, Any]] = field(default_factory=list)
    #: GenAI spans that became tasks.
    mapped_spans: int = 0
    #: Spans that are not GenAI work, or an operation that is not mapped.
    other_spans: int = 0
    #: Mapped spans without an end: their tasks stay running.
    unfinished_spans: int = 0
    #: Mapped spans with no start time, or an end before the start.
    invalid_spans: int = 0


def map_spans(spans: Iterable[SpanRecord], config: MappingConfig | None = None) -> MappingResult:
    """Map spans of any number of traces. The result does not depend on their order."""
    config = config or MappingConfig()
    by_key: dict[tuple[str, str], SpanRecord] = {}
    for span in spans:
        known = by_key.get(span.key)
        # A span exported twice counts once; the finished copy says more.
        if known is None or (known.end_ns is None and span.end_ns is not None):
            by_key[span.key] = span

    def ancestors(span: SpanRecord) -> list[SpanRecord]:
        found: list[SpanRecord] = []
        seen = {span.key}
        while span.parent_span_id is not None:
            key = (span.trace_id, span.parent_span_id)
            if key in seen or key not in by_key:
                break
            seen.add(key)
            span = by_key[key]
            found.append(span)
        return found

    result = MappingResult()
    tasks = {k for k, s in by_key.items() if s.start_ns > 0 and task_type_of(s.attributes)}
    traces = {trace_id for trace_id, _ in tasks}

    def workflow(chain: list[SpanRecord]) -> str | None:
        named = (workflow_of(s.attributes) for s in reversed(chain))  # outermost wins
        return next((w for w in named if w), config.workflow_id)

    for key in sorted(by_key):
        span = by_key[key]
        chain = [span, *ancestors(span)]
        if span.parent_span_id is None and span.trace_id in traces and span.start_ns > 0:
            result.events.append(run_started_event(span, workflow(chain)))
            done = run_completed_event(span, workflow(chain))
            if done is not None:
                result.events.append(done)
        if key not in tasks:
            if task_type_of(span.attributes):
                result.invalid_spans += 1  # GenAI work without a start time
            else:
                result.other_spans += 1
            continue
        result.mapped_spans += 1
        parent = next((task_id_of(*s.key) for s in chain[1:] if s.key in tasks), None)
        named = workflow(chain)
        dependencies = [task_id_of(*k) for k in declared_links(span) if k in tasks]
        result.events += start_events(span, parent, named, dependencies)
        done = end_event(span, parent, named, config)
        if done is not None:
            result.events.append(done)
        elif span.end_ns is None:
            result.unfinished_spans += 1
        else:
            result.invalid_spans += 1
    result.events.sort(key=lambda e: (e["occurred_at"], e["sequence"], e["event_id"]))
    return result
