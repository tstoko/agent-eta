# Integration examples

Three programs that send to a live ETA server, read back what was stored, ask for a forecast of a
running task from the history they just made, and exit non-zero if anything differs.

| Program | Shows |
|---|---|
| `generic_agent.py` | A hand-written agent loop with the Python SDK: retry, failure, cancellation, waiting |
| `otel_agent.py` | OpenTelemetry GenAI spans: live processor, then OTLP JSON file import twice |
| `openai_agents_fake_model.py` | The OpenAI Agents SDK with a **local fake model**: approval, resume, cancellation |

No model is called by any of them. The work is `sleep`, so the timings are real and the forecasts
describe only these stand-ins.

With a server running (see the [developer guide](../../docs/developer-guide.md)):

```bash
uv run python examples/integrations/generic_agent.py --url http://127.0.0.1:8000
```

```bash
uv run python examples/integrations/otel_agent.py --url http://127.0.0.1:8000
```

```bash
uv run python examples/integrations/openai_agents_fake_model.py --url http://127.0.0.1:8000
```

With a server that needs a key, set `ETA_API_KEY` or pass `--api-key`. `--runs` sets how much
history is built first (default 12).

`pytest examples/integrations` starts a server of its own on a scratch database and runs all
three, plus the developer guide's Python blocks.
