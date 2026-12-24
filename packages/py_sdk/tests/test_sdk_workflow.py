"""Declaring graphs and reading workflow forecasts: useful answers, and never an exception."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from sdk_support import StubBackend, closed_port_url, stub_backend
from universal_eta import Client, WorkflowGraph

FORECAST: dict[str, Any] = {
    "workflow_id": "launch-flow",
    "run_id": "run_1",
    "status": "running",
    "as_of": "2026-11-16T14:00:00Z",
    "remaining_seconds": {"p50": 600, "p90": None},
    "predicted_finish_at": {"p50": "2026-11-16T14:10:00Z", "p90": None},
    "reason": None,
    "tasks": [
        {
            "task_id": "t1",
            "task_key": "research",
            "status": "running",
            "planned": False,
            "remaining_seconds": {"p50": 240},
            "predicted_start_at": {"p50": None},
            "criticality": 0.4,
        },
        {
            "task_id": None,
            "task_key": "write",
            "status": "pending",
            "planned": True,
            "remaining_seconds": {"p50": 600},
            "predicted_start_at": {"p50": "2026-11-16T14:04:00Z"},
            "waiting_for": [{"task_id": "t1", "task_key": "research"}],
            "criticality": 1.0,
        },
    ],
    "bottlenecks": [{"task_key": "write"}, {"task_id": "t9", "task_key": None}],
    "critical_path": {"tasks": [{"task_key": "research"}, {"task_key": "write"}], "share": 0.9},
    "changes": [{"kind": "task_status", "task_key": "research", "detail": "failed -> running"}],
    "assumptions": ["x"],
}


@pytest.fixture
def stub() -> Iterator[StubBackend]:
    with stub_backend() as s:
        yield s


def graph() -> WorkflowGraph:
    g = WorkflowGraph()
    g.task("research", agent="a1", model="m", pool="llm", input_bytes=5)
    g.task("write up", agent="a 2", category="writing", depends_on="research", key="write")
    g.task("review", depends_on=["write", "research"])
    g.pool("llm", capacity=2)
    return g


def test_declares_steps_dependencies_and_pools(stub: StubBackend) -> None:
    stub.put_reply = (200, {"revision": 3, "changed": True}, {})
    with Client(stub.url, api_key="eta_key") as eta:
        result = eta.declare_workflow("Launch flow", graph())
    assert result.ok and (result.workflow_id, result.revision) == ("Launch_flow", 3)
    [request] = stub.requests
    assert (request["method"], request["path"]) == ("PUT", "/v1/workflows/Launch_flow/graph")
    assert request["headers"]["If-Match"] == "*"
    assert request["headers"]["Authorization"] == "Bearer eta_key"
    body = request["body"]
    assert body["name"] == "Launch flow"
    assert body["tasks"][0] == {
        "key": "research",
        "agent_id": "a1",
        "task_type": "user_defined",
        "task_category": "research",
        "source_type": "sdk_instrumented",
        "source_name": "python-sdk",
        "model_id": "m",
        "resource_pool": "llm",
        "input_bytes": 5,
    }
    assert (body["tasks"][1]["key"], body["tasks"][1]["task_category"]) == ("write", "writing")
    pairs = [(d["upstream"], d["downstream"]) for d in body["dependencies"]]
    assert pairs == [("research", "write"), ("write", "review"), ("research", "review")]
    assert body["pools"] == [{"name": "llm", "capacity": 2}]


def test_tasks_carry_the_key_and_pool_of_their_step(stub: StubBackend) -> None:
    with Client(stub.url) as eta, eta.workflow("w") as wf:
        wf.task("write up", pool="llm")
        wf.task("second draft", key="write")
        eta.flush()
    queued = [e["attributes"] for e in stub.events if e["event_type"] == "task_queued"]
    assert [(a["task_key"], a.get("resource_pool")) for a in queued] == [
        ("write_up", "llm"),
        ("write", None),
    ]
    stub.validated()


@pytest.mark.parametrize(
    ("status", "body", "reason", "detail"),
    [
        (409, {"detail": {"message": "a -> b -> a", "cycle": ["a"]}}, "cycle", "a -> b -> a"),
        (422, {"detail": {"message": "unknown task"}}, "invalid_graph", "unknown task"),
        (
            422,
            {"detail": [{"loc": ["body", "pools", 0, "capacity"], "msg": "too small"}]},
            "invalid_graph",
            "pools.0.capacity: too small",
        ),
        (404, {"detail": "Not Found"}, "endpoint_not_found", None),
        (401, {"detail": "invalid API key"}, "http_401", None),
        (503, b"<html>", "http_503", None),
        (200, b"<html>", "invalid_response", None),
        (200, {"revision": "x"}, "invalid_response", None),
    ],
)
def test_a_refused_declaration_says_why(
    stub: StubBackend, status: int, body: Any, reason: str, detail: str | None
) -> None:
    stub.put_reply = (status, body, {})
    with Client(stub.url) as eta:
        result = eta.declare_workflow("w", graph())
    assert (result.ok, result.reason, result.detail) == (False, reason, detail)


def test_nothing_raises_without_a_usable_backend(stub: StubBackend) -> None:
    with Client(closed_port_url()) as eta:
        assert eta.declare_workflow("w", graph()).reason == "unreachable"
        assert eta.get_workflow_forecast("w").reason == "unreachable"
    stub.delay = 5.0
    with Client(stub.url, timeout=0.2) as eta:
        assert eta.declare_workflow("w", graph()).reason == "timeout"
        assert eta.get_workflow_forecast("w").reason == "timeout"
    off = Client(None)
    assert off.declare_workflow("w", graph()).reason == "disabled"
    assert off.get_workflow_forecast("w").reason == "disabled"


def test_unusable_values_do_not_raise(stub: StubBackend) -> None:
    odd: Any = object()
    g = WorkflowGraph()
    g.task(odd, depends_on=odd, model=odd)
    g.pool("p", odd)
    with Client(stub.url) as eta:
        assert eta.declare_workflow("w", g).reason == "invalid_graph"
        assert eta.declare_workflow(odd, graph()).reason == "invalid_workflow_id"
        assert eta.get_workflow_forecast(odd).reason == "invalid_workflow_id"
        assert eta.get_workflow_forecast("w", quantiles=[odd]).reason == "invalid_response"
    assert stub.requests == []
    with pytest.raises(TypeError, match="modle"):  # a typo in code is still reported
        g.task("x", modle="m")


def test_reads_a_workflow_forecast(stub: StubBackend) -> None:
    stub.get_reply = (200, FORECAST, {})
    with Client(stub.url) as eta:
        with eta.workflow("launch-flow") as wf:
            f = eta.get_workflow_forecast(wf)
        eta.get_workflow_forecast("launch-flow", quantiles=(0.5,))
    gets = [r["path"] for r in stub.requests if r["method"] == "GET"]
    assert gets == [
        f"/v1/workflows/launch-flow/forecast?quantiles=0.5,0.8,0.9&run_id={wf.id}",
        "/v1/workflows/launch-flow/forecast?quantiles=0.5",
    ]
    assert f.available and f.remaining_seconds == {"p50": 600.0, "p90": None}
    assert f.predicted_finish_at == {"p50": "2026-11-16T14:10:00Z"}
    assert (f.bottlenecks, f.critical_path) == (("write", "t9"), ("research", "write"))
    assert f.changes == ("research: task_status: failed -> running",)
    write = f.task("write")
    assert write is not None and write.planned and write.waiting_for == ("research",)
    assert write.predicted_start_at["p50"] == "2026-11-16T14:04:00Z"
    assert f.task("t1") == f.task("research") and f.task("nope") is None
    assert f.raw == FORECAST


def test_no_estimate_keeps_the_reason_and_the_steps(stub: StubBackend) -> None:
    body = {
        **FORECAST,
        "remaining_seconds": {"p50": None},
        "reason": "blocked",
        "reason_detail": "task_failed",
    }
    stub.get_reply = (200, body, {})
    with Client(stub.url) as eta:
        f = eta.get_workflow_forecast("launch-flow")
        assert (f.available, f.reason, f.reason_detail) == (False, "blocked", "task_failed")
        assert len(f.tasks) == 2
        stub.get_reply = (404, {"detail": "workflow 'x' not found"}, {})
        assert eta.get_workflow_forecast("x").reason == "workflow_not_found"
        stub.get_reply = (200, {"tasks": "?", "critical_path": 3, "remaining_seconds": 1}, {})
        assert eta.get_workflow_forecast("x").reason == "no_estimate"
        with eta.run() as unnamed:
            assert eta.get_workflow_forecast(unnamed).reason == "invalid_workflow_id"


def test_async_variants(stub: StubBackend) -> None:
    stub.put_reply = (200, {"revision": 1, "changed": False}, {})
    stub.get_reply = (200, FORECAST, {})

    async def main() -> tuple[bool, bool]:
        async with Client(stub.url) as eta:
            declared = await eta.adeclare_workflow("w", graph())
            return declared.ok, (await eta.aget_workflow_forecast("w")).available

    assert asyncio.run(main()) == (True, True)
