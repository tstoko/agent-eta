# Export format, version 1

`GET /v1/export` needs a key with the scope `admin`. The dashboard has it under **Data & privacy**.

```bash
curl -fH "Authorization: Bearer $ETA_ADMIN_KEY" http://127.0.0.1:8000/v1/export -o export.ndjson
```

UTF-8, one JSON object per line, `application/x-ndjson`. Everything is from one moment. All times are UTC.

- The first line has `type: export` with `format` (`agent-eta-export`), `version`, `exported_at` and the workspace.
- **The last line has `type: end`** and the number of lines of each type. Without it the file is incomplete.
- `version` changes when a reader of the previous one would misunderstand something. New types and fields do not change it: ignore
  what you do not know.

| `type` | one line per | fields |
|---|---|---|
| `retention` | setting | `run_days`, `forecast_days` (`null`: kept), `updated_at` |
| `shared_training_decision` | decision, oldest first | `allowed`, `statement_version`, `decided_at`, `recorded_via` |
| `deleted_run` | run deleted by hand | `run_digest`, `deleted_at` |
| `workflow` | declared workflow | `workflow_id`, `name`, `revision`, … |
| `workflow_graph` | revision of its graph | `workflow_id`, `revision`, `definition`, `content_sha256`, `created_at` |
| `event` | event, in the order of arrival | `received_at`, `event`: as accepted, without the workspace |
| `run`, `task` | run, task | the derived state, as `GET /v1/runs/{id}` shows it |
| `dependency` | dependency reported by events | `upstream_task_id`, `downstream_task_id`, `run_id`, `provenance` |
| `task_forecast` | stored forecast of a task | every stored field, also what it was based on |
| `workflow_forecast` | stored forecast of a run | the same, with `inputs` and the complete `result` |

**Not in it:** API keys (not even their digests), other workspaces, and the server's own counters.

## Sending the events to a server again

Runs, tasks and dependencies are derived from the events, so only those are needed. Declare workflows with `PUT /v1/workflows/{id}/graph`.

```bash
jq -c 'select(.type == "event") | .event' export.ndjson | split -l 500 - part.
```

```bash
for f in part.*; do jq -s '{events: .}' "$f" | curl -fsS -H "Authorization: Bearer $ETA_API_KEY" -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:8000/v1/events | jq -c '{accepted, duplicates, conflicts}'; done
```

- In the same workspace they are all `duplicate`. Events of a run that was deleted there are `conflict`; use another workspace.
- A dependency on a task that later turned up in another run is refused if both are in one request. Send fewer events at a time.
- Events that a server older than M6 accepted with content in nested attributes are refused.

`services/api/tests/test_export.py` checks that the same state results.

## Limits

One export per workspace and two per server process at a time; more get 429. A client that reads nothing for 60 seconds is disconnected.
