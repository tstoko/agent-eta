"""OpenTelemetry GenAI spans as Universal AI ETA events (metadata only).

Importing this needs no OpenTelemetry. The live span processor is in :mod:`eta_otel.live`.
"""

from eta_otel.capabilities import CAPABILITIES
from eta_otel.mapping import (
    MAPPING_VERSION,
    SEMCONV_COMMIT,
    SEMCONV_SCHEMA_URL,
    SEMCONV_VERSION,
    Link,
    MappingConfig,
    MappingResult,
    SpanRecord,
    map_spans,
)
from eta_otel.otlp import OtlpError, OtlpFile, read_otlp_json

__version__ = "0.1.0"
__all__ = [
    "CAPABILITIES",
    "MAPPING_VERSION",
    "SEMCONV_COMMIT",
    "SEMCONV_SCHEMA_URL",
    "SEMCONV_VERSION",
    "Link",
    "MappingConfig",
    "MappingResult",
    "OtlpError",
    "OtlpFile",
    "SpanRecord",
    "map_spans",
    "read_otlp_json",
]
