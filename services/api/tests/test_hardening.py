"""Limits, and what must never be in a log, an error or an answer to somebody else."""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import ev, key_for, make_client
from eta_api import logs
from eta_api.db import Database
from eta_api.limits import _MAX_CLIENTS, RateLimit, client_network
from eta_api.models import ApiKey, Event
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

Headers = dict[str, str]
#: Must not turn up anywhere but in the workspace that sent it.
MARK = "maria.example@mail.example"


# --- limits --------------------------------------------------------------------------------------


def test_token_bucket() -> None:
    now = 0.0
    limit = RateLimit(60, clock=lambda: now)
    assert [limit.take("a") for _ in range(60)] == [0] * 60
    assert limit.take("a") == 1
    assert limit.take("b") == 0  # everybody has their own
    now = 0.5
    assert limit.take("a") == 1
    now = 1.0
    assert (limit.take("a"), limit.take("a")) == (0, 1)
    now = 1000.0
    assert [limit.take("a") for _ in range(61)] == [0] * 60 + [1]
    assert [RateLimit(0).take("a") for _ in range(100)] == [0] * 100
    slow = RateLimit(2, clock=lambda: now)
    assert [slow.take("a") for _ in range(3)] == [0, 0, 30]
    assert (slow.blocked("a"), slow.blocked("never seen")) == (30, 0)
    for i in range(_MAX_CLIENTS + 50):
        slow.take(i)
    assert len(slow._buckets) == _MAX_CLIENTS


def test_client_networks() -> None:
    assert client_network("192.0.2.7") == "192.0.2.7"
    assert client_network("2001:db8::1") == client_network("2001:db8::ffff:1")
    assert client_network("2001:db8::1") != client_network("2001:db8:0:1::1")
    assert client_network(None) == "unknown"


def test_requests_per_key(db: Database) -> None:
    a, b = key_for(db, "wk"), key_for(db, "wk")
    with make_client(db, rate_limit_per_minute=5) as c:
        assert [c.get("/v1/runs", headers=a).status_code for _ in range(5)] == [200] * 5
        r = c.post("/v1/events", json={"events": [ev("task_started")]}, headers=a)
        assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 12
        assert c.get("/v1/runs", headers=b).status_code == 200
        assert c.get("/healthz").status_code == 200
        with db.sessionmaker() as s:
            assert s.scalars(select(Event)).all() == []
    with make_client(db, "local", rate_limit_per_minute=1) as c:
        assert [c.get("/v1/runs").status_code for _ in range(5)] == [200] * 5


def test_failed_attempts_are_slowed_down_without_locking_others_out(db: Database) -> None:
    working, new = key_for(db, "wk"), key_for(db, "wk")
    wrong = {"Authorization": "Bearer eta_guess"}
    with make_client(db, auth_failures_per_minute=3) as c:
        assert c.get("/v1/runs", headers=working).status_code == 200
        assert [c.get("/v1/runs", headers=wrong).status_code for _ in range(3)] == [401] * 3
        for h in (wrong, {}, new):
            r = c.get("/v1/runs", headers=h)
            assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
        # A key that already worked here goes on working, for example behind the same proxy.
        assert c.get("/v1/runs", headers=working).status_code == 200
        with db.sessionmaker() as s:
            s.execute(text("UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP"))
            s.commit()
        assert c.get("/v1/runs", headers=working).status_code == 401
        assert c.get("/v1/runs", headers=working).status_code == 429


