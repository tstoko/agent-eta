# Six agents: parallel work, a failure and a changed critical path

```text
plan ─┬─ research ── write ─┬─ review
      └─ code ────── test ──┘          research, code and write share two model slots
```

**`simulated.py`** is SIMULATED: invented durations, a virtual clock, no server, the same output every time.

```bash
make five-agents-simulated
```

**`live.py`** runs against a server. The agents run concurrently through the SDK; events, storage and forecasts are real.
Their work is simulated: they sleep. The failure is injected. It takes about 25 seconds.

```bash
make five-agents ARGS="--url http://127.0.0.1:8000"     # add --api-key <key> unless the server is in local mode
```

Both show, in order: the review starting only when both branches are done; research and code in parallel; research
failing, which leaves `write` and `review` without a finish time while `test` keeps its own; and the rerun, after which
the critical path is `research > write > review` instead of `code > test > review`.

**`load_smoke.py`** measures forecast latency for a 20-step workflow and runs 100 concurrent tasks with synthetic data.
Use a scratch database.

```bash
make workflow-load-smoke ARGS="--url http://127.0.0.1:8000"
```
