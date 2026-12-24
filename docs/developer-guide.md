# Developer guide: sending your agents' work to Universal AI ETA

Three ways in, all recording the same canonical events (schema v1). Only metadata is sent: ids,
times, states, model and provider names, token counts, and the names you give agents, tools, tasks
and workflows. Prompts, outputs, tool arguments, results and error messages are never sent. Do not
put content into those names.

| You have | Use | Events say |
|---|---|---|
| Your own agent or pipeline code | the Python SDK, `universal_eta` | `sdk_instrumented` |
| OpenTelemetry GenAI spans | `eta_otel`: live processor or OTLP JSON import | `otel_imported` |
| The OpenAI Agents SDK | `universal_eta.integrations.openai_agents` | `sdk_instrumented` |

Nothing here is published to PyPI. None of it was tried against a real OpenAI or other provider
model: the tests and examples use local stand-ins.

## 1. Start a server

From a checkout, in local mode (no key, this machine only). Run the server in a terminal of its own.

```bash
make setup
```

```bash
ETA_AUTH_MODE=local make migrate serve
```

With `ETA_AUTH_MODE=api_key` (the default) create a key with `eta-api create-workspace <id>` and
`eta-api create-key <id>`, and give it to clients as `ETA_API_KEY`.

<!-- check-after-merge -->
Keys have scopes: give a client that only reports `ingest`, one that also asks for forecasts `read` as well, and keep
`admin` to yourself. `eta-api keys create <workspace> --scopes ingest` makes one; `keys list` and `keys revoke` manage
them, and `--expires-days` limits a key's life.
<!-- end check-after-merge -->

## 2. Install into your own project

Python 3.12 or later. Take only what you use; `<repo>` is the checkout.

```text
pip install <repo>/packages/py_sdk                                  # SDK only, no dependencies
pip install "<repo>/packages/py_sdk[openai-agents]"                 # + OpenAI Agents SDK
pip install <repo>/packages/py_sdk <repo>/packages/otel_mapper      # + OTLP file import
pip install <repo>/packages/py_sdk "<repo>/packages/otel_mapper[sdk]"   # + live span processor
```

With `uv`, use `uv add --editable` with the same paths; without `--editable` uv refuses the pair
with the mapper. Always name `py_sdk` in the same command as `otel_mapper`: on its own the
installer would look for a package called `universal-eta` on PyPI, which is not this one.
`sh examples/integrations/check_install.sh` checks these combinations from outside the checkout.

## 3. The Python SDK

The Python blocks in this guide build on each other: run them in order, in one session.
(`examples/integrations/test_developer_guide.py` does exactly that against a live server.)

```python
import os
import time

from universal_eta import Client

URL = os.environ.get("ETA_URL", "http://127.0.0.1:8000")
eta = Client(URL, os.environ.get("ETA_API_KEY"))  # a local-mode server needs no key

with eta.workflow("guide-flow") as run:
    research = run.task("research", task_type="agent_run", agent="researcher")
    review = run.task("review", task_type="agent_run", agent="reviewer", depends_on=research)
    with research, research.tool("search"):
        time.sleep(0.05)
    with review:
        time.sleep(0.05)

assert eta.flush(10), eta.stats  # events are sent in the background
```

Leaving a `with` block records how it ended: completed, failed for an `Exception`, cancelled for
cancellation or an interrupt. A task you declare and never enter stays `pending`. All task options
and states are in the [SDK README](../packages/py_sdk/README.md).

### Ask how long a running task has left

A forecast needs history: with too little, the server says so instead of guessing.

```python
def summarise(ask: bool = False) -> None:
    with (
        eta.workflow("guide-flow") as run,
        run.task("summarise", task_type="model_call", model="local-stand-in") as task,
    ):
        if ask:
            eta.flush()  # the server must have seen the task
            forecast = eta.get_task_forecast(task)
            if forecast.available:
                print("p50 seconds left:", forecast.remaining_seconds["p50"])
                print("confidence:", forecast.confidence_label)
            else:
                print("no ETA:", forecast.reason)
        time.sleep(0.3)


for _ in range(8):
    summarise()
summarise(ask=True)
```

## 4. OpenTelemetry GenAI spans

Mapped against the GenAI semantic conventions release **v0.1.0** (commit `d0e74ba`). A span is
work when `gen_ai.operation.name` is `chat`, `generate_content`, `text_completion`, `embeddings`,
`invoke_agent`, `execute_tool` or `invoke_<something>`; other spans only carry nesting. Spans are
never named or described from their span name, status text or events' messages.

### Live, from a Python process

The processor only observes: your exporters and other processors stay as they are.

```python
from eta_otel.live import EtaSpanProcessor
from opentelemetry.sdk.trace import TracerProvider

provider = TracerProvider()
provider.add_span_processor(EtaSpanProcessor(eta))
tracer = provider.get_tracer("my-agent")

AGENT = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "planner"}
TOOL = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "fetch"}

with tracer.start_as_current_span("invoke_agent planner", attributes=AGENT):
    with tracer.start_as_current_span("execute_tool fetch", attributes=TOOL):
        time.sleep(0.05)

assert eta.flush(10), eta.stats
```

Set the identifying attributes (operation, agent, tool, model, provider) when the span is created,
as above. That is what the running task is known by.

### From a file

`eta-otel import` reads OTLP/JSON: one trace export request, or one per line, which is what the
OpenTelemetry Collector's `file` exporter writes. Binary protobuf is not read. To have a file to try,
with `opentelemetry-exporter-otlp-json-common` installed:

