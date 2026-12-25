"""Turns stored workspace tasks into forecasts, immutable snapshots and calibration.

Only the authenticated workspace's own ``tasks`` rows are read here. Imported public datasets
live in ``dataset_records`` and never reach a live forecast.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from threading import Lock
from typing import Any, Final, Literal, cast
from uuid import uuid4

from eta_evaluation import forecast_metrics
from eta_predictor import (
    Forecast,
    History,
    Observation,
    Outcome,
    PredictorConfig,
    TaskContext,
    forecast,
)
from eta_schemas import TERMINAL_STATUSES
from fastapi.encoders import jsonable_encoder as jsonable
from sqlalchemy import select
from sqlalchemy.orm import Session

from eta_api.changes import current_seq
from eta_api.config import Settings
from eta_api.models import Prediction, Run, Task, WorkflowForecast

#: Always computed and stored, whatever the caller asks for, so calibration can score them.
STORED_QUANTILES: Final = (0.1, 0.2, 0.5, 0.8, 0.9)
HISTORY_SCOPE: Final = "workspace"
CONFIG: Final = PredictorConfig()
#: Forecasts are CPU-bound, so threads gain nothing from overlapping. On SQLite they lose a lot:
#: it hands over the interpreter lock on every row, and eight overlapping forecasts took about
#: six times longer than eight in a row.
ONE_AT_A_TIME: Final = Lock()

#: Evidence needed before a forecast is labelled better than "limited history".
_MEDIUM_MIN_SCORED = 30
_MEDIUM_MIN_N_EFF = 20.0
_MEDIUM_P80_COVERAGE = (0.7, 0.9)
_SPECIFIC_LEVELS = frozenset({"same_group", "exact_model", "provider_task"})
#: Most recent forecasts read for calibration.
CALIBRATION_LIMIT = 20_000
#: Recent forecasts consulted for the confidence label of a new one.
_CONFIDENCE_LIMIT = 500

#: Said out loud whenever the most relevant history was missing.
FALLBACK_NOTES: Final = {
    "nearest_model": "too little history for this model; based on other models with a similar "
    "measured workload",
    "target_type": "too little closely matching history; based on tasks of the same type, "
    "including other task categories and models",
}

_TERMINAL = frozenset(s.value for s in TERMINAL_STATUSES)
Selection = Literal["first", "last", "all"]


def quantile_name(q: float) -> str:
    return f"p{100 * q:g}"


# --- tasks -> predictor inputs -------------------------------------------------------------------


@dataclass(frozen=True)
class Timing:
    """Time spent in the current attempt as of the forecast."""

    active: float | None
    waiting: float
    blocked: float
    clock_ahead: bool = False


def timing_at(task: Task, now: datetime) -> Timing:
    if task.end_reason is not None and task.last_event_at is not None:
        now = min(now, task.last_event_at)  # it was last seen then, and may have ended since
    active, waiting, blocked = (
        task.active_seconds,
        task.waiting_seconds or 0.0,
        task.blocked_seconds or 0.0,
    )
    since = task.active_since or task.idle_since
    open_seconds = 0.0 if since is None else (now - since).total_seconds()
    ahead, open_seconds = open_seconds < 0, max(open_seconds, 0.0)
    if task.active_since is not None and active is not None:
        active += open_seconds
    elif task.idle_since is not None and task.status == "waiting":
        waiting += open_seconds
    elif task.idle_since is not None:
        blocked += open_seconds
    return Timing(active, waiting, blocked, ahead)


def describe(task: Task) -> dict[str, Any]:
    """Predictor features of a task; only values known when its attempt started."""
    features = dict(task.start_features or {})
    tool = features.pop("tool_name", None)
    category = task.task_category
    categorical = {"attempt": "first" if task.attempt == 1 else "retry"}
    if task.task_type == "tool_call" and category is None:
        category = tool  # the tool is the kind of work a tool call does
    elif tool is not None:
        categorical["tool_name"] = tool
    if task.source_name is not None:
        categorical["source_name"] = task.source_name
    if (bucket := features.pop("complexity_bucket", None)) is not None:
        categorical["complexity_bucket"] = bucket
    if task.workflow_id is not None:
        # Work of one workflow (for a coding agent: one project) is alike, whichever run it was in.
        categorical["workflow"] = task.workflow_id
    return {
        "stratum": task.source_type,
        "task_category": category,
        "provider": task.provider,
        "model_id": task.model_id,
        "numeric": features,
        "categorical": categorical,
        # Tasks of one run share a machine, a project and a moment: its own earlier tasks are the
        # closest history there is.
        "group": task.run_id,
    }


def _observation(task: Task, now: datetime, stale_after: float) -> Observation | None:
    """A task as history. Only a verified completion is a duration."""
    if task.task_type is None or task.started_at is None:
        return None
    if task.status in _TERMINAL:
        seconds, known_at = task.active_seconds, task.finished_at
        outcome: Outcome = "completed" if task.status == "completed" else "stopped"
    else:
        last = task.last_event_at or task.started_at
        silent = (now - last).total_seconds() > stale_after
        seconds, known_at = timing_at(task, last if silent else now).active, now
        outcome = "open"
    if seconds is None or known_at is None:
        return None
    return Observation(
        observation_id=task.task_id,
        target_type=task.task_type,
        duration_seconds=seconds,
        outcome=outcome,
        available_at=known_at,
        **describe(task),
    )


#: Everything ``_observation`` looks at. Reading plain rows takes a fraction of the time of loading
#: whole ``Task`` objects, and this is most of the work of a forecast.
_HISTORY_COLUMNS: Final = tuple(
    getattr(Task, name)
    for name in (
        "task_id",
        "run_id",
        "workflow_id",
        "task_type",
        "status",
        "attempt",
        "started_at",
        "finished_at",
        "last_event_at",
        "active_seconds",
        "waiting_seconds",
        "blocked_seconds",
        "active_since",
        "idle_since",
        "end_reason",
        "start_features",
        "source_type",
        "source_name",
        "task_category",
        "provider",
        "model_id",
    )
)


class Histories:
    """The workspace's own past tasks as of one moment, one ``History`` per target type.

    Forecasting a workflow asks for the same types again and again; each is read once.
    """

    def __init__(
        self, session: Session, workspace_id: str, now: datetime, settings: Settings
    ) -> None:
        self._session, self._workspace_id = session, workspace_id
        self._now, self.settings = now, settings
        #: The workspace's change number before anything was read. Create this object first: then
        #: everything read afterwards includes every change up to this number.
        self.state_seq = current_seq(session, workspace_id)
        self._loaded: dict[str | None, History] = {None: History([])}
        #: How earlier forecasts held up, per kind of forecast (see ``_confidence``).
        self.p80_scores: dict[tuple[str | None, str | None, bool], dict[str, Any] | None] = {}

    def of(self, task_type: str | None) -> History:
        if task_type not in self._loaded:
            self._loaded[task_type] = self._load(task_type)
        return self._loaded[task_type]

    def _load(self, task_type: str | None) -> History:
        """Most recent started tasks of the type."""
        rows = self._session.execute(
            select(*_HISTORY_COLUMNS)
            .where(
                Task.workspace_id == self._workspace_id,
                Task.task_type == task_type,
                Task.started_at.is_not(None),
            )
            .order_by(Task.last_event_at.desc(), Task.task_id)
            .limit(self.settings.forecast_history_limit)
        )
        # A row has the attributes of a task under the same names.
        tasks = (cast(Task, row) for row in rows)
        found = (_observation(t, self._now, self.settings.stale_task_seconds) for t in tasks)
        return History(o for o in found if o is not None)


# --- forecast ------------------------------------------------------------------------------------


def time_at(now: datetime, seconds: float | None) -> datetime | None:
    if seconds is None:
        return None
    try:
        return now + timedelta(seconds=seconds)
    except OverflowError:
        return None


def _p80_score(session: Session, task: Task, histories: Histories) -> dict[str, Any] | None:
    running = task.status == "running"
    kind = (task.task_type, task.source_type, running)
    if kind not in histories.p80_scores:
        rows, _ = _read_predictions(
            session, task.workspace_id, task.task_type, task.source_type, _CONFIDENCE_LIMIT
        )
        pairs, _ = _score((r for r in rows if (r[0].status == "running") == running), "first")
        metrics = forecast_metrics((actual, _quantiles(p)) for p, actual in pairs)
        histories.p80_scores[kind] = metrics["quantiles"].get("p80") if metrics else None
    return histories.p80_scores[kind]


def _confidence(
    session: Session,
    task: Task,
    f: Forecast,
    reason: str | None,
    detail: str | None,
    histories: Histories,
) -> tuple[str, str]:
    """Judged by how earlier forecasts of the same kind turned out: a forecast of a task that
    still has to start also depends on its workflow, so the two kinds are not mixed."""
    if f.distribution is None or reason in ("blocked", "insufficient_history"):
        return "none", "no forecast: " + (detail or f.detail or "unknown").replace("_", " ")
    size = (
        f"{f.n_completed} comparable completed tasks from {f.n_groups} "
        f"{'run' if f.n_groups == 1 else 'runs'} "
        f"(effective sample size {f.effective_sample_size:.1f}, cohort {f.cohort_level})"
    )
    p80 = _p80_score(session, task, histories)
    if p80 is None or p80["n"] < _MEDIUM_MIN_SCORED:
        return "limited_history", f"broad uncertainty; {size}; accuracy not yet measured here"
    measured = f"P80 held for {p80['coverage']:.0%} of {p80['n']} finished forecasts"
    low, high = _MEDIUM_P80_COVERAGE
    if (
        low <= p80["coverage"] <= high
        and f.effective_sample_size >= _MEDIUM_MIN_N_EFF
        and f.cohort_level in _SPECIFIC_LEVELS
    ):
        return "medium", f"{size}; {measured}"
    return "limited_history", f"broad uncertainty; {size}; {measured}"


def has_not_started(task: Task) -> bool:
    return task.started_at is None and task.status != "running"


def predict(task: Task, histories: Histories, now: datetime) -> Forecast:
    """Remaining active time of the task's current attempt."""
    if task.end_reason is not None:
        # It may have ended already; there is no remaining time to speak of.
        return Forecast(None, "unknown", "end_not_observed", None, (), 0.0, 0, 0, 0)
    context = TaskContext(
        target_type=task.task_type,
        as_of=now,
        elapsed_active_seconds=0.0 if has_not_started(task) else timing_at(task, now).active,
        exclude_id=task.task_id,
        **describe(task),
    )
    return forecast(context, histories.of(task.task_type), CONFIG)


