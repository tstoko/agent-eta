"""What the SDK records: schema-valid events for runs, tasks and their lifecycle."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from eta_schemas import CanonicalEvent, EventType
from sdk_support import StubBackend, stub_backend
from universal_eta import Client


@pytest.fixture
def stub() -> Iterator[StubBackend]:
    with stub_backend() as s:
        yield s


@pytest.fixture
def eta(stub: StubBackend) -> Iterator[Client]:
    client = Client(stub.url)
    yield client
    client.close()


def recorded(eta: Client, stub: StubBackend) -> list[CanonicalEvent]:
    assert eta.flush(5.0), eta.stats
    return sorted(stub.validated(), key=lambda e: e.order_key())


def for_task(events: list[CanonicalEvent], task_id: str) -> list[str]:
    return [e.event_type.value for e in events if e.task_id == task_id]


def test_spec_example_declares_tasks_and_dependencies(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("launch-flow") as wf:
        research = wf.task("research", agent="a1", model="provider/model")
        testing = wf.task("testing", agent="a2", depends_on=[research.id])
    events = recorded(eta, stub)

    assert {e.run_id for e in events} == {wf.id}
    assert {e.workflow_id for e in events} == {"launch-flow"}
    assert research.id != testing.id
    # Declared but never entered: queued, never claimed to have started or finished.
    assert for_task(events, research.id) == ["task_queued"]
    assert for_task(events, testing.id) == ["task_queued", "dependency_added"]
    dep = next(e for e in events if e.event_type is EventType.DEPENDENCY_ADDED)
    assert dep.attributes.upstream_task_id == research.id
    assert events[0].event_type is EventType.RUN_STARTED
    assert events[-1].event_type is EventType.RUN_COMPLETED

    first = next(e for e in events if e.task_id == research.id)
    assert first.source_type.value == "sdk_instrumented"
    assert first.source_name == "python-sdk"
    assert first.source_confidence.value == "instrumented"
    assert (first.agent_id, first.model_id, first.task_category) == (
        "a1",
        "provider/model",
        "research",
    )


def test_unknown_model_and_tokens_stay_null(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf, wf.task("t"):
        pass
    for e in recorded(eta, stub):
        assert e.model_id is None
        assert e.provider is None  # never split out of a model string
        assert e.attributes.input_tokens is None
        assert e.attributes.input_bytes is None
        assert e.attributes.output_tokens is None


def test_supplied_metadata_is_sent(eta: Client, stub: StubBackend) -> None:
    with (
        eta.workflow("w") as wf,
        wf.task(
            "t",
            provider="acme",
            model="acme-1",
            category="parsing",
            task_type="tool_call",
            input_tokens=12,
            input_bytes=4096,
            complexity="small",
        ) as task,
    ):
        pass
    events = [e for e in recorded(eta, stub) if e.task_id == task.id]
    for e in events:
        assert (e.provider, e.model_id, e.task_category) == ("acme", "acme-1", "parsing")
        assert e.task_type is not None and e.task_type.value == "tool_call"
        assert e.attributes.input_tokens == 12
        assert e.attributes.input_bytes == 4096
        assert e.attributes.complexity_bucket == "small"


def test_success_records_start_and_completion(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf, wf.task("t") as task:
        pass
    events = recorded(eta, stub)
    assert for_task(events, task.id) == ["task_queued", "task_started", "task_completed"]
    run_end = events[-1]
    assert run_end.event_type is EventType.RUN_COMPLETED
    assert run_end.status is not None and run_end.status.value == "completed"


def test_failure_propagates_unchanged_and_is_recorded(eta: Client, stub: StubBackend) -> None:
    error = ValueError("the secret is hunter2")
    with pytest.raises(ValueError) as caught, eta.workflow("w") as wf, wf.task("t") as task:
        raise error
    assert caught.value is error
    assert error.__context__ is None
    events = recorded(eta, stub)
    failed = events[-2]
    assert failed.task_id == task.id and failed.event_type is EventType.TASK_FAILED
    assert failed.attributes.model_extra == {"error_type": "ValueError"}
    assert events[-1].status is not None and events[-1].status.value == "failed"


def test_reentering_a_failed_task_records_a_retry(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf:
        task = wf.task("flaky")
        for attempt in range(3):
            try:
                with task:
                    if attempt < 2:
                        raise ConnectionError
                break
            except ConnectionError:
                pass
    events = [e for e in recorded(eta, stub) if e.task_id == task.id]
    assert [(e.event_type.value, e.attributes.attempt) for e in events] == [
        ("task_queued", 1),
        ("task_started", 1),
        ("task_failed", 1),
        ("task_retrying", 2),
        ("task_started", 2),
        ("task_failed", 2),
        ("task_retrying", 3),
        ("task_started", 3),
        ("task_completed", 3),
    ]


def test_explicit_retrying_waits_for_the_next_start(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf, wf.task("t") as task:
        task.retrying(TimeoutError("x"))
        task.start()
    events = [e for e in recorded(eta, stub) if e.task_id == task.id]
    assert [(e.event_type.value, e.attributes.attempt) for e in events] == [
        ("task_queued", 1),
        ("task_started", 1),
        ("task_retrying", 2),
        ("task_started", 2),
        ("task_completed", 2),
    ]
    assert events[2].attributes.model_extra == {"error_type": "TimeoutError"}


def test_progress_waiting_blocked_and_tools(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf, wf.task("t") as task:
        task.progress(0.5)
        task.progress()
        task.waiting()
        task.resume()
        task.blocked()
        task.resume()
        task.tool_started("grep")
        task.tool_finished("grep")
        with pytest.raises(KeyError), task.tool("fetch"):
            raise KeyError("k")
    events = [e for e in recorded(eta, stub) if e.task_id == task.id]
    assert [e.event_type.value for e in events] == [
        "task_queued",
        "task_started",
        "task_progress",
        "task_progress",
        "task_waiting",
        "task_started",
        "task_blocked",
        "task_started",
        "tool_started",
        "tool_finished",
        "tool_started",
        "tool_finished",
        "task_completed",
    ]
    assert events[2].attributes.model_extra == {"progress_fraction": 0.5}
    assert events[3].attributes.model_extra == {}
    assert events[8].attributes.tool_name == "grep"
    assert events[11].attributes.tool_name == "fetch"
    assert events[11].attributes.model_extra == {"error_type": "KeyError"}


def test_manual_lifecycle_without_context_manager(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf:
        task = wf.task("t")
        task.start()
        task.fail(RuntimeError("x"))
        task.complete()  # ignored: the attempt already ended
        task.progress()  # ignored too
        other = wf.task("u")
        other.cancel()
    events = recorded(eta, stub)
    assert for_task(events, task.id) == ["task_queued", "task_started", "task_failed"]
    assert for_task(events, other.id) == ["task_queued", "task_cancelled"]


def test_explicit_failure_is_not_overridden_on_exit(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf, wf.task("t") as task:
        task.fail(PermissionError)
    events = recorded(eta, stub)
    assert for_task(events, task.id) == ["task_queued", "task_started", "task_failed"]
    failed = next(e for e in events if e.event_type is EventType.TASK_FAILED)
    assert failed.attributes.model_extra == {"error_type": "PermissionError"}


@pytest.mark.parametrize("error", [KeyboardInterrupt(), SystemExit(1), asyncio.CancelledError()])
def test_interruption_is_cancellation(eta: Client, stub: StubBackend, error: BaseException) -> None:
    with pytest.raises(type(error)) as caught, eta.workflow("w") as wf, wf.task("t") as task:
        raise error
    assert caught.value is error
    events = recorded(eta, stub)
    assert for_task(events, task.id)[-1] == "task_cancelled"
    assert events[-1].status is not None and events[-1].status.value == "cancelled"


def test_nested_tasks_get_a_parent(eta: Client, stub: StubBackend) -> None:
    with eta.workflow("w") as wf:
        with wf.task("outer") as outer, wf.task("inner") as inner:
            pass
        with wf.task("after") as after:
            pass
    parents = {e.task_id: e.parent_task_id for e in recorded(eta, stub)}
    assert parents[inner.id] == outer.id
    assert parents[outer.id] is None
    assert parents[after.id] is None


def test_depends_on_accepts_handles_and_ignores_unusable_values(
    eta: Client, stub: StubBackend
) -> None:
    with eta.workflow("w") as wf:
        a = wf.task("a")
        b = wf.task("b", depends_on=a)
        c = wf.task("c", depends_on=[a, b.id, a.id, "not a valid id", 7])  # type: ignore[list-item]
    deps = [
        (e.task_id, e.attributes.upstream_task_id)
        for e in recorded(eta, stub)
        if e.event_type is EventType.DEPENDENCY_ADDED
    ]
    assert deps == [(b.id, a.id), (c.id, a.id), (c.id, b.id)]


def test_odd_values_still_produce_valid_events(eta: Client, stub: StubBackend) -> None:
    with (
        eta.workflow("My launch flow! ✨") as wf,
        wf.task(
            "  ✨ weird name / with spaces " + "x" * 300,
            agent="research agent #1",
            model="m" * 500,
            provider=123,  # type: ignore[arg-type]
            input_tokens=-5,
            input_bytes=True,
            complexity="huge",  # type: ignore[arg-type]
            task_type="nonsense",  # type: ignore[arg-type]
        ) as task,
    ):
        task.progress(float("nan"))
        task.tool_started("t" * 500)
    events = recorded(eta, stub)  # validated() would raise on any schema violation
    mine = [e for e in events if e.task_id == task.id]
    assert mine[0].agent_id == "research_agent__1"
    assert mine[0].model_id is None and mine[0].provider is None
    assert mine[0].attributes.input_tokens is None and mine[0].attributes.input_bytes is None
    assert mine[0].attributes.complexity_bucket is None
    assert mine[0].task_type is not None and mine[0].task_type.value == "user_defined"
    assert mine[0].workflow_id == "My_launch_flow"


def test_async_context_managers_and_concurrency(eta: Client, stub: StubBackend) -> None:
    async def work(wf: Any, name: str) -> str:
        async with wf.task(name) as task:
            await asyncio.sleep(0.01)
            child = wf.task(f"{name}-child")
            async with child:
                await asyncio.sleep(0)
            return str(task.id)

    async def main() -> list[str]:
        async with eta.workflow("async-flow") as wf:
            return await asyncio.gather(work(wf, "a"), work(wf, "b"))

    a_id, b_id = asyncio.run(main())
    events = recorded(eta, stub)
    parents = {e.task_category: e.parent_task_id for e in events if e.task_category}
    assert parents == {"a": None, "b": None, "a-child": a_id, "b-child": b_id}
    assert for_task(events, a_id) == ["task_queued", "task_started", "task_completed"]


def test_async_cancellation_propagates(eta: Client, stub: StubBackend) -> None:
    ids: list[str] = []

    async def main() -> None:
        async with eta.workflow("w") as wf, wf.task("t") as task:
            ids.append(task.id)
            await asyncio.sleep(30)

    async def cancel_it() -> None:
        job = asyncio.create_task(main())
        await asyncio.sleep(0.05)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job

    asyncio.run(cancel_it())
    assert for_task(recorded(eta, stub), ids[0])[-1] == "task_cancelled"


def test_decorator_joins_the_active_run(eta: Client, stub: StubBackend) -> None:
    @eta.instrument("double", category="math")
    def double(x: int) -> int:
        return 2 * x

    with eta.workflow("w") as wf:
        assert double(4) == 8
        assert double(5) == 10
    events = recorded(eta, stub)
    mine = [e for e in events if e.task_category == "math"]
    assert {e.run_id for e in mine} == {wf.id}
    assert len({e.task_id for e in mine}) == 2  # each call is its own task
    assert double.__name__ == "double"


def test_decorator_outside_a_run_creates_one(eta: Client, stub: StubBackend) -> None:
    @eta.instrument()
    def boom() -> None:
        raise OSError("disk")

    @eta.instrument(model="m1")
    async def ahalf(x: int) -> float:
        return x / 2

    with pytest.raises(OSError):
        boom()
    assert asyncio.run(ahalf(3)) == 1.5
    events = recorded(eta, stub)
    assert [e.event_type.value for e in events] == [
        "run_started",
        "task_queued",
        "task_started",
        "task_failed",
        "run_completed",
        "run_started",
        "task_queued",
        "task_started",
        "task_completed",
        "run_completed",
    ]
    assert events[1].task_category == "boom"  # the function name, never its arguments
    assert len({e.run_id for e in events}) == 2


def test_decorator_refuses_generators(eta: Client) -> None:
    def gen() -> Iterator[int]:
        yield 1

    with pytest.raises(TypeError):
        eta.instrument()(gen)


def test_a_misspelled_option_is_an_error_not_silently_lost(eta: Client) -> None:
    with eta.workflow("w") as wf, pytest.raises(TypeError, match="modle"):
        wf.task("t", modle="m")  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="modle"):
        eta.instrument(modle="m")  # type: ignore[call-arg]  # at decoration, not first call


@pytest.mark.parametrize("nothing", [None, (), 5])
def test_an_empty_or_unusable_depends_on_is_harmless(
    eta: Client, stub: StubBackend, nothing: Any
) -> None:
    with eta.workflow("w") as wf, wf.task("t", depends_on=nothing) as task:
        pass
    events = recorded(eta, stub)
    assert for_task(events, task.id) == ["task_queued", "task_started", "task_completed"]


def test_decorating_an_async_callable_object_times_the_await(
    eta: Client, stub: StubBackend
) -> None:
    class Worker:
        async def __call__(self) -> int:
            await asyncio.sleep(0.05)
            return 1

    wrapped = eta.instrument("worker")(Worker())
    assert asyncio.run(wrapped()) == 1
    events = {e.event_type: e for e in recorded(eta, stub)}
    started, done = events[EventType.TASK_STARTED], events[EventType.TASK_COMPLETED]
    assert (done.occurred_at - started.occurred_at).total_seconds() >= 0.04
