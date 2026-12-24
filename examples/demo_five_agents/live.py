"""LIVE scenario: six concurrent agents, instrumented with the SDK, against a running server.

    make five-agents ARGS="--url http://127.0.0.1:8000 [--api-key KEY]"

What is real: the agents run concurrently, every event is sent by ``universal_eta`` when it
happens, the server stores it, and every forecast shown was computed by the server from the
durations it recorded before.

What is simulated: the agents' work. They sleep for a random time instead of calling a model, and
the failure is injected on purpose.
"""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime

from universal_eta import Client, Run, Task, WorkflowForecast, WorkflowGraph

#: Typical sleep of each step in seconds, and what it depends on.
STEPS: dict[str, tuple[float, list[str]]] = {
    "plan": (0.8, []),
    "research": (3.0, ["plan"]),
    "code": (4.2, ["plan"]),
    "write": (2.4, ["research"]),
    "test": (2.0, ["code"]),
    "review": (1.2, ["write", "test"]),
}
#: These share an endpoint that serves two agents at a time.
POOL = {"research": "llm", "code": "llm", "write": "llm"}
SLOTS = 2
#: The research agent of the shown run fails after this time and is rerun after a pause.
FAILS_AFTER, RERUN_PAUSE = 2.2, 1.2


class ProviderError(RuntimeError):
    """The injected failure."""


def declare(eta: Client, name: str) -> None:
    graph = WorkflowGraph()
    for step, (_, needs) in STEPS.items():
        graph.task(
            step,
            agent=f"{step}-agent",
            task_type="agent_run",
            pool=POOL.get(step),
            depends_on=needs,
        )
    graph.pool("llm", SLOTS)
    result = eta.declare_workflow(name, graph)
    if not result.ok:
        sys.exit(f"could not declare the workflow: {result.reason} {result.detail or ''}")
    print(f"declared {len(STEPS)} steps, revision {result.revision}")


Moment = Callable[[str], Awaitable[None]]


async def execute(wf: Run, rng: random.Random, fail: bool, moment: Moment) -> dict[str, Task]:
    """One run. Every agent waits for its dependencies and a slot, then sleeps."""
    tasks: dict[str, Task] = {}
    for step, (_, needs) in STEPS.items():
        tasks[step] = wf.task(
            step,
            agent=f"{step}-agent",
            task_type="agent_run",
            pool=POOL.get(step),
            depends_on=[tasks[n] for n in needs],
        )
    done = {step: asyncio.Event() for step in STEPS}
    slots = asyncio.Semaphore(SLOTS)
    work = {step: seconds * rng.uniform(0.85, 1.15) for step, (seconds, _) in STEPS.items()}

    async def agent(step: str) -> None:
        for upstream in STEPS[step][1]:
            await done[upstream].wait()
        async with slots if step in POOL else asyncio.Semaphore():
            if fail and step == "research":
                try:
                    async with tasks[step]:
                        await asyncio.sleep(FAILS_AFTER)
                        raise ProviderError
                except ProviderError:
                    await moment("research failed")
                    await asyncio.sleep(RERUN_PAUSE)
            async with tasks[step]:
                await moment(f"{step} started")
                await asyncio.sleep(work[step])
        done[step].set()

    await asyncio.gather(*(agent(step) for step in STEPS))
    return tasks


async def nothing(_: str) -> None:
    pass


def local(stamp: str | None) -> str:
    if stamp is None:
        return "--"
    return datetime.fromisoformat(stamp).astimezone().strftime("%H:%M:%S.%f")[:10]


def show(title: str, f: WorkflowForecast) -> None:
    print(f"\n[{local(f.as_of)}] {title}")
    print(f"  {'step':9} {'status':10} {'start P50':10} {'finish P50':10} {'P80':10} critical")
    for t in f.tasks:
        note = f"waits for {', '.join(t.waiting_for)}" if t.waiting_for else ""
        if t.reason and t.reason != "finished":
            note = f"{t.reason}: {t.reason_detail}"
        start = local(t.predicted_start_at.get("p50")) if t.predicted_start_at else ""
        finish = t.predicted_finish_at
        cells = (start, local(finish.get("p50")), local(finish.get("p80")))
        if t.status == "completed":
            cells = ("", "", "")
        print(
            f"  {t.name:9} {t.status or '':10} {cells[0]:10} {cells[1]:10} {cells[2]:10} "
            f"{t.criticality or 0:7.0%}  {note}".rstrip()
        )
    if f.available:
        p = f.predicted_finish_at
        print(f"  workflow finish: P50 {local(p.get('p50'))}, P80 {local(p.get('p80'))}")
        print(f"  most likely delaying path: {' > '.join(f.critical_path)}")
    else:
        print(f"  workflow finish: none ({f.reason}: {f.reason_detail})")
    for change in f.changes:
        print(f"  changed: {change}")


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--api-key", help="omit when the server runs ETA_AUTH_MODE=local")
    p.add_argument("--history", type=int, default=16, help="earlier runs to record first")
    p.add_argument("--seed", type=int, default=5)
    args = p.parse_args()
    rng = random.Random(args.seed)
    name = f"five-agents-{uuid.uuid4().hex[:6]}"
    print("Agents SIMULATE work by sleeping; events, storage and forecasts are real.")
    async with Client(args.url, api_key=args.api_key, timeout=10, flush_timeout=10) as eta:
        declare(eta, name)

        async def earlier() -> None:
            async with eta.workflow(name) as wf:
                await execute(wf, rng, False, nothing)

        await asyncio.gather(*(earlier() for _ in range(args.history)))
        if not await asyncio.to_thread(eta.flush):
            sys.exit(f"events were not delivered: {eta.stats}")
        print(f"recorded {args.history} earlier runs (at the same time)")

        shown: list[WorkflowForecast] = []
        wanted = {
            "plan started": "1. Planning has begun",
            "code started": "2. Research and code run in parallel",
            "research failed": "3. Research failed (injected)",
            "research started": "4. Research was started again",
            "review started": "5. Everything meets in the review",
        }

        async def moment(what: str) -> None:
            title = wanted.get(what)
            if title is None:
                return
            await asyncio.to_thread(eta.flush)
            f = await eta.aget_workflow_forecast(wf)
            if f.reason in {"unreachable", "timeout"} or (f.reason or "").startswith("http_"):
                sys.exit(f"no answer from the server: {f.reason}")
            shown.append(f)
            show(title, f)

        begun = time.time()
        async with eta.workflow(name) as wf:
            tasks = await execute(wf, rng, True, moment)
        await asyncio.to_thread(eta.flush)
        ended = await eta.aget_workflow_forecast(wf)
        waiting = await eta.aget_task_forecast(tasks["review"])
        actual = datetime.fromisoformat(ended.raw["actual_finished_at"])
        print(f"\nfinished {local(actual.isoformat())} after {actual.timestamp() - begun:.1f} s")
        print(f"  run {ended.status}; review {waiting.status}")
        for i, f in enumerate(shown, 1):
            median = f.predicted_finish_at.get("p50")
            if median is None:
                print(f"  forecast {i}: none, because {f.reason_detail}")
            else:
                error = (datetime.fromisoformat(median) - actual).total_seconds()
                print(f"  forecast {i}: P50 was {error:+.1f} s from the actual finish")
        print("  One run says nothing about accuracy; forecast 1 could not foresee the failure.")


if __name__ == "__main__":
    asyncio.run(main())