@dataclass(frozen=True)
class Schedule:
    """When a task that is not running will start and finish, according to its workflow graph.

    ``start`` and ``finish`` are seconds from now per quantile.
    """

    start: dict[float, float | None]
    finish: dict[float, float | None]
    reason: str | None
    detail: str | None
    waiting_for: list[dict[str, Any]]
    limited_by: list[dict[str, Any]]
    assumptions: list[str]


def forecast_task(
    session: Session,
    task: Task,
    quantiles: Sequence[float],
    now: datetime,
    histories: Histories,
    schedule: Schedule | None = None,
) -> dict[str, Any]:
    """Forecast one task and add the snapshot to the session; the caller commits. Returns the
    response fields.

    ``schedule`` supplies start and finish times of a task that is not running.
    """
    timing = timing_at(task, now)
    names = [quantile_name(q) for q in quantiles]
    empty: dict[str, float | None] = dict.fromkeys(names)
    out: dict[str, Any] = {
        "target_id": task.task_id,
        "target_type": task.task_type,
        "as_of": now,
        "status": task.status,
        "attempt": task.attempt,
        "predicted_start_at": empty,
        "elapsed_active_seconds": timing.active,
        "waiting_seconds": timing.waiting,
        "blocked_seconds": timing.blocked,
        "actual_finished_at": task.finished_at if task.status in _TERMINAL else None,
        "source_type": task.source_type,
        "history_scope": HISTORY_SCOPE,
        "waiting_for": [],
        "limited_by": [],
    }
    if task.status in _TERMINAL:
        finished = Forecast(None, None, None, None, (), 0.0, 0, 0, 0)
        return out | {
            "predicted_finish_at": empty,
            "remaining_seconds": empty,
            "active_remaining_seconds": empty,
            "reason": "finished",
            "reason_detail": f"task_{task.status}",
            "method": finished.method,
            "predictor_version": finished.predictor_version,
            "effective_sample_size": 0.0,
            "cohort": _cohort(finished),
            "confidence_label": "none",
            "confidence_reason": f"task already {task.status}",
            "assumptions": [],
            "prediction_id": None,
        }

    not_started = has_not_started(task)
    description = describe(task)
    f = predict(task, histories, now)
    wanted = sorted({*STORED_QUANTILES, *quantiles})
    active = {quantile_name(q): v for q, v in f.remaining(wanted).items()}

    reason: str | None = f.reason
    detail = f.detail
    assumptions = ["time to completion if this attempt completes successfully"]
    if schedule is not None:
        reason, detail = schedule.reason, schedule.detail
        assumptions = list(schedule.assumptions)
    elif f.distribution is not None and task.status != "running":
        reason, detail = "unknown", _not_running(task.status, not_started)
        assumptions.append("active time only; when execution (re)starts is not predicted")
    elif f.distribution is not None:
        assumptions.append("no further waiting or blocked time")
    if f.cohort_level in FALLBACK_NOTES:
        assumptions.append(FALLBACK_NOTES[f.cohort_level])
    if timing.clock_ahead:
        assumptions.append("the client clock is ahead of the server; elapsed time counted as zero")
    start: dict[str, float | None] = dict.fromkeys(active)
    if schedule is not None:
        start = {quantile_name(q): schedule.start.get(q) for q in wanted}
        remaining = {quantile_name(q): schedule.finish.get(q) for q in wanted}
        out |= {"waiting_for": schedule.waiting_for, "limited_by": schedule.limited_by}
    else:
        remaining = active if reason is None else dict.fromkeys(active)
    label, why = _confidence(session, task, f, reason, detail, histories)

    assumptions += f.notes

    snapshot = Prediction(
        prediction_id=str(uuid4()),
        workspace_id=task.workspace_id,
        task_id=task.task_id,
        attempt=task.attempt,
        generated_at=now,
        target_type=task.task_type,
        status=task.status,
        source_type=task.source_type,
        task_category=description["task_category"],
        provider=task.provider,
        model_id=task.model_id,
        elapsed_active_seconds=0.0 if not_started else timing.active,
        waiting_seconds=timing.waiting,
        blocked_seconds=timing.blocked,
        remaining_seconds=remaining,
        start_seconds=start if schedule is not None else None,
        waiting_for=jsonable(schedule.waiting_for) if schedule is not None else None,
        active_remaining_seconds=active,
        reason=reason,
        reason_detail=detail,
        limited_by=jsonable(schedule.limited_by) if schedule is not None else None,
        confidence_label=label,
        confidence_reason=why,
        assumptions=assumptions,
        effective_sample_size=f.effective_sample_size,
        cohort=_cohort(f),
        features={"numeric": description["numeric"], "categorical": description["categorical"]},
        config=asdict(CONFIG),
        history_scope=HISTORY_SCOPE,
        method=f.method,
        predictor_version=f.predictor_version,
        state_seq=histories.state_seq,
    )
    session.add(snapshot)
    return out | {
        "predicted_start_at": {n: time_at(now, start[n]) for n in names},
        "predicted_finish_at": {n: time_at(now, remaining[n]) for n in names},
        "remaining_seconds": {n: remaining[n] for n in names},
        "active_remaining_seconds": {n: active[n] for n in names},
        "reason": reason,
        "reason_detail": detail,
        "method": f.method,
        "predictor_version": f.predictor_version,
        "effective_sample_size": f.effective_sample_size,
        "cohort": snapshot.cohort,
        "confidence_label": label,
        "confidence_reason": why,
        "assumptions": assumptions,
        "prediction_id": snapshot.prediction_id,
    }


