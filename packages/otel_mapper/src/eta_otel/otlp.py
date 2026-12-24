"""Reads OTLP/JSON trace files (OTLP specification, "JSON Protobuf Encoding").

One ``ExportTraceServiceRequest`` object, or one per line as the OpenTelemetry Collector's
``file`` exporter writes. Ids are hex, enums are integers, 64-bit integers are strings, and
unknown fields are ignored. Only what the mapping reads is kept: not span names, status messages
or exception messages.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eta_otel.mapping import Link, SpanRecord

_TRACE_ID = re.compile(r"[0-9a-fA-F]{32}")
_SPAN_ID = re.compile(r"[0-9a-fA-F]{16}")
_STATUS_ERROR = 2


class OtlpError(ValueError):
    """The file is not OTLP JSON. The message never quotes the file."""


@dataclass
class OtlpFile:
    spans: list[SpanRecord] = field(default_factory=list)
    #: Spans without a usable trace or span id.
    invalid: int = 0


def read_otlp_json(path: str | Path) -> OtlpFile:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise OtlpError("not a UTF-8 text file (binary OTLP is not supported)") from exc
    return parse_otlp_json(text)


def parse_otlp_json(text: str) -> OtlpFile:
    result = OtlpFile()
    for request in _documents(text):
        resource_spans = request.get("resourceSpans") if isinstance(request, dict) else None
        if not isinstance(resource_spans, list):
            raise OtlpError("no resourceSpans: this is not an OTLP JSON trace export")
        for resource in _dicts(resource_spans):
            for scope in _dicts(resource.get("scopeSpans")):
                for raw in _dicts(scope.get("spans")):
                    span = _span(raw)
                    if span is None:
                        result.invalid += 1
                    else:
                        result.spans.append(span)
    return result


def _documents(text: str) -> Iterator[Any]:
    try:
        yield json.loads(text)
        return
    except ValueError:
        pass
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise OtlpError("the file is empty")
    for number, line in enumerate(lines, 1):
        try:
            yield json.loads(line)
        except ValueError as exc:
            raise OtlpError(f"line {number} is not JSON") from exc


def _dicts(value: object) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _span(raw: dict[str, Any]) -> SpanRecord | None:
    trace_id = _hex(raw.get("traceId"), _TRACE_ID)
    span_id = _hex(raw.get("spanId"), _SPAN_ID)
    if trace_id is None or span_id is None:
        return None
    status = raw.get("status")
    exception_types: list[str] = []
    for event in _dicts(raw.get("events")):
        if event.get("name") == "exception":
            kind = _attributes(event.get("attributes")).get("exception.type")
            if isinstance(kind, str):
                exception_types.append(kind)
    links = []
    for link in _dicts(raw.get("links")):
        link_trace = _hex(link.get("traceId"), _TRACE_ID)
        link_span = _hex(link.get("spanId"), _SPAN_ID)
        if link_trace and link_span:
            links.append(Link(link_trace, link_span, _attributes(link.get("attributes"))))
    end = _int(raw.get("endTimeUnixNano"))
    return SpanRecord(
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=_hex(raw.get("parentSpanId"), _SPAN_ID),
        start_ns=_int(raw.get("startTimeUnixNano")) or 0,
        end_ns=end or None,  # zero: not ended
        attributes=_attributes(raw.get("attributes")),
        error=isinstance(status, dict)
        and status.get("code") in (_STATUS_ERROR, "STATUS_CODE_ERROR"),
        exception_types=tuple(exception_types),
        links=tuple(links),
    )


def _hex(value: object, pattern: re.Pattern[str]) -> str | None:
    if not isinstance(value, str) or not pattern.fullmatch(value) or not value.strip("0"):
        return None
    return value.lower()


def _int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    return number if 0 <= number < 2**64 else None


def _attributes(value: object) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for pair in _dicts(value):
        key, any_value = pair.get("key"), pair.get("value")
        if isinstance(key, str) and isinstance(any_value, dict):
            found[key] = _value(any_value)
    return found


def _value(any_value: dict[str, Any]) -> Any:
    """Scalars and arrays of scalars; maps and bytes are never needed."""
    if "stringValue" in any_value:
        value = any_value["stringValue"]
        return value if isinstance(value, str) else None
    if "boolValue" in any_value:
        return any_value["boolValue"] is True
    if "intValue" in any_value:
        try:
            return int(any_value["intValue"])
        except (TypeError, ValueError):
            return None
    if "doubleValue" in any_value:
        number = any_value["doubleValue"]
        return number if isinstance(number, int | float) else None
    if "arrayValue" in any_value and isinstance(any_value["arrayValue"], dict):
        items = _dicts(any_value["arrayValue"].get("values"))
        return [_value(v) for v in items if "arrayValue" not in v]
    return None
