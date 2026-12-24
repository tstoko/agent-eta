"""The change log behind live updates, and the one watcher per process that reads it.

Every transaction that changes what a client can see takes the next number of its workspace
(``record_change``) as its last step and stamps the rows it touched. The workspace row stays locked
from there to the commit, so numbers appear in commit order: whoever has seen number N and asks
for everything above N misses nothing. That holds for any number of server processes, on
PostgreSQL and on SQLite, without a queue or a table that grows.

A row carries only its latest number. A message therefore says *what* changed and how it is now;
a hundred changes of one run are one entry with the last state.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Collection, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.orm import Session

from eta_api.auth import key_is_valid
from eta_api.config import Settings
from eta_api.db import Database, utcnow
from eta_api.models import ApiKey, Run, Task, Workflow, Workspace

log = logging.getLogger("eta_api.changes")

#: Most rows of one kind named in a message. Beyond that it only says that much has changed.
MAX_NAMED: Final = 200
#: Least time between two reads of the change numbers, however often writers announce changes.
_MIN_POLL_GAP: Final = 0.05


class ChangedRun(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: str
    workflow_id: str | None
    status: str
    event_count: int


class ChangedTask(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: str
    run_id: str
    status: str
    attempt: int
    end_reason: str | None


class ChangedWorkflow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    workflow_id: str
    #: Of the declared graph.
    revision: int


class ChangesOut(BaseModel):
    """What changed since a number, in its present state. Stored forecasts are not changes."""

    #: Ask for what comes after this number next time.
    seq: int
    as_of: datetime
    runs: list[ChangedRun] = []
    tasks: list[ChangedTask] = []
    workflows: list[ChangedWorkflow] = []
    #: Too much to name, something was deleted, or unknown: load everything again.
    truncated: bool = False


def record_change(
    session: Session,
    workspace_id: str,
    *,
    run_ids: Collection[str] = (),
    task_ids: Collection[str] = (),
    workflow_ids: Collection[str] = (),
    deletion: bool = False,
) -> None:
    """Number this transaction's changes. Must be the last thing before the commit: other
    writers of the workspace wait from here until then.

    ``deletion``: something is gone. Clients are then told to load everything again, because rows
    that no longer exist cannot be named to one that resumes later.
    """
    session.flush()
    number = Workspace.change_seq + 1
    seq = session.scalar(
        update(Workspace)
        .where(Workspace.id == workspace_id)
        .values(change_seq=number, **({"deletion_seq": number} if deletion else {}))
        .returning(Workspace.change_seq)
        .execution_options(synchronize_session=False)
    )
    touched: tuple[tuple[Any, Any, Collection[str]], ...] = (
        (Run, Run.run_id, run_ids),
        (Task, Task.task_id, task_ids),
        (Workflow, Workflow.workflow_id, workflow_ids),
    )
    for model, column, ids in touched:
        if ids:
            session.execute(
                update(model)
                .where(model.workspace_id == workspace_id, column.in_(ids))
                .values(change_seq=seq)
                .execution_options(synchronize_session=False)
            )


# --- reading -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Scope:
    """What one client follows. The workspace always comes from authentication."""

    workspace_id: str
    workflow_id: str | None = None
    run_id: str | None = None
    task_id: str | None = None

    def select(self, change: ChangesOut) -> ChangesOut | None:
        """The part of a workspace's change that is in scope; ``None`` if there is none."""
        named = bool(change.runs or change.tasks or change.workflows)
        if change.truncated or not named or self == Scope(self.workspace_id):
            return change
        if self.task_id is not None:
            tasks = [t for t in change.tasks if t.task_id == self.task_id]
            of = {t.run_id for t in tasks}
            runs, workflows = [r for r in change.runs if r.run_id in of], []
        elif self.run_id is not None:
            tasks = [t for t in change.tasks if t.run_id == self.run_id]
            runs = [r for r in change.runs if r.run_id == self.run_id]
            workflows = [w for w in change.workflows if w.workflow_id == self.workflow_id]
        else:
            runs = [r for r in change.runs if r.workflow_id == self.workflow_id]
            of = {r.run_id for r in runs}
            tasks = [t for t in change.tasks if t.run_id in of]
            workflows = [w for w in change.workflows if w.workflow_id == self.workflow_id]
        if not (runs or tasks or workflows):
            return None
        return change.model_copy(update={"runs": runs, "tasks": tasks, "workflows": workflows})


