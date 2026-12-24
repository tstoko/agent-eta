"""Runtime settings, read from ``ETA_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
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
    #: How often one process looks for changes made by others while someone is listening.
    stream_poll_seconds: Annotated[float, Field(ge=0.05, le=60)] = 0.5
    #: Least time between two messages of one stream. What happens in between is combined.
    stream_min_interval_seconds: Annotated[float, Field(ge=0, le=60)] = 0.5
    stream_heartbeat_seconds: Annotated[float, Field(ge=0.1, le=300)] = 15.0
    #: How soon an open stream notices that its key was revoked.
    stream_key_check_seconds: Annotated[float, Field(ge=0.05, le=300)] = 5.0
    #: Open streams per process; more are refused with 503.
    stream_max_connections: Annotated[int, Field(ge=1)] = 500
    #: The same per workspace, so that one cannot take all of them.
    stream_max_per_workspace: Annotated[int, Field(ge=1)] = 200
    #: Built dashboard to serve under /dashboard/. Default: the one built in this repository.
    dashboard_dir: Path | None = None
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
