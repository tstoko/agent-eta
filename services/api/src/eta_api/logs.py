"""One JSON object per line, with nothing in it that a client chose.

Messages are fixed texts written in this code base, values are passed as ``fields``. An exception is
reduced to its type and to where it happened: its text can hold event data, for example the
parameters of a failed SQL statement.
"""

from __future__ import annotations

import json
import logging
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Final, TextIO

_HANDLER: Final = "eta-json"
#: Innermost frames named for an exception.
_FRAMES: Final = 8


def where(tb: TracebackType | None) -> list[str]:
    """``file:line function`` of the innermost frames; no source text and no values."""
    frames = traceback.extract_tb(tb)[-_FRAMES:]
    return [f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in frames]


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        line |= getattr(record, "fields", {})
        if record.exc_info and record.exc_info[0] is not None:
            line["error"] = record.exc_info[0].__name__
            line["where"] = where(record.exc_info[2])
        return json.dumps(line, default=str)


class _Stderr(logging.StreamHandler[TextIO]):
    """Whatever ``sys.stderr`` is when a line is written."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self) -> TextIO:
        return sys.stderr

    @stream.setter
    def stream(self, value: TextIO) -> None: ...


def configure(level: str) -> None:
    """Log as JSON. Also when somebody else started the server, as the container does: uvicorn's own
    access log prints whole addresses, with the identifiers in them, so it is switched off."""
    ours = logging.getLogger("eta_api")
    ours.setLevel(level.upper())
    if not any(h.get_name() == _HANDLER for h in ours.handlers):
        handler = _Stderr()
        handler.set_name(_HANDLER)
        handler.setFormatter(JsonFormatter())
        ours.addHandler(handler)
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        for existing in logging.getLogger(name).handlers:
            existing.setFormatter(JsonFormatter())


def write(logger: logging.Logger, level: int, message: str, **fields: Any) -> None:
    logger.log(level, message, extra={"fields": fields})
