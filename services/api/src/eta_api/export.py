"""Everything stored for one workspace, as one JSON object per line.

The format is described in ``docs/export-format.md``. Rows are read from one consistent view of the
database and written as they come, so memory does not depend on how much there is.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections import Counter
from collections.abc import Generator, Mapping
from datetime import UTC, datetime
from threading import Lock
from typing import Any, Final

from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import Select, Table, select
from starlette.types import Message, Receive, Scope, Send

from eta_api import __version__
from eta_api.db import Database, utcnow
from eta_api.models import (
    Base,
    DeletedRun,
    Event,
    Prediction,
    RetentionSettings,
    Run,
    Task,
    TaskDependency,
    TrainingPermission,
    Workflow,
    WorkflowForecast,
    WorkflowGraphRow,
    Workspace,
)

FORMAT: Final = "agent-eta-export"
#: Changes when a reader of the previous version would misunderstand something. New kinds of lines
#: and new fields do not change it.
FORMAT_VERSION: Final = 1
MEDIA_TYPE: Final = "application/x-ndjson"

#: Kind of line -> table and order. Events are in the order of arrival, in which they can be sent
#: to ``POST /v1/events`` again.
_CONTENTS: Final[tuple[tuple[str, type[Base], tuple[Any, ...]], ...]] = (
    ("retention", RetentionSettings, (RetentionSettings.workspace_id,)),
    ("shared_training_decision", TrainingPermission, (TrainingPermission.id,)),
    ("deleted_run", DeletedRun, (DeletedRun.deleted_at, DeletedRun.run_digest)),
    ("workflow", Workflow, (Workflow.workflow_id,)),
    ("workflow_graph", WorkflowGraphRow, (WorkflowGraphRow.workflow_id, WorkflowGraphRow.revision)),
    ("event", Event, (Event.id,)),
    ("run", Run, (Run.run_id,)),
    ("task", Task, (Task.task_id,)),
    (
        "dependency",
        TaskDependency,
        (TaskDependency.downstream_task_id, TaskDependency.upstream_task_id),
    ),
    ("task_forecast", Prediction, (Prediction.generated_at, Prediction.prediction_id)),
    ("workflow_forecast", WorkflowForecast, (WorkflowForecast.id,)),
)
#: Bookkeeping of the server: says nothing about the workspace, or repeats something exported.
LEFT_OUT: Final = frozenset(
    {"workspace_id", "id", "change_seq", "state_seq", "timing_version", "payload_sha256"}
)
#: Tables of a workspace that are not exported, and why.
NOT_EXPORTED: Final = {
    "api_keys": "access to the workspace, not data about it",
    "dataset_records": "public data sets; nothing writes records of a workspace",
}
_ROWS_AT_A_TIME: Final = 500
_CHUNK_BYTES: Final = 64 * 1024
#: A client that takes nothing for this long loses the connection, and gives back what it holds.
SEND_TIMEOUT_SECONDS: Final = 60.0


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    raise TypeError(f"cannot export a {type(value).__name__}")


def _finite(value: Any) -> Any:
    """Numbers JSON does not know become null. Old servers accepted them in attributes."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    return [_finite(v) for v in value] if isinstance(value, list) else value


def _line(kind: str, content: Mapping[str, Any]) -> bytes:
    fields = {"type": kind, **content}
    try:
        text = json.dumps(fields, default=_plain, allow_nan=False, separators=(",", ":"))
    except ValueError:
        text = json.dumps(_finite(fields), default=_plain, allow_nan=False, separators=(",", ":"))
    return text.encode() + b"\n"


def _content(kind: str, row: dict[str, Any]) -> dict[str, Any]:
    if kind == "event":
        # Without the workspace, so that the same event can be sent to another one.
        event = {k: v for k, v in row["payload"].items() if k != "workspace_id"}
        return {"received_at": row["received_at"], "event": event}
    return {k: v for k, v in row.items() if k not in LEFT_OUT}


def _statement(model: type[Base], order: tuple[Any, ...], workspace_id: str) -> Select[Any]:
    table = model.__table__
    assert isinstance(table, Table)
    return select(*table.columns).where(table.c.workspace_id == workspace_id).order_by(*order)


def export_lines(db: Database, workspace_id: str) -> Generator[bytes]:
    """The whole export in pieces of about 64 KB. Uses one connection until it is closed."""
    postgres = db.engine.dialect.name == "postgresql"
    options: dict[str, Any] = {"yield_per": _ROWS_AT_A_TIME}
    with db.engine.connect() as connection:
        if postgres:
            connection = connection.execution_options(
                isolation_level="REPEATABLE READ", postgresql_readonly=True
            )
        else:
            # The driver begins a transaction only before a write; without one, every statement
            # would see another state.
            connection.exec_driver_sql("BEGIN")
        workspace = connection.execute(
            select(Workspace.name, Workspace.created_at).where(Workspace.id == workspace_id)
        ).one_or_none()
        buffer = bytearray(
            _line(
                "export",
                {
                    "format": FORMAT,
                    "version": FORMAT_VERSION,
                    "server_version": __version__,
                    "exported_at": utcnow(),
                    "workspace_id": workspace_id,
                    "workspace_name": workspace.name if workspace else None,
                    "workspace_created_at": workspace.created_at if workspace else None,
                },
            )
        )
        counts: Counter[str] = Counter({kind: 0 for kind, _, _ in _CONTENTS})
        for kind, model, order in _CONTENTS:
            statement = _statement(model, order, workspace_id).execution_options(**options)
            for row in connection.execute(statement).mappings():
                buffer += _line(kind, _content(kind, dict(row)))
                counts[kind] += 1
                if len(buffer) >= _CHUNK_BYTES:
                    yield bytes(buffer)
                    buffer.clear()
        # Its absence tells that the file is not complete.
        buffer += _line("end", {"lines": dict(counts)})
        yield bytes(buffer)


class ExportBusyError(Exception):
    """Another export has to finish first."""


class ExportSlots:
    """Each export holds a database connection for as long as the client takes to read it."""

    def __init__(self, at_once: int = 2) -> None:
        self._at_once, self._active, self._lock = at_once, set[str](), Lock()

    def take(self, workspace_id: str) -> None:
        with self._lock:
            if workspace_id in self._active:
                raise ExportBusyError("an export of this workspace is still running")
            if len(self._active) >= self._at_once:
                raise ExportBusyError("too many exports at once")
            self._active.add(workspace_id)

    def give_back(self, workspace_id: str) -> None:
        with self._lock:
            self._active.discard(workspace_id)


class ExportResponse(StreamingResponse):
    """Ends the reading of the database however the response ends."""

    media_type = MEDIA_TYPE

    def __init__(self, db: Database, workspace_id: str, slots: ExportSlots) -> None:
        self._lines = export_lines(db, workspace_id)
        self._workspace_id, self._slots = workspace_id, slots
        name = f"agent-eta-export-{utcnow():%Y-%m-%d}.ndjson"
        super().__init__(
            self._lines, headers={"Content-Disposition": f'attachment; filename="{name}"'}
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def in_time(message: Message) -> None:
            async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
                await send(message)

        try:
            await super().__call__(scope, receive, in_time)
        finally:
            try:
                await run_in_threadpool(self._lines.close)
            finally:
                self._slots.give_back(self._workspace_id)
