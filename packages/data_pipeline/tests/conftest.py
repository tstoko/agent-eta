from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from eta_api.cli import migrate
from eta_api.db import Database
from sqlalchemy import text
from sqlalchemy.orm import Session

ALL_TABLES = [
    "training_snapshot_records",
    "evaluation_runs",
    "training_snapshots",
    "data_quality_reports",
    "import_errors",
    "dataset_records",
    "import_batches",
    "dataset_rights",
    "data_sources",
    "task_dependencies",
    "tasks",
    "runs",
    "events",
    "training_permissions",
    "api_keys",
    "workspaces",
]


@pytest.fixture(scope="session")
def pipeline_db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    url = os.environ.get("ETA_TEST_DATABASE_URL")
    if url is None:
        url = f"sqlite:///{tmp_path_factory.mktemp('pipeline') / 'p.db'}"
    migrate(url)
    return url


@pytest.fixture
def session(pipeline_db_url: str) -> Iterator[Session]:
    db = Database(pipeline_db_url)
    with db.engine.begin() as conn:
        for t in ALL_TABLES:
            conn.execute(text(f"DELETE FROM {t}"))
    with db.sessionmaker() as s:
        yield s
    db.engine.dispose()


@pytest.fixture
def fixtures_root() -> Path:
    return Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "sources"
