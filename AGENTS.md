# Coding-agent instructions — Universal AI ETA

Read `README.md`, `PRODUCT_SPEC.md`, `TECHNICAL_SPEC.md`, `DATA_INGESTION.md`, and `MILESTONES.md` before changing code. Treat them as the product contract. The user's decisions are already reflected; do not reopen architecture discussions unless blocked by a fundamental incompatibility.

## Mission

Implement a real, open-source, provider-agnostic execution-time predictor and workflow forecaster. The browser extension must be the easiest path for ChatGPT/Claude users, while SDK/API/OTEL support must enable deep multi-agent coordination visibility. The first release is read-only observation and prediction, not active orchestration.

## Hard rules

1. Build in milestone order (M0 → M1 → M1.5 → M2 → M3 → M4 → M5 → M6), with tests and a demonstrable vertical slice at each step.
2. Do not claim a provider/site/model integration works unless it is implemented and tested.
3. Do not make up provider internals, model identity, token counts, phases, completion times or confidence metrics.
4. Return `insufficient_history` / `unknown` whenever forecasts cannot be justified. Never show a fabricated ETA to make the UX look complete.
5. Keep core predictor free from provider-specific imports and UI selectors; adapters map events to the canonical schema.
6. Keep prediction, scheduling simulation and future control-plane logic separate.
7. Store prompt/response content **only with explicit affirmative user opt-in**; default metadata-only collection and no automatic transfer of local browser history to cloud.
8. Never capture provider session cookies, access tokens or private network traffic; never bypass access controls.
9. Do not require proprietary API keys to run unit tests, deterministic simulations, or local demo.
10. No unverified precision or accuracy marketing. Include calibration and error measurements.
11. Each endpoint must validate workspace access; never trust client-supplied workspace IDs as authority.
12. SDK must not crash or slow agent workloads significantly if the ETA backend is unreachable; bounded retries and queue caps.
13. Browser DOM changes must degrade gracefully. Use recorded fixtures for regression and explicit manual smoke-test checklist.
14. Make timestamps UTC internally; display wall-clock finish in user's local timezone.
15. Do not import external traces without a documented source revision, hash, rights decision and attribution where required. Public availability is not automatic permission for any use.
16. Public trace imports must be metadata-only by default; never persist raw prompts, tool outputs, reasoning or private code from third-party datasets in canonical event tables. A source blocked on licensing stays out of training.
17. Never pool customer telemetry across tenants for prediction training unless that tenant separately and affirmatively authorised shared training. Handle deletes and opt-outs through lineage.
18. Verify that source preprocessing has not removed the very outcomes being learned (especially failed retries, cancels and wait times). Report selection bias and source-specific coverage.
19. At the end of each milestone, report changed files, run commands, tests passed/failed, limitations, and next milestone; no placeholder demos represented as working integrations.

## Code standards

Python: typed, Pydantic, SQLAlchemy/Alembic, Pytest/Ruff; TS strict, Vitest/Playwright. Feature flags and versioned schemas. Consistent CLI development commands. Meaningful errors. Avoid large dependencies without technical need.

## Starter task for a coding agent

> Read all project specification documents, including `DATA_INGESTION.md`. Implement Milestone M0 and M1 as a minimal but runnable monorepo with a Python FastAPI service, PostgreSQL schema, typed canonical events, safe idempotent event ingestion, run/task read endpoints, Docker Compose development setup, and automated tests covering duplicate and out-of-order events, lifecycle statuses and tenant isolation. Add clear run instructions. Then demonstrate a sample task flow with real persisted events. Do not begin browser integration or complex ML until this passes. Flag any deliberate deviations in an ADR.

## Completion definition

A milestone is complete only when the code runs locally, tests pass, the feature is demonstrated against real persisted/test fixture data, and the documentation tells another developer how to repeat it. “Implemented” cannot mean mock-only UI or untested integration.

## Data workstream after M1

Implement M1.5 as specified in `DATA_INGESTION.md` **before fitting the M2 predictor**. First build a rights-aware source catalogue and import manifest; use pinned metadata-only fixtures for approved sources. Do not download an entire public corpus or use a source with unverified licence as a convenience shortcut. Keep public-source staging separate from tenant workspace data. Reproducible baseline evaluation is part of the data-ingestion completion criteria.
