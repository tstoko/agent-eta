"""Shared helpers for SDK tests: a small real HTTP server standing in for the ETA backend.

Deliberately not a ``conftest.py``: other test directories import theirs by that name.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from eta_schemas import CanonicalEvent

Reply = tuple[int, Any, dict[str, str]]


class StubBackend:
    """Records requests; replies with queued replies first, then accepts every batch."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.replies: list[Reply] = []
        self.delay = 0.0
        self.get_reply: Reply = (404, {"detail": "Not Found"}, {})
        self.put_reply: Reply = (404, {"detail": "Not Found"}, {})
        self.url = ""

    def fail_next(self, status: int, body: Any = None, times: int = 1) -> None:
        self.replies.extend([(status, body or {"detail": "stub"}, {})] * times)

    @property
    def posts(self) -> list[dict[str, Any]]:
        return [r for r in self.requests if r["method"] == "POST"]

    @property
    def events(self) -> list[dict[str, Any]]:
        """Events from every POST, including retried ones, in arrival order."""
        return [e for r in self.posts for e in r["body"]["events"]]

    def validated(self) -> list[CanonicalEvent]:
        return [CanonicalEvent.model_validate(e) for e in self.events]


def _handler(stub: StubBackend) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _record(self, body: Any) -> None:
            stub.requests.append(
                {
                    "method": self.command,
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": body,
                }
            )

        def _send(self, reply: Reply) -> None:
            status, body, headers = reply
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass  # the client gave up (timeout tests)

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            body = json.loads(raw)
            self._record(body)
            reply = stub.replies.pop(0) if stub.replies else None  # chosen on arrival
            time.sleep(stub.delay)
            if reply is not None:
                self._send(reply)
                return
            n = len(body["events"])
            self._send((200, {"accepted": n, "duplicates": 0, "conflicts": 0}, {}))

        def do_PUT(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self._record(json.loads(raw))
            time.sleep(stub.delay)
            self._send(stub.put_reply)

        def do_GET(self) -> None:
            self._record(None)
            time.sleep(stub.delay)
            self._send(stub.get_reply)

    return Handler


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass


@contextmanager
def stub_backend() -> Iterator[StubBackend]:
    stub = StubBackend()
    server = _QuietServer(("127.0.0.1", 0), _handler(stub))
    stub.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield stub
    finally:
        server.shutdown()
        server.server_close()


def closed_port_url() -> str:
    """A loopback URL with nothing listening on it."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}"
