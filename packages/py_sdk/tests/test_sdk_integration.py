"""The SDK against the real FastAPI app over HTTP, with API-key auth and real migrations."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import urllib.request
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from eta_api.auth import create_api_key
from eta_api.cli import migrate
from eta_api.config import Settings
from eta_api.db import Database
from eta_api.main import create_app
from eta_api.models import Workspace
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from universal_eta import Client, WorkflowGraph


@dataclass
class Api:
    url: str
    key: str

    def get(self, path: str) -> Any:
        req = urllib.request.Request(
            self.url + path, headers={"Authorization": f"Bearer {self.key}"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.load(resp)


@pytest.fixture(scope="module")
def database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Database]:
    path: Path = tmp_path_factory.mktemp("sdk") / "eta.db"
    url = f"sqlite:///{path}"
    migrate(url)
    db = Database(url)
    yield db
    db.engine.dispose()


def make_app(db: Database) -> FastAPI:
    return create_app(Settings(database_url=db.url, auth_mode="api_key"), db)


@contextmanager
def serve(db: Database, app: FastAPI) -> Iterator[Api]:
    workspace = f"wk_{uuid.uuid4().hex[:12]}"
    with db.sessionmaker() as s:
        s.add(Workspace(id=workspace, name=workspace))
        s.flush()
        key = create_api_key(s, workspace, "sdk-test")
        s.commit()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "server did not start"
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield Api(f"http://127.0.0.1:{port}", key)
    finally:
        server.should_exit = True
        thread.join(10)


@pytest.fixture
def api(database: Database) -> Iterator[Api]:
    with serve(database, make_app(database)) as running:
        yield running


def test_run_and_task_states_match_what_happened(api: Api) -> None:
    with Client(api.url, api_key=api.key) as eta:
        with eta.workflow("launch-flow") as wf:
            research = wf.task("research", agent="a1", model="provider/model", input_bytes=1200)
            testing = wf.task("testing", agent="a2", depends_on=[research.id])
            with research, wf.task("nested") as nested:
                pass
            with testing, testing.tool("pytest"):
                testing.progress(0.5)

            flaky = wf.task("flaky")
            for attempt in range(2):
                try:
                    with flaky:
                        if attempt == 0:
                            raise ConnectionError("not sent")
                except ConnectionError:
                    pass

            with pytest.raises(ZeroDivisionError), wf.task("broken") as broken:
                _ = 1 / 0
            with pytest.raises(asyncio.CancelledError), wf.task("stopped") as stopped:
                raise asyncio.CancelledError
            paused = wf.task("paused")
            paused.start()
            paused.waiting()
            never = wf.task("never", depends_on=[paused])
        assert eta.flush(10.0), eta.stats

    run = api.get(f"/v1/runs/{wf.id}")
    assert (run["status"], run["workflow_id"]) == ("completed", "launch-flow")
    assert run["started_at"] and run["finished_at"]
    tasks = {t["task_id"]: t for t in run["tasks"]}
    states = {k: (tasks[k]["status"], tasks[k]["attempt"]) for k in tasks}
    assert states == {
        research.id: ("completed", 1),
        testing.id: ("completed", 1),
        nested.id: ("completed", 1),
        flaky.id: ("completed", 2),
        broken.id: ("failed", 1),
        stopped.id: ("cancelled", 1),
        paused.id: ("waiting", 1),
        never.id: ("pending", 1),
        # Server behaviour: the task_id that run events must carry shows up as a task.
        f"{wf.id}.run": ("unknown", 1),
    }
    assert all(t["anomalies"] == [] for t in tasks.values())
    assert tasks[nested.id]["parent_task_id"] == research.id
    assert tasks[testing.id]["upstream_task_ids"] == [research.id]
    assert tasks[never.id]["upstream_task_ids"] == [paused.id]
    first = tasks[research.id]
    assert (first["agent_id"], first["model_id"], first["provider"]) == (
        "a1",
        "provider/model",
        None,
    )
    assert first["source_type"] == "sdk_instrumented" and first["source_name"] == "python-sdk"
    assert first["active_duration_seconds"] >= 0
    assert tasks[never.id]["active_duration_seconds"] is None

    detail = api.get(f"/v1/tasks/{broken.id}")
    failed = detail["events"][-1]["payload"]
    assert failed["attributes"]["error_type"] == "ZeroDivisionError"


def test_async_tasks_persist(api: Api) -> None:
    async def main() -> str:
        async with Client(api.url, api_key=api.key) as eta:

            async def one(name: str) -> None:
                async with wf.task(name):
                    await asyncio.sleep(0)

            async with eta.workflow("async-flow") as wf:
                await asyncio.gather(one("a"), one("b"), one("c"))
        return str(wf.id)

    run = api.get(f"/v1/runs/{asyncio.run(main())}")
    assert run["status"] == "completed"
    done = [t for t in run["tasks"] if t["status"] == "completed"]
    assert sorted(t["task_category"] for t in done) == ["a", "b", "c"]


def test_a_lost_response_does_not_double_count(database: Database) -> None:
    app = make_app(database)
    lost: list[int] = []

    @app.middleware("http")
    async def lose_first_response(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)  # the batch is committed
        if request.method == "POST" and not lost:
            lost.append(response.status_code)
            return JSONResponse(status_code=503, content={"detail": "response lost"})
        return response

    with serve(database, app) as api:
        with Client(api.url, api_key=api.key, backoff=0.01) as eta:
            with eta.workflow("w") as wf, wf.task("t") as task:
                pass
            assert eta.flush(10.0), eta.stats
        assert lost == [200]
        run = api.get(f"/v1/runs/{wf.id}")
        assert run["event_count"] == 5
        assert api.get(f"/v1/tasks/{task.id}")["event_count"] == 3


def test_a_wrong_api_key_loses_telemetry_but_not_the_work(api: Api) -> None:
    with Client(api.url, api_key="eta_wrong") as eta:
        with eta.workflow("w") as wf, wf.task("t"):
            answer = 6 * 7
        assert eta.flush(10.0) is False
    assert answer == 42
    assert eta.stats.sent == 0 and eta.stats.dropped_rejected == 5
    assert api.get("/v1/runs")["total"] == 0


def test_forecast_for_a_task_with_no_history(api: Api) -> None:
    with (
        Client(api.url, api_key=api.key) as eta,
        eta.workflow("w") as wf,
        wf.task("first-ever") as task,
    ):
        assert eta.flush(10.0)
        forecast = eta.get_task_forecast(task)
    # Before the forecast endpoint exists this is "endpoint_not_found"; afterwards it must be a
    # readable server answer. Either way there is a reason or a real number, never a guess.
    assert forecast.available or forecast.reason
    assert forecast.reason not in {"unreachable", "timeout", "invalid_response"}
    assert not (forecast.reason or "").startswith("http_")


def test_declared_workflow_is_forecast_from_its_own_earlier_runs(api: Api) -> None:
    graph = WorkflowGraph()
    graph.task("fetch", pool="io")
    graph.task("parse", depends_on="fetch")
    graph.pool("io", capacity=1)

    async def run_once(eta: Client) -> None:
        async with eta.workflow("etl") as wf:
            fetch = wf.task("fetch", pool="io")
            parse = wf.task("parse", depends_on=fetch)
            async with fetch:
                await asyncio.sleep(1.5)  # long enough for the live run to still be inside it
            async with parse:
                await asyncio.sleep(0.05)

    async def history(eta: Client) -> None:
        await asyncio.gather(*(run_once(eta) for _ in range(12)))

    with Client(api.url, api_key=api.key, timeout=10) as eta:
        first = eta.declare_workflow("etl", graph)
        assert first.ok and first.revision == 1 and first.changed
        again = eta.declare_workflow("etl", graph)
        assert again.ok and not again.changed
        asyncio.run(history(eta))
        with eta.workflow("etl") as wf, wf.task("fetch", pool="io"):
            assert eta.flush(10.0), eta.stats
            f = eta.get_workflow_forecast(wf)
            assert f.available, (f.reason, f.reason_detail)
            assert f.run_id == wf.id and len(f.tasks) == 2
            parse = f.task("parse")
            assert parse is not None and parse.planned and parse.waiting_for == ("fetch",)
            assert parse.predicted_start_at["p50"] < parse.predicted_finish_at["p50"]

        looped = WorkflowGraph()
        looped.task("a", depends_on="b")
        looped.task("b", depends_on="a")
        refused = eta.declare_workflow("etl", looped)
        assert refused.reason == "cycle" and "a -> b -> a" in (refused.detail or "")
