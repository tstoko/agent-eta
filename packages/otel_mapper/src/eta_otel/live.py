"""A span processor that reports GenAI spans of a running Python process.

Needs ``opentelemetry-sdk`` (the ``sdk`` extra). It only observes: it changes no span and leaves
every other processor and exporter in place. Events go through ``universal_eta.Client``, so
nothing here waits for the network or raises into the traced code.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from typing import Any

from universal_eta import Client

from eta_otel.mapping import (
    Link,
    MappingConfig,
    SpanRecord,
    declared_links,
    end_event,
    run_completed_event,
    run_started_event,
    start_events,
    task_id_of,
    task_type_of,
    workflow_of,
)

try:
    from opentelemetry.context import Context
    from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor
    from opentelemetry.trace import StatusCode
except ImportError as exc:  # pragma: no cover - exercised by the external install check
    raise ImportError(
        "the live processor needs OpenTelemetry: pip install 'universal-eta-otel[sdk]'"
    ) from exc

log = logging.getLogger("universal_eta")


@dataclass
class _Node:
    """What later spans need to know about an earlier one."""

    #: Its own task id, if it is a task.
    task_id: str | None
    #: Nearest task around it.
    parent_task_id: str | None
    #: Workflow named by it or around it.
    workflow_id: str | None
    started: bool = False
    #: The exception that was already being handled when the span began.
    handling: BaseException | None = None


@dataclass
class _Trace:
    root: SpanRecord | None = None
    has_tasks: bool = False
    run_started: bool = False


class EtaSpanProcessor(SpanProcessor):
    def __init__(
        self,
        client: Client,
        config: MappingConfig | None = None,
        *,
        max_spans: int = 20_000,
    ) -> None:
        self._client = client
        self._config = config or MappingConfig()
        self._max = max(1, max_spans)
        self._spans: OrderedDict[tuple[str, str], _Node] = OrderedDict()
        self._traces: OrderedDict[str, _Trace] = OrderedDict()
        self._lock = threading.RLock()

    # --- SpanProcessor -----------------------------------------------------------------------

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        try:
            with self._lock:
                self._start(_record(span), sys.exception())
        except Exception as exc:  # tracing must never break the traced code
            log.debug("could not read a span (%s)", type(exc).__name__)

    def on_end(self, span: ReadableSpan) -> None:
        # Read first: inside a ``with`` block this is the exception the span is ending on.
        ending_on = sys.exception()
        try:
            with self._lock:
                self._end(_record(span), ending_on)
        except Exception as exc:
            log.debug("could not read a span (%s)", type(exc).__name__)

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._client.flush(timeout_millis / 1000)

    def shutdown(self) -> None:
        """Flush within the client's time limit. The client stays open: it is the caller's."""
        self._client.flush()

    # --- internals ---------------------------------------------------------------------------

    def _node(self, record: SpanRecord) -> _Node:
        parent = None
        if record.parent_span_id is not None:
            parent = self._spans.get((record.trace_id, record.parent_span_id))
        around = None if parent is None else parent.task_id or parent.parent_task_id
        outer = None if parent is None else parent.workflow_id
        return _Node(None, around, outer or workflow_of(record.attributes))

    def _trace(self, trace_id: str) -> _Trace:
        trace = self._traces.get(trace_id)
        if trace is None:
            trace = self._traces[trace_id] = _Trace()
            while len(self._traces) > self._max:
                self._traces.popitem(last=False)
        return trace

    def _start(self, record: SpanRecord, handling: BaseException | None) -> None:
        node = self._node(record)
        node.handling = handling
        self._spans[record.key] = node
        while len(self._spans) > self._max:
            self._spans.popitem(last=False)
        trace = self._trace(record.trace_id)
        if record.parent_span_id is None:
            trace.root = record
        if task_type_of(record.attributes) and record.start_ns > 0:
            self._start_task(record, node, trace)

    def _start_task(self, record: SpanRecord, node: _Node, trace: _Trace) -> None:
        node.task_id = task_id_of(*record.key)
        node.started = trace.has_tasks = True
        self._start_run(trace)
        upstream = [
            known.task_id
            for key in declared_links(record)
            if (known := self._spans.get(key)) is not None and known.task_id
        ]
        workflow = node.workflow_id or self._config.workflow_id
        for event in start_events(record, node.parent_task_id, workflow, upstream):
            self._client.submit_event(event)

    def _start_run(self, trace: _Trace) -> None:
        if trace.root is None or trace.run_started:
            return
        trace.run_started = True
        workflow = workflow_of(trace.root.attributes) or self._config.workflow_id
        self._client.submit_event(run_started_event(trace.root, workflow))

    def _end(self, record: SpanRecord, ending_on: BaseException | None) -> None:
        node = self._spans.get(record.key) or self._node(record)
        trace = self._trace(record.trace_id)
        # A cancellation or interrupt passing through leaves no mark on an OpenTelemetry span.
        # Errors are not taken from here: the span records those itself.
        cancelled = (
            ending_on is not None
            and not isinstance(ending_on, Exception)
            and ending_on is not node.handling
        )
        outcome = "cancelled" if cancelled else None
        node.handling = None
        if task_type_of(record.attributes) and record.start_ns > 0:
            if not node.started:  # the operation was named only after the span began
                self._start_task(record, node, trace)
            workflow = node.workflow_id or self._config.workflow_id
            done = end_event(record, node.parent_task_id, workflow, self._config, outcome)
            if done is not None:
                self._client.submit_event(done)
        if record.parent_span_id is None and trace.has_tasks:
            trace.root = record
            self._start_run(trace)
            workflow = workflow_of(record.attributes) or self._config.workflow_id
            run = run_completed_event(record, workflow, outcome)
            if run is not None:
                self._client.submit_event(run)


def _record(span: ReadableSpan) -> SpanRecord:
    """Ids, times, status and attributes. Not the name, status text or event payloads."""
    context = span.get_span_context()
    assert context is not None
    parent = span.parent
    record = SpanRecord(
        trace_id=format(context.trace_id, "032x"),
        span_id=format(context.span_id, "016x"),
        parent_span_id=format(parent.span_id, "016x")
        if parent is not None and parent.is_valid
        else None,
        start_ns=span.start_time or 0,
        end_ns=span.end_time,
        attributes=dict(span.attributes or {}),
        links=tuple(
            Link(
                format(link.context.trace_id, "032x"),
                format(link.context.span_id, "016x"),
                dict(link.attributes or {}),
            )
            for link in span.links
        ),
    )
    if span.end_time is None:
        return record
    kinds: list[Any] = [
        (event.attributes or {}).get("exception.type")
        for event in span.events
        if event.name == "exception"
    ]
    return replace(
        record,
        error=span.status.status_code is StatusCode.ERROR,
        exception_types=tuple(k for k in kinds if isinstance(k, str)),
    )
