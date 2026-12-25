"""Applies a declared graph to the tasks of one run and forecasts the rest of that run.

The rules are specified in ``docs/workflow.md``. Everything here is scoped to a single run of a
single workspace: tasks of other runs are only ever used as history.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, cast
from uuid import uuid4

from eta_predictor import METHOD, PREDICTOR_VERSION, Forecast
from eta_schemas import TERMINAL_STATUSES
from eta_workflow import (
    SIMULATOR_VERSION,
    Limit,
    Problem,
    SimTask,
    Simulation,
    SimulationConfig,
    Status,
    TaskOutcome,
    descendants,
    find_cycle,
    simulate,
    topological_order,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from eta_api.api_models import WorkflowForecastOut
from eta_api.changes import current_deletion_seq, current_seq
from eta_api.forecasting import (
    FALLBACK_NOTES,
    STORED_QUANTILES,
    Histories,
    Schedule,
    predict,
    quantile_name,
    time_at,
    timing_at,
)
from eta_api.graphs import MAX_TASKS, Graph, load_graph
from eta_api.models import Run, Task, TaskDependency, WorkflowForecast
from eta_api.reducer import DECLARED

WORKFLOW_METHOD: Final = "monte_carlo_schedule_v1"
_TERMINAL = frozenset(s.value for s in TERMINAL_STATUSES)
#: Not running and not ended: the statuses on which an unfinished dependency has an effect.
_AWAITING = frozenset({"pending", "waiting", "blocked", "retrying"})

Refs = dict[str, str | None]


# --- one run as a graph --------------------------------------------------------------------------


@dataclass
class Node:
    #: Unique within the plan. A task id, or ``planned/<key>`` ("/" cannot occur in a task id).
    id: str
    task: Task
    key: str | None
    #: Declared in the graph, but not reported in this run so far.
    planned: bool = False
    pool: str | None = None
    #: Whether the workflow is only complete once this task is.
    counts: bool = True
    hold: Problem | None = None
    #: A planned step that something depending on it has already overtaken.
    skipped: bool = False

    @property
    def ref(self) -> Refs:
        return {"task_id": None if self.planned else self.task.task_id, "task_key": self.key}

    @property
    def label(self) -> str:
        return self.key or self.task.task_id

    @property
    def open(self) -> bool:
        return self.task.status not in _TERMINAL and not self.skipped

    @property
    def begun(self) -> bool:
        return self.task.status in ("running", "completed") or self.task.started_at is not None


@dataclass(frozen=True)
class PlanEdge:
    upstream: str
    downstream: str
    #: ``graph`` (declared for the workflow) or ``event`` (reported in this run).
    source: str
    provenance: str

    @property
    def constrains(self) -> bool:
        return self.provenance == DECLARED


@dataclass
class Plan:
    run: Run
    revision: int
    nodes: dict[str, Node]
    edges: list[PlanEdge]
    capacities: dict[str, int]
    #: Something says how the tasks relate: declared steps, dependencies or a pool capacity.
    has_graph: bool = False
    #: Finished tasks that no dependency or declared step refers to.
    omitted: int = 0
    #: Constraining edges that still matter, after breaking up cycles.
    pending_edges: list[tuple[str, str]] = field(default_factory=list)


def find_run(
    session: Session, workspace_id: str, workflow_id: str, run_id: str | None
) -> Run | None:
    """The named run of this workflow, or the one that started last."""
    query = select(Run).where(Run.workspace_id == workspace_id, Run.workflow_id == workflow_id)
    if run_id is not None:
        query = query.where(Run.run_id == run_id)
    began = func.coalesce(Run.started_at, Run.last_event_at)
    return session.scalars(query.order_by(began.desc(), Run.run_id.desc()).limit(1)).first()


def build_plan(session: Session, run: Run, graph: Graph | None) -> Plan:
    """The run's tasks, the declared steps it has not reported yet, and all their dependencies."""
    # Dependencies first: a task committed in between is then complete, not missing.
    reported = list(
        session.scalars(
            select(TaskDependency)
            .where(
                TaskDependency.workspace_id == run.workspace_id,
                TaskDependency.run_id == run.run_id,
            )
            .order_by(TaskDependency.downstream_task_id, TaskDependency.upstream_task_id)
        )
    )
    stored = session.scalars(
        select(Task)
        .where(Task.workspace_id == run.workspace_id, Task.run_id == run.run_id)
        .order_by(Task.task_id)
        .execution_options(populate_existing=True)
    )
    definition = graph.definition if graph else {"tasks": [], "dependencies": [], "pools": []}
    steps = {t["key"]: t for t in definition["tasks"]}
    nodes: dict[str, Node] = {}
    by_key: dict[str, list[str]] = defaultdict(list)
    for task in stored:
        # Status unknown: only run events carried this id (the SDK's "<run_id>.run"), so there
        # is no such task.
        if task.status == "unknown":
            continue
        key = task.task_key or (task.task_id if task.task_id in steps else None)
        step = steps.get(key) if key else None
        pool = task.resource_pool or (step["resource_pool"] if step else None)
        nodes[task.task_id] = Node(task.task_id, task, key, pool=pool)
        if key:
            by_key[key].append(task.task_id)
    for key, step in steps.items():
        if key not in by_key:
            planned = Node(
                f"planned/{key}",
                _planned_task(run, step),
                key,
                planned=True,
                pool=step["resource_pool"],
            )
            nodes[planned.id] = planned
            by_key[key].append(planned.id)

    edges: dict[tuple[str, str], PlanEdge] = {}
    for d in definition["dependencies"]:
        for up in by_key[d["upstream"]]:
            for down in by_key[d["downstream"]]:
                edges[up, down] = PlanEdge(up, down, "graph", DECLARED)
    for dep in reported:
        up, down = dep.upstream_task_id, dep.downstream_task_id
        if down not in nodes or (up not in nodes and dep.provenance != DECLARED):
            continue
        if up not in nodes:
            missing = _unreported_task(run, up)
            hold = Problem("unknown", "upstream_not_reported")
            nodes[up] = Node(up, missing, None, counts=False, hold=hold)
        known = edges.get((up, down))
        if known is None or not known.constrains:
            edges[up, down] = PlanEdge(up, down, "event", dep.provenance)

    capacities = {p["name"]: p["capacity"] for p in definition["pools"]}
    plan = Plan(run, graph.revision if graph else 0, nodes, list(edges.values()), capacities)
    linked = {t for e in plan.edges if e.constrains for t in (e.upstream, e.downstream)}
    limited = {n.id for n in nodes.values() if n.pool in capacities}
    plan.has_graph = bool(steps or linked or limited)
    _settle_pending_edges(plan)
    _skip_overtaken_steps(plan)
    _decide_what_counts(plan, set(steps), linked | limited)
    _omit_finished(plan, linked)
    return plan


