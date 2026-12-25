"""The pure mapping from GenAI spans to canonical events."""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime
from typing import Any

import pytest
from eta_api.reducer import reduce_run, reduce_task
from eta_otel import (
    SEMCONV_VERSION,
    Link,
    MappingConfig,
    SpanRecord,
    map_spans,
)
from eta_schemas import CONTENT_ATTRIBUTE_KEYS, CanonicalEvent, EventType, TaskStatus

TRACE = "0af7651916cd43dd8448eb211c80319c"
T0 = 1_780_000_000_000_000_000  # ns
SECRET = "SECRET-CONTENT"


def span(
    n: int,
    op: str | None = None,
    *,
    parent: int | None = None,
    start: float = 0.0,
    end: float | None = 1.0,
    trace: str = TRACE,
    error: bool = False,
    exceptions: tuple[str, ...] = (),
    links: tuple[Link, ...] = (),
    **attributes: Any,
) -> SpanRecord:
    attrs = {k.replace("__", "."): v for k, v in attributes.items()}
    if op is not None:
        attrs["gen_ai.operation.name"] = op
    return SpanRecord(
        trace_id=trace,
        span_id=f"{n:016x}",
        parent_span_id=None if parent is None else f"{parent:016x}",
        start_ns=T0 + int(start * 1e9),
        end_ns=None if end is None else T0 + int(end * 1e9),
        attributes=attrs,
        error=error,
        exception_types=exceptions,
        links=links,
    )


def events(*spans: SpanRecord, **config: Any) -> list[CanonicalEvent]:
    result = map_spans(spans, MappingConfig(**config))
    return [CanonicalEvent.model_validate(e) for e in result.events]


def of(found: list[CanonicalEvent], n: int) -> list[CanonicalEvent]:
    return [e for e in found if e.task_id.endswith(f"{n:016x}")]


def kinds(found: list[CanonicalEvent]) -> list[str]:
    return [e.event_type.value for e in found]


def state(found: list[CanonicalEvent], n: int) -> Any:
    mine = of(found, n)
    return reduce_task(mine[0].task_id, mine[0].run_id, mine)


AGENT = dict(
    gen_ai__agent__name="Research Agent",
    gen_ai__provider__name="openai",
    gen_ai__request__model="some-model",
)


def test_an_agent_invocation_becomes_a_started_and_completed_task() -> None:
    found = events(span(1, "invoke_agent", start=0, end=12.5, parent=99, **AGENT))
    assert kinds(found) == ["task_started", "task_completed"]
    start, done = found
    assert start.source_type.value == "otel_imported"
    assert start.source_name == "otel-mapper"
    assert start.task_type is not None and start.task_type.value == "agent_run"
    assert start.task_category == "Research Agent"
    assert start.agent_id == "Research_Agent"
    assert (start.provider, start.model_id) == ("openai", "some-model")
    assert start.run_id == f"otel-{TRACE}"
    assert start.task_id == f"otel-{TRACE}-{1:016x}"
    assert start.attributes.task_key == "Research_Agent"
    assert start.occurred_at == datetime.fromtimestamp(T0 / 1e9, UTC)
    assert start.observed_at == start.occurred_at  # a span carries no observation time
    assert (done.occurred_at - start.occurred_at).total_seconds() == 12.5
    extra = done.attributes.model_extra or {}
    assert extra["otel_semconv_version"] == SEMCONV_VERSION


@pytest.mark.parametrize("op", ["chat", "generate_content", "text_completion", "embeddings"])
def test_inference_operations_become_model_calls(op: str) -> None:
    start, done = events(
        span(
            1,
            op,
            parent=99,
            gen_ai__request__model="m-1",
            gen_ai__response__model="m-1-2026",
            gen_ai__usage__input_tokens=10,
            gen_ai__usage__output_tokens=20,
        )
    )
    assert start.task_type is not None and start.task_type.value == "model_call"
    assert (start.task_category, start.model_id, done.model_id) == (op, "m-1", "m-1")
    # Usage is only known afterwards, so it is never on the event a forecast starts from.
    assert start.attributes.input_tokens is None and start.attributes.output_tokens is None
    assert (done.attributes.input_tokens, done.attributes.output_tokens) == (10, 20)
    assert (done.attributes.model_extra or {})["otel"]["gen_ai.response.model"] == "m-1-2026"


def test_a_model_known_only_from_the_response_is_used_on_completion() -> None:
    start, done = events(span(1, "chat", parent=99, gen_ai__response__model="served-model"))
    assert (start.model_id, done.model_id) == (None, "served-model")


