"""The OpenAI Agents SDK integration, with the real SDK and a local stand-in for the model.

No test here calls an OpenAI model or any server but the stub on this machine.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import pytest
from agents import (
    Agent,
    GuardrailFunctionOutput,
    RunConfig,
    RunContextWrapper,
    Runner,
    ToolGuardrailFunctionOutput,
    function_tool,
    input_guardrail,
    tool_input_guardrail,
)
from agents.items import ModelResponse, TResponseInputItem
from agents.models.interface import Model
from agents.run_error_handlers import RunErrorHandlerResult
from agents.testing import assistant_message, function_call
from agents.tracing import (
    TracingProcessor,
    custom_span,
    function_span,
    generation_span,
    get_trace_processors,
    response_span,
    set_trace_processors,
    trace,
)
from agents.usage import Usage
from eta_api.reducer import reduce_run, reduce_task
from eta_schemas import CanonicalEvent
from openai.types.responses import Response
from sdk_support import StubBackend, closed_port_url, stub_backend
from universal_eta import Client
from universal_eta.integrations.openai_agents import CAPABILITIES, EtaTracingProcessor

SECRET = "SECRET-CONTENT"


class FakeModel(Model):
    """A scripted model that records a generation span, as the SDK's own chat model does."""

    def __init__(self, *turns: Any, name: str = "fake-model", delay: float = 0.0) -> None:
        self.turns = list(turns)
        self.name = name
        self.delay = delay

    async def get_response(
        self,
        system_instructions: str | None,
        input: str | list[TResponseInputItem],
        model_settings: Any,
        tools: Any,
        output_schema: Any,
        handoffs: Any,
        tracing: Any,
        **kwargs: Any,
    ) -> ModelResponse:
        with generation_span(model=self.name, disabled=tracing.is_disabled()) as span:
            await asyncio.sleep(self.delay)
            turn = self.turns.pop(0)
            if isinstance(turn, BaseException):
                raise turn
            span.span_data.input = [{"role": "user", "content": SECRET}]
            span.span_data.output = [{"content": SECRET}]
            span.span_data.usage = {"input_tokens": 11, "output_tokens": 7}
            return ModelResponse(output=turn, usage=Usage(requests=1), response_id=None)

    async def stream_response(self, *args: Any, **kwargs: Any) -> Any:
        tracing = args[6]
        response = await self.get_response(*args[:7])
        del tracing
        from openai.types.responses import ResponseCompletedEvent

        yield ResponseCompletedEvent(
            type="response.completed",
            sequence_number=0,
            response=Response.model_construct(
                id="r", output=response.output, usage=None, model=self.name
            ),
        )


def call(name: str, arguments: str = "{}", call_id: str = "c1") -> Any:
    return function_call(name, arguments, call_id=call_id)


def say(text: str = SECRET) -> list[Any]:
    return [assistant_message(text)]


@function_tool
def lookup(query: str = "x") -> str:
    """Looks something up."""
    return SECRET


@function_tool
def broken() -> str:
    """Fails; the model is told."""
    raise ValueError(SECRET)


@function_tool(failure_error_function=None)
def fatal() -> str:
    """Fails and ends the run."""
    raise KeyError(SECRET)


@function_tool
async def slow() -> str:
    """Takes a long time."""
    await asyncio.sleep(30)
    return "done"


@function_tool(needs_approval=True)
def guarded() -> str:
    """Needs a person to say yes."""
    return SECRET


@dataclass
class Recorded:
    stub: StubBackend
    eta: Client
    processor: EtaTracingProcessor
    _events: list[CanonicalEvent] = field(default_factory=list)

    def events(self) -> list[CanonicalEvent]:
        self.eta.flush()
        return self.stub.validated()

    def kinds(self, task_id: str) -> list[str]:
        return [e.event_type.value for e in self.events() if e.task_id == task_id]

    def tasks(self) -> dict[str, Any]:
        """Reduced task state by ``type:category``; runner runs are ``user_defined``."""
        grouped: dict[str, list[CanonicalEvent]] = {}
        for event in self.events():
            if not event.task_id.endswith(".run"):
                grouped.setdefault(event.task_id, []).append(event)
        found: dict[str, Any] = {}
        for task_id, mine in grouped.items():
            state = reduce_task(task_id, mine[0].run_id, mine)
            name = f"{state.task_type}:{state.task_category}"
            while name in found:
                name += "'"
            found[name] = state
        return found

    def statuses(self) -> dict[str, str]:
        return {name: state.status.value for name, state in self.tasks().items()}

    def run_status(self) -> str:
        events = self.events()
        run_id = events[0].run_id
        return reduce_run(run_id, [e for e in events if e.task_id.endswith(".run")]).status

    def assert_no_content(self) -> None:
        self.eta.flush()
        assert SECRET not in json.dumps(self.stub.events)