def _not_running(status: str, not_started: bool) -> str:
    if not_started:
        return "start_time_unknown"
    return "blocked_time_unknown" if status == "blocked" else "waiting_time_unknown"


def _cohort(f: Forecast) -> dict[str, Any]:
    return {
        "level": f.cohort_level,
        "n_completed": f.n_completed,
        "n_stopped": f.n_stopped,
        "n_unfinished": f.n_unfinished,
        "n_groups": f.n_groups,
        "levels": [asdict(e) for e in f.levels],
        "nearest_models": list(f.nearest_models),
    }


# --- calibration ---------------------------------------------------------------------------------

_Row = tuple[Prediction, Task]
#: ``status`` is the task's status when the forecast was made.
WORKFLOW: Final = "workflow"
_SEGMENTS = ("source_type", "task_category", "provider", "model_id", "status")


def _quantiles(p: Prediction) -> dict[float, float | None]:
    return {q: p.remaining_seconds.get(quantile_name(q)) for q in STORED_QUANTILES}


def _read_predictions(
    session: Session,
    workspace_id: str,
    target_type: str | None,
    source_type: str | None,
    limit: int = CALIBRATION_LIMIT,
) -> tuple[list[_Row], bool]:
    """Stored forecasts joined with the task's current state, oldest first."""
    query = (
        select(Prediction, Task)
        .join(
            Task,
            (Task.workspace_id == Prediction.workspace_id) & (Task.task_id == Prediction.task_id),
        )
        .where(Prediction.workspace_id == workspace_id)
        .order_by(Prediction.generated_at.desc(), Prediction.prediction_id)
        .limit(limit + 1)
    )
    if target_type is not None:
        query = query.where(Prediction.target_type == target_type)
    if source_type is not None:
        query = query.where(Prediction.source_type == source_type)
    rows = [(p, t) for p, t in session.execute(query)]
    return rows[:limit][::-1], len(rows) > limit