def test_a_tool_execution_becomes_a_tool_call() -> None:
    start, done = events(span(1, "execute_tool", parent=99, gen_ai__tool__name="web_search"))
    assert start.task_type is not None and start.task_type.value == "tool_call"
    assert (start.task_category, start.attributes.tool_name) == ("web_search", "web_search")
    assert done.event_type is EventType.TASK_COMPLETED


@pytest.mark.parametrize(
    ("op", "task_type"), [("invoke_workflow", "user_defined"), ("invoke_runner", "user_defined")]
)
def test_other_entry_points_do_not_mix_with_agent_history(op: str, task_type: str) -> None:
    found = events(span(1, op, parent=99, gen_ai__agent__name="pipeline"))
    assert found[0].task_type is not None and found[0].task_type.value == task_type


@pytest.mark.parametrize("op", ["create_agent", "plan", "retrieval", "search_memory", None])
def test_other_spans_are_not_tasks(op: str | None) -> None:
    assert events(span(1, op, parent=99)) == []


def test_unknown_values_stay_null() -> None:
    start, _ = events(span(1, "invoke_agent", parent=99))
    assert (start.provider, start.model_id, start.agent_id, start.workflow_id) == (None,) * 4
    assert start.task_category == "invoke_agent"
    assert start.attributes.input_tokens is None and start.attributes.tool_name is None


def test_nesting_passes_through_other_spans_and_is_never_a_dependency() -> None:
    found = events(
        span(1, "invoke_agent", start=0, end=10),
        span(2, None, parent=1, start=1, end=9),  # an HTTP span in between
        span(3, "chat", parent=2, start=2, end=3),
        span(4, "execute_tool", parent=1, start=4, end=8, gen_ai__tool__name="t"),
    )
    assert of(found, 3)[0].parent_task_id == f"otel-{TRACE}-{1:016x}"
    assert of(found, 4)[0].parent_task_id == f"otel-{TRACE}-{1:016x}"
    assert of(found, 1)[0].parent_task_id is None
    assert EventType.DEPENDENCY_ADDED not in {e.event_type for e in found}


def test_a_tool_is_its_own_task_and_is_not_counted_again_in_its_parent() -> None:
    found = events(
        span(1, "invoke_agent", start=0, end=10),
        span(2, "execute_tool", parent=1, start=2, end=9, gen_ai__tool__name="slow"),
    )
    assert state(found, 1).active_duration_seconds == 10
    assert state(found, 2).active_duration_seconds == 7
    assert not [e for e in of(found, 1) if e.event_type.value.startswith("tool_")]


def test_a_span_error_is_a_failure_with_only_the_error_type() -> None:
    found = events(
        span(1, "chat", parent=99, error=True, error__type="RateLimitError"),
        span(2, "chat", parent=99, error=True, exceptions=("httpx.ReadTimeout",)),
        span(3, "chat", parent=99, error__type="500"),
        span(4, "chat", parent=99, error=True, error__type=f"boom: {SECRET}"),
    )
    assert [state(found, n).status for n in (1, 2, 3, 4)] == [TaskStatus.FAILED] * 4
    error_types = [
        (of(found, n)[-1].attributes.model_extra or {}).get("error_type") for n in (1, 2, 3, 4)
    ]
    assert error_types == ["RateLimitError", "httpx.ReadTimeout", "500", None]
    assert SECRET not in json.dumps([e.model_dump(mode="json") for e in found])


@pytest.mark.parametrize(
    "recorded",
    [
        {"error__type": "CancelledError"},
        {"error__type": "cancelled", "error": True},
        {"exceptions": ("asyncio.exceptions.CancelledError",)},
        {"exceptions": ("KeyboardInterrupt",), "error": True},
    ],
)
def test_a_recorded_cancellation_is_a_cancellation(recorded: dict[str, Any]) -> None:
    found = events(span(1, "invoke_agent", parent=99, **recorded))
    assert state(found, 1).status is TaskStatus.CANCELLED


def test_an_exception_that_was_handled_does_not_fail_the_task() -> None:
    found = events(span(1, "invoke_agent", parent=99, exceptions=("ValueError",)))
    assert state(found, 1).status is TaskStatus.COMPLETED


def test_an_unfinished_span_is_running_and_gets_no_invented_end() -> None:
    found = events(span(1, "invoke_agent", end=None))
    assert kinds([e for e in found if e.task_id.endswith(f"{1:016x}")]) == ["task_started"]
    assert state(found, 1).status is TaskStatus.RUNNING
    assert "run_completed" not in kinds(found)


def test_an_end_before_the_start_is_not_turned_into_a_duration() -> None:
    result = map_spans([span(1, "chat", parent=99, start=5, end=1)])
    assert [e["event_type"] for e in result.events] == ["task_started"]
    assert result.invalid_spans == 1