def current_seq(session: Session, workspace_id: str) -> int:
    return session.scalar(select(Workspace.change_seq).where(Workspace.id == workspace_id)) or 0


def current_deletion_seq(session: Session, workspace_id: str) -> int:
    """Number of the last deletion. A forecast from before may rest on what is gone."""
    found = select(Workspace.deletion_seq).where(Workspace.id == workspace_id)
    return session.scalar(found) or 0


def read_changes(session: Session, workspace_id: str, since: int) -> ChangesOut:
    """Everything that changed after ``since``, in its present state."""
    # The number first: rows committed while the others are read are then delivered twice, not
    # never.
    seq = current_seq(session, workspace_id)
    out = ChangesOut(seq=max(seq, since), as_of=utcnow())
    if seq <= since:
        return out
    if current_deletion_seq(session, workspace_id) > since:
        return out.model_copy(update={"truncated": True})

    def rows(model: Any, *columns: Any) -> list[Any]:
        newer: ColumnElement[bool] = model.change_seq > since
        return list(
            session.execute(
                select(*columns)
                .where(model.workspace_id == workspace_id, newer)
                .order_by(model.change_seq.desc())
                .limit(MAX_NAMED + 1)
            )
        )

    runs = rows(Run, Run.run_id, Run.workflow_id, Run.status, Run.event_count)
    tasks = rows(Task, Task.task_id, Task.run_id, Task.status, Task.attempt, Task.end_reason)
    workflows = rows(Workflow, Workflow.workflow_id, Workflow.revision)
    if max(len(runs), len(tasks), len(workflows)) > MAX_NAMED:
        return out.model_copy(update={"truncated": True})
    return out.model_copy(
        update={
            "runs": [ChangedRun.model_validate(r) for r in runs],
            "tasks": [ChangedTask.model_validate(t) for t in tasks],
            "workflows": [ChangedWorkflow.model_validate(w) for w in workflows],
        }
    )


def merge(earlier: ChangesOut, later: ChangesOut) -> ChangesOut:
    """One message for both: the later state of everything named in either."""
    runs = {r.run_id: r for r in (*earlier.runs, *later.runs)}
    tasks = {t.task_id: t for t in (*earlier.tasks, *later.tasks)}
    workflows = {w.workflow_id: w for w in (*earlier.workflows, *later.workflows)}
    #: An unnamed change (something was removed) must not be hidden by a named one.
    unnamed = any(not (c.runs or c.tasks or c.workflows) for c in (earlier, later))
    truncated = unnamed or max(len(runs), len(tasks), len(workflows)) > MAX_NAMED
    return ChangesOut(
        seq=max(earlier.seq, later.seq),
        as_of=later.as_of,
        runs=[] if truncated else list(runs.values()),
        tasks=[] if truncated else list(tasks.values()),
        workflows=[] if truncated else list(workflows.values()),
        truncated=truncated,
    )


# --- streaming -----------------------------------------------------------------------------------


class StreamRefusedError(Exception):
    """No stream can be opened at the moment."""


def _frame(event: str, data: dict[str, Any], seq: int | None = None) -> bytes:
    head = "" if seq is None else f"id: {seq}\n"
    return f"{head}event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


