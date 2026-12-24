"""Live changes against a real server, because the test client cannot read an endless response."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
import uvicorn
from conftest import ev
from eta_api.config import Settings
from eta_api.db import Database, utcnow
from eta_api.main import create_app
from eta_api.models import ApiKey
from sqlalchemy import update

Headers = dict[str, str]
MakeWs = Callable[[str], Headers]
Message = tuple[str, str | None, dict[str, Any]]


class Server:
    def __init__(self, url: str, app: Any) -> None:
        self.url, self.feed = url, app.state.feed

    def post(self, headers: Headers, *events: dict[str, Any]) -> None:
        r = httpx.post(f"{self.url}/v1/events", json={"events": list(events)}, headers=headers)
        assert r.status_code == 200, r.text


@contextmanager
def serve(db: Database, **settings: Any) -> Iterator[Server]:
    """A server of its own: two of them on one database share nothing but that database."""
    quick = {
        "stream_poll_seconds": 0.1,
        "stream_min_interval_seconds": 0.3,
        "stream_heartbeat_seconds": 0.5,
        "stream_key_check_seconds": 0.2,
    }
    app = create_app(Settings(database_url=db.url, **{**quick, **settings}), Database(db.url))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "server did not start"
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield Server(f"http://127.0.0.1:{port}", app)
    finally:
        app.state.feed.close()
        server.should_exit = True
        thread.join(10)
        assert not thread.is_alive(), "open streams kept the server from stopping"


@pytest.fixture
def server(db: Database) -> Iterator[Server]:
    with serve(db) as running:
        yield running


@contextmanager
def stream(
    server: Server, headers: Headers, last: str | None = None, **params: str
) -> Iterator[Iterator[Message]]:
    sent = headers | ({"Last-Event-ID": last} if last is not None else {})
    with httpx.stream(
        "GET", f"{server.url}/v1/stream", params=params, headers=sent, timeout=10
    ) as response:
        assert response.status_code == 200, response.read()
        assert response.headers["content-type"].startswith("text/event-stream")

        def messages() -> Iterator[Message]:
            fields: dict[str, str] = {}
            for line in response.iter_lines():
                if line:
                    name, _, value = line.partition(": ")
                    fields[name] = value
                elif "event" in fields:
                    yield fields["event"], fields.get("id"), json.loads(fields["data"])
                    fields = {}

        yield messages()


def until(messages: Iterator[Message], event: str) -> Message:
    return next(m for m in messages if m[0] == event)


def wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_changes_arrive_from_this_and_from_another_process(
    db: Database, server: Server, workspace: MakeWs
) -> None:
    h = workspace("wk")
    with serve(db) as other, stream(server, h) as messages:
        kind, _, hello = next(messages)
        assert (kind, hello["resumed"]) == ("ready", False)
        for source, task in ((server, "a"), (other, "b")):
            source.post(h, ev("task_started", task, "run", workflow_id="wf"))
            _, _, change = until(messages, "change")
            assert [(t["task_id"], t["status"]) for t in change["tasks"]] == [(task, "running")]
            assert change["runs"][0]["workflow_id"] == "wf"


def test_a_stream_never_shows_another_workspace(server: Server, workspace: MakeWs) -> None:
    mine, theirs = workspace("wk_a"), workspace("wk_b")
    server.post(theirs, ev("task_started", "secret", "their_run", workflow_id="their_wf"))
    for scope in ({"workflow_id": "their_wf"}, {"run_id": "their_run"}, {"task_id": "secret"}):
        for path in ("stream", "changes"):
            r = httpx.get(f"{server.url}/v1/{path}", params=scope, headers=mine)
            assert r.status_code == 404
    with stream(server, mine) as messages:
        next(messages)
        server.post(theirs, ev("task_completed", "secret", "their_run", 5))
        server.post(mine, ev("task_started", "own", "own_run"))
        kind, _, change = next(messages)
        assert kind == "change" and [t["task_id"] for t in change["tasks"]] == ["own"]
    assert httpx.get(f"{server.url}/v1/stream").status_code == 401


def test_scopes(server: Server, workspace: MakeWs) -> None:
    h = workspace("wk")
    server.post(h, ev("task_started", "a", "r1", workflow_id="wf"), ev("task_started", "b", "r2"))
    for scope in ({"workflow_id": "wf"}, {"run_id": "r1"}, {"task_id": "a"}):
        with stream(server, h, **scope) as messages:
            next(messages)
            server.post(h, ev("task_progress", "b", "r2", 1))
            assert next(messages)[0] == "heartbeat"
            server.post(h, ev("task_progress", "a", "r1", 1, workflow_id="wf"))
            assert [t["task_id"] for t in until(messages, "change")[2]["tasks"]] == ["a"]


def test_resuming_delivers_the_present_state_of_what_was_missed(
    server: Server, workspace: MakeWs
) -> None:
    h = workspace("wk")
    server.post(h, ev("task_started", "old"))
    with stream(server, h) as messages:
        last = next(messages)[1]
    server.post(h, ev("task_started", "new", "run_2", 1))
    server.post(h, ev("task_completed", "new", "run_2", 2))
    with stream(server, h, last) as messages:
        assert next(messages)[2]["resumed"] is True
        change = next(messages)[2]
        assert [(t["task_id"], t["status"]) for t in change["tasks"]] == [("new", "completed")]
    polled = httpx.get(f"{server.url}/v1/changes", params={"since": last}, headers=h).json()
    assert polled["tasks"] == change["tasks"] and polled["seq"] == change["seq"]
    for unusable in ("999999", "nonsense"):
        with stream(server, h, unusable) as messages:
            assert next(messages)[2]["resumed"] is False


def test_a_burst_is_combined_and_ends_with_the_last_state(
    server: Server, workspace: MakeWs
) -> None:
    h = workspace("wk")
    with stream(server, h) as messages:
        next(messages)
        server.post(h, ev("task_started", "t"))
        for i in range(1, 40):
            server.post(h, ev("task_progress", "t", at=i))
        server.post(h, ev("task_completed", "t", at=50))
        seen = 0
        for kind, _, data in messages:
            seen += kind == "change"
            if kind == "change" and data["tasks"][0]["status"] == "completed":
                break
        assert data["runs"][0]["event_count"] == 41
        assert seen < 20


def test_a_revoked_key_ends_the_stream(db: Database, server: Server, workspace: MakeWs) -> None:
    h = workspace("wk")
    with stream(server, h) as messages:
        next(messages)
        with db.sessionmaker() as s:
            s.execute(update(ApiKey).values(revoked_at=utcnow()))
            s.commit()
        assert until(messages, "closing")[2] == {"reason": "key_revoked"}
        assert next(messages, None) is None


def test_idle_streams_hold_nothing_and_leave_nothing_behind(
    db: Database, workspace: MakeWs
) -> None:
    """More streams than worker threads (40) and pooled connections (15)."""
    h = workspace("wk")
    n = 60
    with serve(db, stream_heartbeat_seconds=30, stream_max_per_workspace=n) as server:
        limits = httpx.Limits(max_connections=n + 5)
        with httpx.Client(headers=h, limits=limits, timeout=20) as client:
            request = client.build_request("GET", f"{server.url}/v1/stream")
            open_streams = [client.send(request, stream=True) for _ in range(n)]
            assert {r.status_code for r in open_streams} == {200}
            assert client.get(f"{server.url}/v1/stream").status_code == 503
            # Another workspace still gets its share.
            other = workspace("wk_other")
            with stream(server, other) as messages:
                assert next(messages)[0] == "ready"
            begun = time.monotonic()
            for i in range(20):
                server.post(h, ev("task_started", f"t{i}"))
                assert client.get(f"{server.url}/v1/runs").status_code == 200
            assert time.monotonic() - begun < 10
            # Between two looks of the watcher, no connection is in use.
            wait_for(lambda: server.feed.db.engine.pool.checkedout() == 0)
            assert len(server.feed) == n
            for r in open_streams:
                r.close()
            wait_for(lambda: len(server.feed) == 0)
