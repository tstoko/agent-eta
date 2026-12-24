"""Reads task and workflow forecasts (TECHNICAL_SPEC.md §8).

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


def exchange(
    http: Http,
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[str | None, dict[str, Any]]:
    """One request that never raises: ``(None, answer)``, or a reason and whatever came back."""
    try:
        status, raw = http.request(method, path, body, headers)
        data = parse_json(raw)
        fields = data if isinstance(data, dict) else {}
        if status == 404:
            # FastAPI's answer for a route that does not exist is exactly "Not Found".
            missing = fields.get("detail") == "Not Found"
            return "endpoint_not_found" if missing else "not_found", fields
        if status != 200:
            return f"http_{status}", fields
        return (None if isinstance(data, dict) else "invalid_response"), fields
    except TimeoutError:
        return "timeout", {}
    except urllib.error.URLError as exc:
        return "timeout" if isinstance(exc.reason, TimeoutError) else "unreachable", {}
    except NETWORK_ERRORS:
        return "unreachable", {}
    except Exception:  # talking to the server must never break the host
        return "invalid_response", {}


def fetch_forecast(http: Http, task_id: str, quantiles: Iterable[float]) -> TaskForecast:
    if not is_identifier(task_id):
        return TaskForecast(task_id=task_id, reason="invalid_task_id")
    try:
        path = f"/v1/tasks/{quote(task_id, safe='')}/forecast?quantiles={_joined(quantiles)}"
        reason, data = exchange(http, "GET", path)
        if reason is None:
            return _parse(task_id, data)
    except Exception:  # a forecast read must never break the host
        reason = "invalid_response"
    return TaskForecast(
        task_id=task_id, reason="task_not_found" if reason == "not_found" else reason
    )


def _joined(quantiles: Iterable[float]) -> str:
    return ",".join(f"{float(q):g}" for q in quantiles)


def _parse(task_id: str, data: dict[str, Any]) -> TaskForecast:
    remaining = {k: _seconds(v) for k, v in _mapping(data.get("remaining_seconds")).items()}
    reason = None
    if all(v is None for v in remaining.values()):
        given = (data.get(k) for k in ("reason", "unavailable_reason", "confidence_reason"))
        reason = next((r for r in given if isinstance(r, str) and r), "no_estimate")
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
        assumptions=_texts(data.get("assumptions")),
        raw=data,
    )


@dataclass(frozen=True)
class WorkflowTask:
    """One step of a forecast run. Times are the server's ISO 8601 strings (UTC)."""

    #: The key it is declared under, or else its task id.
    name: str
    task_id: str | None
    status: str | None
    #: Declared, but not reported in this run yet.
    planned: bool = False
    remaining_seconds: Mapping[str, float | None] = field(default_factory=lambda: _EMPTY)
    predicted_start_at: Mapping[str, str] = field(default_factory=lambda: _EMPTY)
    predicted_finish_at: Mapping[str, str] = field(default_factory=lambda: _EMPTY)
    #: Names of the unfinished steps it depends on.
    waiting_for: tuple[str, ...] = ()
    #: Share of simulated schedules in which it delays the workflow.
    criticality: float | None = None
    reason: str | None = None
    reason_detail: str | None = None


@dataclass(frozen=True)
class WorkflowForecast:
    """When one run of a workflow completes, or the reason there is no estimate.

    ``reason`` is the server's, or as for :class:`TaskForecast` with ``invalid_workflow_id`` and
    ``workflow_not_found``. ``tasks`` can hold forecasts of single steps even when the workflow
    as a whole has none.
    """

    workflow_id: str | None
    run_id: str | None = None
    reason: str | None = None
    reason_detail: str | None = None
    remaining_seconds: Mapping[str, float | None] = field(default_factory=lambda: _EMPTY)
    predicted_finish_at: Mapping[str, str] = field(default_factory=lambda: _EMPTY)
    status: str | None = None
    as_of: str | None = None
    tasks: tuple[WorkflowTask, ...] = ()
    #: Names of the steps most likely to delay the workflow, most important first.
    bottlenecks: tuple[str, ...] = ()
    #: The most frequent delaying path, in starting order.
    critical_path: tuple[str, ...] = ()
    #: Why this forecast differs from the previous one of the run.
    changes: tuple[str, ...] = ()
    confidence_label: str | None = None
    confidence_reason: str | None = None
    assumptions: tuple[str, ...] = ()
    raw: Mapping[str, Any] = field(default_factory=lambda: _EMPTY)

    @property
    def available(self) -> bool:
        return any(v is not None for v in self.remaining_seconds.values())

    def task(self, name: str) -> WorkflowTask | None:
        """The step with this name (or task id)."""
        return next((t for t in self.tasks if name in (t.name, t.task_id)), None)


