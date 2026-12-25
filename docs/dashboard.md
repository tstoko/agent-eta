# Dashboard and live API

Shows what is stored in one workspace: running and finished tasks, workflows with expected start and finish times, why a
forecast changed, and how good earlier estimates were. It never controls an agent. With an `admin` key it can also export and
delete data.

## Start it

Needs `make setup` and `make web-setup` once.

```bash
make dashboard
```

```bash
ETA_AUTH_MODE=local ETA_DATABASE_URL=sqlite:///./.data/eta.db make migrate
```

```bash
ETA_AUTH_MODE=local ETA_DATABASE_URL=sqlite:///./.data/eta.db make serve
```

Open <http://127.0.0.1:8000/dashboard/>. The API serves the built files itself. `ETA_DASHBOARD_DIR` names another folder.
In `api_key` mode the page asks for a workspace key. It stays in that tab until the tab is closed, and is sent only as a header.

While working on the dashboard itself: `npm run dev -w @agent-eta/dashboard` next to `make serve`.

## Repeat the demonstration

With the server running, open the dashboard and start:

```bash
make five-agents ARGS="--url http://127.0.0.1:8000"
```

The agents sleep instead of calling a model, and the failure is injected; events and forecasts are real. After about 15
seconds, open **Workflows** and then `five-agents-…`:

1. Research and code run in parallel. The run has an estimate, `write` and `test` an expected start.
2. Research fails. The estimate of the run is withdrawn, and `write` is held up. `code` and `test` keep their times.
3. Research starts again as attempt 2. The estimate is back, and the feed says how much later the finish is than before.
4. The run finishes. The chart compares every stored estimate with the actual finish.

`make dashboard-test` does the same automatically, along with browser-observed responses and a server restart.

| | |
|---|---|
| ![Running](images/dashboard/demo-running-light.png) | ![Failure](images/dashboard/demo-failure-light.png) |
| ![Revised](images/dashboard/demo-revised-dark.png) | ![Finished](images/dashboard/demo-finished-light.png) |

All pictures: [`images/dashboard`](images/dashboard/). Except for the demo, their events are made up by
[`scenes.ts`](../apps/dashboard/tests/e2e/scenes.ts) and their forecasts computed by the server from them.

## How to read it

- **Range:** 20th to 80th percentile. If the task completes, about 6 in 10 comparable ones end inside it. Text rounds
  outwards. Without history that supports an upper end it says `after …`, and without any it says why.
- **`Early estimate (low)`:** accuracy has not been measured enough here. `Medium` needs 30 finished forecasts, see
  [`predictor.md`](predictor.md). There is no higher level.
- **`Finish not verified`:** the source lost sight of the task. It is neither running nor finished, see below.
- **`Browser-observed`** or **`SDK-instrumented`:** where the information comes from.
- **Thick line in the graph:** the set of steps that most often delayed the finish in the simulated schedules.
- **Calibration** draws no conclusion from fewer than 30 finished forecasts, and shows the 95% interval of every share.
- Times are local; the footer switches to UTC. Hovering over a time shows the full date.

### Tasks whose end was not observed

The event schema has no unknown ending. The browser extension reports one as `task_progress` with `status: unknown` and
`attributes.end_reason`, dated when the task was last seen in progress.

| part | effect |
|---|---|
| Reducer | `status` stays `running`; `end_reason` is set for as long as this is the last thing reported. Any later event clears it |
| Its own forecast | None: `unknown` / `end_not_observed`. Its active time stops when it was last seen |
| History for others | Kept, as an open (right-censored) execution that lasted **at least** until it was last seen. Not a completion, not a failure |
| Calibration | Never scored. Its forecasts are counted under `still_open` |

## Data and privacy

The page **Data & privacy** shows how much is stored, and what each key may do. With the scope `admin` it also offers:

| | |
|---|---|
| **Take it along** | Downloads [everything stored](export-format.md), and checks that the file is complete |
| **Delete a run** | Shows the run first, then asks. A run's own page links here |
| **How long it is kept** | Runs and forecasts have separate periods. Before saving it says what would be deleted |
| **Use outside of this workspace** | Permission for a later version. Off by default; nothing uses it now |

![Data and privacy](images/dashboard/data-light.png)

Without `admin` the page says what is missing instead of offering it. A key without `read` sees only this page.

### Keys

```bash
uv run eta-api keys create my-workspace --label laptop --scopes read,admin --expires-days 30
```

`ingest` sends events and declares workflows, `read` sees everything except settings, `admin` exports, deletes and changes settings. The
default is `ingest,read`. `keys list` shows label, scopes, state and the hour of the last use; `keys revoke <id>` ends a key.
Local mode has no keys and allows everything on this computer.

### What deleting does

- A deleted run does not come back: events that arrive for it later are answered with `conflict` and counted in `discarded`.
- Forecasts of other runs that name one of its tasks go as well. Later forecasts do not use it.
- Open pages reload and no longer show it. Exports and backups are not affected.
- `uv run eta-api workspace delete <id>` removes a workspace with everything in it, after its id was typed. In local mode, restart the
  server afterwards.

### Retention

The default is to keep everything. The server checks every hour (`ETA_RETENTION_INTERVAL_SECONDS`; 0 switches it off), one process
at a time. `uv run eta-api retention run --dry-run` says what would go, and without `--dry-run` it goes. A run counts from the last event the
server received. **Runs that are still open are never deleted**, which includes those of agents that crashed.

## Live updates

