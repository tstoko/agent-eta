"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from eta_api import __version__
from eta_api.config import Settings, get_settings
from eta_api.db import Database
from eta_api.models import Workspace
from eta_api.routes import events, forecasts, health, reads, workflows

log = logging.getLogger("eta_api")


def ensure_local_workspace(db: Database, workspace_id: str) -> None:
    with db.sessionmaker() as s:
        if s.get(Workspace, workspace_id) is None:
            s.add(Workspace(id=workspace_id, name="Local development workspace"))
            s.commit()


def create_app(settings: Settings | None = None, db: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = db or Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.auth_mode == "local":
            log.warning("ETA_AUTH_MODE=local: unauthenticated, loopback-only development mode")
            ensure_local_workspace(db, settings.local_workspace_id)
        yield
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

    @app.middleware("http")
    async def limit_body_size(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        length = request.headers.get("content-length")
        if length is not None and length.isdigit() and int(length) > settings.max_request_bytes:
            return JSONResponse(
                status_code=413,
                content={"detail": f"request body exceeds {settings.max_request_bytes} bytes"},
            )
        return await call_next(request)

    app.include_router(health.router)
    app.include_router(events.router)
    app.include_router(reads.router)
    app.include_router(forecasts.router)
    app.include_router(workflows.router)
    return app
