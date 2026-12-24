"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from types import FrameType
from typing import Any

from fastapi import FastAPI

from eta_api import __version__
from eta_api.changes import ChangeFeed
from eta_api.config import Settings, get_settings
from eta_api.db import Database
from eta_api.models import Workspace
from eta_api.routes import events, forecasts, health, reads, stream, workflows
from eta_api.web import HttpGuard, mount_dashboard

log = logging.getLogger("eta_api")


def ensure_local_workspace(db: Database, workspace_id: str) -> None:
    with db.sessionmaker() as s:
        if s.get(Workspace, workspace_id) is None:
            s.add(Workspace(id=workspace_id, name="Local development workspace"))
            s.commit()


@contextmanager
def on_stop_signal(action: Callable[[], None]) -> Iterator[None]:
    """Run ``action`` on the event loop as soon as the process is asked to stop.

    A server first waits for its open responses and only then runs the shutdown code of the
    application, so streams have to be ended before that. Handlers that were there still run.
    """
    if threading.current_thread() is not threading.main_thread():
        yield  # signals only reach the main thread
        return
    loop = asyncio.get_running_loop()
    before: dict[signal.Signals, Any] = {}

    def handle(number: int, frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(action)
        previous = before[signal.Signals(number)]
        if callable(previous):
            previous(number, frame)

    for name in (signal.SIGINT, signal.SIGTERM):
        if callable(signal.getsignal(name)):  # nobody handles it: leave the default effect
            before[name] = signal.signal(name, handle)
    try:
        yield
    finally:
        for name, previous in before.items():
            signal.signal(name, previous)


def create_app(settings: Settings | None = None, db: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = db or Database(settings.database_url)
    feed = ChangeFeed(db, settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.auth_mode == "local":
            log.warning("ETA_AUTH_MODE=local: unauthenticated, loopback-only development mode")
            ensure_local_workspace(db, settings.local_workspace_id)
        with on_stop_signal(feed.close):
            yield
        await feed.aclose()
        db.engine.dispose()

    app = FastAPI(
        title="Universal AI ETA API",
        version=__version__,
        description="Canonical event ingestion, run/task history, and task and workflow "
        "forecasts from the workspace's own completed tasks. Without enough comparable history "
        "a forecast is null with a reason; this service never fabricates ETAs.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db

    app.state.feed = feed
    app.add_middleware(HttpGuard, max_request_bytes=settings.max_request_bytes)
    app.include_router(health.router)
    app.include_router(events.router)
    app.include_router(reads.router)
    app.include_router(forecasts.router)
    app.include_router(workflows.router)
    app.include_router(stream.router)
    mount_dashboard(app, settings.dashboard_dir)
    return app