@contextmanager
def recording() -> Iterator[Recorded]:
    """Only our processor is registered, so nothing can be exported anywhere else."""
    before = get_trace_processors()
    with stub_backend() as stub, Client(stub.url) as eta:
        processor = EtaTracingProcessor(eta)
        set_trace_processors([processor])
        try:
            yield Recorded(stub, eta, processor)
        finally:
            set_trace_processors(list(before))


def test_an_agent_run_with_a_model_call_and_a_tool() -> None:
    agent = Agent(
        name="researcher",
        instructions=SECRET,
        tools=[lookup],
        model=FakeModel([call("lookup", json.dumps({"query": SECRET}))], say()),
    )
    with recording() as rec:
        asyncio.run(Runner.run(agent, SECRET))
        tasks = rec.tasks()
        events = rec.events()
        rec.assert_no_content()
        assert rec.statuses() == {
            "user_defined:Agent workflow": "completed",
            "agent_run:researcher": "completed",
            "model_call:researcher": "completed",
            "tool_call:lookup": "completed",
            "model_call:researcher'": "completed",
        }
        assert rec.run_status() == "completed"
    run, agent_task = tasks["user_defined:Agent workflow"], tasks["agent_run:researcher"]
    assert agent_task.parent_task_id == run.task_id
    assert tasks["model_call:researcher"].parent_task_id == agent_task.task_id
    assert tasks["tool_call:lookup"].parent_task_id == agent_task.task_id
    assert tasks["tool_call:lookup"].agent_id == agent_task.agent_id == "researcher"
    assert tasks["model_call:researcher"].model_id == "fake-model"
    assert tasks["model_call:researcher"].provider is None
    assert {e.source_type.value for e in events} == {"sdk_instrumented"}
    assert {e.source_name for e in events} == {"openai-agents"}
    assert {e.workflow_id for e in events} == {"Agent_workflow"}
    assert not [e for e in events if e.event_type.value.startswith("dependency")]
    done = [e for e in events if e.task_id == tasks["model_call:researcher"].task_id][-1]
    assert (done.attributes.input_tokens, done.attributes.output_tokens) == (11, 7)
    assert not [e for e in events if e.event_type.value.startswith("tool_")]


def test_the_trace_name_is_the_workflow_and_nothing_else_of_the_trace_is_sent() -> None:
    async def run() -> None:
        with trace("nightly report", group_id=SECRET, metadata={"user": SECRET}):  # noqa: SIM117
            with custom_span(SECRET, data={"payload": SECRET}):
                await Runner.run(Agent(name="a", model=FakeModel(say())), SECRET)

    with recording() as rec:
        asyncio.run(run())
        rec.assert_no_content()
        assert {e.workflow_id for e in rec.events()} == {"nightly_report"}


def test_a_handoff_gives_two_agents_and_no_dependency() -> None:
    writer = Agent(name="writer", model=FakeModel(say()))
    researcher = Agent(
        name="researcher", handoffs=[writer], model=FakeModel([call("transfer_to_writer")])
    )
    with recording() as rec:
        asyncio.run(Runner.run(researcher, "p"))
        tasks = rec.tasks()
        assert tasks["agent_run:writer"].status.value == "completed"
        assert tasks["agent_run:researcher"].status.value == "completed"
        assert tasks["agent_run:writer"].upstream == {}
        assert (
            tasks["agent_run:writer"].parent_task_id == tasks["user_defined:Agent workflow"].task_id
        )


def test_a_tool_error_that_the_model_is_told_about_fails_only_the_tool() -> None:
    agent = Agent(name="a", tools=[broken], model=FakeModel([call("broken")], say()))
    with recording() as rec:
        asyncio.run(Runner.run(agent, "p"))
        rec.assert_no_content()
        statuses = rec.statuses()
        assert statuses["tool_call:broken"] == "failed"
        assert statuses["agent_run:a"] == "completed"
        assert rec.run_status() == "completed"


