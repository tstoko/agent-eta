# Technical architecture and contracts — Universal AI ETA

**Version:** 1.1 | **Status:** Implementation contract. Any deviation must be recorded in an ADR and justified with tests.

## 1. Architecture

Build a monorepo with:

```text
apps/
  extension/          # TypeScript, React, Chrome Manifest V3, adapter-based
  dashboard/          # TypeScript, React + Vite, live task/workflow UI
services/
  api/                # Python FastAPI, auth, ingestion, read API, SSE
packages/
  predictor/          # Python library; pure testable forecast functions
  workflow/           # Python library; DAG validation & stochastic scheduling
  py_sdk/             # User-facing Python instrumentation client
  local_predictor/    # TypeScript baseline predictor for offline extension
  schemas/            # Python Pydantic canonical schema + OpenAPI export
  browser-adapters/   # If independently packaged; otherwise within extension
  data_sources/       # Versioned public dataset/customer-trace parsers + rights registry
  data_pipeline/      # Privacy projection, validation, import manifests and snapshots
  evaluation/         # Time-split/transfer evaluation, metrics, dataset cards
examples/
  demo_five_agents/   # Deterministic simulator & one live SDK example
tests/
  fixtures/           # JSON events, sanitized DOM snapshots and tiny rights-cleared trace samples
infra/
  docker-compose.yml # API, dashboard, PostgreSQL, optional queue later
```

A thin TypeScript predictor in `packages/local_predictor/` must support a standalone extension with locally collected browser history. It implements only the robust cohort/quantile baseline and produces compatible output with the Python service; keep shared JSON golden fixtures and semantic-equivalence tests. When an opted-in backend connection is available, prefer the Python engine for advanced workflow forecasting.

Keep v1 simple: Python 3.12+, FastAPI, PostgreSQL, Alembic, SQLAlchemy, Pydantic v2, NumPy/SciPy for prediction, Pytest, Ruff/Mypy; TypeScript strict mode, React, Vite, Playwright, Vitest. Use Docker Compose for local dev. Do **not** require Redis/Kafka, cloud IAM, paid embedding APIs, Kubernetes, or GPU for the first vertical slice. Use Server-Sent Events (SSE) for dashboard/extension forecast subscriptions; authenticated polling as fallback.

All model-specific or website-specific behavior must live in adapters and map to the common schema.

## 2. Data sources and capability tiers

- `browser_observed`: User-visible DOM signals, coarse lifecycle, unknown hidden tool calls. Lower information quality.
- `sdk_instrumented`: Explicit developer run/task/tool events including dependencies and retries. Higher information quality.
- `otel_imported`: OpenTelemetry GenAI spans converted through a versioned mapping; richness varies by exporter.
- `manual`: Submitted event/timing information; mark as user-supplied.
- `public_dataset`: Research trace with source rights, revision, deterministic transform and immutable provenance manifest.
- `customer_import`: Customer-authorised trace export, scoped to their own workspace and retention/consent settings.
- `benchmark_run`: Fully labelled, instrumented reproducible evaluation workload.

The source registry, acquisition candidates, source-specific limitations and full import rules are defined in `DATA_INGESTION.md`. **Do not train on unapproved public sources or use source-card aggregate counts as labels.**

Adapter interface:

```typescript
interface SourceAdapter {
  id: string;
  capabilities: Array<'model_identity'|'run_start'|'run_finish'|'tool_spans'|'agent_spans'|'dependencies'|'tokens'|'costs'>;
  start(): Promise<void>;
  stop(): Promise<void>;
  onEvent(handler: (event: CanonicalEvent) => void): () => void;
}
```

Adapters never imply they support fields absent in their capability set. Capability gaps must be reflected in forecasting confidence / source-quality labels.

## 3. Canonical entities

- `Workspace`: tenancy, access control, retention choices.
- `Run`: parent execution across one prompt, agent invocation or full workflow; timestamps and current state.
- `Task`: unit of execution (model_call, agent_run, tool_call, user_defined). Contains optional parent IDs and assigned agent ID.
- `TaskDependency`: directed edge `(upstream_task_id, downstream_task_id)` with `finish_to_start` semantics in v1; all referenced tasks must belong to one workflow.
- `Agent`: observed worker identity and optional resource-pool/capacity key; **not** autonomous control.
- `Event`: immutable, idempotent action or observation in a task lifecycle.
- `Prediction`: immutable snapshot (target, generated_at, elapsed, quantiles, method, input evidence, sample count, uncertainty reason, model version).
- `RunOutcome`: actual completion, failure, cancellation or unknown; only successfully finished tasks become success-duration training observations; censor unfinished data appropriately.
- `DataSource`: licence/terms, rights review, source/revision, attribution, consent scope, data retention, reliability and permitted modelling uses.
- `ImportBatch`: immutable manifests (source hash, parser version, row counts, accepted/quarantined IDs, privacy projection and imported-at time).
- `TrainingSnapshot`: versioned cohort assembled from rights-eligible canonical records, documented feature cutoff times and complete lineage.

