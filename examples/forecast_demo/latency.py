"""Load smoke test for the forecast endpoint of a *running* API (standard library only).

    python examples/forecast_demo/latency.py --url http://127.0.0.1:8000 [--api-key KEY]

Sends synthetic, clearly labelled history (``source_name=latency-smoke``) and 100 concurrently
running tasks, then measures forecast latency. Use a scratch database: the synthetic tasks stay.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--api-key")
    p.add_argument("--history", type=int, default=1000)
    p.add_argument("--requests", type=int, default=400)
    p.add_argument("--concurrency", type=int, default=8)
    args = p.parse_args()
    tag, now, rng = uuid.uuid4().hex[:8], datetime.now(UTC), random.Random(1)

    def call(path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(args.url + path, data=data)
        request.add_header("Content-Type", "application/json")
        if args.api_key:
            request.add_header("Authorization", f"Bearer {args.api_key}")
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)

    def event(task: str, kind: str, at: datetime) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "event_id": f"evt_{uuid.uuid4().hex}",
            "run_id": f"run_{task}",
            "task_id": task,
            "source_type": "benchmark_run",
            "source_name": "latency-smoke",
            "task_type": "agent_run",
            "task_category": "synthetic",
            "model_id": rng.choice(["m1", "m2", "m3"]),
            "event_type": kind,
            "occurred_at": at.isoformat(),
            "observed_at": at.isoformat(),
        }

    events = []
    for i in range(args.history):
        begun = now - timedelta(hours=2, seconds=i)
        events += [
            event(f"{tag}_h{i}", "task_started", begun),
            event(f"{tag}_h{i}", "task_completed", begun + timedelta(seconds=rng.uniform(60, 600))),
        ]
    running = [f"{tag}_live{i}" for i in range(100)]
    events += [event(t, "task_started", now) for t in running]
    for i in range(0, len(events), 500):
        call("/v1/events", {"events": events[i : i + 500]})

    def timed(i: int) -> float:
        begun = time.perf_counter()
        body = call(f"/v1/tasks/{running[i % len(running)]}/forecast")
        assert body["remaining_seconds"]["p50"] is not None, body["reason_detail"]
        return 1000 * (time.perf_counter() - begun)

    with ThreadPoolExecutor(args.concurrency) as pool:
        ms = sorted(pool.map(timed, range(args.requests)))
    p95 = ms[int(0.95 * len(ms))]
    print(
        f"{len(ms)} forecasts, concurrency {args.concurrency}, {args.history} historical and "
        f"{len(running)} running tasks: median {statistics.median(ms):.0f} ms, P95 {p95:.0f} ms, "
        f"max {ms[-1]:.0f} ms"
    )


if __name__ == "__main__":
    main()
