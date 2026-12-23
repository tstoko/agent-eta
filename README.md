# Universal AI ETA — build handoff

**Status:** M0, M1, M1.5 and the engine, API and evaluation parts of M2 are implemented (Python backend): canonical events and run/task history; rights-gated, metadata-only public trace imports; task forecasts from a workspace's own history, with stored snapshots and calibration. No workflow forecasts (M3), browser extension or dashboard yet. See [`docs/STATUS.md`](docs/STATUS.md).

**What to give a coding agent:** Open this folder as the project requirements and instruct it to read `AGENTS.md` first. Then implement `MILESTONES.md` in order while treating `PRODUCT_SPEC.md`, `TECHNICAL_SPEC.md`, and `DATA_INGESTION.md` as the source of truth.

## Documents

- `PRODUCT_SPEC.md` — product decisions, users, workflows, scope, UX, acceptance criteria.
- `TECHNICAL_SPEC.md` — architecture, event schema, prediction algorithms, API, security, model integrations and tests.
- `DATA_INGESTION.md` — verified public trace sources, opt-in integrations, licence gates, provenance, quality control, normalisation and evaluation.
- `MILESTONES.md` — ordered, independently verifiable engineering deliverables.
- `AGENTS.md` — operating instructions for the coding agent; non-goals and quality bar.

## One-sentence product

A cross-model ETA prediction and multi-agent workflow-forecasting system, accessible as an easy-to-install standalone browser extension for everyday users and as an SDK/API for developer-run agents.

## Product boundaries

No integration can reveal a closed provider's internal state unless the provider exposes that state. Browser observations are lower-confidence estimates; SDK/instrumentation-based predictions can use richer event data. The engine must label source, confidence, and coverage. **Never claim universal automatic coverage without an integration.**

## Build order

1. Schema and event ingestion (M0–M1).
2. Licensed, provenance-tracked public trace import and evaluation foundation (M1.5).
3. Historical estimator with honest uncertainty (M2).
4. Dependency-aware workflow simulator (M3).
5. Chrome extension observers for ChatGPT and Claude (M4).
6. Live dashboard, developer SDK, calibration and release hardening (M5–M6).

Avoid building automatic agent assignment, a marketplace, or a full SaaS billing system in v1.

## Public trace data status

Rights decisions are recorded in [`catalogue.toml`](packages/data_sources/src/eta_data_sources/catalogue.toml) (deny by default). As of 2026-11-17:

| Source | Status | Imported |
|---|---|---|
| Harvard FreeInference (CC BY 4.0) | `metadata_only`: research, training, small samples | one pinned day (17 sessions) |
| UW SyFI TraceLab v0.0.1 (CC BY 4.0) | `metadata_only`: research, training, small samples | full pinned release |
| AgentTrace (Apache-2.0) | `metadata_only`: research, training, small samples | one pinned file (200 runs) |
| Exgentic chat-only v2, Exgentic full, Trace Commons | `review_required` | nothing (Exgentic parser tested on a synthetic fixture only) |

Not approved for hosted production or cross-tenant pooling. Baseline results: [`docs/evaluations/m1_5_baseline`](docs/evaluations/m1_5_baseline/README.md). Attribution: [`tests/fixtures/sources/ATTRIBUTION.md`](tests/fixtures/sources/ATTRIBUTION.md).

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 (`uv python install 3.12`). No paid services or API keys.

```bash
make setup                    # uv sync --all-packages
make check                    # ruff + mypy --strict + pytest (SQLite)
```

The Makefile runs everything with `uv run --no-sync` and exports `PYTHONPATH` for the workspace `src/` dirs. Outside `make`, use `uv run …` as shown below.

Run the API locally with zero setup (SQLite, unauthenticated loopback-only dev mode):

```bash
export ETA_AUTH_MODE=local ETA_DATABASE_URL=sqlite:///./.data/eta.db
uv run eta-api migrate
uv run eta-api serve          # http://127.0.0.1:8000/docs
uv run python examples/sample_task_flow/demo.py    # in another shell
```

With API keys (how any non-loopback deployment must run):

```bash
export ETA_AUTH_MODE=api_key
uv run eta-api migrate
uv run eta-api create-workspace wk_demo    # prints a one-time API key
uv run eta-api serve
uv run python examples/sample_task_flow/demo.py --api-key <key>
```

PostgreSQL via Docker Compose:

```bash
docker compose -f infra/docker-compose.yml up --build -d
docker compose -f infra/docker-compose.yml exec api eta-api create-workspace wk_demo
```

Run the test suite against PostgreSQL: `ETA_TEST_DATABASE_URL=postgresql+psycopg://eta:eta@localhost:5432/eta uv run pytest`.