def _score(
    rows: Iterable[_Row], selection: Selection
) -> tuple[list[tuple[Prediction, float]], dict[str, int]]:
    """Forecasts with an estimate, paired with the realised remaining seconds."""
    chosen: dict[Any, _Row] = {}
    for i, (p, t) in enumerate(rows):
        if p.remaining_seconds.get("p50") is None:
            continue
        key = i if selection == "all" else (p.task_id, p.attempt)
        if selection == "first" and key in chosen:
            continue
        chosen[key] = (p, t)
    excluded = dict.fromkeys(
        ("still_open", "not_successful", "superseded_by_retry", "generated_after_finish"), 0
    )
    pairs = []
    for p, t in chosen.values():
        if t.attempt != p.attempt:
            excluded["superseded_by_retry"] += 1
        elif t.status not in _TERMINAL or t.finished_at is None:
            excluded["still_open"] += 1
        elif t.status != "completed":
            excluded["not_successful"] += 1
        elif t.finished_at <= p.generated_at:
            excluded["generated_after_finish"] += 1
        else:
            pairs.append((p, (t.finished_at - p.generated_at).total_seconds()))
    return pairs, excluded


@dataclass(frozen=True)
class _RunForecast:
    """A stored workflow forecast with the fields ``_score`` looks at."""

    task_id: str
    workflow_id: str
    generated_at: datetime
    remaining_seconds: dict[str, float | None]
    attempt: int = 1