def test_a_span_without_a_start_time_is_left_out() -> None:
    broken = SpanRecord(TRACE, "0" * 15 + "1", None, 0, T0, {"gen_ai.operation.name": "chat"})
    result = map_spans([broken])
    assert result.events == [] and result.invalid_spans == 1


def test_the_same_spans_give_the_same_events_in_any_order() -> None:
    spans = [
        span(1, "invoke_agent", start=0, end=10),
        span(2, "chat", parent=1, start=1, end=2),
        span(3, "execute_tool", parent=1, start=3, end=4, gen_ai__tool__name="t"),
        span(4, None, parent=1),
    ]
    first = map_spans(spans).events
    for seed in range(5):
        shuffled = spans[:]
        random.Random(seed).shuffle(shuffled)
        assert map_spans(shuffled).events == first
    assert len({e["event_id"] for e in first}) == len(first)


def test_a_span_given_twice_counts_once_and_the_finished_copy_wins() -> None:
    found = events(
        span(1, "chat", parent=99, end=None),
        span(1, "chat", parent=99, end=2),
        span(1, "chat", parent=99, end=2),
    )
    assert kinds(found) == ["task_started", "task_completed"]


def test_late_and_out_of_order_batches_converge() -> None:
    parent = span(1, "invoke_agent", start=0, end=10)
    child = span(2, "chat", parent=1, start=1, end=2)
    together = events(parent, child)
    apart = events(child) + events(parent)
    assert state(apart, 2).status is TaskStatus.COMPLETED
    assert state(apart, 1).status is state(together, 1).status
    assert state(list(reversed(together)), 1).active_duration_seconds == 10


def test_a_trace_with_a_root_span_opens_and_closes_its_run() -> None:
    found = events(
        span(1, None, start=0, end=10, error=True),
        span(2, "chat", parent=1, start=1, end=2),
    )
    run = [e for e in found if e.event_type.value.startswith("run_")]
    assert kinds(run) == ["run_started", "run_completed"]
    assert {e.task_id for e in run} == {f"otel-{TRACE}.run"}
    assert reduce_run(run[0].run_id, found).status == "failed"


def test_without_the_root_span_the_run_is_left_open() -> None:
    found = events(span(2, "chat", parent=1))
    assert not [e for e in found if e.event_type.value.startswith("run_")]


def test_a_trace_without_genai_spans_creates_nothing() -> None:
    assert events(span(1, None), span(2, None, parent=1)) == []


def test_a_workflow_names_itself_and_everything_below_it() -> None:
    found = events(
        span(1, "invoke_workflow", gen_ai__agent__name="nightly report"),
        span(2, "invoke_agent", parent=1, gen_ai__agent__name="writer"),
    )
    assert {e.workflow_id for e in found} == {"nightly_report"}


def test_links_are_not_dependencies_unless_the_code_says_so() -> None:
    other = "1" * 32
    found = events(
        span(1, "invoke_agent", parent=99, start=0, end=1),
        span(2, "invoke_agent", parent=99, start=1, end=2),
        span(
            3,
            "invoke_agent",
            parent=99,
            start=2,
            end=3,
            links=(
                Link(TRACE, f"{1:016x}", {}),
                Link(TRACE, f"{2:016x}", {"eta.dependency": True}),
                Link(other, f"{2:016x}", {"eta.dependency": True}),
                Link(TRACE, f"{3:016x}", {"eta.dependency": True}),  # itself
                Link(TRACE, f"{77:016x}", {"eta.dependency": True}),  # not a task
            ),
        ),
    )
    edges = [e for e in found if e.event_type is EventType.DEPENDENCY_ADDED]
    assert [e.attributes.upstream_task_id for e in edges] == [f"otel-{TRACE}-{2:016x}"]
    assert state(found, 3).upstream == {f"otel-{TRACE}-{2:016x}": "declared"}


CONTENT = {
    "gen_ai.input.messages": SECRET,
    "gen_ai.output.messages": SECRET,
    "gen_ai.system_instructions": SECRET,
    "gen_ai.tool.definitions": SECRET,
    "gen_ai.tool.call.arguments": SECRET,
    "gen_ai.tool.call.result": SECRET,
    "gen_ai.tool.description": SECRET,
    "gen_ai.agent.description": SECRET,
    "gen_ai.prompt.variables": SECRET,
    "gen_ai.retrieval.query.text": SECRET,
    "gen_ai.prompt": SECRET,
    "gen_ai.completion": SECRET,
    "input.value": SECRET,
    "output.value": SECRET,
    "http.request.body": SECRET,
    "exception.message": SECRET,
    "myapp.secret": SECRET,
}