**macOS note:** this uv version can leave `.venv` and its editable-install `.pth` files flagged hidden, and Python skips hidden `.pth` files (`ModuleNotFoundError: eta_api`). `make` targets are unaffected; for ad-hoc commands, export the same `PYTHONPATH` as the Makefile.

### Public trace data (M1.5)

```bash
export ETA_DATABASE_URL=sqlite:///./.data/m15.db
uv run eta-api migrate
uv run eta-data sources list                      # rights status of every source
make data-import-fixtures                         # committed metadata-only fixtures, no network

# Full pinned artifacts (explicit download, refused for uncleared sources, sha256-verified):
uv run eta-data fetch uw_syfi_tracelab release_v0.0.1_jsonl     # 53.6 MB into .data/source_cache
uv run eta-data import uw_syfi_tracelab --artifact release_v0.0.1_jsonl
uv run eta-data batches
uv run eta-data quality <batch_id>
uv run eta-data snapshot --name calls --target-type model_call
uv run eta-data evaluate <snapshot_id> --out docs/evaluations/my_run
```

Imports are idempotent (`--replay` re-reads and inserts nothing new) and resume from their last committed chunk after an interruption.

### Forecasts (M2)

With the API running against a new database (see Quickstart):

```bash
make forecast-demo                                # local mode
make forecast-demo ARGS="--api-key <key>"         # api_key mode
```

The demo does real timed work and shows a refusal with no history, forecasts at the start and halfway through a task, a refusal once a task outlasts its history, a waiting task, and the calibration report.

```bash
curl -s "http://127.0.0.1:8000/v1/tasks/<task_id>/forecast?quantiles=0.5,0.8,0.9"
curl -s "http://127.0.0.1:8000/v1/metrics/calibration"
```

How to read a forecast:

- `p80` is the time by which 80% of comparable executions finish, if they complete successfully.
- A null quantile means history does not support it. `reason` and `reason_detail` say why. At least five comparable completed tasks are needed for any estimate and about nine for P90.
- History is the authenticated workspace's own tasks of the same `task_type` and `source_type`. Imported public data is never used.
- To be usable as history, a task needs `task_type`, a `task_started` event and a `task_completed` event. After `task_waiting` or `task_blocked`, send `task_started` again when work resumes.
- Upgrading: `eta-api migrate` applies migration `0003` and derives timing for tasks already stored.

The algorithm is specified in [`docs/predictor.md`](docs/predictor.md). Measured results, including where the predictor loses to simple baselines, are in [`docs/evaluations/m2_predictor/FINDINGS.md`](docs/evaluations/m2_predictor/FINDINGS.md). To repeat them on imported data:

```bash
uv run eta-data snapshot --name m2 --target-type model_call --include-unsuccessful
uv run eta-data evaluate-predictor <snapshot_id> --out docs/evaluations/my_run
```

### Layout

```text
packages/schemas/       eta_schemas: canonical event schema v1 + historical record schema
packages/data_sources/  eta_data_sources: rights catalogue + metadata-only parsers
packages/data_pipeline/ eta_data_pipeline: import, quarantine, quality, snapshots, `eta-data` CLI
packages/evaluation/    eta_evaluation: time-split baselines, predictor comparison, metrics (pure)
packages/predictor/     eta_predictor: similar-history duration forecasts (pure, NumPy only)
services/api/       eta_api: FastAPI app, SQLAlchemy models, Alembic migrations, lifecycle reducer, CLI
examples/           sample_task_flow and forecast_demo (stdlib HTTP clients)
tests/fixtures/     event fixtures; predictor/ = shared golden forecast cases; sources/ = pinned metadata-only trace samples + ATTRIBUTION.md
infra/              docker-compose.yml (PostgreSQL + API)
docs/               status, ADRs, predictor algorithm, evaluations, generated OpenAPI
```

### API (v1, implemented)

| Method | Path | Notes |
|---|---|---|
| POST | `/v1/events` | Batch ≤1000; atomic validation; idempotent on `(workspace, event_id)` |
| GET | `/v1/runs` | `status`, `workflow_id`, `limit`, `offset` |
| GET | `/v1/runs/{id}` | Run, derived task states, finish-to-start dependencies |
| GET | `/v1/runs/{id}/events` | Stable-ordered event log |
| GET | `/v1/tasks/{id}` | Task state + its events + lifecycle anomalies |
| GET | `/v1/tasks/{id}/forecast` | `quantiles=0.5,0.8,0.9`; stores an immutable snapshot |
| GET | `/v1/metrics/calibration` | `target_type`, `source_type`, `selection=first\|last\|all` |
| GET | `/healthz`, `/readyz` | Liveness / DB readiness |

Workflow, stream, export and delete endpoints in `TECHNICAL_SPEC.md` §8 are **not implemented yet**.
