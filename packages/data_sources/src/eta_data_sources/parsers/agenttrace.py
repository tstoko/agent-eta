"""AgentTrace mapper (one local agent run per JSONL line).

- agent_session ``agenttrace_total_duration``: ``total_duration_ms`` reported by the collector.
  ``timestamp_utc`` semantics are undocumented, so it is used only as the split anchor; no
  start/end is claimed. No task-success field upstream: outcome ``unknown``.
- tool_call ``agenttrace_monotonic_span``: ``end_ns - start_ns`` on a monotonic clock (durations
  only). Exit code 0 -> success, non-zero -> failure (confirmed).
LLM step ``duration_ms`` is null upstream, so no model_call records are produced.
Dropped: ``prompt``, ``tool_input``, ``tool_output``, ``reasoning_content``, ``model_output``,
tool-call arguments, ``git_commit``, ``server_args_normalized.api_base``.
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
    iso_to_dt,
    load_json_lines,
    num,
    short,
)

_SRC = "agenttrace"


def _sum_known(items: list[Any], field: str) -> int | None:
    """Sum of a numeric field, or None when no item reports it (never a fabricated 0)."""
    vals = [int(v) for i in items if isinstance(i, dict) and (v := num(i.get(field))) is not None]
    return sum(vals) if vals else None


class AgentTraceParser:
    parser_id: ClassVar[str] = "agenttrace_v1"
    version: ClassVar[str] = "1.0.0"

    def parse(self, lines: Iterable[tuple[int, str]]) -> Iterator[ParseItem]:
        for line_no, row in load_json_lines(lines):
            if not isinstance(row, dict):
                yield Rejection(line_no, "corrupt_json")
                continue
            tid = row.get("trace_id")
            if not isinstance(tid, str) or not tid:
                yield Rejection(line_no, "missing_identity")
                continue
            anchor = iso_to_dt(row.get("timestamp_utc"))
            if anchor is None:
                yield Rejection(line_no, "missing_timestamp", h(_SRC, tid))
                continue
            yield from self._trace(line_no, row, tid, anchor)

    def _trace(
        self, line_no: int, row: dict[str, Any], tid: str, anchor: Any
    ) -> Iterator[ParseItem]:
        group = h(_SRC, "trace", tid)
        key = f"agenttrace/t/{group}"
        meta = as_dict(row.get("metadata"))
        hw = as_dict(meta.get("hardware"))
        steps = as_list(row.get("llm_steps"))
        spans = as_list(row.get("spans"))
        total_ms = num(row.get("total_duration_ms"))
        env = {
            "model_artifact": short(meta.get("model_artifact")),
            "quantization": short(meta.get("quantization")),
            "serving_engine": short(meta.get("serving_engine")),
            "context_length": num(meta.get("context_length")),
            "max_steps": num(meta.get("max_steps")),
            "hw_machine": short(hw.get("machine")),
            "hw_cpu": short(hw.get("cpu")),
            "dataset_name": short(meta.get("dataset_name")),
        }
        model = short(row.get("model"), 120)
        run_actor = h(_SRC, "run", meta["run_id"]) if meta.get("run_id") else None
        yield Parsed(
            line_no,
            HistoryRecord(
                record_key=key,
                group_key=group,
                actor_key=run_actor,
                target_type=TargetType.AGENT_SESSION,
                time_semantics="agenttrace_total_duration",
                reference_time=anchor,
                duration_seconds=total_ms / 1000 if total_ms is not None else None,
                timestamp_quality=TimestampQuality.UNVERIFIED_ANCHOR,
                outcome=Outcome.UNKNOWN,
                completion_verification=CompletionVerification.OBSERVED,
                model_id=model,
                task_category=short(meta.get("dataset_name")),
                features=env,
                post_hoc={
                    "n_llm_steps": len(steps),
                    "n_tool_spans": len(spans),
                    "output_tokens": _sum_known(steps, "output_tokens"),
                },
                missing={
                    "started_at": "timestamp_utc_semantics_undocumented",
                    "ended_at": "timestamp_utc_semantics_undocumented",
                    "outcome": "no_task_success_field_in_source",
                },
            ),
        )
        for i, s in enumerate(spans):
            if not isinstance(s, dict):
                yield Rejection(line_no, "corrupt_span", h(key, i))
                continue
            skey = f"{key}/span{i}"
            start_ns, end_ns = num(s.get("start_ns")), num(s.get("end_ns"))
            if start_ns is None or end_ns is None:
                yield Rejection(line_no, "missing_timestamp", h(skey))
                continue
            exit_code = num(s.get("exit_code"))
            if exit_code is None:
                out, comp = Outcome.UNKNOWN, CompletionVerification.UNVERIFIED
            elif exit_code == 0:
                out, comp = Outcome.SUCCESS, CompletionVerification.CONFIRMED
            else:
                out, comp = Outcome.FAILURE, CompletionVerification.CONFIRMED
            tel = as_dict(s.get("telemetry"))
            yield Parsed(
                line_no,
                HistoryRecord(
                    record_key=skey,
                    parent_record_key=key,
                    group_key=group,
                    actor_key=run_actor,
                    target_type=TargetType.TOOL_CALL,
                    time_semantics="agenttrace_monotonic_span",
                    reference_time=anchor,
                    duration_seconds=(end_ns - start_ns) / 1e9,
                    timestamp_quality=TimestampQuality.MONOTONIC_NS,
                    outcome=out,
                    completion_verification=comp,
                    model_id=model,
                    features={"tool_name": short(s.get("tool_name")), "span_index": i},
                    post_hoc={
                        "exit_code": exit_code,
                        "user_time_s": num(tel.get("user_time_s")),
                        "system_time_s": num(tel.get("system_time_s")),
                        "max_rss_bytes": num(tel.get("max_rss_bytes")),
                    },
                    missing={
                        "started_at": "monotonic_clock_only",
                        "ended_at": "monotonic_clock_only",
                    },
                ),
            )
