"""Canonical *historical* records (DATA_INGESTION.md §4).

A ``HistoryRecord`` is one metadata-only observation of a timed unit of work (an agent session,
a model call or a tool call) projected from an imported source. It never carries prompt,
response, reasoning or tool I/O text. Fields that a source does not provide stay ``None`` and are
listed in ``missing`` with a reason; nothing is back-filled or guessed.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from eta_schemas.events import UtcDatetime

HISTORY_SCHEMA_VERSION: Final = "history-1.0"

#: Scalar values allowed in ``features`` / ``post_hoc``. Strings are capped so free text cannot
#: slip through: anything longer is a content leak, not a categorical feature.
MAX_FEATURE_STRING: Final = 80
FeatureValue = int | float | bool | Annotated[str, StringConstraints(max_length=80)] | None


class TargetType(StrEnum):
    AGENT_SESSION = "agent_session"
    MODEL_CALL = "model_call"
    TOOL_CALL = "tool_call"


class Outcome(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"


class CompletionVerification(StrEnum):
    #: The source explicitly reports how the unit finished (finish_reason, exit code, ...).
    CONFIRMED = "confirmed"
    #: An end event was observed in a log, but no explicit success/finish flag exists.
    OBSERVED = "observed"
    #: Completion derived by a documented rule; never used as a success label by default.
    INFERRED = "inferred"
    UNVERIFIED = "unverified"


class TimestampQuality(StrEnum):
    EPOCH_MS = "epoch_ms"
    ISO_MS = "iso_ms"
    #: Durations from a monotonic clock; no absolute start/end available.
    MONOTONIC_NS = "monotonic_ns"
    #: Duration reported by the source without the underlying timestamps.
    REPORTED_DURATION = "reported_duration"
    #: Absolute time whose meaning (start? end? export?) the source does not define.
    UNVERIFIED_ANCHOR = "unverified_anchor"


Key = Annotated[
    str, StringConstraints(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:/\-]+$")
]
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16,64}$")]


class HistoryRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = HISTORY_SCHEMA_VERSION
    #: Stable source-local key built only from hashed upstream identifiers.
    record_key: Key
    parent_record_key: Key | None = None
    #: Hash of the session/run the record belongs to; used for grouped splits.
    group_key: Hash
    #: Hash of the (already pseudonymous) upstream user/account, if any.
    actor_key: Hash | None = None
    target_type: TargetType
    #: Source-specific identifier of how the duration was measured (documented per mapper).
    time_semantics: Annotated[str, StringConstraints(max_length=80)]
    #: The time used for time-separated splits: earliest absolute time tied to the record.
    reference_time: UtcDatetime
    started_at: UtcDatetime | None = None
    ended_at: UtcDatetime | None = None
    duration_seconds: float | None = None
    timestamp_quality: TimestampQuality
    outcome: Outcome
    completion_verification: CompletionVerification
    provider: Annotated[str, StringConstraints(max_length=80)] | None = None
    model_id: Annotated[str, StringConstraints(max_length=120)] | None = None
    harness: Annotated[str, StringConstraints(max_length=80)] | None = None
    task_category: Annotated[str, StringConstraints(max_length=80)] | None = None
    #: Known when the unit *starts*; the only values a forecaster may condition on.
    features: dict[str, FeatureValue] = Field(default_factory=dict)
    #: Known only after the unit ends (output tokens, tool counts, ...). Never a forecast feature.
    post_hoc: dict[str, FeatureValue] = Field(default_factory=dict)
    #: Field name -> why it is missing (e.g. "not_in_source", "monotonic_clock_only").
    missing: dict[str, Annotated[str, StringConstraints(max_length=80)]] = Field(
        default_factory=dict
    )
    quality_flags: list[Annotated[str, StringConstraints(max_length=80)]] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _consistent(self) -> HistoryRecord:
        overlap = set(self.features) & set(self.post_hoc)
        if overlap:
            raise ValueError(f"keys in both features and post_hoc: {sorted(overlap)}")
        return self

    @property
    def is_success_label(self) -> bool:
        """Eligible as a *successful duration* observation (no censored/failed/unknown)."""
        return (
            self.outcome is Outcome.SUCCESS
            and self.completion_verification
            in (CompletionVerification.CONFIRMED, CompletionVerification.OBSERVED)
            and self.duration_seconds is not None
        )
