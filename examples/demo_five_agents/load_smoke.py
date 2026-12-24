"""Load smoke test against a *running* server, with SYNTHETIC data. Use a scratch database.

    make workflow-load-smoke ARGS="--url http://127.0.0.1:8000 [--api-key KEY]"

1. Stores synthetic history (``source_name=load-smoke``) and one 20-step workflow run, then
   measures the latency of its forecast, one client at a time and with several.
2. Runs 100 concurrent tasks in one run through one SDK client, and 100 more that each report
   with their own request, while forecasts are read; then checks that no event was lost.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
import urllib.request
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from universal_eta import Client

TAG = uuid.uuid4().hex[:8]
STEPS = 20


class Api:
    def __init__(self, url: str, key: str | None) -> None:
        self.url, self.key = url.rstrip("/"), key

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        if self.key:
            request.add_header("Authorization", f"Bearer {self.key}")
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)

    def send(self, events: list[dict[str, Any]]) -> None:
        for i in range(0, len(events), 500):
            self.call("POST", "/v1/events", {"events": events[i : i + 500]})


def event(kind: str, run: str, task: str, at: datetime, **fields: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "event_id": f"evt_{uuid.uuid4().hex}",
        "run_id": run,
        "task_id": task,
        "source_type": "benchmark_run",
        "source_name": "load-smoke",
        "event_type": kind,
        "occurred_at": at.isoformat(),
        "observed_at": at.isoformat(),
        **fields,
    }


def summary(ms: list[float]) -> str:
    ms = sorted(ms)
    p95 = ms[min(len(ms) - 1, int(0.95 * len(ms)))]
    return f"median {statistics.median(ms):.0f} ms, P95 {p95:.0f} ms, max {ms[-1]:.0f} ms"


def measure(n: int, clients: int, request: Callable[[int], Any]) -> list[float]:
    def timed(i: int) -> float:
        begun = time.perf_counter()
        request(i)
        return 1000 * (time.perf_counter() - begun)

    with ThreadPoolExecutor(clients) as pool:
        return list(pool.map(timed, range(n)))


def forecast_latency(api: Api, history: int, requests: int) -> None:
    now, rng = datetime.now(UTC), random.Random(1)
    kinds = [f"kind{i}" for i in range(5)]
    past = []
    for i in range(history):
        begun, name = now - timedelta(hours=2, seconds=i), f"{TAG}_h{i}"
        what = {"task_type": "agent_run", "task_category": kinds[i % 5], "model_id": f"m{i % 3}"}
        past.append(event("task_started", name, name, begun, **what))
        end = begun + timedelta(seconds=rng.uniform(60, 600))
        past.append(event("task_completed", name, name, end, **what))
    api.send(past)
    steps = [
        {
            "key": f"s{i:02d}",
            "task_type": "agent_run",
            "task_category": kinds[i % 5],
            "model_id": f"m{i % 3}",
            "source_type": "benchmark_run",
            "source_name": "load-smoke",
            "resource_pool": "workers" if i % 2 else None,
        }
        for i in range(STEPS)
    ]
    edges = [
        {"upstream": f"s{i - back:02d}", "downstream": f"s{i:02d}"}
        for i in range(4, STEPS)
        for back in (3, 4)
    ]
    for label, pools in (("no limits", []), ("a pool of 3", [{"name": "workers", "capacity": 3}])):
        workflow = f"{TAG}_wf{len(pools)}"
        graph = {"tasks": steps, "dependencies": edges, "pools": pools}
        api.call("PUT", f"/v1/workflows/{workflow}/graph", graph)
        run = f"{workflow}_run"
        begun = datetime.now(UTC)
        api.send(
            [
                event(
                    "task_started" if i < 3 else "task_queued",
                    run,
                    f"{run}.s{i:02d}",
                    begun,
                    workflow_id=workflow,
                    task_type="agent_run",
                    task_category=kinds[i % 5],
                    model_id=f"m{i % 3}",
                    attributes={"task_key": f"s{i:02d}"},
                )
                for i in range(STEPS)
            ]
        )

        def read(_: int, workflow: str = workflow) -> None:
            body = api.call("GET", f"/v1/workflows/{workflow}/forecast")
            assert body["remaining_seconds"]["p50"] is not None, body["reason_detail"]
            assert len(body["tasks"]) == STEPS

        for clients in (1, 4):
            ms = measure(requests, clients, read)
            print(f"  {STEPS} steps, {label}, {clients} client(s): {summary(ms)} (n={len(ms)})")
    waiting = f"{TAG}_wf1_run.s19"
    ms = measure(requests, 1, lambda _: api.call("GET", f"/v1/tasks/{waiting}/forecast"))
    print(f"  one waiting task of it, 1 client: {summary(ms)} (n={len(ms)})")


async def concurrent_tasks(api: Api, n: int) -> None:
    rng = random.Random(2)
    async with Client(api.url, api_key=api.key, timeout=30, flush_timeout=60) as eta:
        begun = time.perf_counter()
        slowest = 0.0
        async with eta.workflow(f"{TAG}_load") as wf:

            async def work(i: int) -> None:
                nonlocal slowest
                task = wf.task(f"t{i}", task_type="agent_run", category="load")
                async with task:
                    for step in range(4):
                        await asyncio.sleep(rng.uniform(0.2, 0.8))
                        before = time.perf_counter()
                        task.progress(step / 4)
                        slowest = max(slowest, time.perf_counter() - before)

            async def watch() -> list[float]:
                ms = []
                for _ in range(8):
                    before = time.perf_counter()
                    await eta.aget_workflow_forecast(wf)
                    ms.append(1000 * (time.perf_counter() - before))
                    await asyncio.sleep(0.1)
                return ms

            watching = asyncio.create_task(watch())
            await asyncio.gather(*(work(i) for i in range(n)))
            reads = await watching
        delivered = await asyncio.to_thread(eta.flush)
        seconds = time.perf_counter() - begun
        stats = eta.stats
        print(
            f"  one SDK client, {n} concurrent tasks: {stats.sent} events in {seconds:.1f} s, "
            f"{stats.dropped} dropped, slowest recording call {1000 * slowest:.2f} ms"
        )
        print(f"  forecasts of that run meanwhile: {summary(reads)} (n={len(reads)})")
        run = api.call("GET", f"/v1/runs/{wf.id}")
    finished = sum(t["status"] == "completed" for t in run["tasks"])
    assert delivered and (finished, run["event_count"]) == (n, stats.sent), "events were lost"


def separate_reporters(api: Api, n: int) -> None:
    run, kinds = f"{TAG}_many", ("task_started", "task_progress", "task_completed")

    def report(i: int) -> None:
        for kind in kinds:
            what = {"workflow_id": f"{TAG}_many", "task_type": "agent_run"}
            api.send([event(kind, run, f"{run}.t{i}", datetime.now(UTC), **what)])

    begun = time.perf_counter()
    ms = measure(n, n, report)
    seconds = time.perf_counter() - begun
    got = api.call("GET", f"/v1/runs/{run}")
    assert got["event_count"] == n * len(kinds) and len(got["tasks"]) == n, "events were lost"
    assert all(t["status"] == "completed" for t in got["tasks"])
    per_request = [m / len(kinds) for m in ms]
    print(
        f"  {n} separate reporters in one run: {n * len(kinds)} requests in {seconds:.1f} s, "
        f"per request {summary(per_request)}"
    )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--api-key")
    p.add_argument("--history", type=int, default=1000)
    p.add_argument("--requests", type=int, default=60)
    p.add_argument("--tasks", type=int, default=100)
    args = p.parse_args()
    api = Api(args.url, args.api_key)
    print(f"SYNTHETIC load, {args.history} historical tasks\nforecast latency")
    forecast_latency(api, args.history, args.requests)
    print("concurrent instrumented tasks")
    asyncio.run(concurrent_tasks(api, args.tasks))
    separate_reporters(api, args.tasks)


if __name__ == "__main__":
    main()
