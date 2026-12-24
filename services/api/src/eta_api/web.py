"""Response headers, and the built dashboard served from the API's own origin."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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


class HttpGuard:
    """Limits request bodies and sets headers that belong on every answer.

    Plain ASGI: Starlette's function middleware passes every chunk of a response through a queue
    and a task of its own, which long-lived streams would keep occupied.
    """

    def __init__(self, app: ASGIApp, max_request_bytes: int) -> None:
        self.app, self.max_request_bytes = app, max_request_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        length = Headers(scope=scope).get("content-length")
        if length is not None and length.isdigit() and int(length) > self.max_request_bytes:
            too_large = JSONResponse(
                status_code=413,
                content={"detail": f"request body exceeds {self.max_request_bytes} bytes"},
            )
            await too_large(scope, receive, send)
            return
        private = scope["path"].startswith("/v1/")

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                if private:  # nobody's data stays in a cache after the key is gone
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, with_headers)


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
            # Their names contain a hash of the content.
            cache = "public, max-age=31536000, immutable"
            return FileResponse(file, headers={**_PAGE_HEADERS, "Cache-Control": cache})
        return FileResponse(
            folder / "index.html", headers={**_PAGE_HEADERS, "Cache-Control": "no-cache"}
        )
