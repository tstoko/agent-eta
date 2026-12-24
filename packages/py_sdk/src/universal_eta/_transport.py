"""HTTP and background delivery.

Recording an event only appends to a bounded in-memory queue. One daemon thread sends batches,
retries transient failures a bounded number of times with the identical payload (so ingestion
stays idempotent) and counts whatever it has to give up on. Logs carry status codes and
exception class names only, never event data or the API key.
"""

from __future__ import annotations

import http.client
import json
import logging
import math
import threading
import urllib.error
import urllib.request
from collections import Counter, deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger("universal_eta")

_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
#: Network-level failures worth retrying (``URLError`` and timeouts are ``OSError``).
NETWORK_ERRORS = (OSError, http.client.HTTPException)
#: Longest pause a server can ask for with ``Retry-After``.
_MAX_RETRY_AFTER = 60.0


def retry_after_seconds(value: str | None) -> float:
    """The pause a server asks for, within reason; 0 if it names none in seconds."""
    try:
        seconds = float(value or 0)
    except ValueError:  # the form with a date, which the ETA server does not use
        return 0.0
    return min(seconds, _MAX_RETRY_AFTER) if math.isfinite(seconds) and seconds > 0 else 0.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would replay the Authorization header to whatever host a redirect names."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Http:
    def __init__(
        self,
        endpoint: str,
        api_key: str | None,
        timeout: float,
        *,
        allow_insecure_http: bool = False,
    ) -> None:
        parts = urlsplit(endpoint)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("endpoint must be an http(s) URL such as http://127.0.0.1:8000")
        _ = parts.port  # raises ValueError for a malformed port
        self.base = endpoint.rstrip("/")
        self.timeout = timeout
        self._headers = {"Content-Type": "application/json", "User-Agent": "universal-eta-python"}
        key = api_key.strip() if api_key else ""
        if key:
            self._headers["Authorization"] = f"Bearer {key}"
        handlers: list[urllib.request.BaseHandler] = [_NoRedirect()]
        if parts.hostname in _LOOPBACK:
            handlers.append(urllib.request.ProxyHandler({}))
        elif key and parts.scheme == "http" and not allow_insecure_http:
            raise ValueError(
                "the API key would be sent unencrypted to another computer; use https, or pass "
                "allow_insecure_http=True on a private network you trust"
            )
        self._opener = urllib.request.build_opener(*handlers)

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, bytes]:
        """Return (status, body) for any HTTP response; raise for network failures."""
        status, raw, _ = self.exchange(method, path, body, headers)
        return status, raw

    def exchange(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, bytes, float]:
        """The same, and how many seconds the server asks to wait."""
        req = urllib.request.Request(
            self.base + path, data=body, method=method, headers=self._headers | (headers or {})
        )
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                return resp.status, resp.read(_MAX_RESPONSE_BYTES), 0.0
        except urllib.error.HTTPError as exc:
            with exc:
                pause = retry_after_seconds(exc.headers.get("Retry-After"))
                return exc.code, exc.read(_MAX_RESPONSE_BYTES), pause


