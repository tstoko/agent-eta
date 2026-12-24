"""SIMULATED scenario: six agents, a failure and a rerun, on a virtual clock.

    make five-agents-simulated

Nothing here runs or is measured. Task durations are invented, the clock is virtual and no server
is involved, so the output is the same every time. It exercises the real predictor
(``eta_predictor``) and the real scheduler (``eta_workflow``).
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from eta_predictor import History, Observation, TaskContext, forecast
from eta_workflow import Problem, SimTask, Simulation, SimulationConfig, Status, simulate

BEGIN = datetime(2026, 11, 16, 14, 0, tzinfo=UTC)
#: Invented typical duration of each step, in seconds.
TYPICAL = {
    "plan": 60,
    "research": 300,
    "code": 420,
    "write": 240,
    "test": 200,
    "review": 120,
}
EDGES = [
    ("plan", "research"),
    ("plan", "code"),
    ("research", "write"),
    ("code", "test"),
    ("write", "review"),
    ("test", "review"),
]
#: At most two agents may use the shared model endpoint at once.
POOL = {"research": "llm", "code": "llm", "write": "llm"}
CAPACITY = {"llm": 2}


def invented_history() -> History:
    """Forty invented past executions of every step, within about 15% of the typical duration."""
    rng = random.Random(7)
    return History(
        Observation(
            observation_id=f"{step}{i}",
            target_type="agent_run",
            duration_seconds=seconds * rng.lognormvariate(0, 0.15),
            outcome="completed",
            available_at=BEGIN - timedelta(hours=1 + i),
            stratum="benchmark_run",
            task_category=step,
        )
        for step, seconds in TYPICAL.items()
        for i in range(40)
    )


HISTORY = invented_history()


def look(at: float, states: dict[str, tuple[Status, float]]) -> Simulation:
    """Forecast at ``at`` seconds; ``states`` gives (status, active seconds so far) per step."""
    tasks = []
    for step in TYPICAL:
        status, elapsed = states.get(step, ("pending", 0.0))
        f = forecast(
            TaskContext(
                target_type="agent_run",
                as_of=BEGIN + timedelta(seconds=at),
                elapsed_active_seconds=elapsed,
                stratum="benchmark_run",
                task_category=step,
            ),
            HISTORY,
        )
        duration = f.distribution or Problem("insufficient_history", f.detail or "unknown")
        tasks.append(SimTask(step, status, duration, pool=POOL.get(step)))
    return simulate(tasks, EDGES, CAPACITY, SimulationConfig(seed=1))


def clock(at: float, seconds: float | None) -> str:
    if seconds is None:
        return "   --   "
    return (BEGIN + timedelta(seconds=at + seconds)).strftime("%H:%M:%S")


def show(title: str, at: float, states: dict[str, tuple[Status, float]]) -> Simulation:
    s = look(at, states)
    print(f"\n[{clock(at, 0)}] {title}")
    print(f"  {'step':9} {'status':10} {'start P50':9} {'finish P50':10} {'P90':9} critical")
    for step in TYPICAL:
        status = states.get(step, ("pending", 0.0))[0]
        t = s.tasks.get(step)
        if t is None:
            print(f"  {step:9} {status:10}")
            continue
        start = "" if status == "running" else clock(at, t.start[0.5])
        why = f"  {t.reason.reason}: {t.reason.detail}" if t.reason else ""
        if t.waiting_for and not why:
            why = f"  waits for {', '.join(t.waiting_for)}"
        print(
            f"  {step:9} {status:10} {start:9} {clock(at, t.finish[0.5]):10} "
            f"{clock(at, t.finish[0.9]):9} {t.criticality:7.0%}{why}"
        )
    done = s.completion.quantiles
    if s.reason:
        names = ", ".join(x.task_id for x in s.limited_by)
        print(f"  workflow: no finish time ({s.reason.detail}: {names})")
    else:
        print(f"  workflow: finish P50 {clock(at, done[0.5])}, P90 {clock(at, done[0.9])}")
        print(f"  most likely delaying path: {' > '.join(s.critical_path)}")
    return s


def main() -> None:
    print("SIMULATED: invented durations, virtual clock, no server. Six agents, two model slots.")
    show("Planning has begun", 0, {"plan": ("running", 0)})
    busy: dict[str, tuple[Status, float]] = {
        "plan": ("completed", 60),
        "research": ("running", 200),
        "code": ("running", 200),
    }
    show("Research and code run in parallel", 260, busy)
    failed: dict[str, tuple[Status, float]] = {
        **busy,
        "research": ("failed", 280),
        "code": ("running", 280),
    }
    show("Research fails: what depends on it has no finish time", 340, failed)
    rerun: dict[str, tuple[Status, float]] = {
        **busy,
        "research": ("running", 0),
        "code": ("running", 340),
    }
    show("Research is rerun and now decides when the workflow ends", 400, rerun)


if __name__ == "__main__":
    main()
