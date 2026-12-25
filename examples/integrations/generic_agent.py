"""A hand-written agent loop instrumented with the Python SDK, with no agent framework.

It plans, searches (one flaky tool call, retried) and writes. The "model" and the tools only
sleep: the timings are real, what they are timings of is not. No model is called.

    uv run python examples/integrations/generic_agent.py --url http://127.0.0.1:8000
"""

from __future__ import annotations

import random
import time

from eta_example_support import (
    arguments,
    check,
    check_forecast,
    delivered,
    longer_seconds,
    seconds,
)
from universal_eta import Client, Task

WORKFLOW = "example-generic-agent"


def run_agent(eta: Client, rng: random.Random, *, ask: bool = False) -> str:
    """One run: plan, then search, then write. Returns the run id."""
    with eta.workflow(WORKFLOW) as run:
        plan = run.task("plan", task_type="model_call", agent="planner", model="local-stand-in")
        search = run.task("search", task_type="tool_call", agent="planner", depends_on=plan)
        write = run.task(
            "write", task_type="model_call", agent="writer", model="local-stand-in",
            depends_on=search,
        )  # fmt: skip
        with plan:
            time.sleep(seconds(rng))
        flaky_search(search, rng, ask=ask, eta=eta)
        with write:
            time.sleep(seconds(rng))
    return run.id


def flaky_search(task: Task, rng: random.Random, *, ask: bool, eta: Client) -> None:
    """A tool that can need a second attempt. ``ask`` shows that, and forecasts it."""
    if ask:  # in the run that is checked, the first attempt comes back empty
        try:
            with task:
                raise ConnectionError("no results")
        except ConnectionError:
            pass
    with task, task.tool("web_search"):
        if ask:
            delivered(eta)  # the server has to know the task before it can forecast it
            check_forecast(eta.get_task_forecast(task))
        time.sleep(longer_seconds(rng))


def main() -> int:
    args = arguments("A plain agent loop instrumented with universal-eta.")
    rng = random.Random(7)
    with Client(args.url, args.api_key, timeout=10) as eta:
        print(f"building history: {args.runs} runs ...")
        for _ in range(args.runs):
            run_agent(eta, rng)
        delivered(eta)

        print("one more run, forecasting the search while it runs:")
        done = run_agent(eta, rng, ask=True)
        delivered(eta)
        found = check(
            args.url, args.api_key, done,
            run="completed",
            tasks={"plan": ["completed"], "search": ["completed"], "write": ["completed"]},
        )  # fmt: skip
        attempts = found["search"][0]["attempt"]
        if attempts < 2:
            raise SystemExit(f"the retried search shows {attempts} attempt(s)")

        print("a run that ends badly:")
        other = eta.workflow(WORKFLOW)
        try:
            with other:
                review = other.task("review", task_type="agent_run")
                review.start()
                review.waiting()  # for a person: not work, and not finished
                stopped = other.task("search", task_type="tool_call")
                stopped.start()
                stopped.cancel()
                with other.task("write", task_type="model_call"):
                    raise RuntimeError("the writer gave up")
        except RuntimeError:
            pass
        delivered(eta)
        check(
            args.url, args.api_key, other.id,
            run="failed",
            tasks={"review": ["waiting"], "search": ["cancelled"], "write": ["failed"]},
        )  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
