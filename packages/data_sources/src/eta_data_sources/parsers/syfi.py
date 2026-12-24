"""SyFI TraceLab mapper (one LLM round per JSONL line; sessions aggregated at end of stream).

- model_call ``syfi_client_observed_generation``: from the latest input event (user_message /
  tool_result) at or before the first output event, to the last output event (reasoning, text,
  tool_call, usage_report) in the round. Client-log timestamps. No explicit finish flag, so
  completion is ``observed``. Rounds without an input event are rejected (no defensible start).
- tool_call ``syfi_client_tool_wall``: ``emitted_at`` -> ``result_at`` (``tool_wall_latency_ms``);
  ``is_error`` -> failure. Missing ``result_at`` -> unknown/unverified (censored).
- agent_session ``syfi_session_span``: earliest round start to latest round/tool end of the
  session; outcome unknown (no session finish signal upstream).
Kept: token counts, char counts (no text), tool names, model, harness (claude|codex).
Dropped: ``project``, ``round_id``, ``trace_key``, ``tool_call_id`` (identifiers are hashed).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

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
    as_list,
    h,
    iso_to_dt,
    load_json_lines,
    num,
    seconds_between,
    short,
)

_SRC = "syfi"
_INPUT = {"user_message", "tool_result"}
_OUTPUT = {"reasoning", "text", "tool_call", "usage_report"}


@dataclass
class _SessionAgg:
    group: str
    actor: str | None
    harness: str | None
    start: datetime
    end: datetime
    rounds: int = 0
    tools: int = 0
    models: set[str] = field(default_factory=set)


class SyfiParser:
    parser_id: ClassVar[str] = "syfi_rounds_v1"
    version: ClassVar[str] = "1.0.0"

    def parse(self, lines: Iterable[tuple[int, str]]) -> Iterator[ParseItem]:
        sessions: dict[str, _SessionAgg] = {}
        last_line = 0
        for line_no, row in load_json_lines(lines):
            last_line = line_no
            if not isinstance(row, dict):
                yield Rejection(line_no, "corrupt_json")
                continue
            sid, rnd = row.get("session_id"), num(row.get("round_index"))
            if not isinstance(sid, str) or not sid or rnd is None:
                yield Rejection(line_no, "missing_identity")
                continue
            group = h(_SRC, "session", sid)
            yield from self._round(line_no, row, group, int(rnd), sessions)
        # Session records come last so resumed imports can always re-derive them.
        final_line = last_line + 1
        for agg in sorted(sessions.values(), key=lambda a: a.group):
            yield Parsed(
                final_line,
                HistoryRecord(
                    record_key=f"syfi/s/{agg.group}",
                    group_key=agg.group,
                    actor_key=agg.actor,
                    target_type=TargetType.AGENT_SESSION,
                    time_semantics="syfi_session_span",
                    reference_time=agg.start,
                    started_at=agg.start,
                    ended_at=agg.end,
                    duration_seconds=seconds_between(agg.start, agg.end),
                    timestamp_quality=TimestampQuality.ISO_MS,
                    outcome=Outcome.UNKNOWN,
                    completion_verification=CompletionVerification.UNVERIFIED,
                    harness=agg.harness,
                    features={"harness": agg.harness},
                    post_hoc={
                        "n_rounds": agg.rounds,
                        "n_tool_calls": agg.tools,
                        "n_models": len(agg.models),
                    },
                    missing={"outcome": "no_session_finish_signal_in_source"},
                ),
            )

    def _round(
        self,
        line_no: int,
        row: dict[str, Any],
        group: str,
        rnd: int,
        sessions: dict[str, _SessionAgg],
    ) -> Iterator[ParseItem]:
        key = f"syfi/s/{group}/r{rnd}"
        events: list[tuple[datetime, str]] = []
        for e in as_list(row.get("timing_events")):
            if isinstance(e, dict):
                ts = iso_to_dt(e.get("timestamp"))
                if ts is not None and isinstance(e.get("event_type"), str):
                    events.append((ts, e["event_type"]))
        events.sort()
        outputs = [ts for ts, et in events if et in _OUTPUT]
        if not outputs:
            yield Rejection(line_no, "no_output_event", h(key))
            return
        first_out = outputs[0]
        inputs = [ts for ts, et in events if et in _INPUT and ts <= first_out]
        if not inputs:
            yield Rejection(line_no, "no_input_event_before_output", h(key))
            return
        start, end = inputs[-1], outputs[-1]
        harness = short(row.get("provider"))
        actor = h(_SRC, "user", row["user"]) if row.get("user") else None
        tools = [t for t in as_list(row.get("tools")) if isinstance(t, dict)]
        model = short(row.get("model"), 120)

        agg = sessions.get(group)
        if agg is None:
            agg = sessions[group] = _SessionAgg(group, actor, harness, start, end)
        agg.rounds += 1
        agg.start, agg.end = min(agg.start, start), max(agg.end, end)
        if model:
            agg.models.add(model)

        yield Parsed(
            line_no,
            HistoryRecord(
                record_key=key,
                parent_record_key=f"syfi/s/{group}",
                group_key=group,
                actor_key=actor,
                target_type=TargetType.MODEL_CALL,
                time_semantics="syfi_client_observed_generation",
                reference_time=start,
                started_at=start,
                ended_at=end,
                duration_seconds=seconds_between(start, end),
                timestamp_quality=TimestampQuality.ISO_MS,
                outcome=Outcome.SUCCESS,
                completion_verification=CompletionVerification.OBSERVED,
                model_id=model,
                harness=harness,
                features={
                    "input_tokens": num(row.get("input_tokens_total")),
                    "prefix_tokens": num(row.get("prefix_tokens")),
                    "newly_append_tokens": num(row.get("newly_append_tokens")),
                    "current_input_chars": num(row.get("current_input_chars")),
                    "first_input_event_type": short(row.get("first_input_event_type")),
                    "round_index": rnd,
                },
                post_hoc={
                    "output_tokens": num(row.get("output_tokens")),
                    "reasoning_output_tokens": num(row.get("reasoning_output_tokens")),
                    "n_tool_calls": len(tools),
                },
                missing={"provider": "harness_only_in_source"},
            ),
        )
        for t in tools:
            idx = num(t.get("tool_index"))
            tkey = f"{key}/t{idx if idx is not None else len(tools)}"
            emitted, result = iso_to_dt(t.get("emitted_at")), iso_to_dt(t.get("result_at"))
            if emitted is None:
                yield Rejection(line_no, "missing_timestamp", h(tkey))
                continue
            agg.tools += 1
            if result is not None:
                agg.end = max(agg.end, result)
            if result is None:
                out, comp = Outcome.UNKNOWN, CompletionVerification.UNVERIFIED
            elif t.get("is_error") is True:
                out, comp = Outcome.FAILURE, CompletionVerification.OBSERVED
            else:
                out, comp = Outcome.SUCCESS, CompletionVerification.OBSERVED
            yield Parsed(
                line_no,
                HistoryRecord(
                    record_key=tkey,
                    parent_record_key=key,
                    group_key=group,
                    actor_key=actor,
                    target_type=TargetType.TOOL_CALL,
                    time_semantics="syfi_client_tool_wall",
                    reference_time=emitted,
                    started_at=emitted,
                    ended_at=result,
                    duration_seconds=seconds_between(emitted, result),
                    timestamp_quality=TimestampQuality.ISO_MS,
                    outcome=out,
                    completion_verification=comp,
                    harness=harness,
                    features={
                        "tool_name": short(t.get("tool_name")),
                        "input_chars": num(t.get("input_chars")),
                    },
                    post_hoc={
                        "result_chars": num(t.get("result_chars")),
                        "tool_internal_latency_ms": num(t.get("tool_internal_latency_ms")),
                    },
                ),
            )
