"""Lists and stored forecasts for people looking at a workspace.

Nothing here computes a forecast except ``refresh_task_forecasts``, which is only reached by POST.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from datetime import datetime
from typing import Any, Final, Literal

from eta_schemas import TERMINAL_STATUSES
from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    func,
    literal,
    select,
    union_all,
)
from sqlalchemy.orm import Session

from eta_api.api_models import (
    BlockerOut,
    CurrentTaskForecast,
    CurrentWorkflowForecast,
    RunForecast,
    RunForecastHistory,
    RunOut,
    StoredTaskForecast,
    TaskFilterValues,
    TaskForecastHistory,
    WorkflowListItem,
)
from eta_api.changes import current_deletion_seq, current_seq
from eta_api.config import Settings
from eta_api.erasure import hold_runs
from eta_api.forecasting import (
    ONE_AT_A_TIME,
    STORED_QUANTILES,
    Histories,
    forecast_task,
    time_at,
)
from eta_api.graphs import Graph, load_graph
from eta_api.models import Prediction, Run, Task, Workflow, WorkflowForecast
from eta_api.workflows import (
    build_plan,
    forecast_workflow,
    is_current,
    is_recent,
    schedule_task,
    still_refused,
    unfinished_upstream,
)

_TERMINAL: Final = tuple(s.value for s in TERMINAL_STATUSES)
_AWAITING: Final = ("pending", "waiting", "blocked", "retrying")
_MOST_FILTER_VALUES: Final = 200

TaskStateFilter = Literal["open", "running", "waiting", "completed", "unsuccessful", "unverified"]

# --- tasks ---------------------------------------------------------------------------------------

#: Run events are stored under a task id of their own (the SDK's ``<run_id>.run``); that is no task.
IS_TASK: Final = Task.status != "unknown"


def state_condition(state: TaskStateFilter) -> ColumnElement[bool]:
    is_open = Task.status.not_in(_TERMINAL)
    seen = Task.end_reason.is_(None)
    return {
        "open": and_(is_open, seen),
        "running": and_(Task.status == "running", seen),
        "waiting": and_(Task.status.in_(_AWAITING), seen),
        "completed": Task.status == "completed",
        "unsuccessful": Task.status.in_(("failed", "cancelled")),
        "unverified": and_(is_open, Task.end_reason.is_not(None)),
    }[state]


def filter_values(session: Session, workspace_id: str) -> TaskFilterValues:
    def values(column: Any) -> list[str]:
        return list(
            session.scalars(
                select(column)
                .where(Task.workspace_id == workspace_id, IS_TASK, column.is_not(None))
                .distinct()
                .order_by(column)
                .limit(_MOST_FILTER_VALUES)
            )
        )

    return TaskFilterValues(
        source_types=values(Task.source_type),
        providers=values(Task.provider),
        model_ids=values(Task.model_id),
        task_types=values(Task.task_type),
    )


class RunsOf:
    """The runs of some tasks and their declared graphs, each read once.

    Read before the tasks' stored forecasts are judged, so that "nothing was reported since" is
    never said too early.
    """

    def __init__(self, session: Session, workspace_id: str, tasks: Iterable[Task]) -> None:
        self._session, self._workspace_id = session, workspace_id
        ids = {t.run_id for t in tasks}
        self.runs = {
            r.run_id: r
            for r in session.scalars(
                select(Run)
                .where(Run.workspace_id == workspace_id, Run.run_id.in_(ids))
                .execution_options(populate_existing=True)
            )
        }
        self._deletion_seq = current_deletion_seq(session, workspace_id)
        self._graphs: dict[str, Graph | None] = {}

    def graph(self, run: Run) -> Graph | None:
        name = run.workflow_id
        if name is None:
            return None
        if name not in self._graphs:
            self._graphs[name] = load_graph(self._session, self._workspace_id, name)
        return self._graphs[name]

    def knows(self, task: Task, seq: int | None) -> bool:
        """Whether a forecast made at change number ``seq`` knew everything that matters now."""
        run = self.runs.get(task.run_id)
        if seq is None or run is None:  # no run: deleted a moment ago
            return False
        if task.status == "running":  # depends on nothing but itself, and history
            return max(task.change_seq, self._deletion_seq) <= seq
        return is_current(seq, run, self.graph(run), self._deletion_seq)


def _can_be_forecast(task: Task) -> bool:
    return task.status not in (*_TERMINAL, "unknown") and task.end_reason is None


def blockers(session: Session, tasks: Sequence[Task], runs: RunsOf) -> dict[str, list[BlockerOut]]:
    """Per task that is not running, the unfinished tasks it depends on."""
    held: dict[str, list[Task]] = defaultdict(list)
    for task in tasks:
        if task.status in _AWAITING:
            held[task.run_id].append(task)
    out: dict[str, list[BlockerOut]] = {}
    for run_id, members in held.items():
        run = runs.runs.get(run_id)
        if run is None:  # deleted a moment ago
            continue
        plan = build_plan(session, run, runs.graph(run))
        for task in members:
            out[task.task_id] = [
                BlockerOut.model_validate(b) for b in unfinished_upstream(plan, task.task_id)
            ]
    return out


def workflow_names(session: Session, workspace_id: str, tasks: Iterable[Task]) -> dict[str, str]:
    ids = {t.workflow_id for t in tasks if t.workflow_id is not None}
    rows = session.execute(
        select(Workflow.workflow_id, Workflow.name).where(
            Workflow.workspace_id == workspace_id, Workflow.workflow_id.in_(ids)
        )
    )
    return {workflow_id: name for workflow_id, name in rows}


# --- stored forecasts of tasks -------------------------------------------------------------------


def _from_prediction(p: Prediction) -> dict[str, Any]:
    def times(seconds: dict[str, float | None]) -> dict[str, datetime | None]:
        return {name: time_at(p.generated_at, s) for name, s in seconds.items()}

    return {
        "forecast_id": p.prediction_id,
        "basis": "task",
        "as_of": p.generated_at,
        "attempt": p.attempt,
        "status": p.status,
        "predicted_start_at": times(p.start_seconds or dict.fromkeys(p.remaining_seconds)),
        "predicted_finish_at": times(p.remaining_seconds),
        "remaining_seconds": p.remaining_seconds,
        "active_remaining_seconds": p.active_remaining_seconds,
        "elapsed_active_seconds": p.elapsed_active_seconds,
        "waiting_for": p.waiting_for or [],
        "limited_by": p.limited_by or [],
        "reason": p.reason,
        "reason_detail": p.reason_detail,
        "confidence_label": p.confidence_label,
        "confidence_reason": p.confidence_reason,
        "assumptions": p.assumptions or [],
        "effective_sample_size": p.effective_sample_size,
        "cohort_level": p.cohort["level"],
        "cohort": p.cohort,
        "method": p.method,
        "predictor_version": p.predictor_version,
    }


def _entry_of(tasks: list[dict[str, Any]], task: Task) -> dict[str, Any] | None:
    """The task in a stored workflow forecast; before it was reported, its declared step."""
    step = None
    for entry in tasks:
        if entry["task_id"] == task.task_id:
            return entry
        if entry["planned"] and task.task_key is not None and entry["task_key"] == task.task_key:
            step = entry
    return step


def _from_workflow(row: Any, entry: dict[str, Any]) -> dict[str, Any]:
    known = entry["remaining_seconds"].get("p50") is not None
    return {
        "forecast_id": row.forecast_id,
        "basis": "workflow",
        "as_of": row.generated_at,
        **{
            name: entry[name]
            for name in (
                "attempt",
                "status",
                "predicted_start_at",
                "predicted_finish_at",
                "remaining_seconds",
                "waiting_for",
                "limited_by",
                "reason",
                "reason_detail",
                "effective_sample_size",
                "cohort_level",
            )
        },
        # Accuracy of these is not measured per task, so they never claim more.
        "confidence_label": "limited_history" if known else "none",
        "method": row.method,
        "predictor_version": row.predictor_version,
    }


#: Reading only what is needed of a result, which also holds the dependencies and more.
_RESULT_TASKS: Final = (
    WorkflowForecast.id,
    WorkflowForecast.forecast_id,
    WorkflowForecast.run_id,
    WorkflowForecast.generated_at,
    WorkflowForecast.state_seq,
    WorkflowForecast.predictor_version,
    WorkflowForecast.result["method"].as_string().label("method"),
    WorkflowForecast.result["tasks"].as_json().label("tasks"),
)


def latest_task_forecasts(
    session: Session, workspace_id: str, tasks: Sequence[Task], runs: RunsOf
) -> dict[str, CurrentTaskForecast]:
    found = _latest_with_seq(session, workspace_id, tasks, runs)
    return {task_id: forecast for task_id, (forecast, _) in found.items()}


def _latest_with_seq(
    session: Session, workspace_id: str, tasks: Sequence[Task], runs: RunsOf
) -> dict[str, tuple[CurrentTaskForecast, int | None]]:
    """The newest stored forecast of each open task, made for itself or for its whole run."""
    wanted = {t.task_id: t for t in tasks if _can_be_forecast(t)}
    if not wanted:
        return {}
    found: dict[str, tuple[datetime, int | None, dict[str, Any]]] = {}
    newest = (
        select(Prediction.task_id, func.max(Prediction.generated_at).label("at"))
        .where(Prediction.workspace_id == workspace_id, Prediction.task_id.in_(wanted))
        .group_by(Prediction.task_id)
        .subquery()
    )
    for p in session.scalars(
        select(Prediction)
        .join(
            newest,
            (Prediction.task_id == newest.c.task_id) & (Prediction.generated_at == newest.c.at),
        )
        .where(Prediction.workspace_id == workspace_id)
    ):
        found[p.task_id] = (p.generated_at, p.state_seq, _from_prediction(p))
    last = (
        select(func.max(WorkflowForecast.id))
        .where(
            WorkflowForecast.workspace_id == workspace_id,
            WorkflowForecast.run_id.in_({t.run_id for t in wanted.values()}),
        )
        .group_by(WorkflowForecast.run_id)
    )
    of_runs = {
        row.run_id: row
        for row in session.execute(select(*_RESULT_TASKS).where(WorkflowForecast.id.in_(last)))
    }
    for task in wanted.values():
        row = of_runs.get(task.run_id)
        if row is None or (task.task_id in found and found[task.task_id][0] >= row.generated_at):
            continue
        if (entry := _entry_of(row.tasks, task)) is not None:
            found[task.task_id] = (row.generated_at, row.state_seq, _from_workflow(row, entry))
    return {
        task_id: (
            CurrentTaskForecast.model_validate(
                fields | {"up_to_date": runs.knows(wanted[task_id], seq)}
            ),
            seq,
        )
        for task_id, (_, seq, fields) in found.items()
    }


def refresh_task_forecasts(
    session: Session,
    workspace_id: str,
    task_ids: Collection[str],
    max_age_seconds: float,
    now: datetime,
    settings: Settings,
) -> tuple[dict[str, CurrentTaskForecast], int]:
    """Make sure that every open task among ``task_ids`` has a recent stored forecast.

    One is recent if it is at most ``max_age_seconds`` old and nothing was reported since that
    could change it. So however many clients watch the same tasks, there is one computation per
    change and one per ``max_age_seconds``, not one per client.

    A task that is waiting in a run of a workflow gets its times from a forecast of that whole
    run, which serves all others of the run as well.
    """

    Loaded = tuple[list[Task], RunsOf, dict[str, CurrentTaskForecast], list[Task]]

    def load() -> Loaded:
        workspace_seq = current_seq(session, workspace_id)
        tasks = list(
            session.scalars(
                select(Task)
                .where(Task.workspace_id == workspace_id, Task.task_id.in_(task_ids))
                .order_by(Task.task_id)
                .execution_options(populate_existing=True)
            )
        )
        runs = RunsOf(session, workspace_id, tasks)
        stored = _latest_with_seq(session, workspace_id, tasks, runs)

        def usable(task: Task) -> bool:
            f, seq = stored.get(task.task_id, (None, None))
            if f is None or not f.up_to_date:
                return False
            return is_recent(f.as_of, now, max_age_seconds) or still_refused(
                f.remaining_seconds.get("p50"), seq, workspace_seq
            )

        missing = [t for t in tasks if _can_be_forecast(t) and not usable(t)]
        missing.sort(key=lambda t: (t.run_id, t.task_id))  # the order in which runs are held
        return tasks, runs, {i: f for i, (f, _) in stored.items()}, missing

    _, _, stored, missing = load()
    # Nothing is held while waiting for the turn: the pool has few connections.
    session.rollback()
    if not missing:
        return stored, 0
    computed = 0
    with ONE_AT_A_TIME:
        histories = Histories(session, workspace_id, now, settings)
        tasks, runs, stored, missing = load()
        if not missing:
            return stored, 0
        whole_runs: set[str] = set()
        for task in missing:
            run = runs.runs.get(task.run_id)
            if run is None or not hold_runs(session, workspace_id, [task.run_id]):
                continue  # deleted a moment ago
            if task.status != "running" and run.workflow_id is not None:
                if run.run_id not in whole_runs and run.status not in _TERMINAL:
                    whole_runs.add(run.run_id)
                    result = forecast_workflow(
                        session,
                        run.workflow_id,
                        run,
                        runs.graph(run),
                        STORED_QUANTILES,
                        now,
                        histories,
                    )
                    computed += result.forecast_id is not None
                continue
            schedule = schedule_task(session, task, STORED_QUANTILES, now, histories)
            forecast_task(session, task, STORED_QUANTILES, now, histories, schedule)
            computed += 1
        session.commit()
        return latest_task_forecasts(session, workspace_id, tasks, runs), computed


# --- forecasts over time -------------------------------------------------------------------------


def _choose(ids: list[Any], limit: int, offset: int, spread: bool) -> list[Any]:
    """A page, or ``limit`` items evenly spread over all of them including both ends."""
    if not spread:
        return ids[offset : offset + limit]
    if len(ids) <= limit:
        return ids
    if limit == 1:
        return ids[-1:]
    step = (len(ids) - 1) / (limit - 1)
    return [ids[round(i * step)] for i in range(limit)]


def task_forecast_history(
    session: Session, task: Task, limit: int, offset: int, spread: bool
) -> TaskForecastHistory:
    ended = task.finished_at if task.status in _TERMINAL else None

    def while_open(at: Any) -> list[ColumnElement[bool]]:
        return [] if ended is None else [at <= ended]

    index = union_all(
        select(
            literal("task").label("basis"),
            Prediction.prediction_id.label("id"),
            Prediction.generated_at.label("at"),
        ).where(
            Prediction.workspace_id == task.workspace_id,
            Prediction.task_id == task.task_id,
            *while_open(Prediction.generated_at),
        ),
        select(
            literal("workflow"),
            WorkflowForecast.forecast_id,
            WorkflowForecast.generated_at,
        ).where(
            WorkflowForecast.workspace_id == task.workspace_id,
            WorkflowForecast.run_id == task.run_id,
            *while_open(WorkflowForecast.generated_at),
        ),
    ).subquery()
    entries = [
        (basis, ident)
        for basis, ident in session.execute(
            select(index.c.basis, index.c.id).order_by(index.c.at, index.c.id)
        )
    ]
    chosen = _choose(entries, limit, offset, spread)
    own = {i for basis, i in chosen if basis == "task"}
    whole = {i for basis, i in chosen if basis == "workflow"}
    found: dict[str, dict[str, Any]] = {}
    for p in session.scalars(select(Prediction).where(Prediction.prediction_id.in_(own))):
        found[p.prediction_id] = _from_prediction(p)
    for row in session.execute(
        select(*_RESULT_TASKS).where(WorkflowForecast.forecast_id.in_(whole))
    ):
        if (entry := _entry_of(row.tasks, task)) is not None:
            found[row.forecast_id] = _from_workflow(row, entry)
    return TaskForecastHistory(
        items=[StoredTaskForecast.model_validate(found[i]) for _, i in chosen if i in found],
        total=len(entries),
        status=task.status,
        attempt=task.attempt,
        actual_finished_at=ended,
    )


def _summary(row: Any) -> dict[str, Any]:
    return {
        "forecast_id": row.forecast_id,
        "run_id": row.run_id,
        "as_of": row.generated_at,
        "graph_revision": row.graph_revision,
        "remaining_seconds": row.remaining_seconds,
        "predicted_finish_at": {
            name: time_at(row.generated_at, s) for name, s in row.remaining_seconds.items()
        },
        "reason": row.reason,
        "reason_detail": row.reason_detail,
    }


def run_forecast_history(
    session: Session, run: Run, limit: int, offset: int, spread: bool
) -> RunForecastHistory:
    ids = list(
        session.scalars(
            select(WorkflowForecast.id)
            .where(
                WorkflowForecast.workspace_id == run.workspace_id,
                WorkflowForecast.run_id == run.run_id,
            )
            .order_by(WorkflowForecast.id)
        )
    )
    f = WorkflowForecast
    rows = session.execute(
        select(
            f.forecast_id,
            f.run_id,
            f.generated_at,
            f.graph_revision,
            f.remaining_seconds,
            f.reason,
            f.reason_detail,
            f.result["changes"].as_json().label("changes"),
            f.result["p50_shift_seconds"].as_json().label("shift"),
        )
        .where(f.id.in_(_choose(ids, limit, offset, spread)))
        .order_by(f.id)
    )
    return RunForecastHistory(
        items=[
            RunForecast.model_validate(
                _summary(r) | {"changes": r.changes, "p50_shift_seconds": r.shift}
            )
            for r in rows
        ],
        total=len(ids),
        status=run.status,
        actual_finished_at=run.finished_at if run.status in _TERMINAL else None,
    )


# --- workflows -----------------------------------------------------------------------------------


def list_workflows(
    session: Session, workspace_id: str, limit: int, offset: int
) -> tuple[list[WorkflowListItem], int]:
    """Declared workflows and those only seen in events, most recently active first."""
    known = union_all(
        select(Run.workflow_id.label("workflow_id"), Run.last_event_at.label("at")).where(
            Run.workspace_id == workspace_id, Run.workflow_id.is_not(None)
        ),
        select(Workflow.workflow_id, Workflow.updated_at).where(
            Workflow.workspace_id == workspace_id
        ),
    ).subquery()
    by_id = select(known.c.workflow_id, func.max(known.c.at).label("at")).group_by(
        known.c.workflow_id
    )
    total = session.scalar(select(func.count()).select_from(by_id.subquery())) or 0
    ordered = by_id.order_by(func.max(known.c.at).desc(), known.c.workflow_id)
    ids = [row.workflow_id for row in session.execute(ordered.limit(limit).offset(offset))]

    declared = {
        w.workflow_id: w
        for w in session.scalars(
            select(Workflow).where(
                Workflow.workspace_id == workspace_id, Workflow.workflow_id.in_(ids)
            )
        )
    }
    here = (Run.workspace_id == workspace_id, Run.workflow_id.in_(ids))
    still_open = case((Run.status.not_in(_TERMINAL), 1), else_=0)
    counts = {
        row.workflow_id: row
        for row in session.execute(
            select(
                Run.workflow_id,
                func.count().label("runs"),
                func.sum(still_open).label("open"),
                func.max(Run.last_event_at).label("last"),
            )
            .where(*here)
            .group_by(Run.workflow_id)
        )
    }
    # The same choice as ``find_run``.
    began = func.coalesce(Run.started_at, Run.last_event_at)
    ranked = (
        select(
            Run.run_id,
            func.row_number()
            .over(partition_by=Run.workflow_id, order_by=(began.desc(), Run.run_id.desc()))
            .label("place"),
        )
        .where(*here)
        .subquery()
    )
    latest = {
        r.workflow_id: r
        for r in session.scalars(
            select(Run).where(
                Run.workspace_id == workspace_id,
                Run.run_id.in_(select(ranked.c.run_id).where(ranked.c.place == 1)),
            )
        )
    }
    open_ids = [r.run_id for r in latest.values() if r.status not in _TERMINAL]
    deletion_seq = current_deletion_seq(session, workspace_id)
    f = WorkflowForecast
    newest = (
        select(func.max(f.id))
        .where(f.workspace_id == workspace_id, f.run_id.in_(open_ids))
        .group_by(f.run_id)
    )
    forecasts = {
        row.run_id: row
        for row in session.execute(
            select(
                f.forecast_id,
                f.run_id,
                f.generated_at,
                f.graph_revision,
                f.remaining_seconds,
                f.reason,
                f.reason_detail,
                f.state_seq,
            ).where(f.id.in_(newest))
        )
    }

    def item(workflow_id: str) -> WorkflowListItem:
        workflow, count = declared.get(workflow_id), counts.get(workflow_id)
        run = latest.get(workflow_id)
        row = forecasts.get(run.run_id) if run is not None else None
        current = None
        if row is not None and run is not None:
            seq = max(run.change_seq, workflow.change_seq if workflow else 0, deletion_seq)
            known_since = row.state_seq is not None and seq <= row.state_seq
            current = CurrentWorkflowForecast.model_validate(
                _summary(row) | {"up_to_date": known_since}
            )
        return WorkflowListItem(
            workflow_id=workflow_id,
            name=workflow.name if workflow else None,
            revision=workflow.revision if workflow else 0,
            runs=count.runs if count else 0,
            open_runs=count.open if count else 0,
            last_event_at=count.last if count else None,
            latest_run=RunOut.model_validate(run) if run else None,
            forecast=current,
        )

    return [item(i) for i in ids], total