`GET /v1/stream` sends server-sent events, for the whole workspace or one `workflow_id`, `run_id` or `task_id`:

| event | data |
|---|---|
| `ready` | `seq`, `resumed`, `heartbeat_seconds`. If `resumed` is false, load everything again |
| `change` | `seq` and the runs, tasks and workflows that changed, in their **present** state. `truncated`: too many to name, or something was deleted; load everything again |
| `heartbeat` | Server time, every 15 s |
| `closing` | `reason`: `key_revoked`, `server_shutdown`, `database_unavailable`, `workspace_removed` |

Send the last `id` as `Last-Event-ID` to go on after an interruption; it works however long ago that was. What happens within
half a second is combined into one message. A stream ends within about 5 seconds after its key was revoked or expired.

**Without a stream:** `GET /v1/changes?since=<seq>` has the same content. The dashboard does this every 5 s when no stream can be
opened, for example behind a proxy that holds answers back.

```bash
curl -N http://127.0.0.1:8000/v1/stream
```

How it works, and why it needs no queue: [ADR 0007](adr/0007-m5-live-api-and-dashboard.md).

### Forecasts in a live view

Every computed forecast is stored. A view that is kept up to date therefore passes the age it accepts:

- `GET /v1/workflows/{id}/forecast?max_age_seconds=25`
- `POST /v1/tasks/forecasts` with `task_ids` and `max_age_seconds`

A stored forecast is reused if it is that young and nothing was reported since that could change it. The dashboard renews on every
change, and otherwise every 30 s on a workflow or task page and every 60 s in lists, only while the page is visible. A watched run thus
stores one snapshot per change plus at most two a minute, however many people watch. A forecast without an estimate stays valid until
anything new is reported in the workspace, so an abandoned task does not collect snapshots.

### Settings

| variable | default | |
|---|---|---|
| `ETA_STREAM_POLL_SECONDS` | 0.5 | How often a process looks for changes made by other processes |
| `ETA_STREAM_MIN_INTERVAL_SECONDS` | 0.5 | Least time between two messages of one stream |
| `ETA_STREAM_HEARTBEAT_SECONDS` | 15 | |
| `ETA_STREAM_KEY_CHECK_SECONDS` | 5 | |
| `ETA_STREAM_MAX_CONNECTIONS` | 500 | Per process; more get 503 |
| `ETA_STREAM_MAX_PER_WORKSPACE` | 200 | The same for one workspace |
| `ETA_RATE_LIMIT_PER_MINUTE` | 1200 | Requests per key and process; 0 for none. More get 429 |
| `ETA_AUTH_FAILURES_PER_MINUTE` | 30 | Failed attempts per client address and process |
| `ETA_RETENTION_INTERVAL_SECONDS` | 3600 | How often old data is looked for |
| `ETA_DASHBOARD_DIR` | `apps/dashboard/dist` | |

A reverse proxy must not buffer `/v1/stream` (the header `X-Accel-Buffering: no` tells nginx) and needs a read timeout above
the heartbeat.

## Measured

On the development laptop (Apple M2, 8 GB), with synthetic events. Another session was using the same machine.

| | SQLite | PostgreSQL 16 |
|---|---|---|
| Event sent until shown on the page, same server, 40 events | median 34 ms, P95 44 ms | not measured |
| Event sent until a stream has it, 50 streams, same server | median 20 ms, P95 24 ms | median 28 ms, P95 31 ms |
| The same, event accepted by another server process | median 252 ms, P95 493 ms | median 294 ms, P95 490 ms |
| Processor use when idle, 0 → 50 streams | 0.1% → 0.7% of a core | 0.2% → 0.7% of a core |
| Memory, 0 → 50 streams | 124 → 128 MB | 78 → 84 MB |
| Storing an event, 0 → 50 streams, P95 | 4 → 5 ms | 6 → 7 ms |
| Listing tasks, 20 requests at a time, 0 → 50 streams, P95 | 176 → 174 ms | 103 → 107 ms |

These are for events that come one at a time. Within half a second after a message, the next one waits.

## Tests

| Command | What it does |
|---|---|
| `make web-check` | Lint, types, build, unit tests: wording, ranges, graph layout on random graphs, reconnecting, polling |
| `make dashboard-test` | Built dashboard in Chromium against a real `eta-api` per test: the demo above, browser responses, server restart, no stream, wrong and revoked key, 32 steps by keyboard, every page at 380 px, export, deletion and retention |
| `uv run pytest services/api` | Stream isolation, resuming, bursts, revoked keys, 60 idle streams; lists and shared forecasts |
| `npm run screenshots -w @agent-eta/dashboard` | Renews the pictures |
| `make stream-load`, `npm run measure -w @agent-eta/dashboard` | The numbers above |

The browser commands need `npx playwright install chromium --no-shell` once. The dashboard's API types are generated from
`docs/openapi.json` with `npm run types -w @agent-eta/dashboard`; a unit test fails if they are out of date.

## Limits

- Tested in Chromium only, and without a real screen reader.
- Without a declared graph or reported dependencies, a run gets no finish time.
- An earlier attempt of a step is not drawn: only the current one is kept with its times.
- A browser conversation has no observable end, so its run shows `No active task` rather than `Finished`.
- Forecasts are only stored while somebody looks or asks, and calibration only knows those.
- An export is held in the browser's memory until it is complete.
- Keys are managed on the command line only.
- A tab open in the background for 10 s closes its stream and catches up when shown again.