@pytest.mark.parametrize(
    ("agent", "failed_part"),
    [
        (
            lambda: Agent(name="a", tools=[fatal], model=FakeModel([call("fatal")])),
            "tool_call:fatal",
        ),
        (lambda: Agent(name="a", model=FakeModel(RuntimeError(SECRET))), "model_call:a"),
    ],
)
def test_an_error_that_ends_the_run_fails_everything_around_it(
    agent: Any, failed_part: str
) -> None:
    with recording() as rec:
        with pytest.raises(Exception, match=SECRET):
            asyncio.run(Runner.run(agent(), "p"))
        rec.assert_no_content()
        statuses = rec.statuses()
        assert statuses[failed_part] == "failed"
        assert statuses["agent_run:a"] == "failed"
        assert statuses["user_defined:Agent workflow"] == "failed"
        assert rec.run_status() == "failed"


def test_running_out_of_turns_is_a_failure() -> None:
    agent = Agent(name="a", tools=[lookup], model=FakeModel([call("lookup")], say()))
    with recording() as rec:
        with pytest.raises(Exception, match="Max turns"):
            asyncio.run(Runner.run(agent, "p", max_turns=1))
        assert rec.statuses()["agent_run:a"] == "failed"
        assert rec.statuses()["user_defined:Agent workflow"] == "failed"


def test_a_handled_turn_limit_fails_the_agent_but_not_the_run() -> None:
    agent = Agent(name="a", tools=[lookup], model=FakeModel([call("lookup")], say()))
    handlers = {"max_turns": lambda _: RunErrorHandlerResult(final_output="fallback")}
    with recording() as rec:
        asyncio.run(Runner.run(agent, "p", max_turns=1, error_handlers=handlers))
        assert rec.statuses()["agent_run:a"] == "failed"
        assert rec.statuses()["user_defined:Agent workflow"] == "completed"


def test_a_guardrail_that_trips_fails_the_run() -> None:
    @input_guardrail
    async def refuse(
        ctx: RunContextWrapper[Any], agent: Any, given: Any
    ) -> GuardrailFunctionOutput:
        return GuardrailFunctionOutput(output_info=SECRET, tripwire_triggered=True)

    agent = Agent(name="a", input_guardrails=[refuse], model=FakeModel(say(), delay=0.2))
    with recording() as rec:
        with pytest.raises(Exception, match="Guardrail"):
            asyncio.run(Runner.run(agent, "p"))
        rec.assert_no_content()
        assert "completed" not in {
            status
            for name, status in rec.statuses().items()
            if name.startswith(("agent_run", "user_defined"))
        }


async def cancel_soon(coroutine: Any) -> None:
    task = asyncio.create_task(coroutine)
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)


@pytest.mark.parametrize(
    ("agent", "cancelled_part"),
    [
        (lambda: Agent(name="a", model=FakeModel(say(), delay=30)), "model_call:a"),
        (
            lambda: Agent(name="a", tools=[slow], model=FakeModel([call("slow")])),
            "tool_call:slow",
        ),
    ],
)
def test_a_cancelled_run_is_never_recorded_as_completed(agent: Any, cancelled_part: str) -> None:
    with recording() as rec:
        asyncio.run(cancel_soon(Runner.run(agent(), "p")))
        statuses = rec.statuses()
        assert statuses[cancelled_part] == "cancelled"
        assert statuses["agent_run:a"] == "cancelled"
        assert statuses["user_defined:Agent workflow"] == "cancelled"
        assert rec.run_status() == "cancelled"


def test_cancelling_a_streamed_run() -> None:
    agent = Agent(name="a", tools=[slow], model=FakeModel([call("slow")]))

    async def run() -> None:
        result = Runner.run_streamed(agent, "p")

        async def consume() -> None:
            async for _ in result.stream_events():
                pass

        consumer = asyncio.create_task(consume())
        await asyncio.sleep(0.2)
        result.cancel()
        await consumer
        await asyncio.sleep(0.05)

    with recording() as rec:
        asyncio.run(run())
        assert set(rec.statuses().values()) <= {"cancelled", "completed"}
        assert rec.statuses()["agent_run:a"] == "cancelled"
        assert rec.statuses()["user_defined:Agent workflow"] == "cancelled"