@contextmanager
def server(db: Database, **env: str) -> Iterator[tuple[int, Callable[[], str]]]:
    """Started as in the container: by uvicorn's own command, not by ``eta-api serve``."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    path = os.pathsep.join(p for p in sys.path if p)
    process = subprocess.Popen(
        [
            *(sys.executable, "-m", "uvicorn", "eta_api.main:create_app", "--factory"),
            *("--host", "127.0.0.1", "--port", str(port), "--timeout-graceful-shutdown", "2"),
        ],
        env={**os.environ, "PYTHONPATH": path, "ETA_DATABASE_URL": db.url, **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    output: list[str] = []

    def stop() -> str:
        if not output:
            process.terminate()
            output.append(process.communicate(timeout=15)[0])
        return output[0]

    try:
        for _ in range(200):
            try:
                httpx.get(f"http://127.0.0.1:{port}/healthz")
                break
            except httpx.ConnectError:
                assert process.poll() is None, process.communicate()[0]
                time.sleep(0.05)
        yield port, stop
    finally:
        stop()


def raw(port: int, head: str, chunks: Iterator[bytes]) -> tuple[bytes, int]:
    """Send a request piece by piece. The answer, and how much could be sent."""
    sent, answer = 0, b""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(head.encode())
        try:
            for chunk in chunks:
                s.sendall(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                sent += len(chunk)
        except OSError:
            pass
        try:
            while piece := s.recv(65536):
                answer += piece
        except OSError:
            pass
    return answer, sent


def test_size_limit_of_bodies(db: Database) -> None:
    h = key_for(db, "wk")
    limit = 100_000
    with server(db, ETA_MAX_REQUEST_BYTES=str(limit)) as (port, _):
        url = f"http://127.0.0.1:{port}/v1/events"
        big = json.dumps({"events": [ev("task_started", attributes={"x": "y" * 900})] * 200})
        assert len(big) > limit
        small = json.dumps({"events": [ev("task_started")]})

        def chunked(body: str) -> Iterator[bytes]:
            for i in range(0, len(body), 5000):
                yield body[i : i + 5000].encode()

        kind = {**h, "Content-Type": "application/json"}
        assert httpx.post(url, content=chunked(small), headers=kind).status_code == 200
        for content in (big, chunked(big)):
            assert httpx.post(url, content=content, headers=kind).status_code == 413
        with db.sessionmaker() as s:
            assert len(s.scalars(select(Event)).all()) == 1

        head = (
            "POST /v1/events HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
            "Transfer-Encoding: chunked\r\n{}\r\n"
        )
        endless = 60_000_000
        for auth, status in ((h["Authorization"], b" 413 "), ("Bearer wrong", b" 401 ")):
            forever = (b"z" * 100_000 for _ in range(endless // 100_000))
            answer, sent = raw(port, head.format(f"Authorization: {auth}\r\n"), forever)
            assert sent < endless / 4, status
            assert not answer or status in answer.splitlines()[0]
        assert httpx.get(f"http://127.0.0.1:{port}/healthz").status_code == 200


def test_a_wrong_content_length_does_not_help(db: Database) -> None:
    h = key_for(db, "wk")
    with make_client(db, max_request_bytes=1000) as c:
        r = c.post("/v1/events", content=b"x" * 1001, headers=h)
        assert r.status_code == 413 and r.headers["connection"] == "close"
        for length in ("9" * 5000, "00001001"):
            claimed = {**h, "Content-Length": length}
            assert c.post("/v1/events", content=b"x", headers=claimed).status_code == 413
        for length in ("\xb2", "-1", "x"):
            claimed = {**h, "Content-Length": length.encode("latin-1")}  # type: ignore[dict-item]
            assert c.post("/v1/events", content=b"x", headers=claimed).status_code in (400, 422)


# --- what must not be seen -----------------------------------------------------------------------


def test_nothing_personal_in_the_log_of_a_real_server(db: Database) -> None:
    h = key_for(db, "wk")
    key = h["Authorization"].split()[1]
    secret_run = "run_confidential_merger"
    with server(db, ETA_LOG_LEVEL="DEBUG") as (port, stop):
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=h) as c:
            event = ev(
                "task_started",
                "task_confidential",
                secret_run,
                agent_id="agent_confidential",
                model_id=MARK,
                attributes={"note": MARK},
            )
            assert c.post("/v1/events", json={"events": [event]}).status_code == 200
            bad = {**event, "event_id": MARK, "surprise": MARK}
            for body in ({"events": [bad]}, {MARK: 1}, {"events": MARK}):
                r = c.post("/v1/events", json=body)
                assert r.status_code == 422
                assert MARK not in r.text or MARK in json.dumps(list(body))
            r = c.post("/v1/events", content=b'{"events": [{"' + MARK.encode())
            assert r.status_code == 422 and MARK not in r.text
            c.get("/v1/tasks", params={"run_id": secret_run, "api_key": key, "q": MARK})
            c.get(f"/v1/runs/{secret_run}", headers={"X-Request-ID": MARK, "User-Agent": MARK})
            c.get(f"/v1/tasks/{MARK}")
            c.get(f"/v1/nothing/{MARK}")
            c.get(f"/dashboard/runs/{secret_run}")
            c.get("/v1/runs", headers={"Authorization": f"Bearer {MARK}"})
            c.get("/v1/export")
            c.delete(f"/v1/runs/{secret_run}")
        printed = stop()
    for private in (key, MARK, "confidential", "eta_guess", ev("x")["source_name"]):
        assert private not in printed, private
    lines = [json.loads(line) for line in printed.splitlines() if line.startswith("{")]
    requests = [line for line in lines if line["message"] == "request"]
    assert {r["route"] for r in requests} >= {"/v1/events", "/v1/runs/{run_id}", None}
    done = next(r for r in requests if r["method"] == "DELETE")
    assert (done["status"], done["workspace_id"]) == (200, "wk")
    assert done["key_id"] and len(done["request_id"]) == 16
    actions = [line["message"] for line in lines if line["logger"] == "eta_api.audit"]
    assert actions == ["export", "run deleted"]


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (RuntimeError(MARK), 500),
        (KeyError(MARK), 500),
        (IntegrityError(f"INSERT {MARK}", {"p": MARK}, Exception(MARK)), 503),
        (OperationalError(f"SELECT {MARK}", {"p": MARK}, Exception(MARK)), 503),
    ],
)
def test_unexpected_errors_say_nothing(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    status: int,
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise error

    monkeypatch.setattr("eta_api.routes.events.ingest_events", broken)
    h = key_for(db, "wk")
    with make_client(db) as c:
        r = c.post("/v1/events", json={"events": [ev("task_started")]}, headers=h)
    assert r.status_code == status
    printed = capsys.readouterr().err
    line = json.loads(printed.splitlines()[-1])
    assert (line["error"], line["level"]) == (type(error).__name__, "error")
    assert any("test_hardening.py" in w for w in line["where"])
    assert r.headers["x-request-id"] == line["request_id"]
    if status == 500:
        assert line["request_id"] in r.json()["detail"]
    else:
        assert int(r.headers["retry-after"]) > 0
    for seen in (r.text, printed, caplog.text, repr([vars(x) for x in caplog.records])):
        assert MARK not in seen


def test_database_errors_do_not_quote_values(db: Database) -> None:
    key_for(db, "wk")
    with db.sessionmaker() as s, pytest.raises(IntegrityError) as caught:
        s.add(ApiKey(workspace_id="nobody", key_hash=MARK, label=MARK))
        s.flush()
    assert MARK not in str(caught.value).replace("DETAIL", "")


def test_log_formatter_leaves_out_messages_of_exceptions() -> None:
    try:
        raise ValueError(MARK)
    except ValueError:
        record = logging.LogRecord("n", logging.ERROR, "p", 1, "failed", (), sys.exc_info())
    line = json.loads(logs.JsonFormatter().format(record))
    assert (line["error"], line["message"]) == ("ValueError", "failed")
    assert MARK not in json.dumps(line)


def test_headers_and_documentation_pages(db: Database, client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/docs/oauth2-redirect"):
        assert client.get(path).status_code == 404
    r = client.get("/healthz", headers={"X-Request-ID": "mine"})
    assert r.headers["x-request-id"] != "mine"
    assert r.headers["x-content-type-options"] == "nosniff"
    h = key_for(db, "wk")
    assert client.get("/v1/runs", headers=h).headers["cache-control"] == "no-store"
    assert client.get("/v1/runs").headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in client.get("/v1/runs", headers=h).headers
    with make_client(db, "local") as local:
        assert local.get("/docs").status_code == 200


@pytest.mark.parametrize(
    "path", ["/v1/runs/a%00b", "/v1/runs?workflow_id=%00", "/v1/stream?run_id=%00"]
)
def test_characters_that_no_database_stores(db: Database, client: TestClient, path: str) -> None:
    assert client.get(path, headers=key_for(db, "wk")).status_code == 400


def test_no_answer_is_broken_by_what_was_accepted(db: Database, client: TestClient) -> None:
    """One event must not make a workspace unreadable or stop its forecasts for good."""
    h = key_for(db, "wk")
    base = json.dumps({"events": [ev("task_started", task_type="agent_run")]})
    for attributes in ('{"x": "\\ud800"}', '{"input_tokens": ' + "9" * 400 + "}", '{"x": NaN}'):
        content = base.replace('"attributes": {}', f'"attributes": {attributes}')
        sent = client.post("/v1/events", content=content, headers={**h, **JSON})
        assert sent.status_code == 422, attributes
    for field, value in (("sequence", 10**30), ("occurred_at", "0001-01-01T00:00:00+14:00")):
        event = {**ev("task_started"), field: value}
        r = client.post("/v1/events", json={"events": [event]}, headers=h)
        assert r.status_code == 422, field


JSON = {"Content-Type": "application/json"}


def test_only_files_with_a_hash_in_their_name_are_kept_for_long(
    db: Database, tmp_path: Path
) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "secret.txt").write_text("not served")
    for name in ("index.html", "assets/index-DMqbUJ73.js", "assets/NOTICES.txt"):
        (tmp_path / name).write_text("x")
    with make_client(db, dashboard_dir=tmp_path) as c:
        cache = {
            name: c.get(f"/dashboard/assets/{name}").headers["cache-control"]
            for name in ("index-DMqbUJ73.js", "NOTICES.txt")
        }
        assert "immutable" in cache["index-DMqbUJ73.js"] and cache["NOTICES.txt"] == "no-cache"
        for path in ("assets/../secret.txt", "assets/%2e%2e/secret.txt", "assets//etc/passwd"):
            r = c.get(f"/dashboard/{path}")
            assert "not served" not in r.text and "root:" not in r.text


def test_new_sqlite_folders_are_private(tmp_path: Path) -> None:
    database = Database(f"sqlite:///{tmp_path}/new/eta.db")
    database.engine.dispose()
    assert (tmp_path / "new").stat().st_mode & 0o077 == 0


def test_forecasts_of_one_workspace_do_not_stop_the_others(db: Database) -> None:
    """Forecasts are computed one at a time. Those that wait must not take all worker threads."""
    from concurrent.futures import ThreadPoolExecutor

    from eta_api.forecasting import ONE_AT_A_TIME

    busy, other = key_for(db, "wk_busy"), key_for(db, "wk_other")
    with make_client(db) as c:
        for h in (busy, other):
            c.post("/v1/events", json={"events": [ev("task_started", "t")]}, headers=h)
        with ThreadPoolExecutor(70) as pool:  # 60 of these threads only wait for answers
            with ONE_AT_A_TIME:  # a long calculation
                waiting = [
                    pool.submit(c.get, "/v1/tasks/t/forecast", headers=busy) for _ in range(60)
                ]
                time.sleep(0.5)
                begun = time.monotonic()
                for path in ("/v1/session", "/v1/runs", "/healthz"):
                    assert pool.submit(c.get, path, headers=other).result(5).status_code == 200
                assert time.monotonic() - begun < 2
                theirs = pool.submit(c.get, "/v1/tasks/t/forecast", headers=other)
                time.sleep(0.2)
            assert theirs.result(20).status_code == 200
            # They only had to wait.
            assert {w.result(20).status_code for w in waiting} == {200}


def test_places_for_slow_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from eta_api.limits import Places

    monkeypatch.setattr(Places, "PATIENCE", 0.05)
    monkeypatch.setattr(Places, "WAITING", 2)

    async def check() -> None:
        places = Places()
        assert [await places.take("a") for _ in range(8)] == [True] * 8
        assert await places.take("a") is False  # after waiting in vain
        waiting = [asyncio.create_task(places.take("a")) for _ in range(2)]
        await asyncio.sleep(0)
        assert await places.take("a") is False  # at once: too many are waiting
        assert await places.take("b") is True
        waiting[0].cancel()
        await asyncio.sleep(0)
        places.give_back("a")
        assert await waiting[1] is True
        # All places together, and whoever came first gets the next one.
        for name, n in (("b", 7), ("c", 8)):
            assert [await places.take(name) for _ in range(n)] == [True] * n
        first, second = (asyncio.create_task(places.take(w)) for w in ("d", "e"))
        await asyncio.sleep(0)
        places.give_back("c")
        assert await first is True and await second is False
        for name, n in (("a", 8), ("b", 8), ("c", 7), ("d", 1)):
            for _ in range(n):
                places.give_back(name)
        assert not places._taken and not places._waiting

    asyncio.run(check())