def fetch_workflow_forecast(
    http: Http, workflow_id: str | None, run_id: str | None, quantiles: Iterable[float]
) -> WorkflowForecast:
    if workflow_id is None or not is_identifier(workflow_id):
        return WorkflowForecast(workflow_id, run_id, reason="invalid_workflow_id")
    try:
        path = f"/v1/workflows/{quote(workflow_id, safe='')}/forecast"
        path += f"?quantiles={_joined(quantiles)}"
        if run_id is not None:
            path += f"&run_id={quote(run_id, safe='')}"
        reason, data = exchange(http, "GET", path)
        if reason is None:
            return _parse_workflow(workflow_id, data)
    except Exception:  # a forecast read must never break the host
        reason = "invalid_response"
    if reason == "not_found":
        reason = "workflow_not_found"
    return WorkflowForecast(workflow_id, run_id, reason=reason)


def _parse_workflow(workflow_id: str, data: dict[str, Any]) -> WorkflowForecast:
    remaining = {k: _seconds(v) for k, v in _mapping(data.get("remaining_seconds")).items()}
    reason = None
    if all(v is None for v in remaining.values()):
        reason = _text(data.get("reason")) or "no_estimate"
    changes = [
        ": ".join(p for p in (_name(c), str(c.get("kind")), str(c.get("detail"))) if p)
        for c in _records(data.get("changes"))
    ]
    return WorkflowForecast(
        workflow_id=workflow_id,
        run_id=_text(data.get("run_id")),
        reason=reason,
        reason_detail=_text(data.get("reason_detail")),
        remaining_seconds=remaining,
        predicted_finish_at=_times(data.get("predicted_finish_at")),
        status=_text(data.get("status")),
        as_of=_text(data.get("as_of")),
        tasks=tuple(_workflow_task(t) for t in _records(data.get("tasks"))),
        bottlenecks=_names(data.get("bottlenecks")),
        critical_path=_names(_mapping(data.get("critical_path")).get("tasks")),
        changes=tuple(changes),
        confidence_label=_text(data.get("confidence_label")),
        confidence_reason=_text(data.get("confidence_reason")),
        assumptions=_texts(data.get("assumptions")),
        raw=data,
    )


def _workflow_task(t: dict[str, Any]) -> WorkflowTask:
    return WorkflowTask(
        name=_name(t),
        task_id=_text(t.get("task_id")),
        status=_text(t.get("status")),
        planned=t.get("planned") is True,
        remaining_seconds={k: _seconds(v) for k, v in _mapping(t.get("remaining_seconds")).items()},
        predicted_start_at=_times(t.get("predicted_start_at")),
        predicted_finish_at=_times(t.get("predicted_finish_at")),
        waiting_for=_names(t.get("waiting_for")),
        criticality=_seconds(t.get("criticality")),
        reason=_text(t.get("reason")),
        reason_detail=_text(t.get("reason_detail")),
    )


def _records(value: object) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _name(ref: dict[str, Any]) -> str:
    return _text(ref.get("task_key")) or _text(ref.get("task_id")) or ""


def _names(value: object) -> tuple[str, ...]:
    return tuple(_name(r) for r in _records(value))


def _texts(value: object) -> tuple[str, ...]:
    return tuple(v for v in value if isinstance(v, str)) if isinstance(value, list) else ()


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
