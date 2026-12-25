# ADR 0001 — M0/M1 backend foundation and deliberate deviations

**Status:** accepted · **Date:** 2026-11-17

## Context
`TECHNICAL_SPEC.md` defines the M0/M1 contract. The first slice was built on a machine without Docker
or a local PostgreSQL install, and M0 lists TypeScript/extension tooling that the starter task says
not to begin until the backend passes.

## Decisions
1. **Python workspace via uv.** `packages/schemas` (`eta_schemas`) and `services/api` (`eta_api`) are
   uv workspace members; one lockfile, one `.venv`.
2. **Portable schema, PostgreSQL first-class, SQLite for zero-setup dev/tests.** Models use portable
   types (`JSON` → `JSONB` on Postgres; a `UTCDateTime` type that guarantees aware UTC values on
   SQLite). The single Alembic migration is the only way the schema is created, including in tests.
   CI runs the full suite on both SQLite and PostgreSQL 16; the suite was also run locally against an
   embedded PostgreSQL. *Deviation:* the spec says PostgreSQL; SQLite is an additional dev backend,
   never a production target.
3. **Recompute-from-history reducer.** Task/run state is re-derived from the full stable-ordered
   event history of each touched task on every ingest (row-locked on Postgres). This makes
   out-of-order and duplicate delivery converge trivially. Cost is O(events per task) per ingest;
   revisit if per-task histories become large.
4. **`task_id` is unique per workspace.** An event placing an existing task in a different run is
   rejected with 409. Matches the spec's `(workspace_id, task_id)` index and `/v1/tasks/{id}` route.
5. **Atomic batches.** Any invalid event rejects the whole batch (422, per-index errors). A reused
   `event_id` with different content is reported as `conflict`, the original is kept.
6. **Content keys rejected.** Attributes such as `prompt`, `response`, `messages`, `tool_output` are
   rejected at validation: there is no content opt-in mechanism yet (AGENTS.md rule 7).
7. **Auth.** `api_key` mode (sha256-hashed bearer keys mapped to one workspace) is the default.
   `local` mode is unauthenticated, single-workspace, loopback-only (checked per request and at
   `serve`). A client-supplied `workspace_id` that differs from the authenticated one gets 403.
   `users`/`memberships` tables are deferred until there is a user-facing login (M5/M6).
8. **Deferred from M0/M1** (tracked in `docs/STATUS.md`): TypeScript/React/extension toolchain and
   the local browser event queue interface (M4), `task_dependencies` same-workflow validation
   (M3 workflow DAG API), retention/export/delete endpoints (M6).
9. **Licence.** `PRODUCT_SPEC.md` §11 proposes Apache-2.0 subject to a pre-release licensing review.
   No LICENSE file is committed until that decision is made; the GitHub repository is private.
   *Decided on 2026-12-24: Apache-2.0, see [ADR 0010](0010-m6-release-and-packaging.md#licence).*

## Correction (2026-12-24)
Decision 3 was not safe for several writers in one run: the run's events were read before its row was
locked, and `FOR UPDATE` deadlocked with the key-share locks taken by inserting tasks. Rows are now
locked `FOR NO KEY UPDATE` before their events are read. `services/api/tests/test_concurrency.py`
reproduces the failure on PostgreSQL (it is skipped on SQLite, which serialises writers).
