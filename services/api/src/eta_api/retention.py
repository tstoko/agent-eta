"""Deleting what a workspace does not want to keep any longer.

Off unless a workspace sets a period. A run counts from the last event *received* for it, by the
server's clock: the times in events come from clients, and a wrong clock must neither delete a run
at once nor keep it for ever. Runs that are still open are never deleted.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from threading import Event as Flag
from typing import Any, Final

from eta_schemas import TERMINAL_STATUSES
from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select, update
from sqlalchemy.orm import Session

from eta_api import logs
from eta_api.changes import record_change
from eta_api.config import Settings
from eta_api.db import Database, utcnow
from eta_api.erasure import MAX_RUNS, Erased, erase_runs, foreign_references, one_batch
from eta_api.ingest import insert_into
from eta_api.models import (
    MaintenanceLease,
    Prediction,
    RetentionSettings,
    Run,
    Task,
    WorkflowForecast,
)

log = logging.getLogger("eta_api.retention")

_TERMINAL: Final = [s.value for s in TERMINAL_STATUSES]
_SNAPSHOTS_PER_BATCH: Final = 1_000
#: Between two batches, so that other writers get their turn; SQLite lets in one at a time.
_PAUSE_SECONDS: Final = 0.02
_LEASE: Final = "retention"
#: A process that died while deleting is replaced after this time.
_LEASE_TIME: Final = timedelta(minutes=5)


def is_open() -> ColumnElement[bool]:
    """A run without a reported end that said it had begun, or that has a task not known to have
    ended. A browser conversation reports neither, so it is not open once its responses ended."""
    open_task = exists().where(
        Task.workspace_id == Run.workspace_id,
        Task.run_id == Run.run_id,
        Task.status.not_in([*_TERMINAL, "unknown"]),
        Task.end_reason.is_(None),
    )
    return and_(Run.status.not_in(_TERMINAL), or_(Run.started_at.is_not(None), open_task))


def _expired(workspace_id: str, days: int, now: datetime) -> tuple[ColumnElement[bool], ...]:
    return Run.workspace_id == workspace_id, Run.updated_at < now - timedelta(days=days)


@dataclass(frozen=True)
class Preview:
    """What a period would delete now."""

    runs: int = 0
    events: int = 0
    forecasts: int = 0
    #: Past the period, but not known to have ended. Only a person can delete them.
    open_runs_kept: int = 0


def preview(
    session: Session, workspace_id: str, run_days: int | None, forecast_days: int | None
) -> Preview:
    now = utcnow()
    runs = events = kept = forecasts = 0
    if run_days is not None:
        past = _expired(workspace_id, run_days, now)
        runs, events = session.execute(
            select(func.count(), func.coalesce(func.sum(Run.event_count), 0)).where(
                *past, ~is_open()
            )
        ).one()
        kept = session.scalar(select(func.count()).select_from(Run).where(*past, is_open())) or 0
    if forecast_days is not None:
        before = now - timedelta(days=forecast_days)
        for model in (Prediction, WorkflowForecast):
            old = select(func.count()).where(
                model.workspace_id == workspace_id, model.generated_at < before
            )
            forecasts += session.scalar(old) or 0
    return Preview(runs, int(events), forecasts, kept)


@dataclass
class Report:
    workspace_id: str
    deleted: Erased = field(default_factory=Erased)
    #: Snapshots past their own period, besides those deleted with a run.
    old_forecasts: int = 0
    open_runs_kept: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _delete_old_forecasts(
    session: Session, workspace_id: str, days: int, now: datetime, tick: Callable[[], bool]
) -> int:
    before, removed = now - timedelta(days=days), 0
    for model, key in (
        (Prediction, Prediction.prediction_id),
        (WorkflowForecast, WorkflowForecast.id),
    ):
        while tick():
            some = (
                select(key)
                .where(model.workspace_id == workspace_id, model.generated_at < before)
                .order_by(model.generated_at)
                .limit(_SNAPSHOTS_PER_BATCH)
            )
            result: Any = session.execute(
                delete(model).where(key.in_(some)).execution_options(synchronize_session=False)
            )
            session.commit()
            removed += result.rowcount
            if result.rowcount == 0:
                break
    return removed


def _delete_old_runs(
    session: Session, workspace_id: str, days: int, now: datetime, tick: Callable[[], bool]
) -> Erased:
    total = Erased()
    past = (*_expired(workspace_id, days, now), ~is_open())
    if session.scalar(select(Run.run_id).where(*past).limit(1)) is None:
        return total
    references = foreign_references(session, workspace_id)
    session.rollback()
    while tick():
        # A run that is locked is just receiving something, so it is not old any more.
        runs = session.execute(
            select(Run.run_id, Run.event_count)
            .where(*past)
            .order_by(Run.updated_at, Run.run_id)
            .limit(MAX_RUNS)
            .with_for_update(skip_locked=True, of=Run)
        )
        batch = one_batch((run_id, count) for run_id, count in runs)
        if not batch:
            session.rollback()
            break
        # No trace of the run ids is kept: unlike after a deletion by hand, a conversation that
        # goes on after a long pause is reported again.
        total.add(erase_runs(session, workspace_id, batch, references))
        record_change(session, workspace_id, deletion=True)
        session.commit()
    return total


def apply(
    db: Database, workspace_id: str | None = None, keep_going: Callable[[], bool] = lambda: True
) -> list[Report]:
    """Delete everything past its period, in one workspace or in all of them. Safe to run any
    number of times at once: each batch locks what it deletes."""
    reports: list[Report] = []
    first = True

    def tick() -> bool:
        nonlocal first
        if not first:
            time.sleep(_PAUSE_SECONDS)
        first = False
        return keep_going()

    with db.sessionmaker() as session:
        wanted = select(RetentionSettings).order_by(RetentionSettings.workspace_id)
        if workspace_id is not None:
            wanted = wanted.where(RetentionSettings.workspace_id == workspace_id)
        rules = [(r.workspace_id, r.run_days, r.forecast_days) for r in session.scalars(wanted)]
        session.rollback()
        for name, run_days, forecast_days in rules:
            now, report = utcnow(), Report(name)
            if run_days is not None:
                report.deleted = _delete_old_runs(session, name, run_days, now, tick)
                report.open_runs_kept = preview(session, name, run_days, None).open_runs_kept
                session.rollback()
            if forecast_days is not None:
                report.old_forecasts = _delete_old_forecasts(
                    session, name, forecast_days, now, tick
                )
            reports.append(report)
    return reports


# --- in the server -------------------------------------------------------------------------------


def _take_lease(session: Session, interval: timedelta) -> bool:
    """Whether it is this process's turn. False if another one is at it or has just finished."""
    now = utcnow()
    session.execute(
        insert_into(session, MaintenanceLease).values(name=_LEASE).on_conflict_do_nothing()
    )
    free = or_(MaintenanceLease.leased_until.is_(None), MaintenanceLease.leased_until < now)
    due = or_(
        MaintenanceLease.last_finished_at.is_(None),
        MaintenanceLease.last_finished_at <= now - interval,
    )
    taken: Any = session.execute(
        update(MaintenanceLease)
        .where(MaintenanceLease.name == _LEASE, free, due)
        .values(leased_until=now + _LEASE_TIME)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return bool(taken.rowcount == 1)


def _set_lease(db: Database, **values: datetime | None) -> None:
    with db.sessionmaker() as session:
        session.execute(
            update(MaintenanceLease)
            .where(MaintenanceLease.name == _LEASE)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        session.commit()


def last_finished(session: Session) -> datetime | None:
    lease = session.get(MaintenanceLease, _LEASE)
    return lease.last_finished_at if lease else None


def run_if_due(
    db: Database, interval: timedelta, keep_going: Callable[[], bool] = lambda: True
) -> list[Report] | None:
    """One pass, unless another server process does it or has done it within the interval."""
    with db.sessionmaker() as session:
        if not _take_lease(session, interval):
            return None
    renewed = time.monotonic()

    def going() -> bool:
        nonlocal renewed
        if time.monotonic() - renewed > _LEASE_TIME.total_seconds() / 3:
            _set_lease(db, leased_until=utcnow() + _LEASE_TIME)
            renewed = time.monotonic()
        return keep_going()

    finished: dict[str, datetime | None] = {}
    try:
        reports = apply(db, keep_going=going)
        if keep_going():
            finished = {"last_finished_at": utcnow()}
        return reports
    finally:
        _set_lease(db, leased_until=None, **finished)


class RetentionSchedule:
    """Runs a pass now and then in the server, on a thread of its own."""

    def __init__(self, db: Database, settings: Settings, announce: Callable[[], None]) -> None:
        self._db, self._announce = db, announce
        self._interval = settings.retention_interval_seconds
        self._stopping = Flag()
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._interval > 0:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="eta-retention")

    def stop(self) -> None:
        self._stopping.set()
        self._wake.set()

    async def aclose(self) -> None:
        self.stop()
        if self._task is not None:
            await self._task

    async def _loop(self) -> None:
        # Not at once: a server that is being restarted again and again has other worries, and
        # several processes that start together do not all ask in the same moment.
        pause = min(self._interval, 30 + 30 * random.random())
        with ThreadPoolExecutor(1, thread_name_prefix="eta-retention") as thread:
            while True:
                try:
                    async with asyncio.timeout(pause):
                        await self._wake.wait()
                    return
                except TimeoutError:
                    pass
                try:
                    await asyncio.get_running_loop().run_in_executor(thread, self._pass)
                except Exception:
                    log.exception("retention pass failed; trying again later")
                pause = self._interval

    def _pass(self) -> None:
        interval = timedelta(seconds=0.9 * self._interval)
        reports = run_if_due(self._db, interval, lambda: not self._stopping.is_set())
        for report in reports or ():
            if report.deleted.runs or report.old_forecasts or report.open_runs_kept:
                logs.write(log, logging.INFO, "retention", **report.as_dict())
        if reports:
            self._announce()
