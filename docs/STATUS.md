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

## M1.5 — Trace sourcing, rights gates and validated history · done
Acceptance criteria from `DATA_INGESTION.md` §10:

1. **Source registry + rights:** versioned `catalogue.toml`, deny-by-default gate, append-only
   `dataset_rights`. `review_required` sources fail import, fetch and snapshot (tested).
2. **Pinned imports, FreeInference + SyFI:** committed fixtures (17 FI sessions; 4 SyFI sessions /
   216 rounds) with `FIXTURE.json` lineage. Full pinned artifacts were also imported locally
   (sha256 verified); manifests in `docs/evaluations/m1_5_baseline/imports.json`.
3. **Exgentic mapper** on a synthetic, schema-shaped fixture only; content markers proven dropped.
4. **Third mapper:** AgentTrace (metadata-only; monotonic-clock spans; no outcome).
5. **Quarantine report** per batch: corrupt rows, missing identity/timestamps, zero/negative/
   implausible durations, impossible timestamps, sensitive values, in-source duplicates,
   unverified terminal states, suspected cross-source duplicates.
6. **Tests:** replay idempotency, resume after a simulated crash, no workspace-table writes,
   namespace exclusion, censored/unknown/failed never in success snapshots.
7. **Redaction negative tests:** prompts, tool I/O, reasoning, arguments, keys, emails, paths:
   absent from records, quarantine rows, quality reports and logs.
8. **Baseline evaluation:** time-separated, session-grouped, per source:
   `docs/evaluations/m1_5_baseline/` (results + findings, no target number).
9. **Attribution manifest:** `tests/fixtures/sources/ATTRIBUTION.md` (generated, CI-checked).
10. **No automatic downloads:** only `eta-data fetch` touches the network, for cleared sources.

Tests: 91 (SQLite and embedded PostgreSQL). Key findings, including Codex selection bias in SyFI
round timing and fully censored session outcomes, are in `docs/evaluations/m1_5_baseline/FINDINGS.md`.

**Limitations / deferred:** dataset/import/evaluation HTTP endpoints are CLI-only (allowed by
spec). Leave-one-model/source-out and elapsed-checkpoint evaluation move to M2. Encrypted raw
staging isn't needed yet because no approved source requires retaining content. Rights were
approved for research, training and small samples only, not hosted production or cross-tenant
pooling. See ADR 0002.

## Next: M2 — First usable ETA engine
Weighted similar-history cohorts, cold-start shrinkage, elapsed-conditional remaining time,
forecast snapshots + read endpoint, calibration evaluator, measured against the M1.5 baselines.
