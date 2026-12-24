"""How often a client may ask. Counted in this process only: with several server processes each
allows the configured rate, so a strict overall limit belongs in the reverse proxy."""

from __future__ import annotations

import asyncio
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
    """How many slow requests may occupy a worker thread. There are 40 of those for everything a
    process does, so without a limit the forecasts of one workspace could keep everybody else
    out. The others wait here, where waiting costs nothing. Used on the event loop only."""

    TOTAL: Final = 24
    PER_WORKSPACE: Final = 8
    #: Requests of one workspace that may wait, and for how many seconds.
    WAITING: Final = 100
    PATIENCE: Final = 10.0

    def __init__(self) -> None:
        self._taken: Counter[str] = Counter()
        self._waiting: list[tuple[str, asyncio.Future[None]]] = []

    def _free(self, workspace_id: str) -> bool:
        return self._taken.total() < self.TOTAL and self._taken[workspace_id] < self.PER_WORKSPACE

    async def take(self, workspace_id: str) -> bool:
        """Wait for a place. False if there are too many waiting or it takes too long."""
        ahead = sum(w == workspace_id for w, _ in self._waiting)
        if not ahead and self._free(workspace_id):
            self._taken[workspace_id] += 1
            return True
        if ahead >= self.WAITING:
            return False
        given = asyncio.get_running_loop().create_future()
        entry = (workspace_id, given)
        self._waiting.append(entry)
        try:
            async with asyncio.timeout(self.PATIENCE):
                await asyncio.shield(given)
            return True
        except TimeoutError:
            return given.done()  # given in the very last moment
        except asyncio.CancelledError:
            if given.done():
                self.give_back(workspace_id)
            raise
        finally:
            if entry in self._waiting:
                self._waiting.remove(entry)

    def give_back(self, workspace_id: str) -> None:
        self._taken[workspace_id] -= 1
        if self._taken[workspace_id] <= 0:
            del self._taken[workspace_id]
        for entry in list(self._waiting):  # in the order of arrival
            waiting, given = entry
            if self._free(waiting):
                self._taken[waiting] += 1
                self._waiting.remove(entry)
                given.set_result(None)
