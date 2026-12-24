"""OpenAI Agents SDK runs as ETA tasks, through the SDK's tracing processor interface.

::

    from agents import add_trace_processor
    from universal_eta import Client
    from universal_eta.integrations.openai_agents import EtaTracingProcessor

    add_trace_processor(EtaTracingProcessor(Client("http://127.0.0.1:8000")))

The processor only adds itself: your other processors, including the SDK's default exporter to
OpenAI, stay as they are. It sends to the client's server and nowhere else. It sends ids, times,
model names, token counts, exception class names, and the names you gave your trace, agents and
tools. Inputs, outputs, tool arguments, error messages, trace metadata and group ids are never
sent. Two things are looked at without being kept: whether a tool span has an output at all (it
tells a refused call from one waiting for approval), and whether its error message is one of the
SDK's two fixed cancellation texts. Install with ``universal-eta[openai-agents]``.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

try:
    from agents.tracing import Span, Trace, TracingProcessor, get_current_span
except ImportError as exc:  # pragma: no cover - exercised by the external install check
    raise ImportError(
        "this integration needs the OpenAI Agents SDK: pip install 'universal-eta[openai-agents]'"
    ) from exc

from universal_eta._client import Client
from universal_eta._events import build_event, exact_text, label_text, new_id, slug
from universal_eta.integrations.capabilities import Capabilities

if not hasattr(TracingProcessor, "on_local_tool_start"):  # pragma: no cover - old releases
    raise ImportError("this integration needs openai-agents 0.30.0 or later")

log = logging.getLogger("universal_eta")

SOURCE_NAME = "openai-agents"
#: The messages the SDK puts on a cancelled tool span (constants of the SDK, not content).
_CANCELLED_TOOL = frozenset({"Function span cancelled", "Tool execution cancelled"})

CAPABILITIES = Capabilities(
    source="OpenAI Agents SDK tracing",
    observes=frozenset(
        {"model_identity", "run_start", "run_finish", "tool_spans", "agent_spans", "tokens"}
    ),
    conditions=(
        "model name from generation spans; for the Responses API only when the run records "
        "sensitive data (trace_include_sensitive_data, the SDK's default), and only once the "
        "call has ended",
        "tokens when the model's span reports usage",
        "model calls only for models that record a generation or response span",
        "a run waiting for tool approval is seen as waiting; resumed in the same process it "
        "continues as the same task, matched by name within the trace. Resumed elsewhere, or "
        "never, the waiting tasks stay waiting",
        "cancellation is taken from the exception that ends a span",
    ),
    cannot=(
        "costs and provider names",
        "dependencies: handoffs and nesting are not scheduling dependencies",
        "hosted tools (web search, file search, code interpreter), which run at the provider",
        "a failure the tool's own code catches and returns as a result: recorded as completed",
        "a tool timeout the SDK returns to the model as a result (timeout_behavior="
        "'error_as_result', the default): the span carries no error, so it is recorded as "
        "completed",
        "with trace_include_sensitive_data=False, a tool call refused by an input guardrail in "
        "the run's last turn: it looks like a pause for approval, so the run stays waiting",
        "guardrails, handoffs, custom, speech and MCP listing spans (not recorded as tasks)",
        "anything while tracing is disabled",
    ),
)


@dataclass
class _Paused:
    """A task waiting for approval, as it was first described."""

    task_id: str
    category: str | None
    task_key: str | None


@dataclass
class _Run:
    workflow_id: str | None
    handling: BaseException | None = None
    ended: bool = False
    #: ``_match(kind, name)`` -> the tasks paused for approval, oldest first.
    waiting: dict[tuple[str, str], list[_Paused]] = field(default_factory=dict)


@dataclass
class _Node:
    run_id: str
    parent_span_id: str | None
    kind: str
    name: str = ""
    task_id: str | None = None
    parent_task_id: str | None = None
    fields: dict[str, Any] = field(default_factory=dict)
    attributes: dict[str, Any] = field(default_factory=dict)
    #: Span id of the nearest agent around it (itself for an agent).
    agent_span_id: str | None = None
    started: bool = False
    #: An agent the runner started, whose tool calls report when they really begin.
    runner_agent: bool = False
    #: A tool call in it has not run: the run is paused for approval.
    pending: bool = False
    handling: BaseException | None = None


class EtaTracingProcessor(TracingProcessor):
    """One SDK trace is one ETA run; runner runs, agents, model calls and tools are tasks."""

    def __init__(self, client: Client, *, max_spans: int = 20_000) -> None:
        self._client = client
        self._max = max(1, max_spans)
        self._runs: OrderedDict[str, _Run] = OrderedDict()
        self._spans: OrderedDict[str, _Node] = OrderedDict()
        self._lock = threading.RLock()

    # --- TracingProcessor ----------------------------------------------------------------------
    # Every callback swallows its own faults: tracing must never break a run.

    def on_trace_start(self, trace: Trace) -> None:
        try:
            with self._lock:
                run_id = _run_id(trace.trace_id)
                known = run_id in self._runs
                run = self._run(run_id)
                run.workflow_id = slug(trace.name)
                run.handling = sys.exception()
                run.ended = False
                if not known:
                    self._emit_run(run_id, run, "run_started")
        except Exception as exc:
            _fault(exc)

    def on_trace_end(self, trace: Trace) -> None:
        ending_on = sys.exception()
        try:
            with self._lock:
                run_id = _run_id(trace.trace_id)
                run = self._run(run_id)
                run.ended = True
                if not run.waiting:
                    outcome = _outcome(ending_on, run.handling, None)
                    self._emit_run(run_id, run, "run_completed", outcome)
                run.handling = None
        except Exception as exc:
            _fault(exc)

    def on_span_start(self, span: Span[Any]) -> None:
        handling = sys.exception()
        try:
            with self._lock:
                self._span_start(span, handling)
        except Exception as exc:
            _fault(exc)

    def on_span_end(self, span: Span[Any]) -> None:
        ending_on = sys.exception()
        try:
            with self._lock:
                self._span_end(span, ending_on)
        except Exception as exc:
            _fault(exc)

    def on_agent_run_start(self, span: Span[Any]) -> None:
        try:
            with self._lock:
                if node := self._spans.get(span.span_id):
                    node.runner_agent = True
        except Exception as exc:
            _fault(exc)

    def on_model_call_start(self, span: Span[Any]) -> None:
        """A new model call means the run went on: nothing is waiting for approval."""
        try:
            with self._lock:
                for node in self._chain(span.span_id):
                    node.pending = False
        except Exception as exc:
            _fault(exc)

    def on_local_tool_start(self, span: Span[Any]) -> None:
        """The tool is about to run. Until here it may still be waiting for approval."""
        try:
            with self._lock:
                current = get_current_span()
                node = self._spans.get(current.span_id) if current is not None else None
                if node is not None and node.kind == "function" and not node.started:
                    self._start_task(node, None)
        except Exception as exc:
            _fault(exc)

    def force_flush(self) -> None:
        self._client.flush()

    def shutdown(self, timeout: float | None = None) -> None:
        """Flush within a time limit. The client stays open: it is the caller's."""
        self._client.flush(timeout)

    # --- internals -----------------------------------------------------------------------------

    def _run(self, run_id: str) -> _Run:
        run = self._runs.get(run_id)
        if run is None:
            run = self._runs[run_id] = _Run(None)
            while len(self._runs) > self._max:
                self._runs.popitem(last=False)
        return run

    def _chain(self, span_id: str | None) -> list[_Node]:
        """This span's node and those around it, innermost first."""
        found: list[_Node] = []
        while span_id is not None and (node := self._spans.get(span_id)) is not None:
            if node in found:
                break
            found.append(node)
            span_id = node.parent_span_id
        return found

    def _span_start(self, span: Span[Any], handling: BaseException | None) -> None:
        data = span.span_data
        kind = data.type
        run_id = _run_id(span.trace_id)
        parent = self._spans.get(span.parent_id) if span.parent_id else None
        node = _Node(run_id, span.parent_id, kind, handling=handling)
        if parent is not None:
            node.parent_task_id = parent.task_id or parent.parent_task_id
            node.agent_span_id = parent.agent_span_id
        self._spans[span.span_id] = node
        while len(self._spans) > self._max:
            self._spans.popitem(last=False)
        agent = self._spans.get(node.agent_span_id) if node.agent_span_id else None
        agent_id = agent.fields.get("agent_id") if agent else None

        if kind == "turn":
            for around in self._chain(span.parent_id):
                around.pending = False
            return
        if kind == "agent":
            node.agent_span_id = span.span_id
            name = label_text(data.name, 100) or "agent"
            self._describe(node, "agent_run", name, agent_id=slug(name))
        elif kind == "task":
            if node.parent_task_id is not None:
                return  # a run nested in another task: its agents already describe it
            # The runner run as a whole, kept apart from the history of single agents.
            self._describe(node, "user_defined", label_text(data.name, 100) or "run")
        elif kind in ("generation", "response"):
            name = (agent.name if agent else None) or "model_call"
            model = exact_text(getattr(data, "model", None), 200)
            self._describe(node, "model_call", name, agent_id=agent_id, model_id=model)
        elif kind == "function":
            tool = label_text(data.name, 200) or "tool"
            self._describe(node, "tool_call", tool[:100], agent_id=agent_id)
            node.attributes["tool_name"] = tool
            # A paused tool that runs again (an agent used as a tool) gets no tool-start call.
            resumed = _match(kind, node.name) in self._run(run_id).waiting
            if agent is not None and agent.runner_agent and not resumed:
                return  # starts when the runner says so; see on_local_tool_start
        else:
            return  # guardrail, handoff, custom, ...: only passes nesting through
        self._start_task(node, _iso(span.started_at))

    def _describe(self, node: _Node, task_type: str, name: str, **fields: str | None) -> None:
        node.name = name
        node.task_id = new_id("oai")
        node.fields = {"task_type": task_type, "task_category": name, **fields}
        node.attributes = {"task_key": slug(name)}

    def _start_task(self, node: _Node, at: str | None) -> None:
        run = self._run(node.run_id)
        key = _match(node.kind, node.name)
        if paused := run.waiting.get(key):
            # Resumed after approval: the same task goes on, and the pause is not its work.
            task = paused.pop(0)
            node.task_id = task.task_id
            node.fields["task_category"] = task.category
            node.attributes["task_key"] = task.task_key
            if not paused:
                del run.waiting[key]
        node.started = True
        self._emit(node, run, "task_started", at)

    def _span_end(self, span: Span[Any], ending_on: BaseException | None) -> None:
        node = self._spans.get(span.span_id)
        if node is None:
            return
        error = span.error
        outcome = _outcome(ending_on, node.handling, error)
        node.handling = None
        run = self._run(node.run_id)
        if node.task_id is not None and not node.started:
            # A tool call that never ran. With neither an error nor an output it is waiting
            # for approval; one a guardrail refused has the refusal as its output.
            if outcome == "completed" and getattr(span.span_data, "output", None) is None:
                for around in self._chain(node.parent_span_id):
                    around.pending = True
            node.task_id = None
            return
        if node.task_id is None:
            return
        if node.kind in ("generation", "response"):
            self._read_model(node, span.span_data)
        if outcome == "completed" and node.pending:
            paused = _Paused(
                node.task_id, node.fields.get("task_category"), node.attributes.get("task_key")
            )
            run.waiting.setdefault(_match(node.kind, node.name), []).append(paused)
            for around in self._chain(node.parent_span_id):
                around.pending = True
            self._emit(node, run, "task_waiting", _iso(span.ended_at))
        else:
            if outcome != "completed" and ending_on is not None:
                node.attributes["error_type"] = type(ending_on).__name__[:200]
            self._emit(node, run, f"task_{outcome}", _iso(span.ended_at))
        # A resumed run has no second trace end: the outermost span closes it.
        if run.ended and node.parent_span_id is None and not run.waiting:
            self._emit_run(node.run_id, run, "run_completed", outcome)

    def _read_model(self, node: _Node, data: Any) -> None:
        """Model name and token counts, from the only places they are."""
        response = getattr(data, "response", None)
        model = getattr(data, "model", None) or getattr(response, "model", None)
        node.fields["model_id"] = exact_text(model, 200)
        usage = getattr(data, "usage", None)
        if isinstance(usage, dict):
            for name in ("input_tokens", "output_tokens"):
                value = usage.get(name)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    node.attributes[name] = value

    def _emit(self, node: _Node, run: _Run, event_type: str, at: str | None) -> None:
        assert node.task_id is not None
        self._send(
            event_type,
            node.run_id,
            node.task_id,
            at,
            node.attributes,
            workflow_id=run.workflow_id,
            parent_task_id=node.parent_task_id,
            **node.fields,
        )

    def _emit_run(self, run_id: str, run: _Run, event_type: str, status: str | None = None) -> None:
        self._send(
            event_type,
            run_id,
            f"{run_id}.run",
            None,
            {},
            workflow_id=run.workflow_id,
            status=status,
        )

    def _send(
        self,
        event_type: str,
        run_id: str,
        task_id: str,
        at: str | None,
        attributes: dict[str, Any],
        **fields: Any,
    ) -> None:
        if not self._client.enabled:
            return
        if at is not None:
            fields["occurred_at"] = at
        self._client.submit_event(
            build_event(
                event_type=event_type,
                run_id=run_id,
                task_id=task_id,
                sequence=next(self._client._sequence),
                attributes=dict(attributes),
                source_name=SOURCE_NAME,
                **fields,
            )
        )


def _match(kind: str, name: str) -> tuple[str, str]:
    """What a resumed span is recognised by. The SDK can rename a resumed runner span."""
    return kind, "" if kind == "task" else name


def _run_id(trace_id: str) -> str:
    return "oai-" + (slug(trace_id) or "trace")[:120]


def _iso(value: str | None) -> str | None:
    """The span's own time, if it is a timestamp with a timezone."""
    try:
        at = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    return at.astimezone(UTC).isoformat() if at is not None and at.tzinfo else None


def _outcome(ending_on: BaseException | None, handling: BaseException | None, error: Any) -> str:
    """Most spans carry no error of their own, so the exception that is ending one decides.

    ``handling`` was already being handled when the span began (the run was started inside an
    ``except`` block) and says nothing about it.
    """
    raised = None if ending_on is handling else ending_on
    message = error.get("message") if isinstance(error, dict) else None
    if message in _CANCELLED_TOOL or (raised is not None and not isinstance(raised, Exception)):
        return "cancelled"
    return "failed" if raised is not None or error else "completed"


def _fault(exc: Exception) -> None:
    log.debug("could not record an agent trace event (%s)", type(exc).__name__)
