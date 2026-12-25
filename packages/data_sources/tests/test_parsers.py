from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from eta_data_sources.parsers import PARSERS, Parsed, Rejection, open_lines
from eta_schemas import HistoryRecord

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "sources"
CONTENT_MARKERS = (
    "SECRET_MARKER",
    "SYNTHETIC_PROMPT_MARKER",
    "SYNTHETIC_OUTPUT_MARKER",
    "SYNTHETIC_SYSTEM_MARKER",
    "sk-synthetic",
    "sk-live",
    "/Users/alice",
)


def parse(parser_id: str, fixture: str) -> list[Parsed | Rejection]:
    return list(PARSERS[parser_id]().parse(open_lines(FIXTURES / fixture / "sample.jsonl")))


def parse_lines(parser_id: str, rows: list[object]) -> list[Parsed | Rejection]:
    lines = [(i + 1, r if isinstance(r, str) else json.dumps(r)) for i, r in enumerate(rows)]
    return list(PARSERS[parser_id]().parse(lines))


def records(items: list[Parsed | Rejection]) -> list[HistoryRecord]:
    return [i.record for i in items if isinstance(i, Parsed)]


def counts(items: list[Parsed | Rejection]) -> dict[tuple[str, str, str], int]:
    c: Counter[tuple[str, str, str]] = Counter()
    for r in records(items):
        c[(r.target_type.value, r.outcome.value, r.completion_verification.value)] += 1
    return dict(c)


def assert_no_content(recs: list[HistoryRecord]) -> None:
    blob = json.dumps([r.model_dump(mode="json") for r in recs])
    for marker in CONTENT_MARKERS:
        assert marker not in blob, marker


# --- pinned real fixtures: exact measured counts --------------------------------------------


def test_freeinference_fixture() -> None:
    items = parse("freeinference_trace_v1", "harvard_freeinference")
    assert not [i for i in items if isinstance(i, Rejection)]
    assert counts(items) == {
        ("agent_session", "unknown", "unverified"): 19,  # 17 sessions + 2 nested subagents
        ("model_call", "success", "confirmed"): 383,
        ("tool_call", "success", "confirmed"): 370,
        ("tool_call", "failure", "confirmed"): 1,
        ("tool_call", "unknown", "unverified"): 2,
    }
    recs = records(items)
    subs = [r for r in recs if r.target_type.value == "agent_session" and r.parent_record_key]
    assert len(subs) == 2
    # nested subagents share the root session group (grouped splits keep them together)
    root_groups = {r.group_key for r in recs if r.parent_record_key is None}
    assert {s.group_key for s in subs} <= root_groups
    assert all(r.provider is None or r.provider.startswith("fi_anon_") for r in recs)
    # output tokens are post-hoc only, never a start-time feature
    assert all("output_tokens" not in r.features for r in recs)


def test_syfi_fixture() -> None:
    items = parse("syfi_rounds_v1", "uw_syfi_tracelab")
    assert counts(items) == {
        ("model_call", "success", "observed"): 216,
        ("tool_call", "success", "observed"): 188,
        ("tool_call", "failure", "observed"): 27,
        ("agent_session", "unknown", "unverified"): 4,
    }
    sessions = [
        i for i in items if isinstance(i, Parsed) and i.record.target_type.value == "agent_session"
    ]
    assert {i.line_no for i in sessions} == {217}  # emitted after the last line


def test_agenttrace_fixture() -> None:
    items = parse("agenttrace_v1", "agenttrace")
    assert counts(items) == {
        ("agent_session", "unknown", "observed"): 25,
        ("tool_call", "success", "confirmed"): 30,
        ("tool_call", "failure", "confirmed"): 23,
    }
    for r in records(items):
        assert r.started_at is None and r.ended_at is None  # monotonic / undocumented anchors
        assert r.duration_seconds is not None and r.duration_seconds >= 0


def test_exgentic_synthetic_fixture_drops_content() -> None:
    items = parse("exgentic_chat_v2", "exgentic_synthetic")
    recs = records(items)
    assert counts(items) == {
        ("model_call", "success", "observed"): 5,
        ("model_call", "failure", "observed"): 1,
    }
    assert all("timeline_shifted_failed_retries_removed" in r.quality_flags for r in recs)
    assert_no_content(recs)
    assert "SYNTHETIC_ID_MARKER" not in json.dumps([r.model_dump(mode="json") for r in recs])


def test_parsers_are_deterministic() -> None:
    for pid, fx in [
        ("freeinference_trace_v1", "harvard_freeinference"),
        ("syfi_rounds_v1", "uw_syfi_tracelab"),
        ("agenttrace_v1", "agenttrace"),
    ]:
        a = [r.model_dump(mode="json") for r in records(parse(pid, fx))]
        b = [r.model_dump(mode="json") for r in records(parse(pid, fx))]
        assert a == b
        assert len({r["record_key"] for r in a}) == len(a)


# --- negative tests: content and secrets never reach canonical records ----------------------


def test_freeinference_content_fields_dropped() -> None:
    row = {
        "session_id": "s1",
        "user_id": "u1",
        "harness": "kilo",
        "start_ms": 1779000000000,
        "end_ms": 1779000060000,
        "requests": [
            {
                "step": 0,
                "start_ms": 1779000000000,
                "end_ms": 1779000005000,
                "model": "m",
                "provider": "B",
                "finish_reason": "tool_calls",
                "block_ids": [1, 2, 3],
                "provider_tokens": {"prompt": 10, "completion": 5},
                "tool_calls": [
                    {
                        "call_index": 0,
                        "name": "terminal",
                        "outcome": "ok",
                        "latency_ms": 100,
                        "arguments": [["command", "cat /Users/alice/.env SECRET_MARKER"]],
                    }
                ],
            }
        ],
    }
    recs = records(parse_lines("freeinference_trace_v1", [row]))
    assert len(recs) == 3
    assert_no_content(recs)
    assert "s1" not in json.dumps([r.record_key for r in recs])  # ids hashed


