"""The span processor in a running process, with the real OpenTelemetry SDK."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest
from eta_otel import CAPABILITIES, MappingConfig, map_spans
from eta_otel.live import EtaSpanProcessor
from eta_otel.otlp import parse_otlp_json
from opentelemetry.trace import Link, StatusCode
from otel_support import otlp_json, provider
from sdk_support import closed_port_url, stub_backend
from universal_eta import Client

SECRET = "SECRET-CONTENT"
AGENT = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "planner"}
CHAT = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "m"}
TOOL = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "fetch"}


def by_id(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["event_id"]: e for e in events}


def test_the_live_events_are_those_a_later_import_of_the_same_trace_gives() -> None:
    config = MappingConfig(extra_attributes=("app.tier",))
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, memory = provider(EtaSpanProcessor(eta, config))
        tracer = tracer_provider.get_tracer("t")
        with tracer.start_as_current_span("server request"):  # not GenAI, but the root  # noqa: SIM117
            with tracer.start_as_current_span("a", attributes={**AGENT, "app.tier": "x"}):
                with tracer.start_as_current_span("c", attributes=CHAT) as call:
                    call.set_attribute("gen_ai.usage.output_tokens", 5)
                with tracer.start_as_current_span(
                    "t",
                    attributes=TOOL,
                    links=[Link(call.get_span_context(), {"eta.dependency": True})],
                ) as tool:
                    tool.set_status(StatusCode.ERROR, SECRET)
                    tool.record_exception(RuntimeError(SECRET))
        assert eta.flush()
    imported = map_spans(parse_otlp_json(otlp_json(memory)).spans, config).events
    assert by_id(stub.events) == by_id(imported)
    assert SECRET not in json.dumps(stub.events)
    stub.validated()
    assert next(e["event_type"] for e in stub.events) == "run_started"


def test_a_running_span_is_already_a_running_task() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, _ = provider(EtaSpanProcessor(eta))
        tracer = tracer_provider.get_tracer("t")
        with tracer.start_as_current_span("a", attributes=AGENT):
            eta.flush()
            assert [e["event_type"] for e in stub.events] == ["run_started", "task_started"]


def test_attributes_set_after_the_start_still_give_a_task() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, _ = provider(EtaSpanProcessor(eta))
        with tracer_provider.get_tracer("t").start_as_current_span("late") as span:
            span.set_attributes(CHAT)
        eta.flush()
    assert [e["event_type"] for e in stub.events] == [
        "run_started",
        "task_started",
        "task_completed",
        "run_completed",
    ]


def test_cancelled_work_is_not_recorded_as_completed() -> None:
    """OpenTelemetry puts no status on a span that a CancelledError goes through."""

    async def run(tracer: Any) -> None:
        async def work() -> None:
            with tracer.start_as_current_span("a", attributes=AGENT):  # noqa: SIM117
                with tracer.start_as_current_span("c", attributes=CHAT):
                    await asyncio.sleep(30)

        task = asyncio.create_task(work())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, memory = provider(EtaSpanProcessor(eta))
        asyncio.run(run(tracer_provider.get_tracer("t")))
        eta.flush()
    assert all(s.status.status_code is StatusCode.UNSET for s in memory.get_finished_spans())
    ends = [e["event_type"] for e in stub.events if e["sequence"] >= 2]
    assert ends == ["task_cancelled", "task_cancelled", "run_completed"]
    assert stub.events[-1]["status"] == "cancelled"

    # A file of the same spans cannot show the cancellation. Its end events carry the same ids,
    # so the server keeps the first and reports a conflict instead of holding two endings.
    imported = map_spans(parse_otlp_json(otlp_json(memory)).spans).events
    file_ends = [e for e in imported if e["sequence"] >= 2]
    assert {e["event_type"] for e in file_ends} == {"task_completed", "run_completed"}
    live_ids = {e["event_id"] for e in stub.events if e["sequence"] >= 2}
    assert {e["event_id"] for e in file_ends} == live_ids


def test_an_error_the_span_never_recorded_cannot_be_seen() -> None:
    """A limit, declared in CAPABILITIES: a span ended by hand says only what was set on it."""
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, _ = provider(EtaSpanProcessor(eta))
        span = tracer_provider.get_tracer("t").start_span("c", attributes=CHAT)
        with pytest.raises(ValueError, match="unrecorded"):
            try:
                raise ValueError("unrecorded")
            finally:
                span.end()
        eta.flush()
    assert "task_completed" in [e["event_type"] for e in stub.events]
    assert any("did not record" in item and "completed" in item for item in CAPABILITIES.cannot)


def test_a_span_that_never_ends_is_never_completed() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        processor = EtaSpanProcessor(eta)
        tracer_provider, _ = provider(processor)
        tracer = tracer_provider.get_tracer("t")
        tracer.start_span("a", attributes=AGENT)
        processor.shutdown()
    assert [e["event_type"] for e in stub.events] == ["run_started", "task_started"]


def test_work_done_while_handling_an_earlier_cancellation_is_not_cancelled() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, _ = provider(EtaSpanProcessor(eta))
        tracer = tracer_provider.get_tracer("t")
        try:
            raise KeyboardInterrupt
        except KeyboardInterrupt:
            with tracer.start_as_current_span("cleanup", attributes=CHAT):
                pass
        eta.flush()
    assert "task_completed" in [e["event_type"] for e in stub.events]


def test_a_handled_exception_does_not_mislabel_a_span_ended_next_to_it() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, _ = provider(EtaSpanProcessor(eta))
        span = tracer_provider.get_tracer("t").start_span("c", attributes=CHAT)
        try:
            raise ValueError("recovered from")
        except ValueError:
            span.end()
        eta.flush()
    assert "task_completed" in [e["event_type"] for e in stub.events]


def test_an_unfinished_span_gets_no_invented_end() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        processor = EtaSpanProcessor(eta)
        tracer_provider, _ = provider(processor)
        tracer_provider.get_tracer("t").start_span("a", attributes=AGENT)
        tracer_provider.shutdown()
    assert [e["event_type"] for e in stub.events] == ["run_started", "task_started"]


def test_without_genai_spans_nothing_is_sent() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, _ = provider(EtaSpanProcessor(eta))
        with tracer_provider.get_tracer("t").start_as_current_span("GET /"):
            pass
        eta.flush()
    assert stub.requests == []


def test_a_server_that_is_down_neither_breaks_nor_slows_the_host() -> None:
    with Client(closed_port_url(), max_queue=20, flush_timeout=0.1, backoff=0.01) as eta:
        processor = EtaSpanProcessor(eta)
        tracer_provider, memory = provider(processor)
        tracer = tracer_provider.get_tracer("t")
        began = time.monotonic()
        for _ in range(200):
            with tracer.start_as_current_span("c", attributes=CHAT):
                pass
        assert time.monotonic() - began < 2.0
        assert len(memory.get_finished_spans()) == 200  # the user's own processors are untouched
        assert processor.force_flush(50) is False
        assert eta.dropped_events > 0


def test_a_disabled_client_does_nothing() -> None:
    tracer_provider, memory = provider(EtaSpanProcessor(Client(None)))
    with tracer_provider.get_tracer("t").start_as_current_span("c", attributes=CHAT):
        pass
    assert len(memory.get_finished_spans()) == 1


def test_a_fault_inside_the_processor_never_reaches_the_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import eta_otel.live

    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr(eta_otel.live, "_record", broken)
    with stub_backend() as stub, Client(stub.url) as eta:
        tracer_provider, memory = provider(EtaSpanProcessor(eta))
        with tracer_provider.get_tracer("t").start_as_current_span("c", attributes=CHAT):
            pass
        assert len(memory.get_finished_spans()) == 1
        assert stub.requests == []


def test_memory_stays_bounded() -> None:
    with stub_backend() as stub, Client(stub.url) as eta:
        processor = EtaSpanProcessor(eta, max_spans=10)
        tracer_provider, _ = provider(processor)
        tracer = tracer_provider.get_tracer("t")
        for _ in range(100):
            tracer.start_span("never ended", attributes=CHAT)
        assert len(processor._spans) <= 10 and len(processor._traces) <= 10
