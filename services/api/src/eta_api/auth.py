"""Workspace authentication. The authoritative workspace always comes from here, never from
client-supplied ``workspace_id`` fields.

``HttpGuard`` calls ``authenticate`` for every address below ``/v1/`` before anything else looks at
the request. A route then names the scope it needs with ``Reader``, ``Reporter``, ``Admin`` or
``AnyKey``; the application does not start with a route that names none.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from collections.abc import AsyncIterator, Collection, Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from threading import Lock
from typing import Annotated, Any, Final
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import or_, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from eta_api.config import Settings
from eta_api.db import Database, utcnow
from eta_api.limits import Places, RateLimit, Recent, client_network
from eta_api.models import ApiKey, Workspace

log = logging.getLogger("eta_api.auth")

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_BEARER: Final = {"WWW-Authenticate": "Bearer"}
#: Set by reverse proxies. Behind one, every client seems to be on this computer.
_FORWARDED: Final = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip", "via")


#: ``chrome-extension://``, ``moz-extension://`` and the like.
_EXTENSION: Final = re.compile(r"[a-z]+(-[a-z]+)*-extension://")


class Scope(StrEnum):
    #: Send events and declare workflows.
    INGEST = "ingest"
    #: See runs, tasks, workflows, forecasts and changes, and ask for forecasts.
    READ = "read"
    #: Delete, export and change settings. It does not include the other two.
    ADMIN = "admin"


ALL_SCOPES: Final = frozenset(Scope)
#: What every key could do before there were scopes.
DEFAULT_SCOPES: Final = frozenset({Scope.INGEST, Scope.READ})


def parse_scopes(names: str | Iterable[str]) -> frozenset[Scope]:
    """Scopes from their names, separated by commas or spaces. Raises ``ValueError``."""
    listed = names.replace(",", " ").split() if isinstance(names, str) else list(names)
    try:
        found = frozenset(Scope(name) for name in listed)
    except ValueError:
        raise ValueError(f"scopes must be among {', '.join(Scope)}") from None
    if not found:
        raise ValueError("a key needs at least one scope")
    return found


def scope_names(scopes: Collection[Scope]) -> list[str]:
    return [s.value for s in Scope if s in scopes]


@dataclass(frozen=True)
class Principal:
    workspace_id: str
    auth_mode: str
    #: Which key was used, so that a long-lived response can notice that it was revoked.
    key_id: int | None = None
    scopes: frozenset[Scope] = frozenset()


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def generate_key() -> str:
    return "eta_" + secrets.token_urlsafe(32)


def create_api_key(
    session: Session,
    workspace_id: str,
    label: str = "",
    scopes: Collection[Scope] = DEFAULT_SCOPES,
    expires_at: datetime | None = None,
) -> str:
    """Create a key for an existing workspace; returns the plaintext once."""
    if session.get(Workspace, workspace_id) is None:
        raise ValueError(f"workspace {workspace_id!r} does not exist")
    raw = generate_key()
    session.add(
        ApiKey(
            workspace_id=workspace_id,
            key_hash=hash_key(raw),
            label=label,
            scopes=" ".join(scope_names(scopes)),
            expires_at=expires_at,
        )
    )
    session.flush()
    return raw


def key_is_valid(now: datetime) -> tuple[Any, ...]:
    """Conditions on ``ApiKey``: neither revoked nor expired."""
    return ApiKey.revoked_at.is_(None), or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now)


def _too_many(seconds: int, why: str) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS, why, headers={"Retry-After": str(seconds)}
    )


def _host_of(url: str) -> str | None:
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


class Authenticator:
    """Decides who a request is from. Safe to use from several threads."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self._db, self._settings = db, settings
        self._requests = RateLimit(settings.rate_limit_per_minute)
        self._failures = RateLimit(settings.auth_failures_per_minute)
        #: Digests of keys that worked, so that somebody guessing from the same address, for
        #: example behind the same proxy, does not lock out clients that are already at work.
        self._known = Recent()
        self._used: dict[int, datetime] = {}
        self._used_lock = Lock()

    def __call__(self, request: Request) -> Principal:
        if self._settings.auth_mode == "local":
            return self._local(request)
        return self._by_key(request)

    def _local(self, request: Request) -> Principal:
        def refuse(why: str) -> HTTPException:
            return HTTPException(status.HTTP_403_FORBIDDEN, why)

        host = request.client.host if request.client else None
        if host not in LOOPBACK_HOSTS or any(h in request.headers for h in _FORWARDED):
            raise refuse(
                "local auth mode only accepts loopback clients; configure ETA_AUTH_MODE=api_key"
            )
        # A web page whose name was made to resolve to this computer arrives from a loopback
        # address too, but it cannot choose its Host header.
        if _host_of(f"http://{request.headers.get('host', '')}") not in LOOPBACK_HOSTS:
            raise refuse("local auth mode only answers at localhost or a loopback address")
        # Any page can make a browser send requests here, although it cannot read the answers.
        # Browser extensions have addresses of another kind and need the user's permission.
        origin = request.headers.get("origin")
        known = origin is None or _EXTENSION.match(origin) or _host_of(origin) in LOOPBACK_HOSTS
        if not known:
            raise refuse("local auth mode does not answer other websites")
        return Principal(self._settings.local_workspace_id, "local", scopes=ALL_SCOPES)

    def _by_key(self, request: Request) -> Principal:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        token = token.strip()
        client = client_network(request.client.host if request.client else None)
        digest = hash_key(token)
        if digest not in self._known and (seconds := self._failures.blocked(client)):
            raise _too_many(seconds, "too many failed attempts to authenticate")
        if scheme.lower() != "bearer" or not token:
            self._failures.take(client)
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "missing bearer API key", headers=_BEARER
            )
        now = utcnow()
        with self._db.sessionmaker() as session:
            key = session.scalar(
                select(ApiKey).where(ApiKey.key_hash == digest, *key_is_valid(now))
            )
            if key is None:
                self._known.discard(digest)
                self._failures.take(client)
                raise HTTPException(
                    status.HTTP_401_UNAUTHORIZED, "invalid API key", headers=_BEARER
                )
            self._known.add(digest)
            if seconds := self._requests.take(key.id):
                raise _too_many(seconds, "too many requests with this key")
            principal = Principal(
                key.workspace_id, "api_key", key.id, frozenset(map(Scope, key.scopes.split()))
            )
            self._note_use(session, key, now)
            return principal

    def _note_use(self, session: Session, key: ApiKey, now: datetime) -> None:
        """Remember the hour. At most one write per key, hour and process."""
        hour = now.replace(minute=0, second=0, microsecond=0)
        with self._used_lock:
            if self._used.get(key.id) == hour:
                return
            self._used[key.id] = hour
        if key.last_used_at is not None and key.last_used_at >= hour:
            return
        try:
            session.execute(
                update(ApiKey)
                .where(ApiKey.id == key.id)
                .values(last_used_at=hour)
                .execution_options(synchronize_session=False)
            )
            session.commit()
        except OperationalError:  # busy: no reason to refuse the request
            session.rollback()


class Requires:
    """Dependency of a route: the caller, if the key has the scope. ``None``: any valid key."""

    def __init__(self, scope: Scope | None) -> None:
        self.scope = scope

    async def __call__(self, request: Request) -> Principal:
        principal: Principal = request.state.principal
        if self.scope is not None and self.scope not in principal.scopes:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, f"this needs a key with the scope {self.scope.value!r}"
            )
        return principal


async def slow_request(request: Request) -> AsyncIterator[None]:
    """Dependency of routes that calculate for long: takes one of a limited number of places."""
    places: Places = request.app.state.places
    workspace_id = request.state.principal.workspace_id
    if not await places.take(workspace_id):
        raise _too_many(5, "too many calculations at once; try again in a moment")
    try:
        yield
    finally:
        places.give_back(workspace_id)


SLOW: Final = [Depends(slow_request)]
AnyKey = Annotated[Principal, Depends(Requires(None))]
Reporter = Annotated[Principal, Depends(Requires(Scope.INGEST))]
Reader = Annotated[Principal, Depends(Requires(Scope.READ))]
Admin = Annotated[Principal, Depends(Requires(Scope.ADMIN))]
