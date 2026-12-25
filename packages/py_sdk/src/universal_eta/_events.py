"""Builds canonical event schema v1 payloads with the standard library only.

The server validates a batch atomically, so one bad value would lose the whole batch. Every
caller-supplied value is therefore cleaned here; anything unusable becomes ``None`` rather than
a guess. The test suite validates the output against ``eta_schemas.CanonicalEvent``.
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import UTC, datetime
from typing import Any

SCHEMA_VERSION = "1.0"
SOURCE_NAME = "python-sdk"
TASK_TYPES = frozenset({"model_call", "agent_run", "tool_call", "user_defined"})
COMPLEXITY_BUCKETS = frozenset({"small", "medium", "large", "xlarge"})

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}")
_NOT_IDENTIFIER_CHAR = re.compile(r"[^A-Za-z0-9_.:\-]")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def is_identifier(value: object) -> bool:
    return isinstance(value, str) and _IDENTIFIER.fullmatch(value) is not None


def slug(value: object) -> str | None:
    """Turn a label into a schema identifier, or ``None`` if nothing usable remains."""
    if not isinstance(value, str):
        return None
    cleaned = _NOT_IDENTIFIER_CHAR.sub("_", value).lstrip("_.:-").rstrip("_")
    return cleaned[:128] or None


def exact_text(value: object, max_length: int) -> str | None:
    """For identities (provider, model): truncating would change what they name."""
    return value if isinstance(value, str) and 0 < len(value) <= max_length else None


def label_text(value: object, max_length: int) -> str | None:
    """For labels (category, tool name): a truncated label is still useful."""
    return value[:max_length] if isinstance(value, str) and value else None


def count(value: object) -> int | None:
    is_count = isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return value if is_count else None  # type: ignore[return-value]


def fraction(value: object) -> float | None:
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    return float(value) if math.isfinite(value) and 0 <= value <= 1 else None


def error_type(error: object) -> str | None:
    """The exception class name only. Messages and free-text strings are never sent."""
    if isinstance(error, BaseException):
        return type(error).__name__[:200]
    if isinstance(error, type) and issubclass(error, BaseException):
        return error.__name__[:200]
    return None


def build_event(
    *,
    event_type: str,
    run_id: str,
    task_id: str,
    sequence: int,
    attributes: dict[str, Any] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": new_id("evt"),
        "run_id": run_id,
        "task_id": task_id,
        "source_type": "sdk_instrumented",
        "source_name": SOURCE_NAME,
        "source_confidence": "instrumented",
        "event_type": event_type,
        "occurred_at": now,
        "observed_at": now,
        "sequence": sequence,
        "attributes": {k: v for k, v in (attributes or {}).items() if v is not None},
        **{k: v for k, v in fields.items() if v is not None},
    }