def _planned_task(run: Run, step: dict[str, Any]) -> Task:
    """A declared step as a task that has not been reported. Never added to the session."""
    names = ("input_tokens", "input_bytes", "tool_name", "complexity_bucket")
    return Task(
        workspace_id=run.workspace_id,
        task_id="",
        run_id=run.run_id,
        workflow_id=run.workflow_id,
        status="pending",
        attempt=1,
        start_features={n: step[n] for n in names if step[n] is not None},
        **{
            n: step[n]
            for n in (
                "agent_id",
                "task_type",
                "task_category",
                "source_type",
                "source_name",
                "provider",
                "model_id",
            )
        },
    )


def _unreported_task(run: Run, task_id: str) -> Task:
    return Task(
        workspace_id=run.workspace_id,
        task_id=task_id,
        run_id=run.run_id,
        status="unknown",
        attempt=1,
    )


def _settle_pending_edges(plan: Plan) -> None:
    """Keep the edges that still hold something back, and take cycles apart.

    A declared graph has no cycles, but dependencies reported as events can form one. Its tasks
    can never start; everything else stays predictable.
    """
    nodes = plan.nodes
    pending = [
        (e.upstream, e.downstream)
        for e in plan.edges
        if e.constrains
        and nodes[e.upstream].task.status != "completed"
        and nodes[e.downstream].task.status in _AWAITING
    ]
    while (cycle := find_cycle(nodes, pending)) is not None:
        members = set(cycle)
        for task_id in members:
            nodes[task_id].hold = Problem("blocked", "dependency_cycle")
        pending = [(u, d) for u, d in pending if not (u in members and d in members)]
    plan.pending_edges = pending


def _skip_overtaken_steps(plan: Plan) -> None:
    """A declared step that was never reported, although a task depending on it has begun, will
    not be waited for: the run evidently went on without it."""
    downstream: dict[str, list[str]] = defaultdict(list)
    constraining = [(e.upstream, e.downstream) for e in plan.edges if e.constrains]
    for up, down in constraining:
        downstream[up].append(down)
    if find_cycle(plan.nodes, constraining) is not None:
        constraining = plan.pending_edges
    for task_id in reversed(topological_order(plan.nodes, constraining)):
        node = plan.nodes[task_id]
        after = [plan.nodes[d] for d in downstream[task_id]]
        if node.planned and any(n.begun or n.skipped for n in after):
            node.skipped, node.counts = True, False
    plan.pending_edges = [
        (u, d)
        for u, d in plan.pending_edges
        if not plan.nodes[u].skipped and not plan.nodes[d].skipped
    ]


