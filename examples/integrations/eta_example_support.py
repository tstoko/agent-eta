"""What the integration examples share: arguments, reading back, and checking what was stored."""

from __future__ import annotations

import argparse
import json
import os
import random
import urllib.request
from typing import Any

from universal_eta import Client, TaskForecast


class CheckFailed(SystemExit):
    """The server holds something else than the example did."""


def arguments(description: str) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--url", default=os.environ.get("ETA_URL", "http://127.0.0.1:8000"))
    p.add_argument("--api-key", default=os.environ.get("ETA_API_KEY"))
    p.add_argument("--runs", type=int, default=12, help="history runs before forecasting")
    return p.parse_args()


def seconds(rng: random.Random) -> float:
    """How long a stand-in step takes: the examples' work is only a sleep."""
    return rng.uniform(0.15, 0.3)


def longer_seconds(rng: random.Random) -> float:
    """The step that is forecast while it runs. It has to last longer than sending its events and
    asking take, also on a slow machine: once it has outlasted all earlier runs, the server
    rightly answers ``insufficient_history``."""
    return rng.uniform(0.8, 1.2)


def read(url: str, api_key: str | None, path: str) -> Any:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    request = urllib.request.Request(url.rstrip("/") + path, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def delivered(eta: Client) -> None:
    if not eta.flush(10.0):
        raise CheckFailed(f"events did not all reach the server: {eta.stats}")


def stored(url: str, api_key: str | None, run_id: str) -> tuple[str, dict[str, list[Any]]]:
    """The run's status and its tasks as the server holds them, by task category."""
    run = read(url, api_key, f"/v1/runs/{run_id}")
    tasks: dict[str, list[Any]] = {}
    for task in run["tasks"]:
        if task["task_type"] is not None:  # leaves out the entry that only carries run events
            tasks.setdefault(task["task_category"], []).append(task)
    return run["status"], tasks


def check(
    url: str,
    api_key: str | None,
    run_id: str,
    *,
    run: str,
    tasks: dict[str, list[str]],
) -> dict[str, list[Any]]:
    """Compare the stored statuses with what happened. ``tasks``: category to statuses."""
    run_status, found = stored(url, api_key, run_id)
    statuses = {category: sorted(t["status"] for t in found[category]) for category in found}
    expected = {category: sorted(values) for category, values in tasks.items()}
    if (run_status, statuses) != (run, expected):
        raise CheckFailed(
            f"run {run_id}: stored {run_status} {statuses}, expected {run} {expected}"
        )
    shown = ", ".join(f"{c} {'/'.join(s)}" for c, s in sorted(statuses.items()))
    print(f"  stored: run {run_status}; {shown}")
    return found


def check_forecast(forecast: TaskForecast) -> None:
    """A forecast for a running task, from the history this example just made."""
    if not forecast.available:
        raise CheckFailed(f"no forecast: {forecast.reason}")
    remaining = {k: v for k, v in forecast.remaining_seconds.items() if v is not None}
    ordered = [remaining[k] for k in ("p50", "p80", "p90") if k in remaining]
    if not ordered or ordered != sorted(ordered) or ordered[0] < 0:
        raise CheckFailed(f"a forecast that makes no sense: {remaining}")
    shown = ", ".join(f"{k} {v:.2f}s" for k, v in remaining.items())
    print(
        f"  forecast while running: remaining {shown} (status {forecast.status}, "
        f"effective n {forecast.effective_sample_size}, confidence {forecast.confidence_label})"
    )