def test_a_run_inside_an_except_block_is_not_mistaken_for_a_failure() -> None:
    async def run() -> None:
        try:
            raise KeyError("earlier")
        except KeyError:
            await Runner.run(Agent(name="a", model=FakeModel(say())), "p")

    with recording() as rec:
        asyncio.run(run())
        assert set(rec.statuses().values()) == {"completed"}
        assert rec.run_status() == "completed"


def test_run_sync() -> None:
    with recording() as rec:
        Runner.run_sync(Agent(name="a", model=FakeModel(say())), "p")
        assert set(rec.statuses().values()) == {"completed"}


def test_a_run_waiting_for_approval_is_waiting_and_resumes_as_the_same_tasks() -> None:
    model = FakeModel([call("guarded")], say())
    agent = Agent(name="a", tools=[guarded], model=model)

    async def first() -> Any:
        return await Runner.run(agent, "p")

    with recording() as rec:
        result = asyncio.run(first())
        assert len(result.interruptions) == 1
        paused = rec.tasks()
        assert paused["agent_run:a"].status.value == "waiting"
        assert paused["user_defined:Agent workflow"].status.value == "waiting"
        assert "tool_call:guarded" not in paused  # it has not run
        assert rec.run_status() == "running"

        time.sleep(0.3)  # the person thinks
        state = result.to_state()
        state.approve(result.interruptions[0])
        asyncio.run(Runner.run(agent, state))
        rec.assert_no_content()
        tasks = rec.tasks()
        assert tasks["agent_run:a"].status.value == "completed"
        assert tasks["agent_run:a"].task_id == paused["agent_run:a"].task_id
        assert tasks["tool_call:guarded"].status.value == "completed"
        assert tasks["user_defined:Agent workflow"].status.value == "completed"
        assert rec.run_status() == "completed"
        active = tasks["agent_run:a"].active_duration_seconds
        assert active is not None and active < 0.25  # the wait is not counted as work
        assert tasks["agent_run:a"].waiting_seconds >= 0.3


@tool_input_guardrail
def refuse_input(data: Any) -> ToolGuardrailFunctionOutput:
    return ToolGuardrailFunctionOutput.reject_content(SECRET)


@function_tool(tool_input_guardrails=[refuse_input])
def screened() -> str:
    return SECRET


def test_a_tool_call_refused_by_its_guardrail_is_not_a_wait_for_approval() -> None:
    agent = Agent(
        name="a",
        tools=[screened],
        tool_use_behavior="stop_on_first_tool",
        model=FakeModel([call("screened")]),
    )
    with recording() as rec:
        asyncio.run(Runner.run(agent, "p"))
        rec.assert_no_content()
        statuses = rec.statuses()
        assert "tool_call:screened" not in statuses  # it never ran
        assert statuses["agent_run:a"] == "completed"
        assert rec.run_status() == "completed"


def test_without_sensitive_data_a_pause_for_approval_is_still_a_wait() -> None:
    agent = Agent(name="a", tools=[guarded], model=FakeModel([call("guarded")]))
    with recording() as rec:
        config = RunConfig(trace_include_sensitive_data=False)
        asyncio.run(Runner.run(agent, "p", run_config=config))
        assert rec.statuses()["agent_run:a"] == "waiting"
        assert rec.run_status() == "running"


def asks_inner(*turns: Any) -> Any:
    inner = Agent(name="inner", tools=[guarded], model=FakeModel(*turns))
    return inner.as_tool(tool_name="ask_inner", tool_description="asks")


@pytest.mark.parametrize("calls", [1, 2])
def test_an_agent_tool_paused_for_approval_finishes_when_resumed(calls: int) -> None:
    inner_turns = [[call("guarded", call_id=f"i{i}")] for i in range(calls)]
    tool = asks_inner(*inner_turns, *(say() for _ in range(calls)))
    asks = [call("ask_inner", '{"input": "q"}', call_id=f"o{i}") for i in range(calls)]
    outer = Agent(name="outer", tools=[tool], model=FakeModel(asks, say()))

    with recording() as rec:
        result = asyncio.run(Runner.run(outer, "p"))
        assert len(result.interruptions) == calls
        paused = [s for n, s in rec.tasks().items() if n.startswith("tool_call:ask_inner")]
        assert [s.status.value for s in paused] == ["waiting"] * calls

        time.sleep(0.3)
        state = result.to_state()
        for interruption in result.interruptions:
            state.approve(interruption)
        result = asyncio.run(Runner.run(outer, state))
        assert not result.interruptions
        rec.assert_no_content()
        tasks = rec.tasks()
        assert {n: s.status.value for n, s in tasks.items() if s.status.value != "completed"} == {}
        assert rec.run_status() == "completed"
        resumed = [s for n, s in tasks.items() if n.startswith("tool_call:ask_inner")]
        assert {s.task_id for s in resumed} == {s.task_id for s in paused}
        for state in resumed:
            assert state.active_duration_seconds is not None
            assert state.active_duration_seconds < 0.25 and state.waiting_seconds >= 0.3