def parse_json(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class Stats:
    """Delivery counters. ``queued`` includes the batch currently being sent."""

    queued: int = 0
    sent: int = 0
    dropped_queue_full: int = 0
    dropped_undelivered: int = 0
    dropped_rejected: int = 0
    #: Events the server already had. They are also counted in ``sent``.
    duplicates: int = 0
    #: Why events were last given up on, for example ``HTTP 401``. Never holds event data.
    last_error: str | None = None

    @property
    def dropped(self) -> int:
        return self.dropped_queue_full + self.dropped_undelivered + self.dropped_rejected


class Sender:
    def __init__(
        self,
        http_: Http,
        *,
        max_queue: int,
        batch_size: int,
        max_retries: int,
        backoff: float,
        backoff_max: float,
    ) -> None:
        self._http = http_
        self._max_queue = max(1, max_queue)
        self._batch_size = min(max(1, batch_size), 1000)  # server limit per batch
        self._max_retries = max(0, max_retries)
        self._backoff = backoff
        self._backoff_max = backoff_max
        self._queue: deque[dict[str, Any]] = deque()
        self._cond = threading.Condition()
        self._abort = threading.Event()
        self._thread: threading.Thread | None = None
        self._closing = False
        self._warned = False
        self._inflight = 0
        self._sent = 0
        self._full = 0
        self._undelivered = 0
        self._rejected = 0
        self._duplicates = 0
        self._last_error: str | None = None

    # --- called by the host ----------------------------------------------------------------

    def put(self, event: dict[str, Any]) -> None:
        with self._cond:
            if self._closing:
                self._undelivered += 1
                return
            if self._thread is None and not self._start():
                self._undelivered += 1
                return
            if len(self._queue) >= self._max_queue:
                # Drop the oldest: the newest events describe where tasks actually ended up.
                self._queue.popleft()
                self._full += 1
            self._queue.append(event)
            self._cond.notify_all()

    def discard(self) -> None:
        with self._cond:
            self._undelivered += 1

    def stats(self) -> Stats:
        with self._cond:
            return Stats(
                queued=len(self._queue) + self._inflight,
                sent=self._sent,
                dropped_queue_full=self._full,
                dropped_undelivered=self._undelivered,
                dropped_rejected=self._rejected,
                duplicates=self._duplicates,
                last_error=self._last_error,
            )

    def flush(self, timeout: float) -> bool:
        """Wait up to ``timeout``; True only if every event recorded so far was delivered."""
        with self._cond:
            drained = self._cond.wait_for(lambda: not self._queue and not self._inflight, timeout)
        return drained and self.stats().dropped == 0

    def close(self, timeout: float) -> bool:
        with self._cond:
            self._closing = True
            self._cond.notify_all()
        delivered = self.flush(timeout)
        self._abort.set()
        with self._cond:
            self._undelivered += len(self._queue)
            self._queue.clear()
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(0.1)  # a daemon: never hold the host for a stuck request
        return delivered

    def send_now(self, events: list[dict[str, Any]]) -> Stats:
        """Deliver on the calling thread and return the counts for these events only.

        Not bounded by the queue, for importing a file. Same batching and retries.
        """
        tally: Counter[str] = Counter()
        errors: list[str] = []
        for start in range(0, len(events), self._batch_size):
            batch = events[start : start + self._batch_size]
            try:
                self._deliver(batch, tally, errors)
            except Exception as exc:  # e.g. a value that cannot be written as JSON
                self._give_up(len(batch), "rejected", type(exc).__name__, tally, errors)
        return Stats(
            sent=tally["sent"],
            dropped_undelivered=tally["undelivered"],
            dropped_rejected=tally["rejected"],
            duplicates=tally["duplicates"],
            last_error=errors[-1] if errors else None,
        )

    # --- sender thread ---------------------------------------------------------------------

    def _start(self) -> bool:
        thread = threading.Thread(target=self._run, name="universal-eta-sender", daemon=True)
        try:
            thread.start()
        except RuntimeError:  # interpreter shutting down, or no threads left
            return False
        self._thread = thread
        return True

    def _run(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(lambda: bool(self._queue) or self._closing)
                if self._abort.is_set() or not self._queue:
                    return
                size = min(self._batch_size, len(self._queue))
                batch = [self._queue.popleft() for _ in range(size)]
                self._inflight = size
            try:
                self._deliver(batch)
            except Exception as exc:  # never let the thread die on an unexpected error
                self._give_up(len(batch), "rejected", type(exc).__name__)
            with self._cond:
                self._inflight = 0
                self._cond.notify_all()

    def _count(self, tally: Counter[str] | None, **counts: int) -> None:
        with self._cond:
            self._sent += counts.get("sent", 0)
            self._rejected += counts.get("rejected", 0)
            self._undelivered += counts.get("undelivered", 0)
            self._duplicates += counts.get("duplicates", 0)
        if tally is not None:
            tally.update(counts)

    def _deliver(
        self,
        batch: list[dict[str, Any]],
        tally: Counter[str] | None = None,
        errors: list[str] | None = None,
    ) -> None:
        body = json.dumps({"events": batch}).encode()
        retries = 0
        filtered = False
        while True:
            asked = 0.0
            try:
                status, raw, asked = self._http.exchange("POST", "/v1/events", body)
            except NETWORK_ERRORS as exc:
                reason = type(exc).__name__
            else:
                reply = parse_json(raw)
                if status == 200 and isinstance(reply, dict) and "accepted" in reply:
                    conflicts = int(reply.get("conflicts") or 0)
                    self._count(
                        tally,
                        sent=len(batch) - conflicts,
                        rejected=conflicts,
                        duplicates=int(reply.get("duplicates") or 0),
                    )
                    return
                reason = f"HTTP {status}"
                if status == 422 and not filtered:
                    keep = _without_invalid(batch, reply)
                    if keep is not None:
                        self._give_up(len(batch) - len(keep), "rejected", reason, tally, errors)
                        if not keep:
                            return
                        batch, filtered = keep, True
                        body = json.dumps({"events": batch}).encode()
                        continue
                if status not in (408, 429) and status < 500:
                    self._give_up(len(batch), "rejected", reason, tally, errors)
                    return
            delay = max(min(self._backoff * 2 ** min(retries, 30), self._backoff_max), asked)
            retries += 1
            if retries > self._max_retries or self._abort.wait(delay):
                self._give_up(len(batch), "undelivered", reason, tally, errors)
                return

    def _give_up(
        self,
        n: int,
        kind: str,
        reason: str,
        tally: Counter[str] | None = None,
        errors: list[str] | None = None,
    ) -> None:
        self._count(tally, **{kind: n})
        if errors is not None:
            errors.append(reason)
        with self._cond:
            self._last_error = reason
            first, self._warned = not self._warned, True
        level = logging.WARNING if first else logging.DEBUG
        log.log(level, "dropped %d ETA event(s): %s (%s)", n, kind, reason)


def _without_invalid(batch: list[dict[str, Any]], reply: Any) -> list[dict[str, Any]] | None:
    """Remove the events a 422 response named, or ``None`` if it named none."""
    try:
        bad = {int(item["index"]) for item in reply["detail"]["invalid"]}
    except (KeyError, TypeError, ValueError):
        return None
    keep = [event for i, event in enumerate(batch) if i not in bad]
    return keep if len(keep) < len(batch) else None
