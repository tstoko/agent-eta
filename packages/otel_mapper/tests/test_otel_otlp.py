"""Reading OTLP JSON files and importing them with ``eta-otel``."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from eta_api.cli import migrate
from eta_api.config import Settings
from eta_api.db import Database
from eta_api.main import create_app
from eta_otel import OtlpError, map_spans, read_otlp_json
from eta_otel.cli import main
from eta_otel.otlp import parse_otlp_json
from opentelemetry.trace import Link, StatusCode
from otel_support import otlp_json, provider

SECRET = "SECRET-CONTENT"


def recorded_trace(path: Path, *, lines: bool = False) -> Path:
    """An agent with a model call and a failing tool, recorded by the OpenTelemetry SDK."""
    tracer_provider, memory = provider()
    tracer = tracer_provider.get_tracer("test")
    agent = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "planner"}
    with tracer.start_as_current_span("invoke_agent planner", attributes=agent) as root:
        root.set_attribute("gen_ai.input.messages", SECRET)
        with tracer.start_as_current_span(
            "chat m", attributes={"gen_ai.operation.name": "chat", "gen_ai.request.model": "m"}
        ) as call:
            call.set_attribute("gen_ai.usage.input_tokens", 42)
            call.set_attribute("gen_ai.response.finish_reasons", ["stop"])
            call.add_event("gen_ai.choice", {"content": SECRET})
        try:
            with tracer.start_as_current_span(
                "execute_tool fetch",
                attributes={"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "fetch"},
                links=[Link(call.get_span_context(), {"eta.dependency": True, "note": SECRET})],
            ):
                raise ValueError(SECRET)  # message, stacktrace and status description
        except ValueError:
            pass
        root.set_status(StatusCode.OK)
    text = otlp_json(memory)
    if lines:  # as the Collector writes: one request per line
        document = json.loads(text)
        text = "\n".join(
            json.dumps({"resourceSpans": [{**resource, "scopeSpans": [{**scope, "spans": [s]}]}]})
            for resource in document["resourceSpans"]
            for scope in resource["scopeSpans"]
            for s in scope["spans"]
        )
    path.write_text(text)
    assert SECRET in path.read_text()  # the file holds content; the mapping must not
    return path


def test_real_otlp_json_is_read_and_mapped(tmp_path: Path) -> None:
    found = read_otlp_json(recorded_trace(tmp_path / "trace.json"))
    assert (len(found.spans), found.invalid) == (3, 0)
    result = map_spans(found.spans)
    assert SECRET not in json.dumps(result.events)
    by_type = [e["event_type"] for e in result.events]
    assert by_type.count("task_started") == 3
    assert by_type.count("task_completed") == 2
    assert by_type.count("task_failed") == 1
    assert by_type.count("dependency_added") == 1
    assert by_type.count("run_completed") == 1
    failed = next(e for e in result.events if e["event_type"] == "task_failed")
    assert failed["attributes"]["error_type"] == "ValueError"
    assert failed["attributes"]["tool_name"] == "fetch"


def test_one_request_per_line_reads_the_same(tmp_path: Path) -> None:
    together = read_otlp_json(recorded_trace(tmp_path / "a.json"))
    text = (tmp_path / "a.json").read_text()
    document = json.loads(text)
    scope = document["resourceSpans"][0]["scopeSpans"][0]
    per_line = "\n".join(
        json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [s]}]}]}) for s in scope["spans"]
    )
    apart = parse_otlp_json(per_line + "\n\n")
    assert sorted(apart.spans, key=lambda s: s.span_id) == sorted(
        together.spans, key=lambda s: s.span_id
    )


def raw_span(**changes: Any) -> str:
    span = {
        "traceId": "5B8EFFF798038103D269B633813FC60C",
        "spanId": "EEE19B7EC3C1B174",
        "startTimeUnixNano": "1700000000000000000",
        "endTimeUnixNano": "1700000001000000000",
        "status": {"code": 2},
        "futureField": {"ignored": True},
        "attributes": [
            {"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}},
            {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "7"}},
            {"key": "nested", "value": {"kvlistValue": {"values": []}}},
        ],
        **changes,
    }
    return json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]})


def test_the_json_encoding_rules_of_the_specification() -> None:
    (span,) = parse_otlp_json(raw_span()).spans
    assert span.trace_id == "5b8efff798038103d269b633813fc60c"  # hex, any case
    assert (span.parent_span_id, span.error) == (None, True)
    assert span.end_ns is not None and span.end_ns - span.start_ns == 10**9
    assert span.attributes["gen_ai.usage.input_tokens"] == 7


def test_an_end_of_zero_means_not_ended() -> None:
    (span,) = parse_otlp_json(raw_span(endTimeUnixNano="0")).spans
    assert span.end_ns is None


@pytest.mark.parametrize(
    "changes", [{"traceId": "W47/95gDgQPSabYzgT/GDA=="}, {"spanId": ""}, {"spanId": "0" * 16}]
)
def test_spans_without_a_usable_id_are_counted_not_guessed(changes: dict[str, str]) -> None:
    found = parse_otlp_json(raw_span(**changes))
    assert (found.spans, found.invalid) == ([], 1)


@pytest.mark.parametrize(
    "text", ["", "not json", f'{{"{SECRET}"', "[1]", '{"events": []}', f'{{"a": 1}}\n{SECRET}']
)
def test_other_files_are_refused_without_quoting_them(text: str) -> None:
    with pytest.raises(OtlpError) as error:
        parse_otlp_json(text)
    assert SECRET not in str(error.value)


def test_a_binary_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "b").write_bytes(b"\x0a\xff\xfe\x00")
    with pytest.raises(OtlpError):
        read_otlp_json(tmp_path / "b")


# --- the command ---------------------------------------------------------------------------------


@contextmanager
def live_api(tmp_path: Path) -> Iterator[tuple[str, Database]]:
    url = f"sqlite:///{tmp_path / 'eta.db'}"
    migrate(url)
    db = Database(url)
    app = create_app(Settings(database_url=url, auth_mode="local"), db)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "server did not start"
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}", db
    finally:
        server.should_exit = True
        thread.join(10)
        db.engine.dispose()


def test_importing_twice_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    trace = recorded_trace(tmp_path / "trace.jsonl", lines=True)
    with live_api(tmp_path) as (url, db):
        assert main(["import", str(trace), "--url", url]) == 0
        first = json.loads(capsys.readouterr().out)
        assert main(["import", str(trace), "--url", url]) == 0
        second = json.loads(capsys.readouterr().out)
        with db.sessionmaker() as session:
            from eta_api.models import Run, Task
            from sqlalchemy import select

            tasks = {t.task_category: t for t in session.scalars(select(Task)) if t.task_type}
            (run,) = session.scalars(select(Run)).all()
    assert first["spans"] == 3 and first["mapped_spans"] == 3
    assert first["accepted"] == first["events"] > 0 and first["duplicates"] == 0
    assert second["duplicates"] == second["events"] == first["events"] and second["accepted"] == 0
    assert {c: t.status for c, t in tasks.items()} == {
        "planner": "completed",
        "chat": "completed",
        "fetch": "failed",
    }
    assert tasks["chat"].parent_task_id == tasks["planner"].task_id
    assert tasks["chat"].source_type == "otel_imported"
    assert run.status == "completed"


def test_a_dry_run_sends_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    trace = recorded_trace(tmp_path / "trace.json")
    assert main(["import", str(trace), "--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["events"] > 0 and report["accepted"] == 0 and report["dry_run"] is True


def test_a_server_that_refuses_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    trace = recorded_trace(tmp_path / "trace.json")
    assert main(["import", str(trace), "--url", "http://127.0.0.1:9", "--retries", "0"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["undelivered"] == report["events"] and report["error"]


def test_a_bad_file_is_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "bad").write_text(SECRET)
    assert main(["import", str(tmp_path / "bad"), "--dry-run"]) == 2
    assert main(["import", str(tmp_path / "missing"), "--dry-run"]) == 2
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


def test_the_url_is_required_to_send(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    trace = recorded_trace(tmp_path / "trace.json")
    assert main(["import", str(trace), "--url", ""]) == 2
    assert "--url" in capsys.readouterr().err
