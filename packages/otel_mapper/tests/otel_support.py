"""Real OpenTelemetry spans for the tests, and the OTLP JSON a real encoder makes of them."""

from __future__ import annotations

import json
from typing import Any

from opentelemetry.exporter.otlp.json.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


def provider(*processors: SpanProcessor) -> tuple[TracerProvider, InMemorySpanExporter]:
    """A tracer provider of its own (never the global one) that also keeps finished spans."""
    memory = InMemorySpanExporter()
    tracer_provider = TracerProvider(shutdown_on_exit=False)
    for processor in processors:
        tracer_provider.add_span_processor(processor)
    tracer_provider.add_span_processor(SimpleSpanProcessor(memory))
    return tracer_provider, memory


def otlp_dict(memory: InMemorySpanExporter) -> dict[str, Any]:
    return encode_spans(memory.get_finished_spans()).to_dict()


def otlp_json(memory: InMemorySpanExporter) -> str:
    return json.dumps(otlp_dict(memory))
