# Milestone status

## M0 — Repository and development environment · done (Python scope)
- uv monorepo, ruff, mypy `--strict`, pytest; `make check`.
- `/healthz`, `/readyz`; Dockerfile + `infra/docker-compose.yml` (PostgreSQL 16 + API).
- GitHub Actions: lint, typecheck, tests on SQLite **and** PostgreSQL, OpenAPI drift check, compose smoke test.
- `.env.example` without secrets; no paid services needed.
- **Not yet:** TypeScript/React/extension toolchain (starts with M4 per starter task, see ADR 0001).
- **Not verified locally:** Docker Compose (Docker not installed on the dev machine); covered by the CI `compose` job.

## M1 — Canonical events and durable history · done (backend)
- Pydantic v2 canonical event schema v1, generated OpenAPI (`docs/openapi.json`).
- Alembic migration `0001` (workspaces, api_keys, events, runs, tasks, task_dependencies) with up/down test.
- Idempotent atomic `POST /v1/events`; run/task read endpoints with pagination and filters.
- Lifecycle reducer: stable ordering `(occurred_at, sequence, observed_at, event_id)`, terminal-status
  guard, retries/attempts, no fabricated start times/durations/model IDs.
- Tests (49): 1000-event batch, duplicates (cross-batch and in-batch), id-reuse conflicts, out-of-order
  across batches, failure → retry → success, atomic schema rejection, content-key rejection,
  cross-tenant isolation, workspace-id spoofing, loopback-only local mode, observed vs occurred vs
  received timestamps, UTC normalisation, migrations down/up, sample-flow fixture.
- Demo: `examples/sample_task_flow/demo.py` against a live server with persisted SQLite data.
- **Not yet:** local browser event queue implementation (TypeScript, comes with M4); `users`/`memberships`.

## Next: M1.5 — trace sourcing, rights gates and validated historical data
Source catalogue as versioned manifests, rights gate, resumable metadata-only import CLI, pinned
small fixtures for approved sources, baseline time-split evaluation. See `DATA_INGESTION.md`.