## 4. Event schema v1

Example normalized event:

```json
{
  "schema_version": "1.0",
  "event_id": "evt_01",
  "workspace_id": "wk_demo",
  "run_id": "run_01",
  "workflow_id": "wf_01",
  "task_id": "task_A",
  "parent_task_id": null,
  "agent_id": "researcher",
  "source_type": "sdk_instrumented",
  "source_name": "python-sdk",
  "source_confidence": "instrumented",
  "provider": "anthropic",
  "model_id": "some-model-version",
  "task_type": "agent_run",
  "task_category": "research",
  "event_type": "task_started",
  "status": "running",
  "occurred_at": "2026-11-16T14:00:00Z",
  "observed_at": "2026-11-16T14:00:01Z",
  "sequence": 1,
  "attributes": {
    "input_tokens": null,
    "output_tokens": null,
    "input_bytes": 1200,
    "tool_name": null,
    "attempt": 1,
    "resource_pool": "default",
    "complexity_bucket": "medium"
  }
}
```

Required: schema_version, event_id, workspace_id (server-assigned if authenticated), run_id, task_id, source_type, event_type, occurred_at, observed_at. Optional fields must remain nullable; do not fabricate model_id or token counts. Validate UUID/ULID-like IDs consistently, ISO8601 UTC timestamps, positive units, sensible max payload size and enum values. `workspace_id` cannot be trusted from client alone: derive authoritative scope from auth token. Dedupe by `(workspace_id, event_id)`; preserve original event for audit.

Event types: `run_started`, `task_queued`, `task_started`, `task_progress`, `tool_started`, `tool_finished`, `task_waiting`, `task_blocked`, `task_retrying`, `task_completed`, `task_failed`, `task_cancelled`, `dependency_added`, `dependency_removed`, `run_completed`. Model state transitions explicitly. Events may arrive late or out of order: stable ordering = `(occurred_at, sequence, observed_at, event_id)` with a deterministic tie break. Support reconciliation and status audit. Do not double count tool call spans and parent agent duration.

Additional imported-history envelope (not necessarily attached to every live `CanonicalEvent`): `source_id`, `source_revision`, `import_batch_id`, `raw_record_ref/hash`, `transform_version`, `dataset_rights_scope`, `timestamp_quality`, `field_availability`, `time_semantics`, `target_type`, and `completion_verification`. Preserve separate time semantics: model-call duration != agent end-to-end duration != workflow makespan. Distinguish nested trace/span hierarchy from explicit finish-to-start task dependency edges. Do not keep raw prompt/output/reasoning contents by default.

Allowed task status: `pending`, `running`, `waiting`, `blocked`, `retrying`, `completed`, `failed`, `cancelled`, `unknown`. Terminal statuses cannot revert without a new attempt / explicit correction event.

## 5. Features for prediction and similarity

Use only features available at forecast creation time (prevent data leakage):

- `target_type`, `task_category`, `source_type`, `source_name`, `provider`, `model_id` (or unknown)
- `input_tokens` / `input_bytes`, available context-size buckets, user-supplied complexity bucket, known tool count, expected tool types, agent depth, dependency count, current tool/stage, retry count, elapsed active duration, waiting duration
- Source capability indicators; inferred/task-category signal strength
- Historical per-model, per-provider, per-source duration distributions and empirical throughput when available

Never train on a task's own *future* actual tool count/total output length at its initial prediction. Recompute features as new events arrive. Default task-category inference from prompt text is opt-in: allow user-supplied category or privacy-preserving on-device features. If content-derived embeddings are later added, perform client-side processing where possible and request explicit opt-in; never upload prompts silently.

## 6. Prediction engine design

### Phase A: robust baseline

