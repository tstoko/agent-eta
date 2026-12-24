"""Every route of the application, with every kind of caller that must not get in.

The routes are read from the application itself. One that is missing in ``ROUTES`` fails the test,
so nobody can add an endpoint without saying who may use it and trying it as somebody else.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from conftest import ev, key_for, make_client
from eta_api.db import Database, utcnow
from eta_api.main import create_app, required_scope
from eta_api.models import ApiKey
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_erasure import NOW, contents, fill, send

Headers = dict[str, str]
GRAPH = {"tasks": [{"key": "a"}], "dependencies": [], "pools": []}


@dataclass
class Call:
    scope: str | None
    #: Identifiers in the address: those of the workspace that is being attacked.
    path: dict[str, str] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    body: Any = None
    #: Answer to the owner, and to another workspace that names the same things.
    own: int = 200
    foreign: int = 404


RUN, TASK, WORKFLOW = {"run_id": "secretrun"}, {"task_id": "secretrun.a"}, {"workflow_id": "wf"}
ROUTES: dict[tuple[str, str], Call] = {
    ("POST", "/v1/events"): Call(
        "ingest", body={"events": [ev("task_started", "x", "r_new")]}, foreign=200
    ),
    ("POST", "/v1/workflows"): Call(
        "ingest", body={"workflow_id": "new", "name": "n"}, own=201, foreign=201
    ),
    ("PUT", "/v1/workflows/{workflow_id}/graph"): Call("ingest", WORKFLOW, body=GRAPH, own=409),
    ("GET", "/v1/session"): Call(None, foreign=200),
    ("GET", "/v1/runs"): Call("read", foreign=200),
    ("GET", "/v1/runs/{run_id}"): Call("read", RUN),
    ("GET", "/v1/runs/{run_id}/events"): Call("read", RUN),
    ("GET", "/v1/runs/{run_id}/forecasts"): Call("read", RUN),
    ("GET", "/v1/tasks"): Call("read", params=RUN, foreign=200),
    ("GET", "/v1/task-filters"): Call("read", foreign=200),
    ("GET", "/v1/tasks/{task_id}"): Call("read", TASK),
    ("GET", "/v1/tasks/{task_id}/events"): Call("read", TASK),
    ("GET", "/v1/tasks/{task_id}/forecast"): Call("read", TASK),
    ("GET", "/v1/tasks/{task_id}/forecasts"): Call("read", TASK),
    ("POST", "/v1/tasks/forecasts"): Call(
        "read", body={"task_ids": ["secretrun.a"], "max_age_seconds": 0}, foreign=200
    ),
    ("GET", "/v1/metrics/calibration"): Call("read", foreign=200),
    ("GET", "/v1/workflows"): Call("read", foreign=200),
    ("GET", "/v1/workflows/{workflow_id}"): Call("read", WORKFLOW, RUN),
    ("GET", "/v1/workflows/{workflow_id}/graph"): Call("read", WORKFLOW),
    ("GET", "/v1/workflows/{workflow_id}/forecast"): Call("read", WORKFLOW, RUN),
    ("GET", "/v1/stream"): Call("read", params=RUN),
    ("GET", "/v1/changes"): Call("read", params={**RUN, "since": 0}),
    ("GET", "/v1/stored"): Call("read", foreign=200),
    ("GET", "/v1/export"): Call("admin", foreign=200),
    ("DELETE", "/v1/runs/{run_id}"): Call("admin", RUN),
    ("GET", "/v1/settings/retention"): Call("admin", foreign=200),
    ("PUT", "/v1/settings/retention"): Call(
        "admin", body={"run_days": 5, "forecast_days": 5}, foreign=200
    ),
    ("GET", "/v1/settings/retention/preview"): Call("admin", params={"run_days": 1}, foreign=200),
    ("GET", "/v1/settings/shared-training"): Call("admin", foreign=200),
    ("PUT", "/v1/settings/shared-training"): Call("admin", body={"allowed": False}, foreign=200),
}
#: No workspace data: whether the server runs, its interface, and the dashboard's own files.
PUBLIC = {
    ("GET", "/healthz"),
    ("GET", "/readyz"),
    ("GET", "/openapi.json"),
    ("GET", "/"),
    ("GET", "/dashboard"),
    ("GET", "/dashboard/{path:path}"),
}


def routes_of(app: FastAPI) -> dict[tuple[str, str], Any]:
    """Also those that are hidden from the OpenAPI document."""
    found: dict[tuple[str, str], Any] = {}

    def collect(routes: list[Any]) -> None:
        for route in routes:
            router: APIRouter | None = getattr(route, "original_router", None)
            if router is not None:
                collect(list(router.routes))
                continue
            for method in route.methods - {"HEAD"}:
                found[method, route.path] = route

    collect(list(app.routes))
    return found


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    with make_client(db, now=NOW, auth_failures_per_minute=0) as c:
        yield c


def ask(app: Any, method: str, path: str, call: Call, headers: Headers) -> tuple[int, str]:
    """One request, straight to the application. Hangs up after the first piece of an answer
    that does not end."""
    status, text = 0, ""

    async def talk() -> None:
        nonlocal status, text
        from httpx import QueryParams

        body = b"" if call.body is None else json.dumps(call.body).encode()
        requests = [{"type": "http.request", "body": body, "more_body": False}]
        answered = asyncio.Event()

        async def receive() -> dict[str, Any]:
            if requests:
                return requests.pop()
            await answered.wait()
            return {"type": "http.disconnect"}

        async def reply(message: Any) -> None:
            nonlocal status, text
            if message["type"] == "http.response.start":
                status = message["status"]
            else:
                text += message.get("body", b"").decode()
                if path.endswith("/stream") or not message.get("more_body"):
                    answered.set()

        sent = {"content-type": "application/json", "host": "testserver", **headers}
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path.format(**call.path),
            "raw_path": path.format(**call.path).encode(),
            "query_string": str(QueryParams(call.params)).encode(),
            "root_path": "",
            "headers": [(k.lower().encode(), v.encode()) for k, v in sent.items()],
            "client": ("192.0.2.1", 1),
            "server": ("testserver", 80),
        }
        async with asyncio.timeout(20):
            await app(scope, receive, reply)

    asyncio.run(talk())
    return status, text


def test_every_route_is_listed_here(client: TestClient) -> None:
    found = routes_of(client.app)  # type: ignore[arg-type]
    assert found.keys() == ROUTES.keys() | PUBLIC
    for key, call in ROUTES.items():
        scope = required_scope(found[key]).scope
        assert (scope.value if scope else None) == call.scope, key


def test_a_route_without_a_scope_stops_the_application(monkeypatch: pytest.MonkeyPatch) -> None:
    forgotten = APIRouter(prefix="/v1")
    forgotten.add_api_route("/forgotten", lambda: "secret", methods=["GET"])
    monkeypatch.setattr("eta_api.main.API_ROUTERS", (forgotten,))
    with pytest.raises(RuntimeError, match="/v1/forgotten"):
        create_app()
    assert isinstance(forgotten.routes[0], APIRoute)


@pytest.mark.parametrize("route", ROUTES, ids=" ".join)
def test_refused(client: TestClient, db: Database, route: tuple[str, str]) -> None:
    """Nobody without the right key gets anything, and nothing changes."""
    method, path = route
    call = ROUTES[route]
    owner = key_for(db, "wk")
    fill(client, owner)
    fill(client, key_for(db, "wk_b", "ingest read"))
    revoked, expired = key_for(db, "wk"), key_for(db, "wk", expires_at=utcnow())
    with db.sessionmaker() as s:
        newest = s.query(ApiKey).filter_by(workspace_id="wk").order_by(ApiKey.id).all()
        s.execute(update(ApiKey).where(ApiKey.id == newest[1].id).values(revoked_at=utcnow()))
        s.commit()
    later = key_for(db, "wk", "ingest read admin", utcnow() + timedelta(days=1))
    key = owner["Authorization"].removeprefix("Bearer ")
    before = contents(db, "wk")
    wrong: dict[str, Headers] = {
        "no key": {},
        "unknown key": {"Authorization": "Bearer eta_" + "x" * 43},
        "part of a key": {"Authorization": f"Bearer {key[:-1]}"},
        "another scheme": {"Authorization": f"Basic {key}"},
        "only a scheme": {"Authorization": "Bearer"},
        "revoked": revoked,
        "expired": expired,
    }
    for what, headers in wrong.items():
        status, text = ask(client.app, method, path, call, headers)
        assert status == 401, what
        assert "secret" not in text and key not in text
    # A key can be sent in no other way, where it would end up in logs and in the history.
    for name in ("key", "api_key", "token", "access_token"):
        given = Call(call.scope, call.path, {**call.params, name: key}, call.body)
        assert ask(client.app, method, path, given, {})[0] == 401
    if call.scope is not None:
        others = " ".join({"ingest", "read", "admin"} - {call.scope})
        less = key_for(db, "wk", others)
        status, text = ask(client.app, method, path, call, less)
        assert status == 403 and call.scope in text and "secretrun" not in text
    assert contents(db, "wk") == before
    assert ask(client.app, "GET", "/v1/session", Call(None), later)[0] == 200


@pytest.mark.parametrize("route", ROUTES, ids=" ".join)
def test_another_workspace(client: TestClient, db: Database, route: tuple[str, str]) -> None:
    """With every right in its own workspace, a caller learns and changes nothing elsewhere."""
    method, path = route
    call = ROUTES[route]
    owner = key_for(db, "wk", call.scope or "read")
    attacker = key_for(db, "wk_attacker")
    fill(client, key_for(db, "wk"))
    before = contents(db, "wk")
    expected = 200 if route == ("PUT", "/v1/workflows/{workflow_id}/graph") else call.foreign
    status, text = ask(client.app, method, path, call, attacker)
    assert status == expected, text
    if status == 404:
        # The same words as for something that exists nowhere.
        missing = Call(call.scope, {k: "nowhere" for k in call.path}, call.params, call.body)
        missing.params = {k: "nowhere" if k == "run_id" else v for k, v in call.params.items()}
        _, same = ask(client.app, method, path, missing, attacker)
        for name in {*call.path.values(), *map(str, call.params.values())} - {"0"}:
            text = text.replace(repr(name), "'nowhere'")
        assert text == same
    else:
        for name in ("secretrun", "past", '"wk"'):
            assert name not in text or name in json.dumps(call.body)
    assert contents(db, "wk") == before
    # The owner's key with just this one scope is enough.
    status, text = ask(client.app, method, path, call, owner)
    assert status == call.own, text


def test_a_foreign_run_cannot_be_deleted_or_blocked(client: TestClient, db: Database) -> None:
    """Deleting in one workspace says nothing about the same id in another."""
    a, b = key_for(db, "wk_a"), key_for(db, "wk_b")
    for h in (a, b):
        send(client, h, ev("task_started", "t", "shared"))
    assert client.delete("/v1/runs/shared", headers=b).status_code == 200
    assert client.get("/v1/runs/shared", headers=a).status_code == 200
    assert send(client, a, ev("task_completed", "t", "shared", 4))["accepted"] == 1


def test_local_mode(db: Database) -> None:
    """Everything is allowed from this computer, and nothing from a website or through a proxy."""
    with make_client(db, "local") as c:
        assert c.get("/v1/session").json()["scopes"] == ["ingest", "read", "admin"]
        assert c.get("/v1/export").status_code == 200
        body = {"events": [ev("task_started")]}
        fine = ("http://127.0.0.1", "http://localhost:5173", "chrome-extension://abcdef")
        for origin in fine:
            r = c.post("/v1/events", json=body, headers={"Origin": origin})
            assert r.status_code == 200, origin
        for origin in (
            "https://evil.example",
            "http://127.0.0.1.evil.example",
            "null",
            "http://[",
            "x",
        ):
            r = c.post("/v1/events", json=body, headers={"Origin": origin})
            assert r.status_code == 403, origin
            assert c.delete("/v1/runs/run_01", headers={"Origin": origin}).status_code == 403
        for name in ("X-Forwarded-For", "Forwarded", "X-Real-IP", "Via"):
            assert c.get("/v1/runs", headers={name: "127.0.0.1"}).status_code == 403
        for host in ("evil.example", "127.0.0.1.evil.example", "[::1", "a@b@c", ""):
            assert c.get("/v1/runs", headers={"Host": host}).status_code == 403
    with make_client(db, "local", host="10.0.0.8") as c:
        assert c.get("/v1/session").status_code == 403
