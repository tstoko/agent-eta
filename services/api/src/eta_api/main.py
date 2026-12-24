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

from fastapi import APIRouter, FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from eta_api import __version__, logs
from eta_api.auth import Authenticator, Requires
from eta_api.changes import ChangeFeed
from eta_api.config import Settings, get_settings
from eta_api.db import Database
from eta_api.export import ExportSlots
from eta_api.limits import Places
from eta_api.models import Workspace
from eta_api.retention import RetentionSchedule
from eta_api.routes import data, events, forecasts, health, reads, stream, workflows
from eta_api.web import HttpGuard, invalid_request, mount_dashboard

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


#: Everything below ``/v1/``.
API_ROUTERS: tuple[APIRouter, ...] = (
    events.router,
    reads.router,
    forecasts.router,
    workflows.router,
    stream.router,
    data.router,
)
_COMMON_ANSWERS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Missing, invalid, revoked or expired API key"},
    403: {"description": "The key does not have the scope this needs"},
    429: {"description": "Too many requests or failed attempts; `Retry-After` says how long"},
}


def required_scope(route: APIRoute) -> Requires:
    """What a route demands of the caller. An error if it demands nothing, so that no endpoint can
    be added without deciding this."""

    def search(dependant: Dependant) -> list[Requires]:
        own = [dependant.call] if isinstance(dependant.call, Requires) else []
        return own + [r for d in dependant.dependencies for r in search(d)]

    found = search(route.dependant)
    if len(found) != 1:
        raise RuntimeError(f"{route.methods} {route.path} must name exactly one required scope")
    return found[0]


def create_app(settings: Settings | None = None, db: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = db or Database(settings.database_url)
    feed = ChangeFeed(db, settings)
    retention = RetentionSchedule(db, settings, feed.announce)

    def stop() -> None:
        feed.close()
        retention.stop()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logs.configure(settings.log_level)
        if settings.auth_mode == "local":
            log.warning("ETA_AUTH_MODE=local: unauthenticated, loopback-only development mode")
            ensure_local_workspace(db, settings.local_workspace_id)
        retention.start()
        with on_stop_signal(stop):
            yield
        await retention.aclose()
        await feed.aclose()
        db.engine.dispose()

    app = FastAPI(
        title="Universal AI ETA API",
        version=__version__,
        description="Canonical event ingestion, run/task history, and task and workflow "
        "forecasts from the workspace's own completed tasks. Without enough comparable history "
        "a forecast is null with a reason; this service never fabricates ETAs.",
        lifespan=lifespan,
        # These pages load scripts from a public CDN, which must not run next to anybody's data.
        docs_url="/docs" if settings.auth_mode == "local" else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.db = db

    app.state.feed = feed
    app.state.exports = ExportSlots()
    app.state.places = Places()
    app.add_middleware(
        HttpGuard,
        max_request_bytes=settings.max_request_bytes,
        authenticate=Authenticator(db, settings),
    )
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.include_router(health.router)
    for router in API_ROUTERS:
        for route in router.routes:
            if isinstance(route, APIRoute):
                required_scope(route)
        app.include_router(router, responses=_COMMON_ANSWERS)
    mount_dashboard(app, settings.dashboard_dir)
    return app
