"""Workspace authentication. The authoritative workspace always comes from here, never from
client-supplied ``workspace_id`` fields."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from eta_api.config import Settings
from eta_api.deps import get_session, settings_dep
from eta_api.models import ApiKey, Workspace

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


@dataclass(frozen=True)
class Principal:
    workspace_id: str
    auth_mode: str


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def generate_key() -> str:
    return "eta_" + secrets.token_urlsafe(32)


def create_api_key(session: Session, workspace_id: str, label: str = "") -> str:
    """Create a key for an existing workspace; returns the plaintext once."""
    if session.get(Workspace, workspace_id) is None:
        raise ValueError(f"workspace {workspace_id!r} does not exist")
    raw = generate_key()
    session.add(ApiKey(workspace_id=workspace_id, key_hash=hash_key(raw), label=label))
    session.flush()
    return raw


def get_principal(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(settings_dep)],
) -> Principal:
    if settings.auth_mode == "local":
        host = request.client.host if request.client else None
        if host not in LOOPBACK_HOSTS:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "local auth mode only accepts loopback clients; configure ETA_AUTH_MODE=api_key",
            )
        return Principal(workspace_id=settings.local_workspace_id, auth_mode="local")

    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "missing bearer API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    key = session.scalar(
        select(ApiKey).where(ApiKey.key_hash == hash_key(token), ApiKey.revoked_at.is_(None))
    )
    if key is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid API key", headers={"WWW-Authenticate": "Bearer"}
        )
    workspace_id = key.workspace_id
    # Gives the connection back. The endpoint runs later, once a worker thread is free; holding a
    # connection until then deadlocks as soon as all threads are waiting for one.
    session.rollback()
    return Principal(workspace_id=workspace_id, auth_mode="api_key")


PrincipalDep = Annotated[Principal, Depends(get_principal)]