def _omit_finished(plan: Plan, linked: set[str]) -> None:
    """Leave out finished tasks that say nothing about the rest, so that a long run does not
    make every response and snapshot longer. They have no effect on the simulation."""
    aside = [n for n in plan.nodes.values() if n.task.status in _TERMINAL and not n.counts]
    drop = [n for n in aside if n.id not in linked]
    done = [n for n in plan.nodes.values() if n.task.status == "completed" and n.counts]
    done.sort(key=lambda n: (n.task.finished_at or plan.run.updated_at, n.id))
    drop += done[: max(0, len(done) - MAX_TASKS)]
    for node in drop:
        del plan.nodes[node.id]
    plan.edges = [e for e in plan.edges if {e.upstream, e.downstream} <= plan.nodes.keys()]
    plan.omitted = len(drop)


def _incidental(node: Node, steps: set[str], linked: set[str]) -> bool:
    """Not a scheduled step: no dependency, declared key or limited pool, but either nested in
    another task or unknown to the declared graph."""
    if node.planned or node.id in linked or (node.key in steps):
        return False
    return bool(steps) or node.task.parent_task_id is not None


def _decide_what_counts(plan: Plan, steps: set[str], linked: set[str]) -> None:
    for node in plan.nodes.values():
        status = node.task.status
        if status == "cancelled":
            # Called off. Whatever still depends on it is blocked and counts itself.
            node.counts = False
        elif _incidental(node, steps, linked):
            # Once it has ended it no longer matters. Until then it does, unless the time of an
            # open parent already includes it.
            parent = plan.nodes.get(node.task.parent_task_id or "")
            node.counts = node.open and not (parent is not None and parent.open)


# --- simulation ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Projection:
    """A plan together with its simulated remainder."""

    plan: Plan
    now: datetime
    simulation: Simulation | None
    #: Predicted active time of every open task.
    durations: dict[str, Forecast]
    #: Why nothing was simulated.
    refusal: Problem | None = None

    def finish(self, node_id: str) -> dict[float, float | None]:
        """Seconds until the task finishes, per quantile.

        A running task depends on nothing but itself, so its exact quantiles are used: the same
        numbers as ``GET /v1/tasks/{id}/forecast``.
        """
        assert self.simulation is not None
        outcome = self.simulation.tasks[node_id]
        if self.plan.nodes[node_id].task.status == "running":
            return self.durations[node_id].remaining(list(outcome.finish))
        return outcome.finish


def seed_of(run: Run) -> int:
    """Fixed per run, so identical state gives an identical forecast and successive forecasts
    differ because something changed, not because of other random numbers."""
    digest = hashlib.sha256(f"{run.workspace_id}\0{run.run_id}".encode()).digest()
    return int.from_bytes(digest[:6])


def project(
    plan: Plan, quantiles: Iterable[float], now: datetime, histories: Histories, runs: int
) -> Projection:
    nodes = [n for n in plan.nodes.values() if not n.skipped]
    if sum(n.task.status != "completed" for n in nodes) > MAX_TASKS:
        problem = Problem("unknown", "too_many_open_tasks")
        return Projection(plan, now, None, {}, problem)
    durations = {n.id: predict(n.task, histories, now) for n in nodes if n.open}
    tasks = []
    for node in nodes:
        task, f = node.task, durations.get(node.id)
        hold = node.hold
        if hold is None and not plan.has_graph and task.status == "pending":
            hold = Problem("unknown", "start_time_unknown")
        queued = task.queued_at.timestamp() if task.queued_at else 1e12
        duration: Any = Problem("unknown", "duration_unknown")
        if f is not None:
            duration = f.distribution or Problem(
                f.reason or "unknown", f.detail or "duration_unknown"
            )
        tasks.append(
            SimTask(
                node.id,
                cast(Status, task.status),
                duration,
                pool=node.pool,
                queue_position=2e12 if node.planned else queued,
                counts=node.counts,
                hold=hold,
            )
        )
    config = SimulationConfig(
        runs=runs,
        seed=seed_of(plan.run),
        quantiles=tuple(sorted({*STORED_QUANTILES, *quantiles})),
    )
    pools = {n.pool for n in nodes}
    capacities = {p: c for p, c in plan.capacities.items() if p in pools}
    simulation = simulate(tasks, plan.pending_edges, capacities, config)
    return Projection(plan, now, simulation, durations)


def _limits(plan: Plan, limits: Iterable[Limit]) -> list[dict[str, Any]]:
    return [
        {
            **plan.nodes[x.task_id].ref,
            "reason": x.problem.reason,
            "reason_detail": x.problem.detail,
            "share": x.share,
        }
        for x in limits
    ]


def _upstream(p: Projection, outcome: TaskOutcome, wanted: Sequence[float]) -> list[dict[str, Any]]:
    """The unfinished tasks a task is waiting for and when each is expected to finish."""
    return [
        {
            **p.plan.nodes[up].ref,
            "status": p.plan.nodes[up].task.status,
            "predicted_finish_at": _times(p.now, p.finish(up), wanted),
        }
        for up in outcome.waiting_for
    ]


