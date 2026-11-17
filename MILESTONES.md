# Implementation plan and verifiable milestones

Every milestone must end with executable tests, a brief demonstration, documented limitations and a status update. Do not start a later milestone while the current vertical slice is broken. Do not confuse future roadmap with present implementation.

## M0 — Repository and development environment

**Deliver:** Monorepo skeleton; Python/TS formatting and type checks; local Postgres+FastAPI+React/extension build; Docker Compose, CI, README, env example (no secrets). Healthz/readyz.

**Verify:** Fresh checkout runs setup commands and tests; README includes exact commands; no paid service required for dev.

## M1 — Canonical events and durable history

**Deliver:** Pydantic schemas and OpenAPI, versioned migrations, task lifecycle reducer, idempotent `POST /v1/events`, run/task read endpoints, local browser event queue implementation behind interface, workspace auth in nonlocal mode.

**Verify:** 1000-event ingestion test, duplicate/out-of-order events, failures/retries and schema rejection; no cross-tenant reads; correct observed vs occurred timestamps.

## M1.5 — Trace sourcing, rights gates and validated historical data

**Deliver:** `DATA_INGESTION.md` source catalogue implemented as versioned manifests; legal/consent review gate; a resumable, idempotent ingestion CLI with source-specific parsers, metadata-only projections, SHA/revision lineage, deduplication, quarantine/quality reports, and source-aware training snapshots. Import small approved fixtures for FreeInference and SyFI; build an AgentTrace or Trace Commons parser; keep Exgentic quarantined until its rights are cleared and account for its known removed retry/tool spans. Do not silently download full datasets. Provide a baseline time-split evaluation on actual imported metadata.

**Verify:** Reproducible pinned sample imports, exact accepted/rejected counts and reasons, no retained raw prompt/tool text, no training labels invented for censored or failed sessions, attribution/rights manifest, time-split validation, deduplication and resume tests. Negative tests for private data leakage. No source marked `review_required` appears in training data.

## M2 — First usable ETA engine

**Deliver:** Weighted similar-history cohort selector, cold-start shrinkage, conditional remaining-time prediction, quantile outputs, forecast snapshots, read endpoint, transparent insufficient-data UX, calibration evaluator. Use approved provenance-labelled M1.5 history, measure source-specific/cold-start effects and keep task-type cohorts separate.

**Verify:** Synthetic workloads with known durations produce meaningful ordered quantiles; elapsed conditioning is correct; no negative ETA; time-split validation output on imported history; time/group leakage checks; leave-one-source/model-out reports where sample sizes allow; repeatable seeded results. Include one instrumented SDK real task and predictions.

## M3 — Multi-agent workflow forecasting

**Deliver:** Workflow DAG API, cycle validation, stochastic resource-aware simulator, start/finish quantiles for each task, workflow completion quantiles, bottleneck criticality scores, revision on failed/retried tasks.

**Verify:** Demonstration with >=5 agents includes parallel jobs, dependencies, waiting start times, failed task and rerun, changed critical path. For fixed A=4, B=7 parallel and C=3 after both, makespan=10, not 14. Seeded simulation reproducible.

## M4 — Browser extension (ChatGPT + Claude)

**Deliver:** Chrome MV3 extension with per-site permissions, two isolated adapters, local persisted history, standalone TypeScript historical-baseline predictor, elapsed timer, ETA overlay with uncertainty/source label, adapter diagnostics, optional backend sync; safe disabled state.

**Verify:** DOM fixture tests for submit/start/finish/cancel/navigate cases for both sites; Playwright fixture-based tests; manual release smoke test on both live sites. Failed adapters never show a fabricated 'completed' or exact model. No cookies/keys/network interception. With cloud disabled, extension still forecasts from enough local completed tasks; with no history, it explicitly says so.

## M5 — Live web dashboard and developer experience

**Deliver:** Real-data dashboard task list, DAG, task & workflow ETA panels, event history, calibration chart and SSE updates; Python SDK context managers, examples and API docs.

**Verify:** Complete local E2E flow: run five-agent demo -> inspect predictions -> inject failure -> see revised workflow ETA; run browser task -> see local timing; SDK import works from external sample project.

## M6 — Privacy, security, packaging and beta

**Deliver:** Data export/delete, retention and consent UI, authz test suite, publishable extension privacy policy, dependency audit, self-host guide, release notes, capability matrix and versioning. Include dataset attribution, source rights/lineage ledger, tenant opt-out/delete propagation through training snapshots, and source import privacy review.

**Verify:** Security review checklist; multi-tenant isolation; no raw prompt storage without opt-in; no sensitive data in logs; no blanket host permissions; CI green, documented browser support and limitations.

## Post-v1 roadmap (do not implement until core evidence exists)

- Gemini and other website adapters, plus Firefox/Edge/browser variations.
- More Python and TypeScript SDK adapters; OTEL collector plug-ins.
- Advanced forecasting models, drift detection and user-controlled similarity features.
- Managed cloud accounts, team auth, hosted deployment, telemetry consent flows.
- Read-only coordination recommendations, eventually opt-in automatic scheduling and assignment with policy guardrails.
- Support for richer resource constraints, dynamic DAG expansion and uncertainty correlations.

## First coding-agent execution request

Implement **M0 then M1**, including tests and a sample ingest/retrieval demonstration. Then implement **M1.5** source registry, approved metadata-only imports, and reproducible baseline evaluation before fitting M2. Avoid building the browser extension or dashboard before backend data and estimation semantics are validated. This keeps the first delivery verifiable rather than an empty UI shell.