```python
import json
from pathlib import Path

from opentelemetry.exporter.otlp.json.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

memory = InMemorySpanExporter()
offline = TracerProvider()
offline.add_span_processor(SimpleSpanProcessor(memory))
CHAT = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "local-stand-in"}
with offline.get_tracer("my-agent").start_as_current_span("chat", attributes=CHAT):
    time.sleep(0.05)

request = encode_spans(memory.get_finished_spans()).to_dict()
Path("traces.json").write_text(json.dumps(request))
```

```bash
eta-otel import traces.json --url http://127.0.0.1:8000 --dry-run
```

```bash
eta-otel import traces.json --url http://127.0.0.1:8000
```

The command prints counts. Its exit code is 0 when everything was delivered, 1 when something was
not (`rejected` includes conflicts), and 2 when nothing was tried.

- Importing a file again changes nothing: event ids come from the spans (`duplicates`).
- Give all the files of a trace to one command. A parent in another file is not linked, and
  importing the two together afterwards reports conflicts.
- Do not import a trace that was already captured live. Where the two agree the events are
  duplicates; where they differ (a cancellation the file cannot show) they are conflicts, and the
  first report is kept.
- `--keep my.attribute` also copies an attribute of yours, if it is a number, a flag or a short
  value without spaces. Names that look like content are refused.

### Two times on every event

The schema keeps `occurred_at` (when it happened) and `observed_at` (when the source saw it)
apart. A span carries no second time, so **`observed_at` equals `occurred_at`** and the import time
is not recorded in it. The server stamps `received_at` itself, which is when the data arrived.
Writing the importing machine's clock into `observed_at` would make every re-import differ from the
stored event, and be refused as a conflict instead of recognised as a duplicate.

So for imported data, do not read `observed_at` as "when this was known": use `received_at`.

## 5. OpenAI Agents SDK

One processor, added next to the ones you have. This block uses the SDK's `ScriptedModel`, a test
double, so that it runs without OpenAI; use your own model.

```python
import asyncio

from agents import Agent, Runner, add_trace_processor
from agents.testing import ScriptedModel, assistant_message
from universal_eta.integrations.openai_agents import EtaTracingProcessor

add_trace_processor(EtaTracingProcessor(eta))

model = ScriptedModel([[assistant_message("done")]], emit_traces=True)
asyncio.run(Runner.run(Agent(name="researcher", model=model), "hello"))
assert eta.flush(10), eta.stats
```

`add_trace_processor` leaves the SDK's default processor in place, and that one exports traces to
OpenAI when an API key is set. This integration sends only to your ETA server. To stop the other
export, register with `set_trace_processors([...])` instead, which replaces what was there.
Nothing is recorded while tracing is disabled.

## 6. Read what was stored

```python
import urllib.request


def get(path: str) -> dict:
    key = os.environ.get("ETA_API_KEY")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    with urllib.request.urlopen(urllib.request.Request(URL + path, headers=headers)) as reply:
        return json.load(reply)


for task in get(f"/v1/runs/{run.id}")["tasks"]:
    if task["task_type"]:  # skips the entry that only carries the run's own events
        print(task["task_category"], task["status"], task["active_duration_seconds"])
```

The whole API is described in [`openapi.json`](openapi.json).

### Making history that can be used

A forecast uses the workspace's own earlier tasks with the same `task_type` and `source_type`; public data is never
used. Over plain HTTP, give a task a `task_type`, a `task_started` event and a `task_completed` event. After
`task_waiting` or `task_blocked`, send `task_started` again when work resumes. About five comparable completed tasks are
needed for any estimate, and about nine for a P90.

## 7. What cannot be seen

Each integration declares its limits in code (`CAPABILITIES`). The ones that can mislead:

**Recorded as completed although the work did not succeed**

- Agents SDK: a tool whose own code catches an error and returns it as a result; and a tool that
  times out with `timeout_behavior="error_as_result"`, the SDK's default. The span carries no
  error. Use `timeout_behavior="raise_exception"` if timeouts must show as failures; that also
  ends the run.
- OpenTelemetry: a span ended without recording its error. `start_as_current_span` records it for
  you; a span you end by hand needs `span.set_status(StatusCode.ERROR)`.
- OpenTelemetry files: a cancelled span. OpenTelemetry Python records nothing for
  `CancelledError`. The live processor sees it; a file cannot. Set `error.type` to `cancelled` in
  your instrumentation if you import files.

**Never completed**

- A span or task that never ends stays `running` when captured live. OTLP files hold only ended
  spans, so it is missing there.
- Agents SDK: a run waiting for tool approval is `waiting`, and the wait is not counted as work.
  It continues as the same tasks only when resumed **in the same process**, and is matched by name
  within the trace. Resumed elsewhere, or never, those tasks stay `waiting`.
- Agents SDK with `trace_include_sensitive_data=False`: a tool call refused by a tool input
  guardrail in a run's last turn cannot be told from a pause, so the run stays `waiting`.
- OpenTelemetry: a trace whose root span is not in the data (it started in another service) gets
  its tasks, but the run has no start, finish or status.

**Not there at all**

- Costs, from either. Waiting, retries and queueing, from OpenTelemetry.
- Order between tasks: nesting and handoffs are not dependencies. Declare them
  (`depends_on` in the SDK; a span link with `eta.dependency = true` in OpenTelemetry).
- Agents SDK: hosted tools (web search and the like), guardrail and handoff spans, provider names,
  and with the Responses API the model name unless sensitive data is recorded.

## Examples

[`examples/integrations`](../examples/integrations/README.md) has three programs that run against a
live server and check the stored states and a forecast.