class Subscription:
    """One open stream. Lives on the event loop; holds no thread and no database connection."""

    def __init__(self, feed: ChangeFeed, scope: Scope, key_id: int | None) -> None:
        self.feed, self.scope, self.key_id = feed, scope, key_id
        #: Newest change number considered for this client.
        self.seq = 0
        self.resumed = False
        self._pending: ChangesOut | None = None
        self._wake = asyncio.Event()
        self._closed = asyncio.Event()
        self._reason = ""

    def offer(self, change: ChangesOut) -> None:
        """Take over a change. An unsent one is combined with it, so a slow or paced client
        gets fewer messages and still ends with the last state."""
        self.seq = max(self.seq, change.seq)
        mine = self.scope.select(change)
        if mine is None:
            return
        self._pending = mine if self._pending is None else merge(self._pending, mine)
        self._wake.set()

    def close(self, reason: str) -> None:
        if not self._closed.is_set():
            self._reason = reason
            self._closed.set()
            self._wake.set()

    def release(self) -> None:
        self.feed.unsubscribe(self)

    async def _wait(self, event: asyncio.Event, seconds: float) -> bool:
        try:
            async with asyncio.timeout(seconds):
                await event.wait()
        except TimeoutError:
            return False
        return True

    async def messages(self) -> AsyncIterator[bytes]:
        settings = self.feed.settings
        hello = {
            "seq": self.seq,
            "as_of": utcnow().isoformat(),
            #: False: load everything again. True: only what follows has changed.
            "resumed": self.resumed,
            "heartbeat_seconds": settings.stream_heartbeat_seconds,
        }
        yield b"retry: 2000\n" + _frame("ready", hello, self.seq)
        while True:
            woken = await self._wait(self._wake, settings.stream_heartbeat_seconds)
            if not woken and self.feed.is_stuck():
                self.close("database_unavailable")
            if self._closed.is_set():
                yield _frame("closing", {"reason": self._reason})
                return
            if not woken:
                yield _frame("heartbeat", {"as_of": utcnow().isoformat()}, self.seq)
                continue
            self._wake.clear()
            change, self._pending = self._pending, None
            if change is not None:
                yield _frame("change", change.model_dump(mode="json"), self.seq)
                await self._wait(self._closed, settings.stream_min_interval_seconds)


@dataclass(frozen=True)
class _Findings:
    changes: dict[str, ChangesOut]
    missing_workspaces: set[str]
    revoked_keys: set[int]


