"""The OpenAI Agents SDK with a LOCAL FAKE MODEL. No OpenAI model or endpoint is called.

``LocalFakeModel`` is a script that stands in for a model: it asks for one tool and then answers.
The SDK's runner, tools, approval flow and tracing are the real ones; the timings are of sleeps.
Install with ``universal-eta[openai-agents]``.

    uv run python examples/integrations/openai_agents_fake_model.py --url http://127.0.0.1:8000
"""

from __future__ import annotations

import asyncio
import contextlib
import random
from collections.abc import Awaitable, Callable
from typing import Any

from agents import Agent, Runner, function_tool, set_trace_processors, trace
from agents.items import ModelResponse, TResponseInputItem
from agents.models.interface import Model
from agents.testing import assistant_message, function_call
from agents.tracing import generation_span, get_current_trace
from agents.usage import Usage
from eta_example_support import (
    arguments,
    check,
    check_forecast,
    delivered,
    longer_seconds,
    seconds,
    stored,
)
from universal_eta import Client
from universal_eta.integrations.openai_agents import EtaTracingProcessor

WORKFLOW = "example-openai-agents"
#: The SDK's name for a runner run as a whole (RunConfig.workflow_name), whatever the trace is.
RUN = "Agent workflow"
RNG = random.Random(7)
#: Run once inside the next ``search`` call, while it is running.
DURING_SEARCH: list[Callable[[], Awaitable[None]]] = []


class LocalFakeModel(Model):
    """NOT A MODEL: calls ``tool`` once, then says it is done."""

    def __init__(self, tool: str, delay: float | None = None) -> None:
        self.tool = tool
        self.delay = delay

    async def get_response(
        self,
        system_instructions: str | None,
        input: str | list[TResponseInputItem],
        model_settings: Any,
        tools: Any,
        output_schema: Any,
        handoffs: Any,
        tracing: Any,
        **kwargs: Any,
    ) -> ModelResponse:
        answered = not isinstance(input, str) and any(
            item.get("type") == "function_call_output" for item in input
        )
        with generation_span(model="local-fake-model", disabled=tracing.is_disabled()) as span:
            await asyncio.sleep(self.delay or seconds(RNG))
            span.span_data.usage = {"input_tokens": 120, "output_tokens": 30}
        output = (
            assistant_message("done")
            if answered
            else function_call(self.tool, "{}", call_id=f"call-{self.tool}")
        )
        return ModelResponse(output=[output], usage=Usage(requests=1), response_id=None)

    def stream_response(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("the example does not stream")


@function_tool
async def search() -> str:
    """Stands in for a search."""
    while DURING_SEARCH:
        await DURING_SEARCH.pop()()
    await asyncio.sleep(longer_seconds(RNG))
    return "three results"


@function_tool(needs_approval=True)
async def publish() -> str:
    """Stands in for something a person has to allow."""
    await asyncio.sleep(seconds(RNG))
    return "published"


async def run_once(agent: Agent[Any]) -> str:
    """One trace around one run, so that the run's id is known."""
    with trace(WORKFLOW) as current:
        await Runner.run(agent, "go")
    return f"oai-{current.trace_id}"


async def example(eta: Client, url: str, api_key: str | None, runs: int) -> None:
    researcher = Agent(name="researcher", tools=[search], model=LocalFakeModel("search"))

    print(f"building history: {runs} runs ...")
    for _ in range(runs):
        await run_once(researcher)
    delivered(eta)

    async def ask() -> None:
        current = get_current_trace()
        assert current is not None
        await asyncio.to_thread(delivered, eta)
        _, tasks = await asyncio.to_thread(stored, url, api_key, f"oai-{current.trace_id}")
        (running,) = tasks["search"]
        check_forecast(await eta.aget_task_forecast(running["task_id"]))

    print("one more run, forecasting the search while it runs:")
    DURING_SEARCH.append(ask)
    done = await run_once(researcher)
    delivered(eta)
    check(
        url, api_key, done,
        run="completed",
        tasks={
            RUN: ["completed"],
            "researcher": ["completed"] * 3,  # the agent and its two model calls
            "search": ["completed"],
        },
    )  # fmt: skip

    print("a run that needs approval:")
    editor = Agent(name="editor", tools=[publish], model=LocalFakeModel("publish"))
    with trace(WORKFLOW) as current:
        paused = await Runner.run(editor, "go")
    approval_run = f"oai-{current.trace_id}"
    delivered(eta)
    check(
        url, api_key, approval_run,
        run="running",
        tasks={RUN: ["waiting"], "editor": ["waiting", "completed"]},
    )  # fmt: skip
    state = paused.to_state()
    state.approve(paused.interruptions[0])
    await Runner.run(editor, state)
    delivered(eta)
    print("approved and resumed:")
    check(
        url, api_key, approval_run,
        run="completed",
        tasks={RUN: ["completed"], "editor": ["completed"] * 3, "publish": ["completed"]},
    )  # fmt: skip

    print("a run that is cancelled during its model call:")
    slow = Agent(name="thinker", model=LocalFakeModel("search", delay=60))
    with trace(WORKFLOW) as current:
        task = asyncio.create_task(Runner.run(slow, "go"))
        await asyncio.sleep(0.3)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    delivered(eta)
    check(
        url, api_key, f"oai-{current.trace_id}",
        run="completed",  # the trace around it ended normally: the cancellation was handled
        tasks={RUN: ["cancelled"], "thinker": ["cancelled", "cancelled"]},
    )  # fmt: skip


def main() -> int:
    args = arguments("The OpenAI Agents SDK with a local fake model, sent to an ETA server.")
    with Client(args.url, args.api_key, timeout=10) as eta:
        # Replaces the SDK's default processor, so that this example sends nothing to OpenAI.
        # In your own application use add_trace_processor and your others keep working.
        set_trace_processors([EtaTracingProcessor(eta)])
        asyncio.run(example(eta, args.url, args.api_key, args.runs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
