"""SDK quickstart: instrument real local work, build history, then ask for a forecast.

Each run parses a generated batch of JSON records and then digests it (two dependent tasks).
The data is synthetic; the work and its timings are real. After ``--runs`` executions, one more
is started and the server is asked how long each of its tasks has left while it is running.

Against a running API (no key needed with ``ETA_AUTH_MODE=local``):

    make sdk-quickstart ARGS="--url http://127.0.0.1:8000"

Nothing here invents an ETA: if the server has no forecast endpoint or not enough history, the
script says so.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from universal_eta import Client, Task, TaskForecast

WORKFLOW = "sdk-quickstart"


def make_batch(rng: random.Random) -> bytes:
    lines = (
        json.dumps({"id": i, "user": rng.randrange(500), "amount": rng.random(), "tag": "x" * 40})
        for i in range(rng.randrange(4_000, 60_000))
    )
    return "\n".join(lines).encode()


def parse(data: bytes) -> list[dict[str, Any]]:
    return [json.loads(line) for line in data.splitlines()]


def digest(records: list[dict[str, Any]]) -> str:
    totals: dict[int, float] = {}
    hasher = hashlib.sha256()
    for record in records:
        totals[record["user"]] = totals.get(record["user"], 0.0) + record["amount"]
        hasher.update(json.dumps(record, sort_keys=True).encode())
    hasher.update(json.dumps(totals, sort_keys=True).encode())
    return hasher.hexdigest()


def describe(forecast: TaskForecast) -> str:
    if forecast.available:
        numbers = ", ".join(
            f"{k} {v:.3f}s" for k, v in forecast.remaining_seconds.items() if v is not None
        )
        return (
            f"remaining {numbers} (method {forecast.method}, effective n "
            f"{forecast.effective_sample_size}, confidence {forecast.confidence_label})"
        )
    if forecast.reason == "endpoint_not_found":
        return "no ETA: this server has no forecast endpoint (GET /v1/tasks/{id}/forecast is 404)"
    return f"no ETA: {forecast.reason}"


def timed[T](
    eta: Client, task: Task, work: Callable[[], T], pool: ThreadPoolExecutor, ask: bool
) -> T:
    """Run ``work`` as ``task``; optionally ask for its forecast while it is still running."""
    with task:
        started = time.perf_counter()
        if not ask:
            return work()
        future = pool.submit(work)
        eta.flush()  # the server must have seen the task before it can forecast it
        forecast = eta.get_task_forecast(task)
        result = future.result()
        actual = time.perf_counter() - started
    print(f"  {task.id.split('-')[0]:<7} asked while running: {describe(forecast)}")
    print(f"  {'':<7} took {actual:.3f}s")
    return result


def pipeline(eta: Client, data: bytes, pool: ThreadPoolExecutor, ask: bool = False) -> str:
    with eta.workflow(WORKFLOW) as wf:
        parsing = wf.task("parse", input_bytes=len(data))
        digesting = wf.task("digest", input_bytes=len(data), depends_on=[parsing.id])
        records = timed(eta, parsing, lambda: parse(data), pool, ask)
        timed(eta, digesting, lambda: digest(records), pool, ask)
        return str(wf.id)


def read(url: str, key: str | None, path: str) -> Any:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    request = urllib.request.Request(url.rstrip("/") + path, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    p.add_argument("--url", default=os.environ.get("ETA_ENDPOINT", "http://127.0.0.1:8000"))
    p.add_argument("--api-key", default=os.environ.get("ETA_API_KEY"))
    p.add_argument("--runs", type=int, default=30, help="history runs before forecasting")
    args = p.parse_args()

    rng = random.Random(7)
    with Client(args.url, api_key=args.api_key) as eta, ThreadPoolExecutor(1) as pool:
        print(f"building history: {args.runs} runs of real parse + digest work ...")
        last_run = ""
        for _ in range(args.runs):
            last_run = pipeline(eta, make_batch(rng), pool)
        if not eta.flush(10.0):
            print(
                f"history did not all reach {args.url}: {eta.stats}. The work itself completed; "
                "without the server there is no ETA.",
                file=sys.stderr,
            )
            return 1
        print(f"  {eta.stats.sent} events delivered, {eta.dropped_events} dropped")

        if last_run:
            try:
                run = read(args.url, args.api_key, f"/v1/runs/{last_run}")
                total = read(args.url, args.api_key, f"/v1/runs?workflow_id={WORKFLOW}&limit=1")
            except (OSError, urllib.error.URLError) as exc:
                print(f"could not read the runs back: {exc}", file=sys.stderr)
                return 1
            print(f"persisted on the server: {total['total']} '{WORKFLOW}' runs; the last one:")
            for t in run["tasks"]:
                if t["task_type"] is not None:  # skips the entry that only carries run events
                    seconds, upstream = t["active_duration_seconds"], len(t["upstream_task_ids"])
                    print(
                        f"  {t['task_category']:<7} {t['status']:<10} {seconds:.3f}s  "
                        f"upstream={upstream}"
                    )

        print("next run:")
        pipeline(eta, make_batch(rng), pool, ask=True)
        delivered = eta.flush(10.0)
    return 0 if delivered else 1


if __name__ == "__main__":
    raise SystemExit(main())