1. Choose the relevant cohort by target_type and task category, then provider/model and available size/complexity features.
2. Compute similarity weights across historical **completed** tasks. Initially use standardised structured features, explicit categorical distance and a recency adjustment; use a deterministic kernel (e.g. exp(-distance/temperature)). No proprietary model required.
3. Require a minimum effective sample size before presenting calibrated narrow intervals. Calculate `n_eff = (sum(w)^2 / sum(w^2))`. Unknown values do not count as matches.
4. Use hierarchical shrinkage/backoff: exact-model cohort → same provider/task cohort → nearest observed model/task cohort → broader target_type cohort → historical global baseline → no ETA. Cold-start model matching uses *observed* measurable speed, workload and feature similarity, never unverified claims that two models are equivalent.
5. Provide duration quantiles; use weighted empirical distribution with monotone quantile interpolation and minimum uncertainty floors.
6. For an **active** task with elapsed active time `e`, estimate residual distribution **conditional on actual total duration T > e**. Use historical survival-style conditional samples or a fitted censored survival distribution; do not naively return historical median - elapsed. Respect waiting/blocked states separately.
7. Ensure remaining-time quantiles are >= 0; wall-clock finish = current time + predicted remaining, with timezone handled by UI only. Return `null` ETA + reason if evidence is insufficient.
8. Log every forecast snapshot with input features, cohort sizes and predictor version for audit and evaluation.

### Phase B: learned duration model (later)

Only after useful observed data accumulates, train a tabular quantile model (e.g. gradient boosting) with time-split evaluation, baseline comparison, model/version drift monitoring and calibrated quantiles. Never silently replace a better calibrated baseline with an ML model.

### Data quality

Keep separate estimates for browser-observed versus instrumented runs unless cross-source bias is measured and corrected. Public benchmark corpora form their own source strata until held-out transfer tests justify pooling; preserve source weights, censoring and missingness. Exgentic's chat-only filtered v2 excludes failed retry spans and execute-tool/agent spans, so it cannot be used to learn raw retry/tool times (see `DATA_INGESTION.md`). Detect outliers from device sleep/tab inactivity and incomplete browser observation. Distinguish `run_wall_time`, `task_active_time`, `waiting_time`, `tool_time` and `queue_time`.

## 7. Workflow forecast engine

### Inputs

A DAG of task nodes, edges (finish-to-start), task duration distributions (completed tasks have known duration), state, attempt, resource_pool and pool capacity. Tasks can be running, ready, waiting or blocked; status and dependency finish constraints take precedence over ETA UI.

### Output

- Per-task projected earliest start and finish quantiles (P50/P80/P90); label date/time values in timezone-aware format.
- Workflow projected completion quantiles. Do not compute workflow P90 by adding each individual task's P90.
- Current probable bottlenecks and a **criticality score**: fraction of simulated schedules where task is on a delaying/critical path.
- For each blocked task, reason: which upstream task(s) must finish, and the expected start/finish window.
- `unpredictable` and explanatory reasons when missing task graph, missing durations, deadlocks/cycles, or unknown external blockers prevent defensible forecasting.

### Algorithm

1. Validate graph is acyclic; reject cycles with details, detect missing task IDs and duplicate edges.
2. Estimate each task's duration distribution; use scenario samples across independently observed task durations (flag assumed independence) or a documented correlation strategy when data is available.
3. Run seeded Monte Carlo event-driven simulation (v1 default 2,000 runs, configurable). Enforce dependency readiness, active-task progress, resource pool capacities (default unlimited for unknown pool; **label assumption**), and task statuses; tasks not yet started have no artificially elapsed work.
4. For a dependent B, `start_B = max(finish of all predecessors, available worker/resource slot, now if already ready)`. `finish_B = start_B + sampled duration_B`.
5. For tasks with retries, include additional attempts in observed current state; if retry likelihood can be estimated, offer an optional scenario with retry risk; don't silently assume a fixed failure rate.
6. Aggregate resulting start/finish distributions and workflow max finish. Produce bottleneck/criticality ranking from simulated schedules, not from a static longest path alone.
7. On changed prediction, task completion/failure, new dependency, capacity change, or material source event, invalidate only affected downstream nodes plus workflow forecast. Throttle/coalesce UI push to a reasonable cadence without suppressing meaningful events.

Reference example: A and B run in parallel; C depends on both. A=4m, B=7m, C=3m deterministic means finish in 10m, not 14m. If B starts only after A finishes, B's predicted *finish* is A ETA + B estimated duration.

## 8. API design v1

Use REST JSON with autogenerated OpenAPI spec and SSE. Prefix `/v1`. Minimum endpoints:

