"""Exgentic Agent LLM Traces v2 (chat-only) mapper. **Source is review_required.**

Exercised only against a synthetic, schema-shaped fixture until rights are cleared. Field names
follow the dataset card and its build script at revision ccd4c607 (``spans[].start_time``,
``end_time``, ``status.code``, ``attributes['gen_ai.*']``).

- model_call ``exgentic_chat_v2_shifted``: span start_time -> end_time. Upstream dropped failed
  retry spans and shifted later timestamps, so every record carries the
  ``timeline_shifted_failed_retries_removed`` flag and completion is only ``observed``.
No session records: ``execution_time`` semantics are unverified and tool/agent spans were removed.
Dropped: every ``gen_ai.input.messages`` / ``output.messages`` / ``system_instructions`` /
``tool.definitions`` attribute and ``gen_ai.response.id``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import ClassVar

from eta_schemas import (
    CompletionVerification,
    HistoryRecord,
    Outcome,
    TargetType,
    TimestampQuality,
)

from eta_data_sources.parsers.base import (
    Parsed,
    ParseItem,
    Rejection,
    as_dict,
    as_list,
    h,
    iso_to_dt,
    load_json_lines,
    num,
    seconds_between,
    short,
)

_SRC = "exgentic"
FLAG = "timeline_shifted_failed_retries_removed"


class ExgenticChatV2Parser:
    parser_id: ClassVar[str] = "exgentic_chat_v2"
    version: ClassVar[str] = "1.0.0"

    def parse(self, lines: Iterable[tuple[int, str]]) -> Iterator[ParseItem]:
        for line_no, row in load_json_lines(lines):
            if not isinstance(row, dict):
                yield Rejection(line_no, "corrupt_json")
                continue
            sid = row.get("session_id")
            if not isinstance(sid, str) or not sid:
                yield Rejection(line_no, "missing_identity")
                continue
            group = h(_SRC, "session", sid)
            for i, span in enumerate(as_list(row.get("spans"))):
                if not isinstance(span, dict):
                    yield Rejection(line_no, "corrupt_span", h(group, i))
                    continue
                key = f"exgentic/s/{group}/c{i}"
                start, end = iso_to_dt(span.get("start_time")), iso_to_dt(span.get("end_time"))
                if start is None:
                    yield Rejection(line_no, "missing_timestamp", h(key))
                    continue
                attrs = as_dict(span.get("attributes"))
                status = as_dict(span.get("status"))
                failed = status.get("code") == 2 or attrs.get("error.type") is not None
                yield Parsed(
                    line_no,
                    HistoryRecord(
                        record_key=key,
                        group_key=group,
                        target_type=TargetType.MODEL_CALL,
                        time_semantics="exgentic_chat_v2_shifted",
                        reference_time=start,
                        started_at=start,
                        ended_at=end,
                        duration_seconds=seconds_between(start, end),
                        timestamp_quality=TimestampQuality.ISO_MS,
                        outcome=Outcome.FAILURE if failed else Outcome.SUCCESS,
                        completion_verification=CompletionVerification.OBSERVED,
                        provider=short(attrs.get("gen_ai.provider.name")),
                        model_id=short(attrs.get("gen_ai.request.model"), 120),
                        harness=short(row.get("harness")),
                        task_category=short(row.get("benchmark")),
                        features={
                            "input_tokens": num(attrs.get("gen_ai.usage.input_tokens")),
                            "max_tokens": num(attrs.get("gen_ai.request.max_tokens")),
                        },
                        post_hoc={
                            "output_tokens": num(attrs.get("gen_ai.usage.output_tokens")),
                            "error_type": short(attrs.get("error.type")),
                        },
                        quality_flags=[FLAG],
                    ),
                )
