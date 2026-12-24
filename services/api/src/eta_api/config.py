"""Runtime settings, read from ``ETA_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ETA_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./.data/eta.db"
    #: ``local``: unauthenticated dev mode, loopback clients only, single local workspace.
    #: ``api_key``: every request needs ``Authorization: Bearer <key>`` mapped to a workspace.
    auth_mode: Literal["local", "api_key"] = "api_key"
    local_workspace_id: str = "wk_local"
    max_request_bytes: int = 4 * 1024 * 1024
    #: Most recent workspace tasks of one type considered as history for a forecast.
    forecast_history_limit: int = 5000
    #: An unfinished task silent for longer than this is only known to have lasted until its
    #: last event, not until now.
    stale_task_seconds: float = 86_400.0
    #: Simulated schedules per workflow forecast.
    workflow_simulation_runs: Annotated[int, Field(ge=100, le=100_000)] = 2000
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