def _times(
    now: datetime, seconds: dict[float, float | None], wanted: Sequence[float]
) -> dict[str, datetime | None]:
    return {quantile_name(q): time_at(now, seconds.get(q)) for q in wanted}


def _named(seconds: dict[float, float | None], wanted: Sequence[float]) -> dict[str, float | None]:
    return {quantile_name(q): seconds.get(q) for q in wanted}


def _assumptions(p: Projection) -> list[str]:
    plan = p.plan
    active = [n for n in plan.nodes.values() if n.open]
    out = [
        "every attempt completes successfully; failures and retries are not predicted",
        "task durations are independent of each other",
        "a task starts as soon as its dependencies have finished and a slot is free",
    ]
    pools = {n.pool for n in active if n.pool is not None}
    if limited := sorted(pools & plan.capacities.keys()):
        out.append(
            f"capacity of {', '.join(limited)}: slots go to the task that was ready first, and "
            "only this run's running tasks occupy them"
        )
    if free := sorted(pools - plan.capacities.keys()):
        out.append(f"unlimited capacity of {', '.join(free)} (no capacity declared)")
    if any(n.pool is None for n in active):
        out.append("unlimited capacity for tasks without a resource pool")
    if planned := sorted(n.label for n in active if n.planned):
        out.append(f"declared but not reported yet, and expected to happen: {_listed(planned)}")
    if skipped := sorted(n.label for n in plan.nodes.values() if n.skipped):
        out.append(f"declared but overtaken by the run, and left out: {_listed(skipped)}")
    if any(not n.counts and n.task.status in ("running", *_AWAITING) for n in active):
        out.append("tasks nested in an open task are part of that task's own time")
    ignored = sum(not e.constrains for e in plan.edges)
    if ignored:
        out.append(f"{ignored} inferred or unverified dependencies were ignored")
    for level, note in FALLBACK_NOTES.items():
        affected = sorted(
            plan.nodes[i].label for i, f in p.durations.items() if f.cohort_level == level
        )
        if affected:
            out.append(f"{note} (for {_listed(affected)})")
    if any(timing_at(n.task, p.now).clock_ahead for n in active):
        out.append("a client clock is ahead of the server; elapsed time counted as zero")
    return out


def _listed(names: list[str], most: int = 5) -> str:
    more = f" and {len(names) - most} more" if len(names) > most else ""
    return ", ".join(names[:most]) + more


# --- one task ------------------------------------------------------------------------------------


def schedule_task(
    session: Session, task: Task, quantiles: Sequence[float], now: datetime, histories: Histories
) -> Schedule | None:
    """Start and finish of a task that is not running; ``None`` if no graph says anything."""
    if task.status not in _AWAITING:
        return None
    run = session.get(Run, (task.workspace_id, task.run_id), populate_existing=True)
    if run is None:  # deleted a moment ago
        return None
    plan = build_plan(session, run, load_graph(session, task.workspace_id, run.workflow_id))
    node = plan.nodes.get(task.task_id)
    if not plan.has_graph or node is None:
        return None
    if run.status in _TERMINAL:
        return Schedule({}, {}, "unknown", "run_finished", [], [], [])
    p = project(plan, quantiles, now, histories, histories.settings.workflow_simulation_runs)
    if p.simulation is None:
        assert p.refusal is not None
        return Schedule({}, {}, p.refusal.reason, p.refusal.detail, [], [], [])
    outcome = p.simulation.tasks[node.id]
    return Schedule(
        start=outcome.start,
        finish=outcome.finish,
        reason=outcome.reason.reason if outcome.reason else None,
        detail=outcome.reason.detail if outcome.reason else None,
        waiting_for=_upstream(p, outcome, quantiles),
        limited_by=_limits(plan, outcome.limited_by),
        assumptions=_assumptions(p),
    )


# --- the whole workflow --------------------------------------------------------------------------


def describe_nodes(plan: Plan) -> list[dict[str, Any]]:
    """Current state of every task and declared step, upstream first where possible."""
    return [
        {
            **n.ref,
            "planned": n.planned,
            "target_type": n.task.task_type,
            "status": n.task.status,
            "attempt": n.task.attempt,
            "agent_id": n.task.agent_id,
            "parent_task_id": n.task.parent_task_id,
            "resource_pool": n.pool,
            "started_at": n.task.started_at,
            "finished_at": n.task.finished_at,
            "counts_towards_completion": n.counts,
            **_origin(n.task),
        }
        for n in _in_order(plan)
    ]


def _origin(task: Task) -> dict[str, Any]:
    names = ("source_type", "source_name", "provider", "model_id", "end_reason")
    return {name: getattr(task, name) for name in names}


