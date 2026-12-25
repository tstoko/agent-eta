"""Live forecast demonstration against a *running* API (standard library only).

    python examples/forecast_demo/demo.py --url http://127.0.0.1:8000 [--api-key KEY]

Every task here is real work (key derivation) timed by the wall clock, and every event is stored by
the server. The script shows, in order:

1. a forecast with no history: an explicit refusal;
2. a dozen measured executions, sent as ordinary events;
3. forecasts for a new execution at its start and halfway, then its actual finish;
4. an execution that outlasts everything in history: a refusal instead of a negative ETA;
5. a waiting task: active time is estimated, the finish time is not;
6. the workspace's calibration report.

Step 1 is only a refusal in a workspace without earlier ``user_defined`` tasks: use a new workspace
or database. Each run uses its own task category, so a second run in the same workspace shows the
labelled fallback to other categories instead.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from typing import Any

SESSION = uuid.uuid4().hex[:8]


class Api:
    def __init__(self, url: str, key: str | None) -> None:
        self.url, self.key = url.rstrip("/"), key

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        if self.key:
            request.add_header("Authorization", f"Bearer {self.key}")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            sys.exit(f"{method} {path} -> {exc.code}: {exc.read().decode()}")
        except urllib.error.URLError as exc:
            sys.exit(f"cannot reach {self.url}: {exc.reason}")

    def emit(self, task: str, event_type: str) -> None:
        now = datetime.now(UTC).isoformat()
        event = {
            "schema_version": "1.0",
            "event_id": f"evt_{uuid.uuid4().hex}",
            "run_id": f"run_{task}",
            "task_id": task,
            "source_type": "sdk_instrumented",
            "source_name": "forecast-demo",
            "source_confidence": "instrumented",
            "task_type": "user_defined",
            "task_category": f"key-derivation-{SESSION}",
            "event_type": event_type,
            "occurred_at": now,
            "observed_at": now,
        }
        self.call("POST", "/v1/events", {"events": [event]})

    def forecast(self, task: str) -> dict[str, Any]:
        query = urllib.parse.urlencode({"quantiles": "0.2,0.5,0.8,0.9"})
        result: dict[str, Any] = self.call("GET", f"/v1/tasks/{task}/forecast?{query}")
        return result


def work(units: int) -> float:
    """Real CPU work; returns its measured duration."""
    begun = time.perf_counter()
    for i in range(units):
        hashlib.pbkdf2_hmac("sha256", b"demo", str(i).encode(), 1_000_000)
    return time.perf_counter() - begun


def show(label: str, f: dict[str, Any]) -> None:
    def line(values: dict[str, float | None]) -> str:
        return "  ".join(f"{k}={'null' if v is None else f'{v:.2f}s'}" for k, v in values.items())

    active = f["elapsed_active_seconds"]
    elapsed = "unknown" if active is None else f"{active:.2f}s"
    print(f"{label}")
    print(f"    status={f['status']} elapsed_active={elapsed}")
    print(f"    remaining   {line(f['remaining_seconds'])}")
    if f["reason"]:
        print(f"    reason      {f['reason']} / {f['reason_detail']}")
        if any(v is not None for v in f["active_remaining_seconds"].values()):
            print(f"    active left {line(f['active_remaining_seconds'])}")
    for note in f["assumptions"]:
        if note.startswith("too little"):
            print(f"    note        {note}")
    print(f"    confidence  {f['confidence_label']}: {f['confidence_reason']}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--api-key", help="omit when the server runs ETA_AUTH_MODE=local")
    p.add_argument("--history", type=int, default=12, help="measured executions to record first")
    args = p.parse_args()
    api = Api(args.url, args.api_key)

    def name(kind: str) -> str:
        return f"{kind}_{SESSION}"

    print(f"category key-derivation-{SESSION}\n")
    api.emit(name("first"), "task_started")
    show("1. No history yet", api.forecast(name("first")))
    work(4)
    api.emit(name("first"), "task_completed")

    seconds = []
    for i in range(args.history):
        task = name(f"history{i:02d}")
        api.emit(task, "task_started")
        seconds.append(work(6 + i % 5 * 2))
        api.emit(task, "task_completed")
    print(
        f"\n2. Recorded {len(seconds)} real executions: "
        f"{min(seconds):.2f}s to {max(seconds):.2f}s\n"
    )

    task = name("live")
    api.emit(task, "task_started")
    begun = time.perf_counter()
    show("3a. New execution, just started", api.forecast(task))
    work(5)
    show("3b. Same execution, halfway through its work", api.forecast(task))
    work(5)
    api.emit(task, "task_completed")
    print(f"    finished after {time.perf_counter() - begun:.2f}s in total\n")

    task = name("overrun")
    api.emit(task, "task_started")
    work(26)
    show("4. An execution that has outlasted all history", api.forecast(task))
    api.emit(task, "task_cancelled")

    task = name("paused")
    api.emit(task, "task_started")
    work(2)
    api.emit(task, "task_waiting")
    time.sleep(0.5)
    print()
    show("5. A task waiting on something else", api.forecast(task))
    api.emit(task, "task_cancelled")

    report = api.call("GET", "/v1/metrics/calibration?target_type=user_defined")
    target = report["target_types"]["user_defined"]
    print("\n6. Calibration of this workspace's stored forecasts (target user_defined)")
    print(
        f"    forecasts={target['n_forecasts']} abstention_rate={target['abstention_rate']:.2f} "
        f"scored={target['n_scored']} excluded={target['excluded']}"
    )
    if target["metrics"]:
        m = target["metrics"]
        print(f"    n={m['n']} MAE={m['mae_seconds']:.2f}s bias={m['mean_bias_seconds']:+.2f}s")
        print(
            "    A handful of forecasts says nothing about accuracy; the point is the audit trail."
        )


if __name__ == "__main__":
    main()