class ChangeFeed:
    """Distributes changes to the open streams of this process.

    While anybody listens, one task looks at the change numbers of the workspaces concerned: one
    short query for all streams together, on a thread of its own, so that neither the request
    threads nor the connection pool are affected by how many streams are open. Writers in this
    process announce their commits (``announce``); those of other processes are found by polling.
    """

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db, self.settings = db, settings
        self._subscriptions: set[Subscription] = set()
        #: Per workspace with listeners, the number up to which changes were distributed.
        self._seen: dict[str, int] = {}
        self._watcher: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._announced = asyncio.Event()
        self._reader: ThreadPoolExecutor | None = None
        self._read_ok_at = 0.0
        self._closing = False

    def __len__(self) -> int:
        return len(self._subscriptions)

    async def _read(self, function: Any, *args: Any) -> Any:
        if self._reader is None:
            self._reader = ThreadPoolExecutor(1, thread_name_prefix="eta-changes")
        return await asyncio.get_running_loop().run_in_executor(self._reader, function, *args)

    async def subscribe(self, scope: Scope, key_id: int | None, since: int | None) -> Subscription:
        if self._closing:
            raise StreamRefusedError("the server is shutting down")
        if len(self._subscriptions) >= self.settings.stream_max_connections:
            raise StreamRefusedError("too many open streams")
        here = sum(s.scope.workspace_id == scope.workspace_id for s in self._subscriptions)
        if here >= self.settings.stream_max_per_workspace:
            raise StreamRefusedError("too many open streams of this workspace")
        subscription = Subscription(self, scope, key_id)
        # Registered before reading, so that nothing can fall between the two.
        self._subscriptions.add(subscription)
        try:
            missed: ChangesOut | None
            seq, missed = await self._read(self._catch_up, scope.workspace_id, since)
        except BaseException:
            self.unsubscribe(subscription)
            raise
        subscription.seq = max(subscription.seq, seq)
        subscription.resumed = missed is not None
        if missed is not None and missed.seq > (since or 0):
            subscription.offer(missed)
        seen = self._seen.get(scope.workspace_id, seq)
        self._seen[scope.workspace_id] = min(seen, seq)
        if self._watcher is None or self._watcher.done():
            self._loop = asyncio.get_running_loop()
            self._read_ok_at = time.monotonic()
            self._watcher = self._loop.create_task(self._watch(), name="eta-change-watcher")
        return subscription

    def _catch_up(self, workspace_id: str, since: int | None) -> tuple[int, ChangesOut | None]:
        with self.db.sessionmaker() as session:
            if since is not None:
                seq = current_seq(session, workspace_id)
                if 0 <= since <= seq:  # otherwise the number is not from this database
                    missed = read_changes(session, workspace_id, since)
                    return missed.seq, missed
                return seq, None
            return current_seq(session, workspace_id), None

    def unsubscribe(self, subscription: Subscription) -> None:
        self._subscriptions.discard(subscription)
        workspace_id = subscription.scope.workspace_id
        if not any(s.scope.workspace_id == workspace_id for s in self._subscriptions):
            self._seen.pop(workspace_id, None)

    def announce(self) -> None:
        """Something was committed in this process. Callable from any thread."""
        loop, watcher = self._loop, self._watcher
        if loop is not None and watcher is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._announced.set)

    def close(self) -> None:
        """End all streams; a server cannot stop while responses are open."""
        self._closing = True
        self._close_all(self._subscriptions, "server_shutdown")

    async def aclose(self) -> None:
        self.close()
        if self._watcher is not None:
            self._watcher.cancel()
            await asyncio.gather(self._watcher, return_exceptions=True)
        if self._reader is not None:
            self._reader.shutdown(wait=False)

    @staticmethod
    def _close_all(subscriptions: Iterable[Subscription], reason: str) -> None:
        for subscription in list(subscriptions):
            subscription.close(reason)

    def is_stuck(self) -> bool:
        """The database has not answered for so long that silence no longer means no change."""
        return time.monotonic() - self._read_ok_at > 10 + 5 * self.settings.stream_poll_seconds

    async def _watch(self) -> None:
        keys_checked = time.monotonic()
        while self._subscriptions:
            begun = time.monotonic()
            self._announced.clear()
            due = begun - keys_checked >= self.settings.stream_key_check_seconds
            keys = {s.key_id for s in self._subscriptions if s.key_id is not None}
            try:
                found: _Findings = await self._read(self._look, dict(self._seen), keys, due)
            except Exception:
                log.exception("cannot read changes; closing all streams")
                self._close_all(self._subscriptions, "database_unavailable")
                return
            self._read_ok_at = time.monotonic()
            if due or found.changes:
                keys_checked = begun
            self._distribute(found)
            await asyncio.sleep(_MIN_POLL_GAP)
            rest = self.settings.stream_poll_seconds - (time.monotonic() - begun)
            if rest > 0 and not self._announced.is_set():
                try:
                    async with asyncio.timeout(rest):
                        await self._announced.wait()
                except TimeoutError:
                    pass

    def _look(self, seen: dict[str, int], keys: set[int], check_keys: bool) -> _Findings:
        changes: dict[str, ChangesOut] = {}
        revoked: set[int] = set()
        with self.db.sessionmaker() as session:
            now = {
                workspace_id: seq
                for workspace_id, seq in session.execute(
                    select(Workspace.id, Workspace.change_seq).where(Workspace.id.in_(seen))
                )
            }
            for workspace_id, seq in now.items():
                if seq > seen[workspace_id]:
                    changes[workspace_id] = read_changes(session, workspace_id, seen[workspace_id])
            # Also before anything is sent: a revoked key gets no further data.
            if keys and (check_keys or changes):
                valid = session.scalars(
                    select(ApiKey.id).where(ApiKey.id.in_(keys), *key_is_valid(utcnow()))
                )
                revoked = keys - set(valid)
        return _Findings(changes, seen.keys() - now.keys(), revoked)

    def _distribute(self, found: _Findings) -> None:
        for subscription in list(self._subscriptions):
            workspace_id = subscription.scope.workspace_id
            if subscription.key_id in found.revoked_keys:
                subscription.close("key_revoked")
            elif workspace_id in found.missing_workspaces:
                subscription.close("workspace_removed")
            elif (change := found.changes.get(workspace_id)) is not None:
                subscription.offer(change)
        for workspace_id, change in found.changes.items():
            if workspace_id in self._seen:
                self._seen[workspace_id] = max(self._seen[workspace_id], change.seq)
