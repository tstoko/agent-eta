"""An agent instrumented with OpenTelemetry GenAI spans, captured live and from a file.

The spans follow the GenAI semantic conventions; the "model" and the tool only sleep, and no
model is called. Needs ``opentelemetry-sdk`` and, for writing the file,
``opentelemetry-exporter-otlp-json-common``.

    uv run python examples/integrations/otel_agent.py --url http://127.0.0.1:8000
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from eta_example_support import arguments, check, check_forecast, delivered, longer_seconds, seconds
from eta_otel import cli
from eta_otel.live import EtaSpanProcessor
from eta_otel.mapping import run_id_of, task_id_of
from opentelemetry.exporter.otlp.json.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Span, Tracer
from universal_eta import Client

AGENT = {
    "gen_ai.operation.name": "invoke_agent",
    "gen_ai.agent.name": "planner",
    "eta.workflow_id": "example-otel-agent",
}
CHAT = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "local-stand-in"}
TOOL = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "fetch"}


def trace_id(span: Span) -> str:
    return format(span.get_span_context().trace_id, "032x")


def run_agent(
    tracer: Tracer,
    rng: random.Random,
    *,
    fail_tool: bool = False,
    during_tool: Callable[[Span], None] | None = None,
) -> str:
    """One trace: an agent that calls a model and then a tool. Returns the trace id."""
    with tracer.start_as_current_span("invoke_agent planner", attributes=AGENT) as agent:
        with tracer.start_as_current_span("chat local-stand-in", attributes=CHAT) as chat:
            time.sleep(seconds(rng))
            chat.set_attribute("gen_ai.usage.input_tokens", 100)
            chat.set_attribute("gen_ai.usage.output_tokens", 20)
        try:
            with tracer.start_as_current_span("execute_tool fetch", attributes=TOOL) as tool:
                if during_tool is not None:
                    during_tool(tool)
                time.sleep(longer_seconds(rng))
                if fail_tool:
                    raise TimeoutError("the page did not answer")
        except TimeoutError:
            pass  # the agent goes on without it
    return trace_id(agent)


async def cancelled_run(tracer: Tracer) -> str:
    """The same shape, called off while the tool is running."""
    started = asyncio.Event()
    found: list[str] = []

    async def work() -> None:
        with tracer.start_as_current_span("invoke_agent planner", attributes=AGENT) as agent:
            found.append(trace_id(agent))
            with tracer.start_as_current_span("execute_tool fetch", attributes=TOOL):
                started.set()
                await asyncio.sleep(60)

    task = asyncio.create_task(work())
    await started.wait()
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    return found[0]


def live(url: str, api_key: str | None, runs: int, rng: random.Random) -> None:
    with Client(url, api_key, timeout=10) as eta:
        provider = TracerProvider(shutdown_on_exit=False)
        provider.add_span_processor(EtaSpanProcessor(eta))
        tracer = provider.get_tracer("example")

        print(f"building history: {runs} traces, captured live ...")
        for _ in range(runs):
            run_agent(tracer, rng)
        delivered(eta)

        def ask(span: Span) -> None:
            delivered(eta)
            context = span.get_span_context()
            task_id = task_id_of(format(context.trace_id, "032x"), format(context.span_id, "016x"))
            check_forecast(eta.get_task_forecast(task_id))

        print("one more trace, forecasting the tool while it runs:")
        done = run_agent(tracer, rng, during_tool=ask)
        delivered(eta)
        check(
            url, api_key, run_id_of(done),
            run="completed",
            tasks={"planner": ["completed"], "chat": ["completed"], "fetch": ["completed"]},
        )  # fmt: skip

        print("a trace whose tool fails:")
        failed = run_agent(tracer, rng, fail_tool=True)
        delivered(eta)
        check(
            url, api_key, run_id_of(failed),
            run="completed",
            tasks={"planner": ["completed"], "chat": ["completed"], "fetch": ["failed"]},
        )  # fmt: skip

        print("a trace that is cancelled:")
        called_off = asyncio.run(cancelled_run(tracer))
        delivered(eta)
        check(
            url, api_key, run_id_of(called_off),
            run="cancelled",
            tasks={"planner": ["cancelled"], "fetch": ["cancelled"]},
        )  # fmt: skip


def from_file(url: str, api_key: str | None, rng: random.Random, folder: Path) -> None:
    """Spans written as OTLP JSON, as a collector's file exporter does, then imported twice."""
    memory = InMemorySpanExporter()
    provider = TracerProvider(shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(memory))
    trace = run_agent(provider.get_tracer("example"), rng, fail_tool=True)
    path = folder / "traces.json"
    path.write_text(json.dumps(encode_spans(memory.get_finished_spans()).to_dict()))

    command = ["import", str(path), "--url", url]
    if api_key:
        command += ["--api-key", api_key]
    for attempt in ("first", "second"):
        print(f"eta-otel import, {attempt} time:")
        if cli.main(command) != 0:
            raise SystemExit("the import did not deliver everything")
    check(
        url, api_key, run_id_of(trace),
        run="completed",
        tasks={"planner": ["completed"], "chat": ["completed"], "fetch": ["failed"]},
    )  # fmt: skip


def main() -> int:
    args = arguments("OpenTelemetry GenAI spans sent to an ETA server.")
    rng = random.Random(7)
    live(args.url, args.api_key, args.runs, rng)
    with tempfile.TemporaryDirectory() as folder:
        from_file(args.url, args.api_key, rng, Path(folder))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
