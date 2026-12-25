"""Seeded Monte Carlo simulation of a task graph with limited resource pools.

The rules are specified in ``docs/workflow.md``. All schedules of a simulation are computed side
by side: arrays have one row per simulated schedule and one column per open task.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, Protocol

import numpy as np
from numpy.typing import NDArray

from eta_workflow.graph import Edge, GraphError, check_graph, topological_order

Floats = NDArray[np.float64]
Bools = NDArray[np.bool_]
Ints = NDArray[np.int64]

SIMULATOR_VERSION: Final = "1.0.0"
#: Stands for "at no known time" inside the arrays: unlike ``inf`` it can be compared, added and
#: told apart from an unused slot. It never leaves this module as a number.
NEVER: Final = 1e300

Status = Literal[
    "pending",
    "running",
    "waiting",
    "blocked",
    "retrying",
    "completed",
    "failed",
    "cancelled",
    "unknown",
]
ProblemReason = Literal["blocked", "unknown", "insufficient_history"]


class Durations(Protocol):
    """Active seconds a task still needs; ``inf`` for a draw beyond supported history."""

    def sample_remaining(self, size: int, rng: np.random.Generator) -> Floats: ...


@dataclass(frozen=True)
class Fixed:
    """A known duration (deterministic scenarios and tests)."""

    seconds: float

    def sample_remaining(self, size: int, rng: np.random.Generator) -> Floats:
        return np.full(size, self.seconds, dtype=np.float64)


@dataclass(frozen=True)
class Problem:
    """Why something cannot be predicted: a broad reason and a specific machine-readable one."""

    reason: ProblemReason
    detail: str


@dataclass(frozen=True)
class SimTask:
    task_id: str
    status: Status
    #: Remaining active time if the current attempt completes, or why that is not known.
    duration: Durations | Problem = field(default=Problem("unknown", "duration_unknown"))
    pool: str | None = None
    #: Among tasks ready at the same moment, lower goes first (then the id).
    queue_position: float = 0.0
    #: Whether the workflow is only complete once this task is.
    counts: bool = True
    #: Something outside the graph that keeps the task from starting at any predictable time.
    hold: Problem | None = None


@dataclass(frozen=True)
class SimulationConfig:
    runs: int = 2000
    seed: int = 0
    quantiles: tuple[float, ...] = (0.5, 0.8, 0.9)

    def __post_init__(self) -> None:
        if self.runs < 1:
            raise ValueError("runs must be at least 1")
        if not self.quantiles or not all(0 < q < 1 for q in self.quantiles):
            raise ValueError("every quantile must be strictly between 0 and 1")


@dataclass(frozen=True)
class Limit:
    """A task whose own time is unknown in ``share`` of the schedules, with the effect that the
    estimate naming it is unknown there too."""

    task_id: str
    problem: Problem
    share: float


@dataclass(frozen=True)
class Estimate:
    #: Seconds from now. ``None`` when the quantile falls among schedules without a known time.
    quantiles: dict[float, float | None]
    #: Share of simulated schedules with a known time.
    support: float


@dataclass(frozen=True)
class TaskOutcome:
    task_id: str
    #: Seconds from now until execution (re)starts; empty for a task that is already running.
    start: dict[float, float | None]
    finish: dict[float, float | None]
    support: float
    #: Share of schedules in which this task is on a path that delays the completion.
    criticality: float
    #: Mean seconds this task contributes to that path.
    critical_seconds: float
    #: Share of schedules in which it has to wait for a slot although its dependencies are done.
    slot_wait_share: float
    #: Unfinished tasks it directly depends on.
    waiting_for: tuple[str, ...]
    #: Set when there is no forecast of the finish.
    reason: Problem | None
    #: Root causes if a quantile is missing, most important first.
    limited_by: tuple[Limit, ...]


@dataclass(frozen=True)
class Bottleneck:
    """Ranked: first tasks whose own time is unknown, then by the time they contribute."""

    task_id: str
    criticality: float
    critical_seconds: float


@dataclass(frozen=True)
class Simulation:
    completion: Estimate
    #: Tasks that have not completed.
    tasks: dict[str, TaskOutcome]
    bottlenecks: tuple[Bottleneck, ...]
    #: The most frequent set of delaying tasks, in the order they start.
    critical_path: tuple[str, ...]
    critical_path_share: float
    reason: Problem | None
    limited_by: tuple[Limit, ...]
    #: Nothing that counts towards completion is left to do.
    finished: bool
    config: SimulationConfig


def simulate(
    tasks: Iterable[SimTask],
    edges: Iterable[Edge],
    capacities: Mapping[str, int] | None = None,
    config: SimulationConfig | None = None,
) -> Simulation:
    """Simulate the rest of a workflow from now. Raises ``GraphError`` for an invalid graph.

    ``capacities`` limits how many tasks of a pool run at once; other pools are unlimited.
    """
    cfg = config or SimulationConfig()
    given = list(tasks)
    edges = list(edges)
    if issues := check_graph([t.task_id for t in given], edges):
        raise GraphError(issues)
    for pool, slots in (capacities or {}).items():
        if slots < 1:
            raise ValueError(f"capacity of pool {pool!r} must be at least 1")
    model = _Model(given, edges, capacities or {})
    if not model.tasks:
        nothing = Estimate(dict.fromkeys(cfg.quantiles), 1.0)
        return Simulation(nothing, {}, (), (), 0.0, None, (), True, cfg)
    drawn = _draw(model, cfg)
    schedule = _run(model, drawn)
    return _summarise(model, drawn, schedule, cfg)


class _Model:
    """Open tasks in a canonical order, with everything the scheduler needs as arrays."""

    def __init__(
        self, given: list[SimTask], edges: list[Edge], capacities: Mapping[str, int]
    ) -> None:
        # The order decides ties, so it must not depend on how the caller listed the tasks.
        self.tasks = sorted(
            (t for t in given if t.status != "completed"),
            key=lambda t: (t.queue_position, t.task_id),
        )
        self.ids = [t.task_id for t in self.tasks]
        index = {t: i for i, t in enumerate(self.ids)}
        n = len(self.ids)
        #: Dependencies that still matter: the upstream is open and the downstream not started.
        self.upstream: list[list[int]] = [[] for _ in range(n)]
        open_edges = []
        for up, down in sorted(edges):
            if up in index and down in index and self._awaits(self.tasks[index[down]]):
                self.upstream[index[down]].append(index[up])
                open_edges.append((up, down))
        self.problems = [
            self._problem(t, bool(up)) for t, up in zip(self.tasks, self.upstream, strict=True)
        ]
        self.running = np.array([t.status == "running" for t in self.tasks], dtype=np.bool_)
        self.held = np.array([p is not None for p in self.problems], dtype=np.bool_)
        self.to_start = ~self.running & ~self.held
        self.order = [index[t] for t in topological_order(self.ids, open_edges)]
        #: Limited pools that could actually fill up: ``(slots, member mask)``.
        self.pools: list[tuple[int, Bools]] = []
        for pool in sorted(capacities):
            members = np.array([t.pool == pool for t in self.tasks]) & ~self.held
            if capacities[pool] < members.sum():
                self.pools.append((capacities[pool], members))

    @staticmethod
    def _awaits(task: SimTask) -> bool:
        return task.status in ("pending", "waiting", "blocked") and task.hold is None

    @staticmethod
    def _problem(task: SimTask, has_open_upstream: bool) -> Problem | None:
        """Why the task will not start at a predictable time, whatever its dependencies do."""
        if task.hold is not None:
            return task.hold
        if task.status in ("failed", "cancelled"):
            return Problem("blocked", f"task_{task.status}")
        if task.status == "retrying":
            return Problem("unknown", "retry_not_started")
        if task.status == "unknown":
            return Problem("unknown", "status_unknown")
        if task.status in ("waiting", "blocked") and not has_open_upstream:
            return Problem("unknown", f"{task.status}_time_unknown")
        return None


class _Stratified(np.random.Generator):
    """Uniform draws spread evenly over (0, 1) in random order (Latin hypercube sampling).

    Each task's sample then follows its distribution almost exactly instead of up to sampling
    noise, while different tasks stay independent. A distribution that draws by other methods
    gets ordinary random numbers.
    """

    def random(self, size: Any = None, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(size, int) or args or kwargs:
            return super().random(size, *args, **kwargs)
        return (self.permutation(size) + super().random(size)) / size


def _draw(model: _Model, cfg: SimulationConfig) -> Floats:
    """Remaining durations. Every task has its own random stream, derived from the seed and its
    id, so neither the order of tasks nor a change elsewhere alters its draws."""
    out = np.full((cfg.runs, len(model.tasks)), NEVER)
    for i, task in enumerate(model.tasks):
        if model.held[i] or isinstance(task.duration, Problem):
            continue
        digest = hashlib.sha256(f"{cfg.seed}:{task.task_id}".encode()).digest()
        rng = _Stratified(np.random.PCG64(int.from_bytes(digest[:16])))
        seconds = np.asarray(task.duration.sample_remaining(cfg.runs, rng), dtype=np.float64)
        if np.isnan(seconds).any() or (seconds < 0).any():
            raise ValueError(f"task {task.task_id!r} has a negative or undefined duration")
        out[:, i] = np.minimum(seconds, NEVER)
    return out


@dataclass(frozen=True)
class _Schedule:
    start: Floats
    finish: Floats
    critical: Bools
    #: The start had to wait for a slot after the last dependency finished.
    slot_wait: Bools
    #: ... and that slot is never known to become free.
    slot_never: Bools


def _run(model: _Model, seconds: Floats) -> _Schedule:
    start = np.where(model.running, 0.0, np.full_like(seconds, NEVER))
    finish = np.where(model.running, seconds, NEVER)
    counted = np.array([t.counts for t in model.tasks], dtype=np.bool_)
    if model.pools:
        return _run_with_slots(model, seconds, start, finish, counted)

    for i in model.order:
        if model.to_start[i]:
            ups = model.upstream[i]
            start[:, i] = finish[:, ups].max(axis=1) if ups else 0.0
            finish[:, i] = np.minimum(start[:, i] + seconds[:, i], NEVER)
    critical = _last_to_finish(finish, counted)
    for i in reversed(model.order):
        follows = critical[:, i] & (start[:, i] > 0)
        for up in model.upstream[i]:
            critical[:, up] |= follows & (finish[:, up] == start[:, i])
    none = np.zeros_like(critical)
    return _Schedule(start, finish, critical, none, none)


def _last_to_finish(finish: Floats, counted: Bools) -> Bools:
    if not counted.any():
        return np.zeros(finish.shape, dtype=np.bool_)
    end = finish[:, counted].max(axis=1)
    return np.asarray(counted & (finish == end[:, None]), dtype=np.bool_)


def _run_with_slots(
    model: _Model, seconds: Floats, start: Floats, finish: Floats, counted: Bools
) -> _Schedule:
    """Event-driven list scheduling, one start per schedule and step.

    Each step starts, in every schedule, the task that can start earliest; among those the one
    that has been ready longest. Starts therefore happen in time order, and a task that is not
    ready yet cannot become ready before the start just made.
    """
    runs, n = seconds.shape
    rows = np.arange(runs)
    needs = np.zeros((n, n), dtype=np.bool_)  # needs[down, up]
    for down, ups in enumerate(model.upstream):
        needs[down, ups] = True
    feeds = needs.T

    pool_of = np.full(n, -1, dtype=np.int64)
    #: Latest finishes of each pool. With ``slots`` entries, their minimum is when a slot frees.
    latest: list[Floats] = []
    for p, (slots, members) in enumerate(model.pools):
        pool_of[members] = p
        busy = finish[:, members & model.running]
        padded = np.concatenate([np.zeros((runs, slots)), busy], axis=1)
        latest.append(np.sort(padded, axis=1)[:, -slots:])

    # Held tasks never finish, so whatever needs them is ready at NEVER from the outset.
    settled = model.running | model.held
    ready = np.zeros((runs, n))
    for down in np.flatnonzero(model.to_start).tolist():
        known = [u for u in model.upstream[down] if settled[u]]
        if known:
            ready[:, down] = finish[:, known].max(axis=1)
    unmet = np.tile((needs & ~settled).sum(axis=1), (runs, 1))
    waiting = np.tile(model.to_start, (runs, 1))
    free = np.zeros((runs, n))
    for p, (_, members) in enumerate(model.pools):
        free[:, members] = latest[p].min(axis=1)[:, None]

    steps = int(model.to_start.sum())
    picks = np.empty((steps, runs), dtype=np.int64)
    rank = np.where(model.running, -1, np.full((runs, n), steps))
    slot_free = np.zeros((runs, n))
    for step in range(steps):
        earliest = np.where(waiting & (unmet == 0), np.maximum(ready, free), np.inf)
        first = earliest == earliest.min(axis=1)[:, None]
        pick = np.where(first, ready, np.inf).argmin(axis=1)
        begin = earliest[rows, pick]
        end = np.minimum(begin + seconds[rows, pick], NEVER)
        start[rows, pick], finish[rows, pick] = begin, end
        slot_free[rows, pick] = free[rows, pick]
        waiting[rows, pick] = False
        picks[step], rank[rows, pick] = pick, step
        fed = feeds[pick]
        unmet -= fed
        ready = np.where(fed, np.maximum(ready, end[:, None]), ready)
        for p, (_, members) in enumerate(model.pools):
            mine = np.flatnonzero((pool_of[pick] == p) & (begin < NEVER))
            if len(mine):
                table = latest[p]
                table[mine, table[mine].argmin(axis=1)] = end[mine]
                free[np.ix_(mine, np.flatnonzero(members))] = table[mine].min(axis=1)[:, None]

    critical = _last_to_finish(finish, counted)
    for step in reversed(range(steps)):
        pick = picks[step]
        begin = start[rows, pick]
        follows = critical[rows, pick] & (begin > 0)
        same_time = finish == begin[:, None]
        for_slot = (
            (slot_free[rows, pick] == begin)[:, None]
            & (pool_of[pick][:, None] == pool_of)
            & (pool_of >= 0)
            & (rank < step)
            & (start < NEVER)
        )
        critical |= follows[:, None] & same_time & (needs[pick] | for_slot)
    slot_wait = (start > ready) & model.to_start
    return _Schedule(start, finish, critical, slot_wait, slot_wait & (slot_free >= NEVER))


def _estimate(values: Floats, quantiles: Sequence[float]) -> Estimate:
    """Quantiles of the samples; ``None`` where they reach schedules without a known time.

    Without a supported median nothing is given at all, as for a single task's forecast.
    """
    ordered = np.sort(values)
    known = int(np.searchsorted(ordered, NEVER))
    last = len(ordered) - 1

    def at(q: float) -> float | None:
        position = q * last
        low, high = math.floor(position), math.ceil(position)
        if high >= known:
            return None
        return float(ordered[low] + (ordered[high] - ordered[low]) * (position - low))

    supported = at(0.5) is not None
    return Estimate({q: at(q) if supported else None for q in quantiles}, known / len(ordered))


def _summarise(model: _Model, seconds: Floats, s: _Schedule, cfg: SimulationConfig) -> Simulation:
    never = s.finish >= NEVER
    causes = _Causes(model, seconds, s)
    tasks: dict[str, TaskOutcome] = {}
    for i, task in enumerate(model.tasks):
        finish = _estimate(s.finish[:, i], cfg.quantiles)
        known = ~never[:, i]
        spent = np.where(s.critical[:, i] & known, s.finish[:, i] - s.start[:, i], 0.0)
        limits = causes.of([i], never[:, i], finish)
        tasks[task.task_id] = TaskOutcome(
            task_id=task.task_id,
            start={} if model.running[i] else _estimate(s.start[:, i], cfg.quantiles).quantiles,
            finish=finish.quantiles,
            support=finish.support,
            criticality=float(s.critical[:, i].mean()),
            critical_seconds=float(spent[known].mean()) if known.any() else 0.0,
            slot_wait_share=float(s.slot_wait[:, i].mean()),
            waiting_for=tuple(sorted(model.ids[u] for u in model.upstream[i])),
            reason=None if _median_known(finish) else causes.explain(i, limits[0]),
            limited_by=limits,
        )

    counted = [i for i, t in enumerate(model.tasks) if t.counts]
    if not counted:
        nothing = Estimate(dict.fromkeys(cfg.quantiles), 1.0)
        return Simulation(nothing, tasks, (), (), 0.0, None, (), True, cfg)
    completion = _estimate(s.finish[:, counted].max(axis=1), cfg.quantiles)
    limits = causes.of(counted, never[:, counted].any(axis=1), completion)
    path, share = _usual_path(model, s)
    ranked = sorted(
        (t for t in tasks.values() if t.criticality > 0),
        key=lambda t: (
            t.task_id not in causes.stopped,
            -t.critical_seconds,
            -t.criticality,
            t.task_id,
        ),
    )
    return Simulation(
        completion=completion,
        tasks=tasks,
        bottlenecks=tuple(Bottleneck(t.task_id, t.criticality, t.critical_seconds) for t in ranked),
        critical_path=path,
        critical_path_share=share,
        reason=None if _median_known(completion) else limits[0].problem,
        limited_by=limits,
        finished=False,
        config=cfg,
    )


def _median_known(e: Estimate) -> bool:
    return any(v is not None for v in e.quantiles.values()) or e.support > 0.5


def _usual_path(model: _Model, s: _Schedule) -> tuple[tuple[str, ...], float]:
    packed = np.packbits(s.critical, axis=1)
    _, first, counts = np.unique(packed, axis=0, return_index=True, return_counts=True)
    best = int(counts.argmax())
    row = int(first[best])
    # Starts can tie at "never"; the topological position then keeps upstream first.
    position = {i: k for k, i in enumerate(model.order)}
    on_path = sorted(
        np.flatnonzero(s.critical[row]).tolist(), key=lambda i: (s.start[row, i], position[i])
    )
    return tuple(model.ids[i] for i in on_path), float(counts[best] / len(packed))


class _Causes:
    """Traces unknown times back to the tasks they originate from."""

    def __init__(self, model: _Model, seconds: Floats, s: _Schedule) -> None:
        self._model = model
        self._own: dict[int, tuple[Problem, Bools]] = {}
        for i, task in enumerate(model.tasks):
            problem = model.problems[i]
            if problem is None and isinstance(task.duration, Problem):
                problem = task.duration
            if problem is not None:
                self._own[i] = (problem, np.ones(len(seconds), dtype=np.bool_))
            elif (beyond := (seconds[:, i] >= NEVER) & (s.start[:, i] < NEVER)).any():
                tail = Problem("insufficient_history", "beyond_supported_history")
                self._own[i] = (tail, beyond)
        #: Tasks with no known time of their own in any schedule.
        self.stopped = {model.ids[i] for i, (_, when) in self._own.items() if when.all()}
        self._slot_holders: dict[int, list[int]] = {}
        for _, members in model.pools:
            for i in np.flatnonzero(members & s.slot_never.any(axis=0)).tolist():
                stuck = s.slot_never[:, i][:, None] & (s.start < NEVER) & (s.finish >= NEVER)
                holders = np.flatnonzero(stuck.any(axis=0) & members)
                self._slot_holders[i] = [h for h in holders.tolist() if h != i]

    def _origins(self, targets: Sequence[int]) -> set[int]:
        seen, pending = set(targets), list(targets)
        while pending:
            i = pending.pop()
            for j in [*self._model.upstream[i], *self._slot_holders.get(i, ())]:
                if j not in seen:
                    seen.add(j)
                    pending.append(j)
        return {i for i in seen if i in self._own}

    def of(self, targets: Sequence[int], unknown: Bools, of: Estimate) -> tuple[Limit, ...]:
        """Origins of the schedules in ``unknown``, blocked tasks first, then by share.

        Empty if no quantile is missing. If some origins suffice to hide the median, only those
        are named: the rest would not matter until they are resolved.
        """
        if all(v is not None for v in of.quantiles.values()):
            return ()
        limits = []
        for i in self._origins(targets):
            problem, when = self._own[i]
            share = float((when & unknown).mean())
            if share > 0:
                limits.append(Limit(self._model.ids[i], problem, share))
        if any(x.share >= 0.5 for x in limits):
            limits = [x for x in limits if x.share >= 0.5]
        limits.sort(key=lambda x: (x.problem.reason != "blocked", -x.share, x.task_id))
        return tuple(limits)

    def explain(self, i: int, main: Limit) -> Problem:
        """The reason of task ``i`` in terms of its main root cause."""
        if main.task_id == self._model.ids[i]:
            return main.problem
        ancestors, pending = set[int](), [i]
        while pending:
            for up in self._model.upstream[pending.pop()]:
                if up not in ancestors:
                    ancestors.add(up)
                    pending.append(up)
        if self._model.ids.index(main.task_id) not in ancestors:
            return Problem(main.problem.reason, "slot_unpredictable")
        if main.problem.reason == "blocked":
            return Problem("blocked", "upstream_" + main.problem.detail.removeprefix("task_"))
        return Problem(main.problem.reason, "upstream_unpredictable")