def test_no_content_is_copied_from_any_attribute() -> None:
    attributes = {k.replace(".", "__"): v for k, v in CONTENT.items()}
    found = events(
        span(1, "invoke_agent", error=True, **attributes),
        span(2, "chat", parent=1, **attributes),
        span(3, "execute_tool", parent=1, **attributes),
    )
    assert SECRET not in json.dumps([e.model_dump(mode="json") for e in found])


def test_free_text_is_refused_even_in_whitelisted_places() -> None:
    text = f"please {SECRET} now"
    found = events(
        span(
            1,
            "chat",
            parent=99,
            gen_ai__response__finish_reasons=["stop", text],
            gen_ai__output__type=text,
            gen_ai__request__model=text + "\nsecond line",
            gen_ai__request__max_tokens=text,
        )
    )
    assert SECRET not in json.dumps([e.model_dump(mode="json") for e in found])
    assert (found[-1].attributes.model_extra or {})["otel"]["gen_ai.response.finish_reasons"] == [
        "stop"
    ]


def test_other_attributes_are_kept_only_when_listed_and_only_if_short_and_plain() -> None:
    attributes = dict(
        myapp__tier="gold",
        myapp__shard=3,
        myapp__note="two words",
        myapp__blob={"a": 1},
        myapp__other="x",
    )
    listed = ("myapp.tier", "myapp.shard", "myapp.note", "myapp.blob")
    done = events(span(1, "chat", parent=99, **attributes), extra_attributes=listed)[-1]
    assert (done.attributes.model_extra or {})["otel"] == {
        "gen_ai.operation.name": "chat",
        "myapp.tier": "gold",
        "myapp.shard": 3,
    }


@pytest.mark.parametrize(
    "key",
    ["gen_ai.input.messages", "gen_ai.tool.call.result", "exception.message", "app.user_prompt"],
)
def test_content_attributes_cannot_be_listed(key: str) -> None:
    with pytest.raises(ValueError, match="content"):
        MappingConfig(extra_attributes=(key,))


@pytest.mark.parametrize("name", sorted(CONTENT_ATTRIBUTE_KEYS))
def test_what_the_server_refuses_cannot_be_listed(name: str) -> None:
    """Otherwise the mapper would send events that are lost."""
    for key in (name, f"app.{name}"):
        with pytest.raises(ValueError, match="content"):
            MappingConfig(extra_attributes=(key,))


def test_our_own_attributes_describe_the_task() -> None:
    found = events(
        span(
            1,
            "invoke_agent",
            parent=99,
            gen_ai__agent__name="writer",
            eta__task_key="write",
            eta__task_category="drafting",
            eta__resource_pool="llm",
            eta__complexity_bucket="large",
            eta__workflow_id="report",
        )
    )
    start = found[0]
    assert (start.attributes.task_key, start.task_category, start.workflow_id) == (
        "write",
        "drafting",
        "report",
    )
    assert (start.attributes.resource_pool, start.attributes.complexity_bucket) == ("llm", "large")


def test_huge_labels_stay_within_the_schema() -> None:
    long = "a" * 5000
    found = events(
        span(
            1,
            "execute_tool",
            parent=99,
            gen_ai__tool__name=long,
            gen_ai__request__model=long,
            gen_ai__provider__name=long,
            gen_ai__usage__input_tokens=-1,
        )
    )
    assert len(found[0].task_category or "") == 100
    assert found[0].model_id is None and found[0].provider is None
    assert found[-1].attributes.input_tokens is None


def test_the_result_counts_what_was_left_out() -> None:
    result = map_spans(
        [
            span(1, None),
            span(2, "chat", parent=1),
            span(3, "plan", parent=1),
            span(4, "chat", parent=1, end=None),
        ]
    )
    assert (result.mapped_spans, result.other_spans, result.unfinished_spans) == (2, 2, 1)
    assert result.invalid_spans == 0


def test_a_parent_missing_from_the_data_changes_what_is_said_about_its_child() -> None:
    """Why the files of one trace belong in one import: same event id, different content."""
    trace_id, parent_id, child_id = "a" * 32, "b" * 16, "c" * 16
    agent = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "a"}
    parent = SpanRecord(trace_id, parent_id, None, 1_000, 3_000, agent)
    child = SpanRecord(trace_id, child_id, parent_id, 1_500, 2_000, {**agent})

    alone = map_spans([child]).events
    together = [e for e in map_spans([parent, child]).events if e["task_id"].endswith(child_id)]

    assert [e["event_id"] for e in alone] == [e["event_id"] for e in together]
    assert all("parent_task_id" not in e for e in alone)
    assert all(e["parent_task_id"].endswith(parent_id) for e in together)
    # Without its root span a trace says nothing about the run.
    assert not [e for e in alone if e["event_type"].startswith("run_")]
