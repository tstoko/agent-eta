"""Records what a real eta-api answers, for the tests next to this file.

    python record.py --url http://127.0.0.1:PORT      (a server with an empty scratch database)

The events are made up and dated back; every answer is stored as the server gave it.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
NOW = datetime.now(UTC)


class Api:
    def __init__(self, url: str) -> None:
        self.url = url.rstrip("/")

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)

    def emit(
        self, run: str, task: str, kind: str, minutes_ago: float, task_type: str, **more: Any
    ) -> None:
        at = (NOW - timedelta(minutes=minutes_ago)).isoformat()
        event = {
            "schema_version": "1.0",
            "event_id": f"evt_{uuid.uuid4().hex}",
            "run_id": run,
            "task_id": task,
            "source_type": "sdk_instrumented",
            "source_name": "fixture",
            "source_confidence": "observed",
            "task_type": task_type,
            "event_type": kind,
            "occurred_at": at,
            "observed_at": at,
            **more,
        }
        self.call("POST", "/v1/events", {"events": [event]})


def record(api: Api, name: str, workflow_run: tuple[str, str] | None = None) -> None:
    tasks = api.call("GET", "/v1/tasks?state=open&limit=100")
    ids = [t["task_id"] for t in tasks["items"]]
    forecasts = api.call("POST", "/v1/tasks/forecasts", {"task_ids": ids, "max_age_seconds": 55})
    workflows = {}
    if workflow_run:
        workflow, run = workflow_run
        path = f"/v1/workflows/{workflow}/forecast?run_id={run}"
        workflows[run] = api.call("GET", f"{path}&quantiles=0.2,0.5,0.8&max_age_seconds=55")
    answer = {"tasks": tasks, "forecasts": forecasts, "workflows": workflows}
    (HERE / f"{name}.json").write_text(json.dumps(answer, indent=1) + "\n")
    print(name, len(ids), "open tasks")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    api = Api(parser.parse_args().url)

    # Finished requests of 3 to 9 minutes, and tool calls of about a minute.
    for i in range(14):
        start, length = 900 - 20 * i, 3 + 6 * i / 13
        run = f"earlier-{i}"
        api.emit(run, f"{run}.1", "task_started", start, "agent_run", workflow_id="wf-eta")
        api.emit(
            run, f"{run}.1", "task_completed", start - length, "agent_run", workflow_id="wf-eta"
        )
    for i in range(8):
        run = f"tool-{i}"
        api.emit(run, f"{run}.1", "task_started", 900 - i, "tool_call")
        api.emit(run, f"{run}.1", "task_completed", 899 - i - i / 10, "tool_call")

    # Something without any comparable history.
    api.emit("first-of-its-kind", "nightly-import", "task_started", 12, "model_call")
    record(api, "no_history")

    api.call("POST", "/v1/workflows", {"workflow_id": "wf-eta", "name": "Agent ETA"})
    api.call("POST", "/v1/workflows", {"workflow_id": "wf-site", "name": "website"})
    api.emit("running", "running.1", "task_started", 1, "agent_run", workflow_id="wf-eta")
    api.emit("same-name", "same-name.1", "task_started", 4, "agent_run", workflow_id="wf-eta")
    api.emit("outlasted", "outlasted.1", "task_started", 48, "tool_call")
    api.emit("outlasted", "outlasted.1", "task_progress", 1, "tool_call")
    api.emit("asked", "asked.1", "task_started", 5, "agent_run", workflow_id="wf-site")
    api.emit("asked", "asked.1", "task_blocked", 3, "agent_run", workflow_id="wf-site")
    api.emit("silent", "silent.1", "task_started", 34, "agent_run")

    # Five steps, two of them at work.
    steps = {"plan": [], "research": ["plan"], "code": ["plan"], "review": ["research", "code"]}
    graph = {
        "name": "five agents",
        "tasks": [{"key": key, "task_type": "agent_run"} for key in steps],
        "dependencies": [
            {"upstream": up, "downstream": key} for key, needs in steps.items() for up in needs
        ],
    }
    api.call("PUT", "/v1/workflows/wf-agents/graph", graph)
    for step, begun in {"plan": 6.0, "research": 2.0, "code": 1.0, "review": None}.items():
        more = {"workflow_id": "wf-agents", "attributes": {"task_key": step}}
        if begun is None:
            api.emit("agents", f"agents.{step}", "task_queued", 6, "agent_run", **more)
            continue
        api.emit("agents", f"agents.{step}", "task_started", begun, "agent_run", **more)
        if step == "plan":
            api.emit("agents", f"agents.{step}", "task_completed", 2.5, "agent_run", **more)
    record(api, "busy", ("wf-agents", "agents"))


if __name__ == "__main__":
    main()