def test_agenttrace_content_fields_dropped() -> None:
    row = {
        "trace_id": "t1",
        "timestamp_utc": "2026-03-28T20:50:37+00:00",
        "model": "q",
        "prompt": "SECRET_MARKER do the thing",
        "total_duration_ms": 1000.0,
        "spans": [
            {
                "span_id": "x",
                "type": "TOOL",
                "tool_name": "bash",
                "tool_input": "echo sk-live-0123456789abcdef",
                "tool_output": "SECRET_MARKER",
                "start_ns": 10,
                "end_ns": 20,
                "exit_code": 0,
                "telemetry": {},
            }
        ],
        "llm_steps": [
            {
                "reasoning_content": "SECRET_MARKER",
                "model_output": "SECRET_MARKER",
                "tool_calls": [{"name": "bash", "arguments": {"c": "SECRET_MARKER"}}],
                "input_tokens": 3,
                "output_tokens": 4,
            }
        ],
        "metadata": {"run_id": "r", "git_commit": "abc"},
    }
    recs = records(parse_lines("agenttrace_v1", [row]))
    assert len(recs) == 2
    assert_no_content(recs)


def test_long_free_text_in_categorical_field_is_not_kept() -> None:
    row = {
        "session_id": "s",
        "round_index": 0,
        "model": "m",
        "provider": "codex",
        "first_input_event_type": "user_message " * 20,
        "timing_events": [
            {"event_type": "user_message", "timestamp": "2026-01-01T00:00:00.000Z"},
            {"event_type": "text", "timestamp": "2026-01-01T00:00:02.000Z"},
        ],
        "tools": [],
    }
    recs = records(parse_lines("syfi_rounds_v1", [row]))
    assert recs[0].features["first_input_event_type"] is None


@pytest.mark.parametrize(
    "pid", ["freeinference_trace_v1", "syfi_rounds_v1", "agenttrace_v1", "exgentic_chat_v2"]
)
def test_corrupt_and_identityless_lines_are_rejected(pid: str) -> None:
    items = parse_lines(pid, ["{not json", {"no": "identity"}])
    reasons = [i.reason for i in items if isinstance(i, Rejection)]
    assert reasons[:2] == ["corrupt_json", "missing_identity"]


def test_syfi_round_without_input_event_is_rejected() -> None:
    row = {
        "session_id": "s",
        "round_index": 0,
        "model": "m",
        "provider": "codex",
        "timing_events": [{"event_type": "text", "timestamp": "2026-01-01T00:00:02.000Z"}],
        "tools": [],
    }
    items = parse_lines("syfi_rounds_v1", [row])
    assert [i.reason for i in items if isinstance(i, Rejection)] == ["no_input_event_before_output"]


def test_naive_timestamps_are_not_assumed_utc() -> None:
    row = {
        "session_id": "s",
        "round_index": 0,
        "model": "m",
        "provider": "codex",
        "timing_events": [
            {"event_type": "user_message", "timestamp": "2026-01-01T00:00:00"},
            {"event_type": "text", "timestamp": "2026-01-01T00:00:02"},
        ],
        "tools": [],
    }
    items = parse_lines("syfi_rounds_v1", [row])
    assert [i.reason for i in items if isinstance(i, Rejection)] == ["no_output_event"]


HOSTILE: list[object] = [
    None,
    "",
    "maria.example@mail.example",
    "maria.example@mail.example" * 30,
    "\0",
    "\ud800",
    -1,
    10**400,
    1e308,
    float("nan"),
    float("inf"),
    True,
    [],
    {},
    ["x"],
    [None],
    {"a": "b"},
    "2026-13-45T99:99:99",
    "9999-12-31T23:59:59-14:00",
]


@pytest.mark.parametrize(
    ("folder", "parser_id"),
    [
        ("harvard_freeinference", "freeinference_trace_v1"),
        ("uw_syfi_tracelab", "syfi_rounds_v1"),
        ("agenttrace", "agenttrace_v1"),
        ("exgentic_synthetic", "exgentic_chat_v2"),
    ],
)
def test_whatever_a_field_holds_is_a_record_or_a_rejection(folder: str, parser_id: str) -> None:
    """Never an error, because its text would quote the source on the console and in logs."""
    import copy
    import random

    if parser_id not in PARSERS:
        [parser_id] = [p for p in PARSERS if p.startswith(folder.split("_")[0])]
    lines = (FIXTURES / folder / "sample.jsonl").read_text().splitlines()[:4]
    choose = random.Random(5)

    def places(value: object, path: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
        items = value.items() if isinstance(value, dict) else ()
        if isinstance(value, list):
            items = list(enumerate(value))[:2]  # type: ignore[assignment]
        found = []
        for key, inner in items:
            found += [(*path, key), *places(inner, (*path, key))]
        return found

    for text in lines:
        row = json.loads(text)
        for place in choose.sample(all_ := places(row), min(40, len(all_))):
            for value in choose.sample(HOSTILE, 5):
                changed = copy.deepcopy(row)
                inner = changed
                for key in place[:-1]:
                    inner = inner[key]  # type: ignore[index]
                inner[place[-1]] = value  # type: ignore[index]
                for item in PARSERS[parser_id]().parse([(1, json.dumps(changed))]):
                    if isinstance(item, Parsed):
                        numbers = {**item.record.features, **item.record.post_hoc}
                        json.dumps(numbers, allow_nan=False)
                    else:
                        assert "maria" not in repr(item)
