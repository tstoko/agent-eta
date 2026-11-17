"""Runtime settings, read from ``ETA_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ETA_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./.data/eta.db"
    #: ``local``: unauthenticated dev mode, loopback clients only, single local workspace.
    #: ``api_key``: every request needs ``Authorization: Bearer <key>`` mapped to a workspace.
    auth_mode: Literal["local", "api_key"] = "api_key"
    local_workspace_id: str = "wk_local"
    max_request_bytes: int = 4 * 1024 * 1024
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