```text
POST   /v1/events                 ingest batch of validated events (idempotent)
POST   /v1/workflows              create a workflow
PUT    /v1/workflows/{id}/graph   upsert full DAG with revision/ETag
GET    /v1/workflows/{id}         workflow graph, statuses, latest forecast
GET    /v1/workflows/{id}/forecast?quantiles=0.5,0.8,0.9
GET    /v1/tasks/{id}/forecast?quantiles=0.5,0.8,0.9
GET    /v1/runs/{id}              run timeline and task states
GET    /v1/stream?workflow_id=... server-sent changes; authenticated
GET    /v1/metrics/calibration    scoped actual-vs-predicted evaluation
GET    /v1/export                 download user's event/history data
DELETE /v1/runs/{id}              delete run and related telemetry under retention policy
GET    /healthz                   liveness
GET    /readyz                    readiness
```

Prediction response example:

```json
{
  "target_id": "task_B",
  "target_type": "agent_run",
  "as_of": "2026-11-16T14:00:00Z",
  "status": "waiting",
  "predicted_start_at": {"p50": "2026-11-16T14:04:00Z", "p80": "2026-11-16T14:06:00Z"},
  "predicted_finish_at": {"p50": "2026-11-16T14:14:00Z", "p80": "2026-11-16T14:18:00Z"},
  "remaining_seconds": {"p50": 840, "p80": 1080, "p90": 1320},
  "method": "similarity_survival_v1",
  "source_type": "sdk_instrumented",
  "effective_sample_size": 54.2,
  "confidence_label": "medium",
  "confidence_reason": "Similar runs across two model families; dependency A pending",
  "predictor_version": "0.1.0",
  "assumptions": ["unlimited resource capacity where not specified"]
}
```

Quantiles must be explicitly defined: `p80` means 80th percentile of finish time distribution (80% of outcomes expected to finish **by** this time under model assumptions). User-facing range may be P20–P80 or P10–P90; show its definition in details. Numeric `confidence_label` is only calibrated if out-of-sample coverage warrants it; otherwise use “limited history / broad uncertainty.” For waiting tasks, remaining time includes wait plus execution; also return active runtime estimate separately.

Response errors: 400 malformed, 401 missing auth, 403 forbidden, 404 unknown workspace-scoped object, 409 conflict/cycle, 422 invalid event, 429 limited, 503 degraded. Dedupe duplicate `event_id` without duplicate state changes. Implement pagination, timestamps and filters for historical queries.

## 9. Storage and ownership

PostgreSQL tables: `workspaces`, `users`, `memberships`, `runs`, `tasks`, `task_dependencies`, `events`, `predictions`, `source_adapters`, `retention_settings`, `data_sources`, `dataset_rights`, `import_batches`, `import_errors`, `dataset_records`, `data_quality_reports`, `training_snapshots`, `evaluation_runs`. Keep large raw-source files outside Postgres in local/object storage with restrictive access; by default persist only rights-eligible metadata and lineage. Index by `(workspace_id, event_id)`, `(workspace_id, task_id)`, `(workspace_id, occurred_at)` and `(workspace_id, workflow_id)`.

No personal/raw prompt data stored by default. Treat extension-collected browsing data as particularly sensitive. Raw content collection is separately opted into, encrypted and off by default. Provide deletion and export. Users own their execution data and can turn cloud sync off. Aggregated cross-customer training must require a distinct, affirmative permission and avoid leaking customer-specific workloads; use private tenant-level data by default.

Production cloud: TLS, per-workspace authz, rate limits, access logs, secret rotation, encryption at rest, data retention/erasure, secure extension origins, no credentials committed to source. Dev mode authentication bypass permitted only on loopback and disabled in production build.

## 10. Browser extension specifics

- Manifest V3 content scripts scoped to explicit host patterns. Prefer user-initiated `optional_host_permissions` where practical; do not request blanket `all_urls`.
- `MutationObserver` plus semantic UI state detection; avoid brittle single CSS selector assumptions. Add adapter version, health diagnostics, and central lifecycle detector tests.
- Content scripts operate in isolated context. No invasive instrumentation of the host page, no auth token inspection, no private API interception.
- Use an IndexedDB store in extension origin for local event history and offline queue; use `chrome.storage` for user settings and extension-specific state. Background service worker mediates extension-origin storage and network.
- The extension must produce a local ETA using its own collected history **without an account or server** once sufficient comparable events exist; on first install with no history, show elapsed time and clearly say there is not yet enough data. Advanced synced multi-agent forecasts require the backend. End-to-end task lifecycle must survive tabs closing/reopening as best effort; distinguish `unknown_end`/censored cases from verified completion. Track wall-clock vs page-visible duration.
- Display UI only when site adaptation is verified; if unsupported or broken, fail safely with elapsed timer and adapter warning, not fake ETA.
- Browser adapters must expose capability declarations and sanitised DOM fixture tests. Add site versions/checks for ChatGPT and Claude; add others later.