def unfinished_upstream(plan: Plan, task_id: str) -> list[dict[str, Any]]:
    """What a task is waiting for right now: unfinished tasks it directly depends on."""
    return [
        {**plan.nodes[up].ref, "status": plan.nodes[up].task.status}
        for up, down in sorted(plan.pending_edges)
        if down == task_id
    ]


def _in_order(plan: Plan) -> list[Node]:
    late = datetime.max.replace(tzinfo=plan.run.updated_at.tzinfo)
    order = {t: i for i, t in enumerate(topological_order(plan.nodes, plan.pending_edges))}
    return sorted(plan.nodes.values(), key=lambda n: (n.task.started_at or late, order[n.id], n.id))


def describe_edges(plan: Plan) -> list[dict[str, Any]]:
    return [
        {
            "upstream": plan.nodes[e.upstream].ref,
            "downstream": plan.nodes[e.downstream].ref,
            "source": e.source,
            "provenance": e.provenance,
            "constrains": e.constrains,
        }
        for e in sorted(plan.edges, key=lambda e: (e.upstream, e.downstream))
    ]


def latest_forecast(session: Session, run: Run) -> WorkflowForecast | None:
    return session.scalars(
        select(WorkflowForecast)
        .where(
            WorkflowForecast.workspace_id == run.workspace_id,
            WorkflowForecast.run_id == run.run_id,
        )
        .order_by(WorkflowForecast.id.desc())
        .limit(1)
    ).first()


def is_current(seq: int | None, run: Run, graph: Graph | None, deletion_seq: int) -> bool:
    """Whether nothing was reported about the run or its graph since number ``seq``, and nothing
    deleted from the workspace that the forecast may have used as history."""
    if seq is None:
        return False
    return max(run.change_seq, graph.change_seq if graph else 0, deletion_seq) <= seq


def still_refused(median: float | None, seq: int | None, workspace_seq: int) -> bool:
    """A refusal can only turn into an estimate through something new, usually a finished
    task. Until anything at all was reported in the workspace, it stays valid at any age. So an
    abandoned task does not collect a refusal a minute for as long as somebody shows it."""
    return median is None and seq is not None and workspace_seq <= seq


def is_recent(at: datetime, now: datetime, max_age_seconds: float) -> bool:
    """Of two simultaneous requests the later one to be served can have the earlier time, so a
    forecast from slightly after ``now`` is recent as well."""
    return abs((now - at).total_seconds()) <= max_age_seconds


def reusable_forecast(
    session: Session,
    run: Run | None,
    graph: Graph | None,
    quantiles: Sequence[float],
    now: datetime,
    max_age_seconds: float,
) -> WorkflowForecastOut | None:
    """The last stored forecast, if it is young enough and nothing was reported since."""
    if run is None or run.status in _TERMINAL:
        return None
    stored = latest_forecast(session, run)
    if (
        stored is None
        or not is_current(
            stored.state_seq, run, graph, current_deletion_seq(session, run.workspace_id)
        )
        or not (
            is_recent(stored.generated_at, now, max_age_seconds)
            or still_refused(
                stored.remaining_seconds.get("p50"),
                stored.state_seq,
                current_seq(session, run.workspace_id),
            )
        )
        or (stored.simulator_version, stored.predictor_version)
        != (SIMULATOR_VERSION, PREDICTOR_VERSION)
        or not {quantile_name(q) for q in quantiles} <= stored.result["remaining_seconds"].keys()
    ):
        return None
    return WorkflowForecastOut.model_validate(only_quantiles(stored.result, quantiles))


_QUANTILE_FIELDS = frozenset({"predicted_start_at", "predicted_finish_at", "remaining_seconds"})


def only_quantiles(value: Any, quantiles: Sequence[float]) -> Any:
    """A stored result reduced to the quantiles somebody asked for."""
    names = [quantile_name(q) for q in quantiles]

    def reduce(v: Any) -> Any:
        if isinstance(v, list):
            return [reduce(x) for x in v]
        if not isinstance(v, dict):
            return v
        return {
            k: {n: x[n] for n in names if n in x}
            if k in _QUANTILE_FIELDS and isinstance(x, dict)
            else reduce(x)
            for k, x in v.items()
        }

    return reduce(value)


def forecast_workflow(
    session: Session,
    workflow_id: str,
    run: Run | None,
    graph: Graph | None,
    quantiles: Sequence[float],
    now: datetime,
    histories: Histories,
) -> WorkflowForecastOut:
    """Forecast one run of a workflow and store the snapshot.

    A run that has ended, and a workflow without a run, have nothing to forecast or store.
    The snapshot always has every stored quantile, whichever were asked for, so that it can
    answer the next caller and be scored.
    """
    asked, quantiles = quantiles, sorted({*STORED_QUANTILES, *quantiles})
    full = _forecast_workflow(session, workflow_id, run, graph, quantiles, now, histories)
    return WorkflowForecastOut.model_validate(only_quantiles(full.model_dump(), asked))


