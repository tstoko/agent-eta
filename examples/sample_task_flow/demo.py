"""Sample task flow against a *running* API (stdlib only).

Sends the fixture in three shuffled batches (out-of-order delivery), re-sends one batch
(duplicates), then reads back the persisted run. Usage:

    python examples/sample_task_flow/demo.py --url http://127.0.0.1:8000 [--api-key KEY]

The fixture is synthetic and labelled as such. For forecasts see examples/forecast_demo/demo.py.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "events" / "sample_task_flow.json"
)


def call(method: str, url: str, key: str | None, body: Any = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        sys.exit(f"{method} {url} -> {exc.code}: {exc.read().decode()}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--api-key", default=None, help="omit when the server runs ETA_AUTH_MODE=local")
    args = p.parse_args()

    events = json.loads(FIXTURE.read_text())["events"]
    shuffled = events[:]
    random.Random(42).shuffle(shuffled)
    batches = [shuffled[i::3] for i in range(3)]

    for i, batch in enumerate(batches, 1):
        r = call("POST", f"{args.url}/v1/events", args.api_key, {"events": batch})
        print(f"batch {i}: accepted={r['accepted']} duplicates={r['duplicates']}")
    r = call("POST", f"{args.url}/v1/events", args.api_key, {"events": batches[0]})
    print(f"re-sent batch 1: accepted={r['accepted']} duplicates={r['duplicates']}")

    run = call("GET", f"{args.url}/v1/runs/run_demo_001", args.api_key)
    print(
        f"\nrun {run['run_id']} [{run['status']}] workflow={run['workflow_id']} "
        f"events={run['event_count']}"
    )
    print(f"{'task':<10}{'agent':<12}{'status':<11}{'attempt':<9}{'active_s':<10}upstream")
    for t in run["tasks"]:
        dur = t["active_duration_seconds"]
        print(
            f"{t['task_id']:<10}{t['agent_id'] or '-':<12}{t['status']:<11}{t['attempt']:<9}"
            f"{'-' if dur is None else f'{dur:.0f}':<10}{','.join(t['upstream_task_ids']) or '-'}"
        )
    print("\nNo ETA shown: see examples/forecast_demo/demo.py for forecasts from measured history.")


if __name__ == "__main__":
    main()
