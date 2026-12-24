"""One schedule by a textbook event loop: an independent oracle for the vectorised simulator.

Plain Python, one simulation at a time, written from the rules in ``docs/workflow.md`` and not
from the production code.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Mapping, Sequence


def run(
    seconds: Mapping[str, float],
    edges: Sequence[tuple[str, str]],
    running: frozenset[str] = frozenset(),
    pool_of: Mapping[str, str] | None = None,
    capacity: Mapping[str, int] | None = None,
) -> dict[str, tuple[float, float]]:
    """``task -> (start, finish)``; running tasks start at 0 and hold their slot regardless."""
    pool_of, capacity = pool_of or {}, capacity or {}
    unmet = {t: {u for u, d in edges if d == t and t not in running} for t in seconds}
    busy = dict.fromkeys(capacity, 0)
    times: dict[str, tuple[float, float]] = {}
    events: list[tuple[float, str]] = []
    waiting = [(0.0, t) for t in sorted(seconds) if t not in running and not unmet[t]]

    def begin(task: str, now: float) -> None:
        pool = pool_of.get(task)
        if pool in busy:
            busy[pool] += 1
        times[task] = (now, now + seconds[task])
        if math.isfinite(seconds[task]):
            heapq.heappush(events, (now + seconds[task], task))

    def fill(now: float) -> None:
        for entry in sorted(waiting):
            pool = pool_of.get(entry[1])
            if pool not in busy or busy[pool] < capacity[pool]:
                waiting.remove(entry)
                begin(entry[1], now)

    for task in sorted(running):
        begin(task, 0.0)
    fill(0.0)
    while events:
        now = events[0][0]
        while events and events[0][0] == now:
            _, done = heapq.heappop(events)
            pool = pool_of.get(done)
            if pool in busy:
                busy[pool] -= 1
            for task, needs in unmet.items():
                if done in needs:
                    needs.discard(done)
                    if not needs and task not in times:
                        waiting.append((now, task))
        fill(now)
    never = (math.inf, math.inf)
    return {t: times.get(t, never) for t in seconds}
