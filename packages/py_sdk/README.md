# universal-eta (Python SDK)

Instrument your own agent or pipeline code so an ETA server can record what ran, how long it
took and what depended on what. Import name: `universal_eta`. Python 3.12+, standard library only;
the OpenAI Agents SDK integration is an optional extra.

Not published to PyPI. Install from a checkout of this repository:

```bash
pip install /path/to/repo/packages/py_sdk
# or, in a uv project (add --editable if you also add packages/otel_mapper)
uv add /path/to/repo/packages/py_sdk
```

## Use

```python
from universal_eta import Client

with Client(endpoint="http://127.0.0.1:8000", api_key="eta_...") as eta:
    with eta.workflow("launch-flow") as wf:
        research = wf.task("research", agent="a1", model="provider/model")
        testing = wf.task("testing", agent="a2", depends_on=[research.id])
        with research:
            ...
        with testing:
            ...
```

`wf.task()` declares a task (`task_queued`, plus one `dependency_added` per upstream). Entering it
starts it; leaving it completes, fails or cancels it. A task that is declared but never entered
stays `pending`. `eta.run()` is the same as `workflow()` without a workflow name.

Async code uses the same objects with `async with`. A decorator times each call as one task, in
the current run or in a run of its own:

```python
@eta.instrument("embed", agent="indexer")
async def embed(batch): ...
```

Generators cannot be decorated (their run time is not their call time); use a task inside them.

### Task options

`agent`, `model`, `provider`, `category`, `task_type` (`user_defined` by default, or `model_call`,
`agent_run`, `tool_call`), `input_tokens`, `input_bytes`, `complexity`
(`small` / `medium` / `large` / `xlarge`), `depends_on` (task handles or ids), `pool` (the
resource pool it runs in) and `key` (the step of a declared workflow it carries out; the task
name by default).

Anything you leave out is sent as unknown; a misspelled option raises `TypeError`. `model` is stored exactly as given: it is never split
into a provider and a model. Pass sizes when you declare the task, because the forecaster only
uses what was known when the task started.

### Explicit events

```python
with wf.task("call") as task:
    task.progress(0.4)          # fraction done is optional
    task.waiting()              # or task.blocked()
    task.resume()
    with task.tool("search"):   # or tool_started("search") / tool_finished("search")
        ...
    task.retrying(error)        # this attempt failed
    task.start()                # call when the next attempt actually begins
```

Without a context manager: `task.start()`, then `complete()`, `fail(error)` or `cancel()`.
Entering a task again after it ended records a new attempt:

```python
task = wf.task("fetch")
for _ in range(3):
    try:
        with task:
            fetch()
        break
    except ConnectionError:
        pass
```

An `Exception` escaping a task or run marks it failed. `KeyboardInterrupt`, `SystemExit` and
`asyncio.CancelledError` mark it cancelled. The exception always propagates unchanged.

## Forecasts

```python
eta.flush()                                  # events are sent in the background
forecast = eta.get_task_forecast(task)       # or: await eta.aget_task_forecast(task)
if forecast.available:
    print(forecast.remaining_seconds["p50"], forecast.confidence_label)
else:
    print("no ETA:", forecast.reason)
```

The call never raises. `reason` is the server's explanation, or one of `disabled`,
`invalid_task_id`, `unreachable`, `timeout`, `endpoint_not_found` (the server has no
`GET /v1/tasks/{id}/forecast`), `task_not_found`, `http_<status>`, `invalid_response`,
`no_estimate`. Missing quantiles stay `None`.

## Workflows

Declare the steps once, for example at start-up. Every run of the workflow is then forecast as a
whole, including steps that have not begun:

```python
from universal_eta import WorkflowGraph

graph = WorkflowGraph()
graph.task("research", agent="a1", pool="llm")          # same options as wf.task()
graph.task("write", agent="a2", depends_on=["research"])
graph.pool("llm", capacity=2)                            # at most two at the same time
declared = eta.declare_workflow("launch-flow", graph)
if not declared.ok:
    print(declared.reason, declared.detail)              # e.g. "cycle", "dependency cycle: a -> b -> a"

with eta.workflow("launch-flow") as wf:
    ...
    eta.flush()
    f = eta.get_workflow_forecast(wf)                    # or a workflow id: its latest run
    print(f.remaining_seconds["p50"], f.critical_path, f.reason)
    for step in f.tasks:
        print(step.name, step.status, step.predicted_start_at.get("p50"), step.waiting_for)
```