def _forecast_workflow(
    session: Session,
    workflow_id: str,
    run: Run | None,
    graph: Graph | None,
    quantiles: Sequence[float],
    now: datetime,
    histories: Histories,
) -> WorkflowForecastOut:
    names = [quantile_name(q) for q in quantiles]
    base: dict[str, Any] = {
        "workflow_id": workflow_id,
        "run_id": run.run_id if run else None,
        "status": run.status if run else None,
        "as_of": now,
        "graph_revision": graph.revision if graph else 0,
        "predicted_finish_at": dict.fromkeys(names),
        "remaining_seconds": dict.fromkeys(names),
        "method": WORKFLOW_METHOD,
        "duration_method": METHOD,
        "simulator_version": SIMULATOR_VERSION,
        "predictor_version": PREDICTOR_VERSION,
    }
    if run is None:
        return _refused(base, Problem("unknown", "no_run"))
    plan = build_plan(session, run, graph)
    base |= {
        "tasks": [_task_out(n, None, quantiles) for n in _in_order(plan)],
        "dependencies": describe_edges(plan),
        "omitted_finished_tasks": plan.omitted,
    }
    if run.status in _TERMINAL:
        return _finished(base, f"run_{run.status}", run.finished_at)
    counted = [n for n in plan.nodes.values() if n.counts]
    if plan.has_graph and counted and all(n.task.status == "completed" for n in counted):
        ends = [n.task.finished_at for n in counted if n.task.finished_at is not None]
        return _finished(base, "all_known_tasks_completed", max(ends, default=None))

    p = project(plan, quantiles, now, histories, histories.settings.workflow_simulation_runs)
    if p.simulation is None:
        assert p.refusal is not None
        detail = p.refusal.detail
        base["tasks"] = [_task_out(n, None, quantiles, detail) for n in _in_order(plan)]
        return _refused(base, p.refusal)
    sim = p.simulation
    reason = sim.reason
    if not plan.has_graph or not counted:
        # Without a graph there may be more to come that nobody has mentioned.
        reason = Problem("unknown", "no_graph" if counted else "no_open_tasks")
    seconds = (
        sim.completion.quantiles if reason is None else dict.fromkeys(sim.completion.quantiles)
    )
    previous = latest_forecast(session, run)
    inputs = _inputs(p)
    label = "none" if reason else "limited_history"
    result = WorkflowForecastOut.model_validate(
        base
        | {
            "forecast_id": str(uuid4()),
            "predicted_finish_at": _times(now, seconds, quantiles),
            "remaining_seconds": _named(seconds, quantiles),
            "support": sim.completion.support,
            "reason": reason.reason if reason else None,
            "reason_detail": reason.detail if reason else None,
            "limited_by": _limits(plan, sim.limited_by),
            "tasks": [_task_out(n, p, quantiles) for n in _in_order(plan)],
            "bottlenecks": [
                {
                    **plan.nodes[b.task_id].ref,
                    "criticality": b.criticality,
                    "critical_seconds": b.critical_seconds,
                }
                for b in sim.bottlenecks
            ]
            if plan.has_graph
            else [],
            "critical_path": {
                "tasks": [plan.nodes[t].ref for t in sim.critical_path] if plan.has_graph else [],
                "share": sim.critical_path_share if plan.has_graph else 0.0,
            },
            "simulated_runs": sim.config.runs,
            "seed": sim.config.seed,
            "confidence_label": label,
            "confidence_reason": _confidence(p, reason),
            "assumptions": _assumptions(p),
            **_explain_change(plan, previous, inputs, now, seconds),
        }
    )
    session.add(
        WorkflowForecast(
            forecast_id=result.forecast_id,
            workspace_id=run.workspace_id,
            workflow_id=workflow_id,
            run_id=run.run_id,
            generated_at=now,
            graph_revision=plan.revision,
            previous_forecast_id=previous.forecast_id if previous else None,
            remaining_seconds=_named(seconds, sorted(seconds)),
            reason=result.reason,
            reason_detail=result.reason_detail,
            inputs=inputs,
            result=result.model_dump(mode="json"),
            simulator_version=SIMULATOR_VERSION,
            predictor_version=PREDICTOR_VERSION,
            state_seq=histories.state_seq,
        )
    )
    session.commit()
    return result


def _refused(base: dict[str, Any], problem: Problem) -> WorkflowForecastOut:
    why = "no forecast: " + problem.detail.replace("_", " ")
    return WorkflowForecastOut.model_validate(
        base
        | {
            "reason": problem.reason,
            "reason_detail": problem.detail,
            "confidence_reason": why,
        }
    )


