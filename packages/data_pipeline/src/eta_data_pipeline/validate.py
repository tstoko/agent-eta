"""Record-level quarantine rules and the content/secret guard (DATA_INGESTION.md §5.3, §5.7)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from eta_schemas import HistoryRecord, TargetType

MAX_DURATION = timedelta(days=30)
EARLIEST_PLAUSIBLE = datetime(2015, 1, 1, tzinfo=UTC)
#: Values that look like credentials, private keys, emails or absolute user paths.
SENSITIVE_PATTERNS = [
    re.compile(p)
    for p in (
        r"sk-[A-Za-z0-9_\-]{12,}",
        r"gh[pousr]_[A-Za-z0-9]{20,}",
        r"AKIA[0-9A-Z]{16}",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
        r"(/Users/|/home/|C:\\Users\\)[^/\\\s]+",
        r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}",
    )
]


def quarantine_reasons(rec: HistoryRecord, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(UTC)
    reasons: list[str] = []
    for name in ("reference_time", "started_at", "ended_at"):
        ts = getattr(rec, name)
        if ts is not None and (ts < EARLIEST_PLAUSIBLE or ts > now + timedelta(days=1)):
            reasons.append(f"impossible_timestamp:{name}")
    if rec.started_at and rec.ended_at and rec.ended_at < rec.started_at:
        reasons.append("end_before_start")
    d = rec.duration_seconds
    if d is not None:
        if d < 0:
            reasons.append("negative_duration")
        elif d == 0 and rec.target_type in (TargetType.MODEL_CALL, TargetType.AGENT_SESSION):
            reasons.append("zero_duration")
        elif d > MAX_DURATION.total_seconds():
            reasons.append("implausible_duration")
    reasons.extend(sensitive_value_reasons(rec))
    return sorted(set(reasons))


def sensitive_value_reasons(rec: HistoryRecord) -> list[str]:
    values: list[str] = []
    for bag in (rec.features, rec.post_hoc):
        values.extend(v for v in bag.values() if isinstance(v, str))
    values.extend(v for v in (rec.provider, rec.model_id, rec.harness, rec.task_category) if v)
    values.extend(rec.quality_flags)  # can quote a value of the source, such as a finish reason
    if any(p.search(v) for v in values for p in SENSITIVE_PATTERNS):
        return ["suspected_sensitive_value"]
    return []
