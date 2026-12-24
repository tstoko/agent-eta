"""How often a client may ask. Counted in this process only: with several server processes each
allows the configured rate, so a strict overall limit belongs in the reverse proxy."""

from __future__ import annotations

import ipaddress
import math
import time
from collections import Counter, OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from threading import Lock
from typing import Final

#: Clients remembered at a time. The one unused for longest is forgotten first.
_MAX_CLIENTS: Final = 10_000


@dataclass
class _Bucket:
    tokens: float
    at: float


class RateLimit:
    """A token bucket per client: ``per_minute`` on average, and as many at once after a pause.
    Zero switches the limit off."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._size, self._clock = per_minute, clock
        self._buckets: OrderedDict[Hashable, _Bucket] = OrderedDict()
        self._lock = Lock()

    def _current(self, client: Hashable) -> _Bucket:
        now = self._clock()
        bucket = self._buckets.setdefault(client, _Bucket(float(self._size), now))
        self._buckets.move_to_end(client)
        if len(self._buckets) > _MAX_CLIENTS:
            self._buckets.popitem(last=False)
        gained = (now - bucket.at) * self._size / 60
        bucket.tokens, bucket.at = min(self._size, bucket.tokens + gained), now
        return bucket

    def _wait(self, bucket: _Bucket) -> int:
        return math.ceil((1 - bucket.tokens) * 60 / self._size)

    def take(self, client: Hashable) -> int:
        """Count one request. 0 if it is allowed, otherwise the seconds to wait."""
        if self._size <= 0:
            return 0
        with self._lock:
            bucket = self._current(client)
            if bucket.tokens < 1:
                return self._wait(bucket)
            bucket.tokens -= 1
            return 0

    def blocked(self, client: Hashable) -> int:
        """The seconds to wait, without counting anything."""
        if self._size <= 0:
            return 0
        with self._lock:
            if client not in self._buckets:
                return 0
            bucket = self._current(client)
            return 0 if bucket.tokens >= 1 else self._wait(bucket)


class Recent:
    """A bounded set of what was seen last."""

    def __init__(self) -> None:
        self._items: OrderedDict[Hashable, None] = OrderedDict()
        self._lock = Lock()

    def add(self, item: Hashable) -> None:
        with self._lock:
            self._items[item] = None
            self._items.move_to_end(item)
            if len(self._items) > _MAX_CLIENTS:
                self._items.popitem(last=False)

    def discard(self, item: Hashable) -> None:
        with self._lock:
            self._items.pop(item, None)

    def __contains__(self, item: Hashable) -> bool:
        return item in self._items


def client_network(host: str | None) -> str:
    """One IPv6 user has a whole /64 of addresses."""
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return host or "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


class Places:
    """How many slow requests may be under way, waiting ones included. Each occupies a worker
    thread, and there are 40 for everything a process does, so without a limit the forecasts of
    one workspace could keep everybody else out. Used on the event loop only."""

    TOTAL: Final = 24
    PER_WORKSPACE: Final = 8

    def __init__(self) -> None:
        self._taken: Counter[str] = Counter()

    def take(self, workspace_id: str) -> bool:
        if self._taken.total() >= self.TOTAL or self._taken[workspace_id] >= self.PER_WORKSPACE:
            return False
        self._taken[workspace_id] += 1
        return True

    def give_back(self, workspace_id: str) -> None:
        self._taken[workspace_id] -= 1
        if self._taken[workspace_id] <= 0:
            del self._taken[workspace_id]