def _finished(base: dict[str, Any], detail: str, at: datetime | None) -> WorkflowForecastOut:
    return WorkflowForecastOut.model_validate(
        base
        | {
            "reason": "finished",
            "reason_detail": detail,
            "actual_finished_at": at,
            "confidence_reason": detail.replace("_", " "),
        }
    )


def _confidence(p: Projection, reason: Problem | None) -> str:
    if reason is not None:
        return "no forecast: " + reason.detail.replace("_", " ")
    sizes = [
        (f.effective_sample_size, p.plan.nodes[i].label)
        for i, f in p.durations.items()
        if f.distribution is not None and p.plan.nodes[i].counts
    ]
    smallest, where = min(sizes, default=(0.0, "none"))
    return (
        "broad uncertainty; accuracy of workflow forecasts has not been measured here; smallest "
        f"effective sample size {smallest:.1f} ({where})"
    )


def _task_out(
    node: Node, p: Projection | None, quantiles: Sequence[float], why: str = "run_finished"
) -> dict[str, Any]:
    task = node.task
    nothing = dict.fromkeys(quantile_name(q) for q in quantiles)
    out: dict[str, Any] = {
        **node.ref,
        "planned": node.planned,
        "target_type": task.task_type,
        "status": task.status,
        "attempt": task.attempt,
        "agent_id": task.agent_id,
        "parent_task_id": task.parent_task_id,
        "resource_pool": node.pool,
        "started_at": task.started_at,
        "finished_at": task.finished_at,
        "counts_towards_completion": node.counts,
        **_origin(task),
        "predicted_start_at": nothing,
        "predicted_finish_at": nothing,
        "remaining_seconds": nothing,
    }
    if task.status in _TERMINAL:
        return (
            out
            | {"reason": "finished", "reason_detail": f"task_{task.status}"}
            | (_delay(p, node) if p else {})
        )
    if node.skipped:
        return out | {"reason": "unknown", "reason_detail": "overtaken_by_a_dependent_task"}
    if p is None or p.simulation is None:
        return out | {"reason": "unknown", "reason_detail": why}
    outcome, f = p.simulation.tasks[node.id], p.durations[node.id]
    finish = p.finish(node.id)
    limits, reason = _limits(p.plan, outcome.limited_by), outcome.reason
    if task.status == "running" and f.distribution is not None:
        # Exact quantiles are shown, so their own limit counts, not that of the samples.
        reason = None
        tail = Problem("insufficient_history", "beyond_supported_history")
        own = [Limit(node.id, tail, 1 - outcome.support)]
        limits = _limits(p.plan, own) if None in finish.values() else []
    return out | {
        "predicted_start_at": _times(p.now, outcome.start, quantiles),
        "predicted_finish_at": _times(p.now, finish, quantiles),
        "remaining_seconds": _named(finish, quantiles),
        "waiting_for": _upstream(p, outcome, quantiles),
        "slot_wait_share": outcome.slot_wait_share,
        "support": outcome.support,
        "reason": reason.reason if reason else None,
        "reason_detail": reason.detail if reason else None,
        "limited_by": limits,
        "effective_sample_size": f.effective_sample_size,
        "cohort_level": f.cohort_level,
        **_delay(p, node),
    }


def _delay(p: Projection, node: Node) -> dict[str, Any]:
    outcome = p.simulation.tasks.get(node.id) if p.simulation else None
    if outcome is None or not p.plan.has_graph:
        return {}
    return {"criticality": outcome.criticality, "critical_seconds": outcome.critical_seconds}


# --- why a forecast changed ----------------------------------------------------------------------


def _inputs(p: Projection) -> dict[str, Any]:
    """Everything but the clock that this forecast was computed from."""
    plan = p.plan
    uses = defaultdict[str | None, int](int)
    for n in plan.nodes.values():
        uses[n.key] += 1

    def name(node: Node) -> str:
        # By key where that is unique, so a declared step keeps its name once it is reported.
        return f"key:{node.key}" if node.key and uses[node.key] == 1 else f"task:{node.id}"

    names = {i: name(n) for i, n in plan.nodes.items()}
    return {
        "graph_revision": plan.revision,
        "capacities": plan.capacities,
        "versions": [SIMULATOR_VERSION, PREDICTOR_VERSION],
        "tasks": {
            names[i]: {
                "ref": n.ref,
                "state": [n.task.status, n.task.attempt],
                "planned": n.planned,
                "skipped": n.skipped,
                "pool": n.pool,
                # Completed and stopped executions this task was compared with.
                "history": [f.n_completed, f.n_stopped] if (f := p.durations.get(i)) else None,
            }
            for i, n in plan.nodes.items()
        },
        "dependencies": sorted(
            [names[e.upstream], names[e.downstream]] for e in plan.edges if e.constrains
        ),
    }


