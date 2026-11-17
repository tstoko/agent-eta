"""FastAPI dependency providers."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from eta_api.config import Settings
from eta_api.db import Database


def get_db(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_session(request: Request) -> Iterator[Session]:
    yield from get_db(request).session()