def test_a_run_paused_inside_your_own_trace_resumes_outside_it() -> None:
    """The SDK then names the resumed runner span after the trace, not as it did at first."""
    agent = Agent(name="a", tools=[guarded], model=FakeModel([call("guarded")], say()))

    async def first() -> Any:
        with trace("mine"):
            return await Runner.run(agent, "p")

    with recording() as rec:
        result = asyncio.run(first())
        paused = rec.tasks()["user_defined:Agent workflow"].task_id
        state = result.to_state()
        state.approve(result.interruptions[0])
        asyncio.run(Runner.run(agent, state))
        statuses = rec.statuses()
        assert statuses == {
            "user_defined:Agent workflow": "completed",
            "agent_run:a": "completed",
            "model_call:a": "completed",
            "model_call:a'": "completed",
            "tool_call:guarded": "completed",
        }
        assert rec.tasks()["user_defined:Agent workflow"].task_id == paused
        assert rec.run_status() == "completed"


def test_a_resumed_run_that_then_fails_is_failed() -> None:
    agent = Agent(
        name="a", tools=[guarded], model=FakeModel([call("guarded")], RuntimeError(SECRET))
    )
    with recording() as rec:
        result = asyncio.run(Runner.run(agent, "p"))
        state = result.to_state()
        state.approve(result.interruptions[0])
        with pytest.raises(Exception, match=SECRET):
            asyncio.run(Runner.run(agent, state))
        assert rec.statuses()["agent_run:a"] == "failed"
        assert rec.run_status() == "failed"


def test_a_tool_that_raises_cancellation_itself_is_cancelled_not_failed() -> None:
    @function_tool
    async def gives_up() -> str:
        raise asyncio.CancelledError

    agent = Agent(name="a", tools=[gives_up], model=FakeModel([call("gives_up")], say()))
    with recording() as rec:
        asyncio.run(Runner.run(agent, "p"))
        assert rec.statuses()["tool_call:gives_up"] == "cancelled"


def test_a_timeout_the_sdk_turns_into_a_result_looks_completed() -> None:
    """A limit of the source, declared in CAPABILITIES: the span carries no error."""

    @function_tool(timeout=0.05)
    async def too_slow() -> str:
        await asyncio.sleep(1)
        return "x"

    agent = Agent(name="a", tools=[too_slow], model=FakeModel([call("too_slow")], say()))
    with recording() as rec:
        asyncio.run(Runner.run(agent, "p"))
        assert rec.statuses()["tool_call:too_slow"] == "completed"
    assert any("timeout_behavior" in item for item in CAPABILITIES.cannot)


def test_an_agent_used_as_a_tool_nests_below_the_tool() -> None:
    inner = Agent(name="inner", model=FakeModel(say()))
    outer = Agent(
        name="outer",
        tools=[inner.as_tool(tool_name="ask_inner", tool_description="asks")],
        model=FakeModel([call("ask_inner", '{"input": "q"}')], say()),
    )
    with recording() as rec:
        asyncio.run(Runner.run(outer, "p"))
        tasks = rec.tasks()
        assert [n for n in tasks if n.startswith("user_defined")] == ["user_defined:Agent workflow"]
        assert tasks["tool_call:ask_inner"].parent_task_id == tasks["agent_run:outer"].task_id
        assert tasks["agent_run:inner"].parent_task_id == tasks["tool_call:ask_inner"].task_id


def test_concurrent_runs_stay_apart() -> None:
    async def run() -> None:
        await asyncio.gather(
            *(
                Runner.run(Agent(name=f"a{i}", model=FakeModel(say(), delay=0.05)), "p")
                for i in range(5)
            )
        )

    with recording() as rec:
        asyncio.run(run())
        events = rec.events()
        by_run: dict[str, set[str]] = {}
        for event in events:
            if event.task_category and event.task_category.startswith("a") and event.agent_id:
                by_run.setdefault(event.run_id, set()).add(event.agent_id)
        assert len(by_run) == 5 and all(len(agents) == 1 for agents in by_run.values())


