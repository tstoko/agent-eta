# Universal AI ETA — build handoff

**Status:** M0 + M1 (Python backend) implemented: canonical events, idempotent ingestion, run/task history. No forecasting yet (M2), no browser extension or dashboard yet. See [`docs/STATUS.md`](docs/STATUS.md).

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

Candidate sources have been researched, but **none have been downloaded, imported, licensed for our use, or evaluated as part of this pack**. Source-specific licensing approval is mandatory before ingestion. The most promising starting sources are Harvard FreeInference and SyFI TraceLab; Exgentic requires special handling because its chat-only version removes failed retries and tool spans. See `DATA_INGESTION.md`.

## Quickstart (M0/M1 backend)

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 (`uv python install 3.12`). No paid services or API keys.

```bash
uv sync --all-packages        # install workspace packages + dev tools
make check                    # ruff + mypy --strict + pytest (SQLite)
```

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

**macOS note:** if `import eta_api` fails inside `.venv` although `uv sync` succeeded, the editable-install `.pth` files may carry the macOS "hidden" flag, which Python skips. Fix with `chflags nohidden .venv/lib/python3.12/site-packages/*.pth`.

### Layout

```text
packages/schemas/   eta_schemas: canonical event schema v1 (Pydantic)
services/api/       eta_api: FastAPI app, SQLAlchemy models, Alembic migrations, lifecycle reducer, CLI
examples/           sample_task_flow demo (stdlib HTTP client)
tests/fixtures/     shared JSON event fixtures
infra/              docker-compose.yml (PostgreSQL + API)
docs/               status, ADRs, generated OpenAPI
```

### API (v1, implemented)

| Method | Path | Notes |
|---|---|---|
| POST | `/v1/events` | Batch ≤1000; atomic validation; idempotent on `(workspace, event_id)` |
| GET | `/v1/runs` | `status`, `workflow_id`, `limit`, `offset` |
| GET | `/v1/runs/{id}` | Run, derived task states, finish-to-start dependencies |
| GET | `/v1/runs/{id}/events` | Stable-ordered event log |
| GET | `/v1/tasks/{id}` | Task state + its events + lifecycle anomalies |
| GET | `/healthz`, `/readyz` | Liveness / DB readiness |

Forecast, workflow, stream, export and delete endpoints in `TECHNICAL_SPEC.md` §8 are **not implemented yet**.
