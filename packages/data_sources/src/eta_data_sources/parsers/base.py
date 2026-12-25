"""Parser contract shared by all source mappers.

Parsers are pure, deterministic and streaming: they read upstream lines and yield either a
metadata-only ``HistoryRecord`` or a ``Rejection``. They build records from an explicit
whitelist of fields, so upstream content (prompts, outputs, tool I/O, reasoning) is never copied.
Rejections carry a reason code and a hash reference only, never the raw line.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Protocol

from eta_schemas import HistoryRecord


@dataclass(frozen=True)
class Parsed:
    line_no: int
    record: HistoryRecord


@dataclass(frozen=True)
class Rejection:
    line_no: int
    reason: str
    ref: str | None = None


ParseItem = Parsed | Rejection


class Parser(Protocol):
    parser_id: ClassVar[str]
    version: ClassVar[str]

    def parse(self, lines: Iterable[tuple[int, str]]) -> Iterator[ParseItem]: ...


def h(*parts: object, n: int = 24) -> str:
    """Stable short hash for upstream identifiers (never store them verbatim)."""
    return hashlib.sha256(
        "|".join(str(p) for p in parts).encode(errors="surrogatepass")
    ).hexdigest()[:n]


def ms_to_dt(ms: int | float | None) -> datetime | None:
    """Moment of an epoch time in milliseconds; None if there is no such moment."""
    if ms is None or isinstance(ms, bool):
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, tz=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def iso_to_dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None  # naive timestamps are ambiguous: treat as missing, never assume UTC
        return dt.astimezone(UTC)
    except (ValueError, OverflowError):
        return None  # whatever it is, its text must not end up in an error message


def seconds_between(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return (end - start).total_seconds()


def short(value: Any, limit: int = 80) -> str | None:
    """Categorical string or None; longer strings are treated as content and dropped."""
    if value is None or not isinstance(value, str):
        return None
    if len(value) > limit or "\0" in value or (not value.isascii() and _has_surrogate(value)):
        return None
    return value


def _has_surrogate(value: str) -> bool:
    return any("\ud800" <= c <= "\udfff" for c in value)


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def num(value: Any) -> int | float | None:
    """A number that can be stored and calculated with, or None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value if abs(value) <= _LARGEST else None  # also false for "not a number"


#: Also a clock in nanoseconds since 1970 is smaller.
_LARGEST = 2**63 - 1


def load_json_lines(lines: Iterable[tuple[int, str]]) -> Iterator[tuple[int, Any]]:
    """Yield (line_no, obj) or (line_no, None) for corrupt lines."""
    for line_no, text in lines:
        if not text.strip():
            continue
        try:
            yield line_no, json.loads(text)
        except json.JSONDecodeError:
            yield line_no, None


def open_lines(path: Path, compression: str = "none") -> Iterator[tuple[int, str]]:
    """Stream (1-based line number, text) from a local artifact with bounded memory."""
    if compression == "zstd":
        import zstandard

        raw = path.open("rb")
        stream: io.TextIOBase = io.TextIOWrapper(
            zstandard.ZstdDecompressor().stream_reader(raw), encoding="utf-8"
        )
    elif compression == "gzip":
        stream = io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8")  # noqa: SIM115
    else:
        stream = path.open(encoding="utf-8")
    with stream:
        yield from enumerate(stream, 1)
