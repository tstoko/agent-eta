"""``get_task_forecast``: reports what the server says, and says why when there is nothing."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from sdk_support import StubBackend, closed_port_url, stub_backend
from universal_eta import Client, TaskForecast

#: The response example in TECHNICAL_SPEC.md §8.
SPEC_EXAMPLE: dict[str, Any] = {
    "target_id": "task_B",
    "target_type": "agent_run",
    "as_of": "2026-11-16T14:00:00Z",
    "status": "waiting",
    "predicted_start_at": {"p50": "2026-11-16T14:04:00Z", "p80": "2026-11-16T14:06:00Z"},
    "predicted_finish_at": {"p50": "2026-11-16T14:14:00Z", "p80": "2026-11-16T14:18:00Z"},
    "remaining_seconds": {"p50": 840, "p80": 1080, "p90": 1320},
    "method": "similarity_survival_v1",
    "source_type": "sdk_instrumented",
    "effective_sample_size": 54.2,
    "confidence_label": "medium",
    "confidence_reason": "Similar runs across two model families; dependency A pending",
    "predictor_version": "0.1.0",
    "assumptions": ["unlimited resource capacity where not specified"],
}


@pytest.fixture
def stub() -> Iterator[StubBackend]:
    with stub_backend() as s:
        yield s


def ask(stub: StubBackend, body: Any, status: int = 200) -> TaskForecast:
    stub.get_reply = (status, body, {})
    with Client(stub.url) as eta:
        return eta.get_task_forecast("task_B")


def test_reads_the_spec_response(stub: StubBackend) -> None:
    f = ask(stub, SPEC_EXAMPLE)
    assert f.available and f.reason is None
    assert f.remaining_seconds == {"p50": 840.0, "p80": 1080.0, "p90": 1320.0}
    assert f.predicted_finish_at["p80"] == "2026-11-16T14:18:00Z"
    assert (f.task_id, f.status, f.method) == ("task_B", "waiting", "similarity_survival_v1")
    assert f.effective_sample_size == 54.2
    assert f.confidence_label == "medium" and f.predictor_version == "0.1.0"
    assert f.assumptions == ("unlimited resource capacity where not specified",)
    assert f.raw == SPEC_EXAMPLE
    assert stub.requests[0]["path"] == "/v1/tasks/task_B/forecast?quantiles=0.5,0.8,0.9"


def test_task_handle_custom_quantiles_and_key(stub: StubBackend) -> None:
    stub.get_reply = (200, SPEC_EXAMPLE, {})
    with Client(stub.url, api_key="eta_key") as eta:
        with eta.workflow("w") as wf:
            task = wf.task("t")
        eta.get_task_forecast(task, quantiles=(0.2, 0.95))
    [request] = [r for r in stub.requests if r["method"] == "GET"]
    assert request["path"] == f"/v1/tasks/{task.id}/forecast?quantiles=0.2,0.95"
    assert request["headers"]["Authorization"] == "Bearer eta_key"


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"remaining_seconds": None, "reason": "insufficient_history"}, "insufficient_history"),
        (
            {"remaining_seconds": {"p50": None, "p90": None}, "unavailable_reason": "cold_start"},
            "cold_start",
        ),
        ({"remaining_seconds": None, "confidence_reason": "2 samples"}, "2 samples"),
        ({"status": "running"}, "no_estimate"),
        ({"remaining_seconds": {"p50": -4, "p80": "soon", "p90": True}}, "no_estimate"),
    ],
)
def test_no_estimate_has_a_reason_and_no_numbers(
    stub: StubBackend, body: dict[str, Any], reason: str
) -> None:
    f = ask(stub, body)
    assert not f.available
    assert f.reason == reason
    assert all(v is None for v in f.remaining_seconds.values())


def test_partial_quantiles_are_kept_as_given(stub: StubBackend) -> None:
    f = ask(stub, {"remaining_seconds": {"p50": 0, "p90": None}, "predicted_finish_at": None})
    assert f.available and f.remaining_seconds == {"p50": 0.0, "p90": None}
    assert f.predicted_finish_at == {}


@pytest.mark.parametrize(
    ("status", "body", "reason"),
    [
        (404, {"detail": "Not Found"}, "endpoint_not_found"),
        (404, {"detail": "task 'task_B' not found"}, "task_not_found"),
        (401, {"detail": "invalid API key"}, "http_401"),
        (503, {"detail": "degraded"}, "http_503"),
        (200, b"<html>", "invalid_response"),
        (200, ["not", "an", "object"], "invalid_response"),
    ],
)
def test_server_errors_become_a_reason(
    stub: StubBackend, status: int, body: Any, reason: str
) -> None:
    f = ask(stub, body, status)
    assert not f.available and f.reason == reason


def test_unreachable_backend() -> None:
    with Client(closed_port_url()) as eta:
        f = eta.get_task_forecast("task_B")
    assert not f.available and f.reason == "unreachable"


def test_slow_backend_times_out_quickly(stub: StubBackend) -> None:
    stub.delay = 5.0
    with Client(stub.url, timeout=0.2) as eta:
        f = eta.get_task_forecast("task_B")
    assert f.reason == "timeout"


def test_no_op_client(stub: StubBackend) -> None:
    f = Client(stub.url, enabled=False).get_task_forecast("task_B")
    assert f.reason == "disabled" and not f.available
    assert stub.requests == []


def test_never_raises_for_an_unusable_task_id(stub: StubBackend) -> None:
    with Client(stub.url) as eta:
        f = eta.get_task_forecast("../../runs?x=1\n")
    assert f.reason == "invalid_task_id" and stub.requests == []


def test_async_read(stub: StubBackend) -> None:
    stub.get_reply = (200, SPEC_EXAMPLE, {})

    async def main() -> TaskForecast:
        async with Client(stub.url) as eta:
            return await eta.aget_task_forecast("task_B")

    assert asyncio.run(main()).remaining_seconds["p50"] == 840.0
