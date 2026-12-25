"""FreeInference agentic trace mapper (one session per JSONL line, nested subagents).

Mapping (time semantics documented per target):
- agent_session ``fi_gateway_session_span``: session start_ms -> end_ms at the gateway.
  No session success flag upstream: outcome ``unknown`` / ``unverified`` (never a success label).
- model_call ``fi_gateway_request``: request start_ms -> end_ms at the gateway. ``finish_reason``
  present -> completion ``confirmed``.
- tool_call ``fi_tool_to_next_request_gap``: ``latency_ms`` is the gap until the next LLM request,
  not isolated tool execution; anchored at the emitting request's end.
Dropped: ``block_ids``, tool ``arguments``, ``tool_definition_names`` (count kept), ``user_id``
(hashed into actor_key), ``mutation`` details.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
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
    as_dict,
    as_list,
    h,
    load_json_lines,
    ms_to_dt,
    num,
    seconds_between,
    short,
)

_SRC = "fi"
_FAILURE_FINISH = {"error"}


class FreeInferenceParser:
    parser_id: ClassVar[str] = "freeinference_trace_v1"
    version: ClassVar[str] = "1.0.0"

    def parse(self, lines: Iterable[tuple[int, str]]) -> Iterator[ParseItem]:
        for line_no, obj in load_json_lines(lines):
            if not isinstance(obj, dict):
                yield Rejection(line_no, "corrupt_json")
                continue
            sid = obj.get("session_id")
            if not isinstance(sid, str) or not sid:
                yield Rejection(line_no, "missing_identity")
                continue
            actor = h(_SRC, "user", obj["user_id"]) if obj.get("user_id") else None
            yield from self._session(line_no, obj, sid, actor, parent_key=None, depth=0)

    def _session(
        self,
        line_no: int,
        s: dict[str, Any],
        sid: str,
        actor: str | None,
        parent_key: str | None,
        depth: int,
        root_group: str | None = None,
    ) -> Iterator[ParseItem]:
        # Nested subagents share the root session's group so grouped splits keep them together.
        group = root_group or h(_SRC, "session", sid)
        skey = f"fi/s/{group}" if parent_key is None else f"{parent_key}/sub"
        start, end = ms_to_dt(num(s.get("start_ms"))), ms_to_dt(num(s.get("end_ms")))
        harness = short(s.get("harness"))
        requests = as_list(s.get("requests"))
        if start is None:
            yield Rejection(line_no, "missing_timestamp", h(skey))
            return
        n_tools = sum(len(as_list(r.get("tool_calls"))) for r in requests if isinstance(r, dict))
        yield Parsed(
            line_no,
            HistoryRecord(
                record_key=skey,
                parent_record_key=parent_key,
                group_key=group,
                actor_key=actor,
                target_type=TargetType.AGENT_SESSION,
                time_semantics="fi_gateway_session_span",
                reference_time=start,
                started_at=start,
                ended_at=end,
                duration_seconds=seconds_between(start, end),
                timestamp_quality=TimestampQuality.EPOCH_MS,
                outcome=Outcome.UNKNOWN,
                completion_verification=CompletionVerification.UNVERIFIED,
                harness=harness,
                features={"subagent_depth": depth, "harness": harness},
                post_hoc={"n_requests": len(requests), "n_tool_calls": n_tools},
                missing={"outcome": "no_session_success_flag_in_source"},
            ),
        )
        for idx, r in enumerate(requests):
            if not isinstance(r, dict):
                yield Rejection(line_no, "corrupt_request", h(skey, idx))
                continue
            yield from self._request(line_no, r, skey, group, actor, harness, depth, idx)

    def _request(
        self,
        line_no: int,
        r: dict[str, Any],
        skey: str,
        group: str,
        actor: str | None,
        harness: str | None,
        depth: int,
        idx: int,
    ) -> Iterator[ParseItem]:
        step = num(r.get("step"))
        rkey = f"{skey}/r{step if step is not None else f'i{idx}'}"
        start, end = ms_to_dt(num(r.get("start_ms"))), ms_to_dt(num(r.get("end_ms")))
        if start is None:
            yield Rejection(line_no, "missing_timestamp", h(rkey))
            return
        finish = short(r.get("finish_reason"))
        if finish is None:
            outcome, completion = Outcome.UNKNOWN, CompletionVerification.UNVERIFIED
        elif finish in _FAILURE_FINISH:
            outcome, completion = Outcome.FAILURE, CompletionVerification.CONFIRMED
        else:
            outcome, completion = Outcome.SUCCESS, CompletionVerification.CONFIRMED
        ptok = as_dict(r.get("provider_tokens"))
        provider = short(r.get("provider"))
        tool_calls = as_list(r.get("tool_calls"))
        flags = [f"finish_reason:{finish}"] if finish not in (None, "stop", "tool_calls") else []
        yield Parsed(
            line_no,
            HistoryRecord(
                record_key=rkey,
                parent_record_key=skey,
                group_key=group,
                actor_key=actor,
                target_type=TargetType.MODEL_CALL,
                time_semantics="fi_gateway_request",
                reference_time=start,
                started_at=start,
                ended_at=end,
                duration_seconds=seconds_between(start, end),
                timestamp_quality=TimestampQuality.EPOCH_MS,
                outcome=outcome,
                completion_verification=completion,
                # Upstream providers are anonymised letters; namespace them so they are never
                # mistaken for real provider names.
                provider=f"fi_anon_{provider}" if provider else None,
                model_id=short(r.get("model"), 120),
                harness=harness,
                features={
                    "input_tokens": num(ptok.get("prompt")),
                    "cached_input_tokens": num(ptok.get("cached")),
                    "n_messages": num(r.get("n_messages")),
                    "n_tool_definitions": len(as_list(r.get("tool_definition_names"))),
                    "step": step,
                    "turn_index": num(r.get("turn_index")),
                    "step_trigger": short(r.get("step_trigger")),
                    "stream": r.get("stream") if isinstance(r.get("stream"), bool) else None,
                    "subagent_depth": depth,
                },
                post_hoc={
                    "output_tokens": num(ptok.get("completion")),
                    "ttft_ms": num(r.get("ttft_ms")),
                    "finish_reason": finish,
                    "n_tool_calls": len(tool_calls),
                },
                quality_flags=flags,
            ),
        )
        for t_idx, t in enumerate(tool_calls):
            if not isinstance(t, dict):
                yield Rejection(line_no, "corrupt_tool_call", h(rkey, t_idx))
                continue
            call_index = num(t.get("call_index"))
            tkey = f"{rkey}/t{call_index if call_index is not None else t_idx}"
            latency = num(t.get("latency_ms"))
            outcome_raw = t.get("outcome")
            if outcome_raw == "ok":
                t_out, t_comp = Outcome.SUCCESS, CompletionVerification.CONFIRMED
            elif outcome_raw == "error":
                t_out, t_comp = Outcome.FAILURE, CompletionVerification.CONFIRMED
            else:
                t_out, t_comp = Outcome.UNKNOWN, CompletionVerification.UNVERIFIED
            anchor = end or start
            yield Parsed(
                line_no,
                HistoryRecord(
                    record_key=tkey,
                    parent_record_key=rkey,
                    group_key=group,
                    actor_key=actor,
                    target_type=TargetType.TOOL_CALL,
                    time_semantics="fi_tool_to_next_request_gap",
                    reference_time=anchor,
                    duration_seconds=latency / 1000 if latency is not None else None,
                    timestamp_quality=TimestampQuality.REPORTED_DURATION,
                    outcome=t_out,
                    completion_verification=t_comp,
                    harness=harness,
                    features={
                        "tool_name": short(t.get("name")),
                        "tool_category": short(t.get("category")),
                        "n_programs": len(as_list(t.get("programs"))),
                    },
                    post_hoc={"result_tokens": num(t.get("result_tokens"))},
                    missing={
                        "started_at": "source_reports_gap_duration_only",
                        "ended_at": "source_reports_gap_duration_only",
                    },
                ),
            )
            sub = t.get("subagent")
            if isinstance(sub, dict):
                sub_id = sub.get("session_id") or f"{rkey}/t{t_idx}"
                yield from self._session(
                    line_no, sub, str(sub_id), actor, tkey, depth + 1, root_group=group
                )
