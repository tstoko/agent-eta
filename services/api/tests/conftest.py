"""Test fixtures.

Tests run against ``ETA_TEST_DATABASE_URL`` when set (CI uses PostgreSQL), otherwise a
temporary SQLite file. The schema is always created through the real Alembic migrations.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from eta_api import cli
from eta_api.auth import create_api_key, parse_scopes
from eta_api.cli import alembic_config, migrate
from eta_api.config import Settings, get_settings
from eta_api.db import Database
from eta_api.deps import get_now
from eta_api.main import create_app
from eta_api.models import Workspace
from fastapi.testclient import TestClient
from sqlalchemy import text

TABLES = [
    "maintenance_leases",
    "workflow_forecasts",
    "workflow_graphs",
    "workflows",
    "predictions",
    "task_dependencies",
    "tasks",
    "runs",
    "events",
    "api_keys",
    "workspaces",
]
T0 = datetime(2026, 11, 16, 14, 0, tzinfo=UTC)


@pytest.fixture(scope="session")
def database_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    url = os.environ.get("ETA_TEST_DATABASE_URL")
    if url is None:
        path: Path = tmp_path_factory.mktemp("db") / "test.db"
        url = f"sqlite:///{path}"
    migrate(url)
    yield url


@pytest.fixture
def db(database_url: str) -> Iterator[Database]:
    database = Database(database_url)
    with database.engine.begin() as conn:
        for t in TABLES:
            conn.execute(text(f"DELETE FROM {t}"))
    yield database
    database.engine.dispose()


def make_client(
    db: Database,
    auth_mode: str = "api_key",
    host: str = "127.0.0.1",
    now: datetime | None = None,
    **settings_: Any,
) -> TestClient:
    settings = Settings(database_url=db.url, auth_mode=auth_mode, **settings_)  # type: ignore[arg-type]
    app = create_app(settings, db)
    if now is not None:
        app.dependency_overrides[get_now] = lambda: now
    base = "http://127.0.0.1" if auth_mode == "local" else "http://testserver"
    return TestClient(app, client=(host, 50000), base_url=base)


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    with make_client(db) as c:
        yield c


@pytest.fixture
def workspace(db: Database) -> Callable[[str], dict[str, str]]:
    """Create a workspace and return auth headers for it."""

    def _make(workspace_id: str) -> dict[str, str]:
        with db.sessionmaker() as s:
            s.add(Workspace(id=workspace_id, name=workspace_id))
            s.flush()
            raw = create_api_key(s, workspace_id, "test")
            s.commit()
        return {"Authorization": f"Bearer {raw}"}

    return _make


def key_for(
    db: Database,
    workspace_id: str,
    scopes: str = "ingest read admin",
    expires_at: datetime | None = None,
) -> dict[str, str]:
    """Headers with another key of a workspace; creates the workspace if needed."""
    with db.sessionmaker() as s:
        if s.get(Workspace, workspace_id) is None:
            s.add(Workspace(id=workspace_id, name=workspace_id))
            s.flush()
        raw = create_api_key(s, workspace_id, "test", parse_scopes(scopes), expires_at)
        s.commit()
    return {"Authorization": f"Bearer {raw}"}


_ids = count(1)


def ev(
    event_type: str,
    task_id: str = "task_A",
    run_id: str = "run_01",
    at: float = 0.0,
    *,
    event_id: str | None = None,
    observed_delay: float = 1.0,
    **extra: Any,
) -> dict[str, Any]:
    """Build a raw canonical event; ``at`` is seconds after T0."""
    occurred = T0 + timedelta(seconds=at)
    attributes = extra.pop("attributes", {})
    return {
        "schema_version": "1.0",
        "event_id": event_id or f"evt_{next(_ids):06d}",
        "run_id": run_id,
        "task_id": task_id,
        "source_type": "sdk_instrumented",
        "source_name": "test-suite",
        "event_type": event_type,
        "occurred_at": occurred.isoformat().replace("+00:00", "Z"),
        "observed_at": (occurred + timedelta(seconds=observed_delay)).isoformat(),
        "attributes": attributes,
        **extra,
    }


@pytest.fixture
def alembic_cfg(database_url: str) -> Any:
    return alembic_config(database_url)


@pytest.fixture
def run_cli(db: Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., int]]:
    """Run ``eta-api`` on the test database."""
    monkeypatch.setenv("ETA_DATABASE_URL", db.url)
    get_settings.cache_clear()
    yield lambda *args: cli.main(list(args))
    get_settings.cache_clear()