## 11. SDK and tracing

Python SDK use example (illustrative intended API):

```python
from universal_eta import Client
eta = Client(endpoint="http://localhost:8000", api_key="dev-key")
with eta.workflow("launch-flow") as wf:
    research = wf.task("research", agent="a1", model="provider/model")
    testing = wf.task("testing", agent="a2", depends_on=[research.id])
# SDK emits events on entry/exit and records exceptions/retries; the API exposes forecasts.
```

SDK should also support async context managers and a no-op mode when disconnected. Event emission must never break the host agent. OTEL mapper should support common GenAI `invoke_agent`, `client.inference`, `execute_tool` operations; record original semantic convention version when known and preserve unknown attributes separately if safe. Do not treat tracing provider internals as universally accessible.

## 12. Calibration and evaluation

- Train/validate/test split **by time**, and group correlated tasks/runs to avoid leakage. Check model-held-out and source-held-out transfer; stratify results by dataset and censoring semantics. Report segmented results by source_type, task_type, task_category, provider and known model.
- Metrics: median absolute error of remaining time, MAE, bias, pinball loss at P50/P80/P90, interval coverage, Brier-like on-time probability if supported, and no-prediction rate. Report both at task start and at elapsed-time checkpoints.
- Reliability plots and performance against simple baselines: global median, per-category median, per-model median and elapsed-time naive baseline.
- Acceptance for implementation: metrics generated correctly, simulation forecast coverage tested on synthetic known distributions, and no mathematical invariants violated. **Do not invent a claimed production accuracy target without real data**.
- Property tests: forecasts never precede now for active unfinished tasks; adding a dependency cannot make earliest feasible start earlier for otherwise identical deterministic scenarios; DAG cycles rejected; duplicate events cannot double count completions; model ID unknown doesn't crash; correct timezone; reruns deterministic with seed.
- Load smoke test: 100 concurrent instrumented tasks, 20-task simulated workflow, forecast endpoint P95 latency measured and reported. Optimise after profiling rather than guaranteeing arbitrary production scale.

## 13. Observability and operational quality

Structured logs, trace IDs, request/worker IDs, health/readiness routes, schema migration and rollback process. Version all schema changes. API errors must be actionable. Maintain audit explanations for ETA changes and prevent training on incomplete/failed tasks as if they had successful durations. Production secrets and auth must never be exposed through the extension.

## 14. Reference docs

- OpenTelemetry GenAI conventions: https://github.com/open-telemetry/semantic-conventions-genai
- OpenTelemetry GenAI Python instrumentation: https://github.com/open-telemetry/opentelemetry-python-genai
- Chrome MV3 content scripts: https://developer.chrome.com/docs/extensions/reference/manifest/content-scripts
- Chrome Web Store user-data rules: https://developer.chrome.com/docs/webstore/program-policies
- OpenAI Agents SDK tracing: https://developers.openai.com/api/docs/guides/agents/integrations-observability

These are compatibility references, not dependencies on any single model provider.

## 15. Data import and training pipeline contract

**`DATA_INGESTION.md` is normative** for public trace sources, customer-authorised connectors, provenance, licences and evaluation. Implement a resumable local CLI before adding hosted import APIs. Preserve source-specific parser version and `sha256` in a manifest; validate, metadata-project/redact, deduplicate, quarantine and only then write eligible canonical records. Source rights are deny-by-default; unknown/right-review status produces no training data.

Model training/evaluation must query a **versioned, immutable training snapshot** filtered by target_type, privacy/consent scope, source quality and available information at the forecast timestamp. All source imports report row counts, accepted/rejected counts, missing-field rates, timestamp quality and measured duration distribution. Public data and private user records are separate namespaces; no automatic cross-customer training.

Collector extension points: public Hugging Face dataset parsers, pinned SyFI release asset mapper, opt-in browser data, user-directed local coding-agent session imports, developer SDK and OpenTelemetry, authorised Langfuse v2 observations and other documented authorised trace APIs. Source adapters must declare their observation capabilities (especially `has_confirmed_finish`, `has_real_tool_spans`, `has_retries`, `has_explicit_dependencies`) and never manufacture absent fields.

Before release, tests prove import idempotency, resume after interruption, no licence-blocked examples in training, deterministic source manifest hashing, no raw content leakage, group/time split integrity, and correct treatment of unknown/censored outcomes.
