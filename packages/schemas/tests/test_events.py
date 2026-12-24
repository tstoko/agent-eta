from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from eta_schemas import CanonicalEvent, EventType, SourceType
from pydantic import ValidationError

SPEC_EXAMPLE: dict[str, Any] = {
    "schema_version": "1.0",
    "event_id": "evt_01",
    "workspace_id": "wk_demo",
    "run_id": "run_01",
    "workflow_id": "wf_01",
    "task_id": "task_A",
    "parent_task_id": None,
    "agent_id": "researcher",
    "source_type": "sdk_instrumented",
    "source_name": "python-sdk",
    "source_confidence": "instrumented",
    "provider": "anthropic",
    "model_id": "some-model-version",
    "task_type": "agent_run",
    "task_category": "research",
    "event_type": "task_started",
    "status": "running",
    "occurred_at": "2026-11-16T14:00:00Z",
    "observed_at": "2026-11-16T14:00:01Z",
    "sequence": 1,
    "attributes": {
        "input_tokens": None,
        "output_tokens": None,
        "input_bytes": 1200,
        "tool_name": None,
        "attempt": 1,
        "resource_pool": "default",
        "complexity_bucket": "medium",
    },
}


def make(**overrides: Any) -> CanonicalEvent:
    return CanonicalEvent.model_validate({**SPEC_EXAMPLE, **overrides})


def test_spec_example_validates() -> None:
    e = make()
    assert e.event_type is EventType.TASK_STARTED
    assert e.source_type is SourceType.SDK_INSTRUMENTED
    assert e.occurred_at == datetime(2026, 11, 16, 14, 0, tzinfo=UTC)
    assert e.attributes.input_tokens is None  # unknown stays unknown


def test_minimal_event_leaves_optional_fields_null() -> None:
    e = CanonicalEvent.model_validate(
        {
            k: SPEC_EXAMPLE[k]
            for k in (
                "schema_version",
                "event_id",
                "run_id",
                "task_id",
                "source_type",
                "event_type",
                "occurred_at",
                "observed_at",
            )
        }
    )
    assert e.model_id is None and e.provider is None and e.workspace_id is None
    assert e.attributes.input_tokens is None


def test_offsets_are_normalised_to_utc() -> None:
    e = make(occurred_at="2026-11-16T16:00:00+02:00")
    assert e.occurred_at == datetime(2026, 11, 16, 14, 0, tzinfo=UTC)
    assert e.occurred_at.tzinfo is UTC


@pytest.mark.parametrize(
    "overrides",
    [
        {"occurred_at": "2026-11-16T14:00:00"},  # naive timestamp
        {"schema_version": "2.0"},
        {"event_type": "task_teleported"},
        {"source_type": "screen_scrape"},
        {"event_id": "bad id with spaces"},
        {"event_id": ""},
        {"unexpected_field": 1},
        {"attributes": {"input_tokens": -5}},
        {"attributes": {"prompt": "secret user text"}},
        {"attributes": {"Messages": [{"role": "user"}]}},
        {"attributes": {"blob": "x" * 20000}},
        {"event_type": "dependency_added"},  # missing upstream_task_id
        {"event_type": "dependency_added", "attributes": {"upstream_task_id": "task_A"}},
        {"parent_task_id": "task_A"},
    ],
)
def test_rejections(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make(**overrides)


def test_unknown_metadata_attributes_are_preserved() -> None:
    e = make(attributes={"attempt": 2, "queue_depth": 3})
    assert e.attributes.model_extra == {"queue_depth": 3}


def test_order_key_is_stable() -> None:
    a = make(event_id="a", sequence=None)
    b = make(event_id="b", sequence=None)
    assert sorted([b, a], key=lambda x: x.order_key()) == [a, b]


# --- content and values that nothing can store ----------------------------------------------------


@pytest.mark.parametrize(
    "attributes",
    [
        {"prompt": "x"},
        {"PromptText": "x"},
        {"extra": {"prompt": "x"}},
        {"steps": [{"n": 1}, {"deep": {"messages": []}}]},
        {"gen_ai.prompt": "x"},
        {"gen_ai/input-messages": "x"},
        {"toolOutput": "x"},
    ],
)
def test_content_is_refused_at_every_level_and_in_every_spelling(attributes: Any) -> None:
    with pytest.raises(ValidationError, match="metadata only"):
        make(attributes=attributes)


@pytest.mark.parametrize(
    "attributes",
    [
        {"prompt_tokens": 5},
        {"message_count": 2},
        {"response_bytes": 10},
        {"start_basis": "user_sent", "adapter_version": "1.0.0"},
        {"nested": {"a": [1, 2.5, None, True, "short"]}},
    ],
)
def test_measurements_about_content_are_fine(attributes: Any) -> None:
    assert (make(attributes=attributes).attributes.model_extra or {}) == attributes


@pytest.mark.parametrize(
    "attributes",
    [
        {"x": "a" * 1001},
        {"x": "\0"},
        {"\0": 1},
        {"x": ["\ud800"]},
        {"x": float("nan")},
        {"x": float("inf")},
        {"x": 2**60},
        {"input_tokens": 2**60},
        {"tool_name": "a\0"},
        {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"i": {}}}}}}}}}},
    ],
)
def test_values_that_could_not_be_stored_or_read_back(attributes: Any) -> None:
    with pytest.raises(ValidationError):
        make(attributes=attributes)


@pytest.mark.parametrize(
    "when",
    [
        "0001-01-01T00:00:00+14:00",
        "9999-12-31T23:59:59-14:00",
        "1969-12-31T23:59:59Z",
        "2200-01-01T00:00:00Z",
    ],
)
def test_times_nobody_means(when: str) -> None:
    with pytest.raises(ValidationError, match="out of range"):
        make(occurred_at=when)
    assert make(occurred_at="1970-01-01T00:00:00Z")