def test_manual_spans_of_your_own_are_recorded() -> None:
    with recording() as rec:
        with trace("manual"), function_span("my_step", input=SECRET, output=SECRET):
            pass
        rec.assert_no_content()
        assert rec.statuses() == {"tool_call:my_step": "completed"}


def test_only_model_name_and_usage_are_read_from_a_response() -> None:
    response = Response.model_construct(id="resp_1", model="served-model", output=[SECRET])
    with recording() as rec:
        with trace("t"), response_span(response=response) as span:
            span.span_data.input = SECRET
            span.span_data.usage = {"input_tokens": 3, "output_tokens": 4}
        rec.assert_no_content()
        (task,) = rec.tasks().values()
        assert (task.task_type, task.model_id, task.provider) == (
            "model_call",
            "served-model",
            None,
        )


def test_without_sensitive_data_the_same_tasks_are_recorded() -> None:
    agent = Agent(name="a", tools=[lookup], model=FakeModel([call("lookup")], say()))
    with recording() as rec:
        asyncio.run(
            Runner.run(agent, "p", run_config=RunConfig(trace_include_sensitive_data=False))
        )
        assert set(rec.statuses().values()) == {"completed"}
        assert "tool_call:lookup" in rec.statuses()


def test_your_other_processors_keep_working() -> None:
    class Mine(TracingProcessor):
        ended = 0

        def on_trace_start(self, trace: Any) -> None: ...
        def on_trace_end(self, trace: Any) -> None: ...
        def on_span_start(self, span: Any) -> None: ...

        def on_span_end(self, span: Any) -> None:
            self.ended += 1

        def shutdown(self) -> None: ...
        def force_flush(self) -> None: ...

    from agents.tracing import add_trace_processor

    before = get_trace_processors()
    mine = Mine()
    set_trace_processors([mine])
    try:
        with stub_backend() as stub, Client(stub.url) as eta:
            add_trace_processor(EtaTracingProcessor(eta))
            assert get_trace_processors()[0] is mine
            asyncio.run(Runner.run(Agent(name="a", model=FakeModel(say())), "p"))
            eta.flush()
            assert mine.ended > 0 and stub.events
            assert {r["path"] for r in stub.requests} == {"/v1/events"}
    finally:
        set_trace_processors(list(before))


def test_a_server_that_is_down_does_not_touch_the_agent() -> None:
    before = get_trace_processors()
    with Client(closed_port_url(), flush_timeout=0.1, backoff=0.01) as eta:
        processor = EtaTracingProcessor(eta)
        set_trace_processors([processor])
        try:
            began = time.monotonic()
            result = asyncio.run(Runner.run(Agent(name="a", model=FakeModel(say("ok"))), "p"))
            assert result.final_output == "ok"
            assert time.monotonic() - began < 2.0
            processor.force_flush()
            processor.shutdown(timeout=0.1)
        finally:
            set_trace_processors(list(before))


def test_a_disabled_client_does_nothing() -> None:
    before = get_trace_processors()
    set_trace_processors([EtaTracingProcessor(Client(None))])
    try:
        asyncio.run(Runner.run(Agent(name="a", model=FakeModel(say())), "p"))
    finally:
        set_trace_processors(list(before))


def test_a_fault_inside_the_processor_never_reaches_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken_emit(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("bug")

    with recording():
        monkeypatch.setattr(EtaTracingProcessor, "_emit", broken_emit)
        result = asyncio.run(Runner.run(Agent(name="a", model=FakeModel(say("ok"))), "p"))
        assert result.final_output == "ok"


def test_memory_stays_bounded() -> None:
    with recording() as rec:
        small = EtaTracingProcessor(rec.eta, max_spans=5)
        set_trace_processors([small])
        for _ in range(20):
            with trace("t"), function_span("f"):
                pass
        assert len(small._spans) <= 5 and len(small._runs) <= 5


def test_the_capabilities_say_what_cannot_be_seen() -> None:
    assert "dependencies" not in CAPABILITIES.observes and "costs" not in CAPABILITIES.observes
    assert {"agent_spans", "tool_spans", "run_start", "run_finish"} <= CAPABILITIES.observes
    assert any("hosted" in item for item in CAPABILITIES.cannot)
