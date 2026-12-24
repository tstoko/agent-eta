"""Each example, run as a program against a live server. Each checks what was stored itself."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from eta_example_support import stored
from eta_otel import cli
from eta_otel.live import EtaSpanProcessor
from eta_otel.mapping import run_id_of
from opentelemetry.exporter.otlp.json.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from otel_agent import cancelled_run
from universal_eta import Client

pytest_plugins = ("eta_live_server",)
if TYPE_CHECKING:
    from eta_live_server import Server

HERE = Path(__file__).parent


@pytest.mark.parametrize(
    "name", ["generic_agent.py", "otel_agent.py", "openai_agents_fake_model.py"]
)
def test_the_example_runs_and_its_checks_pass(name: str, eta_server: Server) -> None:
    done = subprocess.run(
        [sys.executable, str(HERE / name), "--runs", "8"],
        env=eta_server.env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "forecast while running: remaining p50" in done.stdout
    assert "stored: run completed" in done.stdout


def test_a_file_of_a_trace_captured_live_cannot_complete_what_was_cancelled(
    eta_server: Server, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory = InMemorySpanExporter()
    with Client(eta_server.url, eta_server.api_key, timeout=10) as eta:
        provider = TracerProvider(shutdown_on_exit=False)
        provider.add_span_processor(EtaSpanProcessor(eta))
        provider.add_span_processor(SimpleSpanProcessor(memory))
        trace_id = asyncio.run(cancelled_run(provider.get_tracer("t")))
        assert eta.flush(10)
    path = tmp_path / "traces.json"
    path.write_text(json.dumps(encode_spans(memory.get_finished_spans()).to_dict()))

    code = cli.main(["import", str(path), "--url", eta_server.url, "--api-key", eta_server.api_key])
    report = json.loads(capsys.readouterr().out)
    assert (code, report["rejected"] > 0) == (1, True)
    run, tasks = stored(eta_server.url, eta_server.api_key, run_id_of(trace_id))
    assert run == "cancelled"
    assert {t["status"] for found in tasks.values() for t in found} == {"cancelled"}
