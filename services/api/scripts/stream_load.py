"""What open live streams cost a server, measured with SYNTHETIC events on a scratch database.

    make stream-load ARGS="[--streams 50] [--database-url postgresql+psycopg://...]"

Starts two servers on one database and stops them again. Reports, with and without idle streams on
the first one: its processor time, memory and request latency; then the delay from sending an event
to its arrival on every stream, for events accepted by the same server and by the other one.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import httpx

IDLE_SECONDS = 10.0
REQUESTS = 60
EVENTS = 20


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


class Server:
    def __init__(self, env: dict[str, str]) -> None:
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        command = [sys.executable, "-m", "eta_api.cli", "serve", "--port", str(self.port)]
        self.process = subprocess.Popen(
            command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        for _ in range(100):
            try:
                if httpx.get(f"{self.url}/readyz").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.1)
        raise SystemExit("the server did not start")

    def usage(self) -> tuple[float, float]:
        """Processor seconds so far, and resident memory in MB."""
        out = subprocess.run(
            ["ps", "-o", "time=,rss=", "-p", str(self.process.pid)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        parts = [float(p) for p in out[0].replace("-", ":").split(":")]
        return sum(p * 60**i for i, p in enumerate(reversed(parts))), int(out[1]) / 1024


def event(task: str) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "schema_version": "1.0",
        "event_id": f"evt_{uuid.uuid4().hex}",
        "run_id": f"run_{task}",
        "task_id": task,
        "source_type": "benchmark_run",
        "source_name": "stream-load",
        "event_type": "task_started",
        "occurred_at": now,
        "observed_at": now,
    }


class Listener(threading.Thread):
    """One open stream that notes when each task was first named."""

    def __init__(self, url: str) -> None:
        super().__init__(daemon=True)
        self.url, self.ready, self.seen = url, threading.Event(), dict[str, float]()

    def run(self) -> None:
        with httpx.stream("GET", f"{self.url}/v1/stream", timeout=None) as response:
            for line in response.iter_lines():
                if line.startswith("event: ready"):
                    self.ready.set()
                if line.startswith('data: {"seq"') and '"tasks"' in line:
                    now = time.perf_counter()
                    for task in json.loads(line[6:])["tasks"]:
                        self.seen.setdefault(task["task_id"], now)


def percentiles(ms: list[float]) -> str:
    cuts = statistics.quantiles(ms, n=20, method="inclusive")
    return f"median {statistics.median(ms):.0f} ms, P95 {cuts[18]:.0f} ms, max {max(ms):.0f} ms"


def measure(server: Server, client: httpx.Client, label: str) -> None:
    before, _ = server.usage()
    time.sleep(IDLE_SECONDS)
    after, memory = server.usage()
    print(f"{label}")
    print(f"  idle: {100 * (after - before) / IDLE_SECONDS:.1f}% of one core, {memory:.0f} MB")

    def timed(send: Any) -> float:
        begun = time.perf_counter()
        assert send().status_code == 200
        return 1000 * (time.perf_counter() - begun)

    reads = [timed(lambda: client.get("/v1/tasks?limit=20")) for _ in range(REQUESTS)]
    body = [event(f"t{uuid.uuid4().hex[:10]}") for _ in range(REQUESTS)]
    writes = [timed(lambda e=e: client.post("/v1/events", json={"events": [e]})) for e in body]
    print(f"  read a list of tasks: {percentiles(reads)}")
    print(f"  store an event:       {percentiles(writes)}")
    with ThreadPoolExecutor(20) as pool:
        together = list(
            pool.map(lambda _: timed(lambda: client.get("/v1/tasks?limit=20")), range(200))
        )
    print(f"  read, 20 at a time:   {percentiles(together)}")


def delays(listeners: list[Listener], to: Server, label: str) -> None:
    found = []
    with httpx.Client(base_url=to.url) as client:
        for _ in range(EVENTS):
            task = f"d{uuid.uuid4().hex[:10]}"
            begun = time.perf_counter()
            client.post("/v1/events", json={"events": [event(task)]}).raise_for_status()
            time.sleep(1.1)  # longer than the least interval between messages
            missing = [x for x in listeners if task not in x.seen]
            assert not missing, f"{len(missing)} streams missed {task}"
            found += [1000 * (x.seen[task] - begun) for x in listeners]
    print(f"  {label}: {percentiles(found)}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--streams", type=int, default=50)
    p.add_argument("--database-url", help="an empty scratch database; default: a new SQLite file")
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        url = args.database_url or f"sqlite:///{folder}/load.db"
        env = {**os.environ, "ETA_AUTH_MODE": "local", "ETA_DATABASE_URL": url}
        subprocess.run(
            [sys.executable, "-m", "eta_api.cli", "migrate"],
            env=env,
            check=True,
            stderr=subprocess.DEVNULL,
        )
        first, second = Server(env), Server(env)
        try:
            with httpx.Client(base_url=first.url, timeout=30) as client:
                events = [event(f"warm{i}") for i in range(300)]
                client.post("/v1/events", json={"events": events}).raise_for_status()
                print(f"SYNTHETIC events; database: {url.split(':', 1)[0]}")
                measure(first, client, "without streams")
                listeners = [Listener(first.url) for _ in range(args.streams)]
                for listener in listeners:
                    listener.start()
                assert all(x.ready.wait(20) for x in listeners)
                measure(first, client, f"with {args.streams} idle streams")
                print(
                    f"from sending an event until a stream has it, over all {args.streams} streams"
                )
                delays(listeners, first, "event accepted by the same server ")
                delays(listeners, second, "event accepted by another server  ")
        finally:
            for server in (first, second):
                server.process.terminate()
                server.process.wait(20)


if __name__ == "__main__":
    main()
