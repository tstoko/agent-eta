from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text

from eta_api import __version__
from eta_api.db import Database
from eta_api.deps import get_db

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
def readyz(db: Annotated[Database, Depends(get_db)]) -> JSONResponse:
    try:
        with db.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            conn.execute(text("SELECT 1 FROM events LIMIT 1"))
    except Exception as exc:  # pragma: no cover - exercised manually
        return JSONResponse(
            status_code=503, content={"status": "degraded", "reason": type(exc).__name__}
        )
    return JSONResponse(content={"status": "ready"})
