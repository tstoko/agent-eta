"""What applies to every request, and the built dashboard served from the API's own origin."""

from __future__ import annotations

import logging
import re
import secrets
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.exc import DataError, IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as NoFreeConnectionError
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from eta_api import logs
from eta_api.auth import Principal

log = logging.getLogger("eta_api.access")

#: The database is busy or gone, or a simultaneous deletion took a row away.
_TRY_AGAIN: Final = (OperationalError, IntegrityError, NoFreeConnectionError)

DASHBOARD_PATH: Final = "/dashboard"
#: ``apps/dashboard/dist`` of the repository this file belongs to, if it does.
_REPOSITORY_BUILD: Final = Path(__file__).parents[4] / "apps" / "dashboard" / "dist"

#: Only the dashboard's own files, and only requests to this server. No inline code or styles, no
#: embedding in other pages, no form submission.
CONTENT_SECURITY_POLICY: Final = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
        "require-trusted-types-for 'script'",
        "trusted-types 'none'",
    )
)
_PAGE_HEADERS: Final = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
_NOT_BUILT: Final = (
    "<!doctype html><title>Dashboard not built</title>"
    "<p>The dashboard has not been built. Run <code>make web-setup dashboard</code> in the "
    "repository, or set <code>ETA_DASHBOARD_DIR</code> to a built copy, and reload."
)


class ResponseBrokenOffError(RuntimeError):
    """Ends a response that already began. Carries no details, because servers log it."""


async def invalid_request(_request: Request, exc: Exception) -> JSONResponse:
    """What is wrong and where, without repeating what was sent."""
    assert isinstance(exc, RequestValidationError)
    detail = [{name: e[name] for name in ("loc", "msg", "type")} for e in exc.errors()]
    return JSONResponse({"detail": detail}, 422)


class HttpGuard:
    """What applies to every request: size limit, authentication, headers, one log line, and an
    answer without details when something unexpected happens.

    Plain ASGI: Starlette's function middleware passes every chunk of a response through a queue
    and a task of its own, which long-lived streams would keep occupied.
    """

    def __init__(
        self,
        app: ASGIApp,
        max_request_bytes: int,
        authenticate: Callable[[Request], Principal],
    ) -> None:
        self.app, self.max_request_bytes = app, max_request_bytes
        self.authenticate = authenticate

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id, begun = secrets.token_hex(8), time.perf_counter()
        private = scope["path"].removeprefix(scope.get("root_path", "")).startswith("/v1/")
        principal: Principal | None = None
        answered: int | None = None

        async def with_headers(message: Message) -> None:
            nonlocal answered
            if message["type"] == "http.response.start":
                answered = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                if private:  # nobody's data stays in a cache after the key is gone
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        async def refuse(code: int, detail: str, headers: Mapping[str, str] | None = None) -> None:
            # Closed, because the body was not read: otherwise the client could go on sending it.
            closed = {} if scope["method"] in ("GET", "HEAD") else {"Connection": "close"}
            answer = JSONResponse({"detail": detail}, code, {**closed, **(headers or {})})
            await answer(scope, receive, with_headers)

        failure: BaseException | None = None
        try:
            length = Headers(scope=scope).get("content-length", "").lstrip("0")
            digits = len(str(self.max_request_bytes))
            if len(length) > digits or (
                length.isdecimal() and int(length) > self.max_request_bytes
            ):
                await refuse(413, self._too_large)
                return
            if "\0" in scope["path"] or b"%00" in scope.get("query_string", b""):
                await refuse(400, "the address contains a character that is not allowed")
                return
            if private:
                # Before the body is read: nobody without a key gets that much work done here.
                try:
                    principal = await run_in_threadpool(self.authenticate, Request(scope))
                except HTTPException as exc:
                    await refuse(exc.status_code, exc.detail, exc.headers)
                    return
                scope.setdefault("state", {})["principal"] = principal
            await self.app(scope, self._limited(receive), with_headers)
        except ClientDisconnect:
            return  # nobody is left to answer
        except Exception as exc:
            failure = exc
            if answered is not None:
                # Too late for another answer: break off, so that nobody takes it for complete.
                raise ResponseBrokenOffError from None
            if isinstance(exc, _TRY_AGAIN):
                detail = "the data is busy or has just changed; try again"
                await refuse(503, detail, {"Retry-After": "2"})
            elif isinstance(exc, DataError):
                await refuse(422, "the request contains a value that cannot be stored")
            else:
                await refuse(500, f"internal error; the server log has more under {request_id}")
        finally:
            fields: dict[str, Any] = {
                "request_id": request_id,
                "method": scope["method"],
                # The pattern, not the address: that can hold identifiers.
                "route": getattr(scope.get("route"), "path", None),
                "status": answered,
                "milliseconds": round(1000 * (time.perf_counter() - begun), 1),
            }
            if principal is not None:
                fields |= {"workspace_id": principal.workspace_id, "key_id": principal.key_id}
            level = logging.INFO
            if failure is not None:
                level = logging.ERROR
                fields |= {
                    "error": type(failure).__name__,
                    "where": logs.where(failure.__traceback__),
                }
            logs.write(log, level, "request", **fields)

    @property
    def _too_large(self) -> str:
        return f"request body exceeds {self.max_request_bytes} bytes"

    def _limited(self, receive: Receive) -> Receive:
        """Counts what actually arrives: a chunked body does not say its size in advance."""
        read = 0

        async def counted() -> Message:
            nonlocal read
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > self.max_request_bytes:
                    raise HTTPException(413, self._too_large, {"Connection": "close"})
            return message

        return counted


def find_dashboard(configured: Path | None) -> Path | None:
    """The folder of the built dashboard, or ``None`` if there is none."""
    folder = configured if configured is not None else _REPOSITORY_BUILD
    return folder.resolve() if (folder / "index.html").is_file() else None


def mount_dashboard(app: FastAPI, configured: Path | None) -> None:
    @app.get("/", include_in_schema=False)
    def root() -> Response:
        return RedirectResponse(f"{DASHBOARD_PATH}/")

    @app.get(f"{DASHBOARD_PATH}/{{path:path}}", include_in_schema=False)
    @app.get(DASHBOARD_PATH, include_in_schema=False)
    def dashboard(path: str = "") -> Response:
        """A built file, or the page itself: its addresses are resolved in the browser."""
        folder = find_dashboard(configured)
        if folder is None:
            return HTMLResponse(_NOT_BUILT, status_code=503, headers=_PAGE_HEADERS)
        if path.startswith("assets/"):
            file = (folder / path).resolve()
            if not file.is_relative_to(folder / "assets") or not file.is_file():
                return Response(status_code=404, headers=_PAGE_HEADERS)
            # A name with a hash of the content never means another content.
            hashed = re.search(r"-[A-Za-z0-9_-]{8}\.\w+$", file.name)
            cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
            return FileResponse(file, headers={**_PAGE_HEADERS, "Cache-Control": cache})
        return FileResponse(
            folder / "index.html", headers={**_PAGE_HEADERS, "Cache-Control": "no-cache"}
        )