def _explain_change(
    plan: Plan,
    previous: WorkflowForecast | None,
    inputs: dict[str, Any],
    now: datetime,
    seconds: dict[float, float | None],
) -> dict[str, Any]:
    if previous is None:
        return {"changes": [{"kind": "first_forecast", "detail": "no earlier forecast"}]}
    changes, touched = compare_inputs(previous.inputs, inputs)
    before = previous.remaining_seconds.get("p50")
    after = seconds.get(0.5)
    shift = None
    if before is not None and after is not None:
        shift = (now - previous.generated_at).total_seconds() + after - before
    refs = {n: t["ref"] for n, t in inputs["tasks"].items()}
    edges = [(u, d) for u, d in inputs["dependencies"]]
    affected = (touched | descendants(touched, edges)) & refs.keys()
    busy = {inputs["tasks"][n]["pool"] for n in affected} & plan.capacities.keys()
    sharing = {n for n, t in inputs["tasks"].items() if t["pool"] in busy}
    affected |= sharing | (descendants(sharing, edges) & refs.keys())
    still_open = [n for n in sorted(affected) if inputs["tasks"][n]["state"][0] not in _TERMINAL]
    earlier = previous.result
    return {
        "changes": changes,
        "affected_tasks": [refs[n] for n in still_open],
        "previous": {
            "forecast_id": previous.forecast_id,
            "as_of": previous.generated_at,
            "predicted_finish_at": {
                q: None if s is None else previous.generated_at + timedelta(seconds=s)
                for q, s in earlier["remaining_seconds"].items()
            },
        },
        "p50_shift_seconds": shift,
    }


def compare_inputs(
    old: dict[str, Any], new: dict[str, Any]
) -> tuple[list[dict[str, Any]], set[str]]:
    """What changed between two forecasts, and the names of the tasks it happened to."""
    changes: list[dict[str, Any]] = []
    touched: set[str] = set()

    def note(kind: str, detail: str, name: str | None = None) -> None:
        source = new["tasks"] if name in new["tasks"] else old["tasks"]
        ref = source[name]["ref"] if name in source else {}
        changes.append({"kind": kind, "detail": detail, **ref})
        if name is not None:
            touched.add(name)

    before, after = old["tasks"], new["tasks"]
    learned = []
    for name in sorted(after.keys() - before.keys()):
        note("task_added", f"now {after[name]['state'][0]}", name)
    for name in sorted(before.keys() - after.keys()):
        if before[name]["state"][0] in _TERMINAL:
            continue  # finished tasks drop out of long runs without changing anything
        note("task_removed", "no longer part of the forecast", name)
    for name in sorted(before.keys() & after.keys()):
        a, b = before[name], after[name]
        if a["planned"] and not b["planned"]:
            note(
                "task_reported", f"declared step reported for the first time: {b['state'][0]}", name
            )
        elif a["state"] != b["state"]:
            attempts = ""
            if a["state"][1] != b["state"][1]:
                attempts = f" (attempt {a['state'][1]} -> {b['state'][1]})"
            note("task_status", f"{a['state'][0]} -> {b['state'][0]}{attempts}", name)
        elif a["skipped"] != b["skipped"]:
            note("task_overtaken", "a task depending on it began without it", name)
        elif b["history"] is not None and a["history"] != b["history"]:
            learned.append(name)
        if a["pool"] != b["pool"]:
            note("pool_changed", f"{a['pool']} -> {b['pool']}", name)
    old_edges = {tuple(e) for e in old["dependencies"]}
    new_edges = {tuple(e) for e in new["dependencies"]}
    gone = {e for e in old_edges - new_edges if set(e) <= after.keys()}
    for kind, edges in (
        ("dependency_added", new_edges - old_edges),
        ("dependency_removed", gone),
    ):
        for up, down in sorted(edges):
            note(kind, f"{_plain(up)} -> {_plain(down)}", down)
    if old["capacities"] != new["capacities"]:
        for pool in sorted(old["capacities"].keys() | new["capacities"].keys()):
            was, now_is = old["capacities"].get(pool), new["capacities"].get(pool)
            if was != now_is:
                shown = [str(c) if c is not None else "unlimited" for c in (was, now_is)]
                note("capacity_changed", f"{pool}: {shown[0]} -> {shown[1]}")
                touched |= {n for n, t in after.items() if t["pool"] == pool}
    if old["graph_revision"] != new["graph_revision"]:
        note("graph_revised", f"revision {old['graph_revision']} -> {new['graph_revision']}")
    if old["versions"] != new["versions"]:
        note("version_changed", json.dumps([old["versions"], new["versions"]]))
        touched |= after.keys()
    if learned:
        note("history_changed", f"different comparable history for {len(learned)} task(s)")
        touched |= set(learned)
    if not changes:
        note("time_elapsed", "only the clock has moved on")
    return changes, touched


def _plain(name: str) -> str:
    return name.split(":", 1)[1].removeprefix("planned/")