- A step and a task belong together if they have the same name (or `key`). Describe the step like the
  task: comparable past tasks are found by type, category, model and sizes.
- Declaring replaces the graph the server has. Declaring the same graph again changes nothing.
- The graph describes and forecasts; it does not start, order or limit anything in your program.
- Without a declared graph, `depends_on` on tasks is enough to forecast waiting tasks.
- Neither call raises because of the backend. Both have async variants: `adeclare_workflow`,
  `aget_workflow_forecast`.

## Integrations

The [developer guide](../../docs/developer-guide.md) covers all the ways in, and what each cannot
see.

### OpenAI Agents SDK

```bash
pip install "/path/to/repo/packages/py_sdk[openai-agents]"   # openai-agents 0.30.0 or later
```

```python
from agents import add_trace_processor
from universal_eta import Client
from universal_eta.integrations.openai_agents import EtaTracingProcessor

add_trace_processor(EtaTracingProcessor(Client("http://127.0.0.1:8000")))
```

One SDK trace is one run; runner runs, agents, model calls and function tools are tasks, and a run
waiting for tool approval is `waiting`. Your other trace processors stay, including the SDK's
default exporter to OpenAI. `CAPABILITIES` in the same module lists what it cannot see. Tested
with openai-agents 0.30.0 and local fake models; no OpenAI model was called.

### Events built elsewhere

`eta.submit_event(event)` queues an already built canonical event; `eta.send_events(events)` sends
a list now and returns counts, for imports. Whoever builds an event answers for what it contains.

OpenTelemetry GenAI spans are handled by [`universal-eta-otel`](../otel_mapper/README.md).

## What is sent

Metadata only: run, task and event ids; event type, attempt and timestamps; the workflow name,
agent id, provider, model, task type and category; input sizes; progress fraction; tool names;
upstream task ids; resource pools and declared graphs; and, for failures, the exception **class name**.

Never sent: arguments, return values, prompts, outputs or exception messages.

The labels you choose are sent as written, so keep content out of them. This matters most for the
**task name**, which is used as the task category unless you pass `category=`, and is part of the
task id. The decorator uses the function name. Characters the schema does not allow in workflow
and agent ids are replaced with `_`.

## Behaviour when the server is slow or down

- Recording an event only appends to an in-memory queue (`max_queue`, default 10,000). A daemon
  thread sends batches. When the queue is full the oldest events are dropped.
- Network errors, 408, 429 and 5xx are retried `max_retries` times (default 3) with exponential
  backoff, using the same event ids, so the server never counts an event twice. If the server names
  a pause (`Retry-After`), it is kept, up to 60 s. Other responses are not retried. Redirects are not followed.
- `eta.stats` and `eta.dropped_events` count what was lost. One warning is logged; later drops
  are logged at debug level. Logs never contain event data or the API key.
- `flush(timeout)` and `close(timeout)` wait at most `timeout` (default `flush_timeout`, 2 s) and
  return `True` only if every event so far was delivered. A client that was not closed is closed
  at interpreter exit.
- `Client(endpoint=None)` or `enabled=False` is a no-op: your code runs, nothing is sent.
- A malformed `endpoint` raises `ValueError` when the client is created. So does an API key with plain
  `http` to another computer, which would send it readable for everybody on the way. On a private
  network you trust, such as between containers, pass `allow_insecure_http=True`.

## Limitations

- The queue is in memory: events still queued when the process is killed are lost.
- The current run and parent task follow `asyncio` tasks and `asyncio.to_thread`, not plain
  threads or thread pools. In a worker thread use the run object (`wf.task(...)`); a decorated
  function called there gets a run of its own.
- Create the client after forking; a forked child does not inherit the sender thread.
- One task handle is one unit of work. Do not share it between concurrent coroutines or threads.
- Run events need a task id in schema v1, so each run also lists an entry `<run_id>.run` with
  status `unknown` and no task type. Skip it when listing tasks.
- Timestamps come from the machine's wall clock.
- No automatic instrumentation of model provider SDKs.

## Example

[`examples/integrations`](../../examples/integrations/README.md) has an instrumented agent loop, an
OpenTelemetry one and an Agents SDK one. [`examples/sdk_quickstart`](../../examples/sdk_quickstart/quickstart.py) instruments real local
work, builds history and asks for a forecast. With a server running:

```bash
make sdk-quickstart ARGS="--url http://127.0.0.1:8000"
```

## Licence

Apache-2.0; see `LICENSE` and `NOTICE` in this package.
