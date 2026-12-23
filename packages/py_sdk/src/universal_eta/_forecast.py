"""Reads ``GET /v1/tasks/{id}/forecast`` (TECHNICAL_SPEC.md §8).

Numbers are passed on exactly as the server gives them, or not at all: a missing, negative or
non-numeric quantile stays ``None``. When there is no estimate, ``reason`` says why.
"""

from __future__ import annotations

import math
import urllib.error
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any
from urllib.parse import quote

from universal_eta._events import is_identifier
from universal_eta._transport import NETWORK_ERRORS, Http, parse_json

_EMPTY: Mapping[str, Any] = MappingProxyType({})


@dataclass(frozen=True)
class TaskForecast:
    """A forecast, or the reason there is none.

    ``reason`` is ``None`` when at least one remaining-time quantile is present. Otherwise it is
    the server's reason, or one of: ``disabled``, ``invalid_task_id``, ``unreachable``,
    ``timeout``, ``endpoint_not_found``, ``task_not_found``, ``http_<status>``,
    ``invalid_response``, ``no_estimate``.
    """

    task_id: str
    reason: str | None = None
    remaining_seconds: Mapping[str, float | None] = field(default_factory=lambda: _EMPTY)
    predicted_start_at: Mapping[str, str] = field(default_factory=lambda: _EMPTY)
    predicted_finish_at: Mapping[str, str] = field(default_factory=lambda: _EMPTY)
    status: str | None = None
    as_of: str | None = None
    method: str | None = None
    source_type: str | None = None
    effective_sample_size: float | None = None
    confidence_label: str | None = None
    confidence_reason: str | None = None
    predictor_version: str | None = None
    assumptions: tuple[str, ...] = ()
    #: The whole response body, including fields this version does not know about.
    raw: Mapping[str, Any] = field(default_factory=lambda: _EMPTY)

    @property
    def available(self) -> bool:
        return any(v is not None for v in self.remaining_seconds.values())


def fetch_forecast(http: Http, task_id: str, quantiles: Iterable[float]) -> TaskForecast:
    def none(reason: str) -> TaskForecast:
        return TaskForecast(task_id=task_id, reason=reason)

    if not is_identifier(task_id):
        return none("invalid_task_id")
    try:
        wanted = ",".join(f"{float(q):g}" for q in quantiles)
        path = f"/v1/tasks/{quote(task_id, safe='')}/forecast?quantiles={wanted}"
        status, body = http.request("GET", path)
        data = parse_json(body)
        if status == 404:
            detail = data.get("detail") if isinstance(data, dict) else None
            # FastAPI's answer for a route that does not exist is exactly "Not Found".
            return none("endpoint_not_found" if detail == "Not Found" else "task_not_found")
        if status != 200:
            return none(f"http_{status}")
        if not isinstance(data, dict):
            return none("invalid_response")
        return _parse(task_id, data)
    except TimeoutError:
        return none("timeout")
    except urllib.error.URLError as exc:
        return none("timeout" if isinstance(exc.reason, TimeoutError) else "unreachable")
    except NETWORK_ERRORS:
        return none("unreachable")
    except Exception:  # a forecast read must never break the host
        return none("invalid_response")


def _parse(task_id: str, data: dict[str, Any]) -> TaskForecast:
    remaining = {k: _seconds(v) for k, v in _mapping(data.get("remaining_seconds")).items()}
    reason = None
    if all(v is None for v in remaining.values()):
        given = (data.get(k) for k in ("reason", "unavailable_reason", "confidence_reason"))
        reason = next((r for r in given if isinstance(r, str) and r), "no_estimate")
    assumptions = data.get("assumptions")
    return TaskForecast(
        task_id=task_id,
        reason=reason,
        remaining_seconds=remaining,
        predicted_start_at=_times(data.get("predicted_start_at")),
        predicted_finish_at=_times(data.get("predicted_finish_at")),
        status=_text(data.get("status")),
        as_of=_text(data.get("as_of")),
        method=_text(data.get("method")),
        source_type=_text(data.get("source_type")),
        effective_sample_size=_seconds(data.get("effective_sample_size")),
        confidence_label=_text(data.get("confidence_label")),
        confidence_reason=_text(data.get("confidence_reason")),
        predictor_version=_text(data.get("predictor_version")),
        assumptions=tuple(a for a in assumptions if isinstance(a, str))
        if isinstance(assumptions, list)
        else (),
        raw=data,
    )


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _times(value: object) -> dict[str, str]:
    return {k: v for k, v in _mapping(value).items() if isinstance(v, str)}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _seconds(value: object) -> float | None:
    """A finite, non-negative number, or ``None``."""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None