@dataclass(frozen=True)
class _RunEnd:
    status: str
    finished_at: datetime | None
    attempt: int = 1


def _read_workflow_forecasts(session: Session, workspace_id: str) -> tuple[list[_Row], bool]:
    query = (
        select(
            WorkflowForecast.run_id,
            WorkflowForecast.workflow_id,
            WorkflowForecast.generated_at,
            WorkflowForecast.remaining_seconds,
            Run.status,
            Run.finished_at,
        )
        .join(
            Run,
            (Run.workspace_id == WorkflowForecast.workspace_id)
            & (Run.run_id == WorkflowForecast.run_id),
        )
        .where(WorkflowForecast.workspace_id == workspace_id)
        .order_by(WorkflowForecast.id.desc())
        .limit(CALIBRATION_LIMIT + 1)
    )
    rows = [
        cast(_Row, (_RunForecast(run_id, workflow_id, at, seconds), _RunEnd(status, finished_at)))
        for run_id, workflow_id, at, seconds, status, finished_at in session.execute(query)
    ]
    return rows[:CALIBRATION_LIMIT][::-1], len(rows) > CALIBRATION_LIMIT


def calibration(
    session: Session,
    workspace_id: str,
    *,
    target_type: str | None,
    source_type: str | None,
    selection: Selection,
) -> dict[str, Any]:
    rows, truncated = _read_predictions(session, workspace_id, target_type, source_type)
    by_target: dict[str, list[_Row]] = defaultdict(list)
    for p, t in rows:
        by_target[p.target_type or "unknown"].append((p, t))
    if target_type in (None, WORKFLOW) and source_type is None:
        # Forecasts of whole runs. They are of no source: a run can mix several.
        by_target[WORKFLOW], cut = _read_workflow_forecasts(session, workspace_id)
        truncated = truncated or cut
        if not by_target[WORKFLOW]:
            del by_target[WORKFLOW]
    result = {}
    for name, group in sorted(by_target.items()):
        pairs, excluded = _score(group, selection)
        segments: dict[str, dict[str, Any]] = {}
        for dimension in ("workflow_id",) if name == WORKFLOW else _SEGMENTS:
            split: dict[str, list[tuple[Prediction, float]]] = defaultdict(list)
            for p, actual in pairs:
                split[getattr(p, dimension) or "unknown"].append((p, actual))
            segments[dimension] = {
                value: forecast_metrics((a, _quantiles(p)) for p, a in part)
                for value, part in sorted(split.items())
            }
        without = sum(p.remaining_seconds.get("p50") is None for p, _ in group)
        result[name] = {
            "n_forecasts": len(group),
            "abstention_rate": without / len(group),
            "n_scored": len(pairs),
            "excluded": excluded,
            "metrics": forecast_metrics((a, _quantiles(p)) for p, a in pairs),
            "segments": segments,
        }
    return {
        "workspace_id": workspace_id,
        "selection": selection,
        "truncated": truncated,
        "definitions": {
            "actual": "wall-clock seconds from the forecast to the observed completion",
            "scored": "forecasts with an estimate whose attempt completed successfully after "
            "the forecast; failed or retried attempts have no successful duration to compare. "
            "Target type workflow: forecasts of whole runs that completed",
            "selection": "first = earliest estimate per task attempt, last = latest, all = every "
            "stored estimate (repeatedly polled tasks weigh more)",
        },
        "target_types": result,
    }
