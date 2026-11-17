# Product requirements — Universal AI ETA

**Document version:** 1.1 | **Date:** 2026-11-16 | **Stage:** Build specification

## 1. Vision

Make execution-time estimates available for (a) individual AI model responses, (b) long-running AI agent tasks, and (c) multi-agent workflows, regardless of model provider. Learn from comparable historical executions and revise predictions based on observed progress. Initially observe and recommend, **never autonomously control** other agents.

Long-term ambition: enable reliable agent coordination by predicting start times, end times, bottlenecks, risks, and the impact of failures or new dependencies.

## 2. Target users and entry points

- **Everyday AI user:** Installs a Chromium extension, grants permissions only on supported sites, sees task ETA in ChatGPT and Claude, and can review past durations. No programming or manual tracking.
- **Agent developer:** Installs a Python SDK or submits OpenTelemetry-compatible events / JSON via REST, obtains predictions for their own model calls, agent runs, and workflows.
- **Team/organisation:** Uses a web dashboard to inspect running agents, linked tasks, projected workflow finish times and bottlenecks. Hosted multi-tenant service later; self-hosted deployment first.

## 3. Core principles

1. **Model-agnostic core**: All adapters convert to one canonical schema. No provider or framework logic inside the prediction or workflow engine.
2. **Broad compatibility, honest claims**: An adapter is necessary for each uninstrumented website/app. It is impossible to guarantee access to every closed-model internal run.
3. **Statistical humility**: Display ranges and observed-data coverage, not a fake exact countdown. If data is insufficient, display a rough baseline or “insufficient history”.
4. **Separate observation from orchestration**: v1 never submits prompts, edits runs, assigns jobs, cancels runs, or controls models.
5. **Privacy by default**: Capture useful structural telemetry, not raw prompts or outputs, unless the user explicitly opts in to richer processing.
6. **Continuous calibration**: Compare predictions against actual completed execution outcomes. Don't claim accuracy without evaluation.
7. **Data rights and provenance**: External datasets and customer traces must have source-specific authorisation, identifiable versions, opt-in scope and reproducible preprocessing before training.

## 4. Product modes

### A. Browser extension — ease of installation

**v1 supported:** Chrome/Chromium, ChatGPT web, Claude web. **Next adapters:** Gemini and additional web clients, prioritised by demand; do not invent support.

- Inject a small, unobtrusive panel into supported chat pages and offer a toolbar popup.
- Detect new user-submitted requests (where observable), response/run start, status change, response complete, and cancellation.
- Record elapsed time even if estimate is unavailable. Show **estimated remaining range**, estimated wall-clock finish window, last update, and data confidence/source.
- Reconcile task IDs across navigation/re-renders when possible; explicitly mark unobservable/ambiguous transitions rather than guessing.
- Maintain local event queue and persist pending events across browser restarts; optional cloud sync/managed service, consented separately.
- Do not intercept secrets, session cookies, hidden API traffic, or bypass authentication/cross-site protections.
- When extension can't observe an agent's hidden background execution, show “progress not observable” and a broad time estimate only if warranted.
- Simple onboarding: install, grant per-site permission, start using. Account not required for locally retained history. Local ETA uses an on-device TypeScript baseline after enough history is gathered; advanced cloud forecasting may require backend login when enabled.

### B. Developer API/SDK — rich tracing

- Python SDK wrapper/decorator and explicit event API for arbitrary models/frameworks.
- Import mapped OpenTelemetry GenAI spans; SDK integration with an OpenAI Agents SDK example and a generic instrumented agent example.
- Users can register task dependency graphs, query individual ETAs and projected workflow completion, and subscribe to updates.
- Provider-specific integrations must be optional modules with capability declarations.

### C. Web dashboard — workflow visibility

- Per-task list: state, model/provider/source, elapsed duration, predicted finish range, confidence, current blocker.
- Workflow directed acyclic graph (DAG) showing agent/task dependencies, planned or estimated starts and ends, and predicted critical-path/bottleneck risks.
- Timeline of historical estimates vs actual finish; calibration view with bias and interval coverage.
- Audit feed with event history and reasons for ETA revisions.
- Link to workflow/run and share within authorised workspace only.

## 5. User stories

1. As a ChatGPT user, when I submit a long prompt I can see elapsed time and a clearly labelled predicted remaining range, even without perfect visibility into internal steps.
2. As a Claude user, the same extension displays predictions in a familiar format without a separately installed model-specific predictor.
3. As an agent developer, I can wrap an execution in the Python SDK and later retrieve its duration and ETA without writing model-specific prediction logic.
4. As a workflow developer, I can declare that task B depends on task A. If A is estimated to finish at 14:10 and B takes about 10 minutes, B shows **starts around 14:10; ends around 14:20**, adjusted for uncertainty and resource limits.
5. As a team lead, I can see which task is most likely to delay the entire workflow (criticality), not just which task has the longest duration.
6. As a user, when a dependency fails or gets retried, every affected downstream estimate updates; a blocked task is not erroneously shown as executing.
7. As a privacy-conscious user, I can use metadata-only collection, inspect data, delete it, and disable cloud sync.

## 6. Distinguish prediction targets

- **Model call:** one inference request. Often short; observable from an SDK more accurately than browser UI.
- **Agent run:** multiple model calls, tools, retries or subtasks; estimate total completion duration and remaining time.
- **Workflow:** multiple agent runs/tasks connected by dependency and capacity constraints. Estimate both finish distribution and earliest-start distribution for each task.

Every prediction must declare its `target_type`; never mix these durations in one unqualified population.

## 7. UX content

- Initial: `Measuring activity…` and elapsed time; add ETA once defensible.
- Active and sufficient history: `Likely 6–11 min remaining`, `Estimated finish 14:30–14:35`, `Confidence: Medium`, `Based on comparable runs (n=...)`, `Updated after tool completion`.
- Limited history: `Early estimate (low confidence)` or `Not enough comparable data yet` rather than invented precision.
- Waiting on upstream task: `Waiting for Agent A; expected start about 14:10; expected finish about 14:20`.
- Stalled: `No observable progress for 8 min; may be waiting or stalled` (do not assert provider failure).
- Completed: `Finished in 12m 03s`; show the prediction from before completion for learning and audit.
- Source quality: `Browser-observed` versus `SDK-instrumented` must be accessible in details.

## 8. Required v1 capabilities

- Normalise and store events from at least two independent data sources: developer SDK/JSON and browser integration.
- A functioning Python SDK and a generic HTTP ingestion endpoint.
- Browser extension that detects runs in ChatGPT and Claude using testable, isolated adapter modules; graceful degradation when selectors break.
- Historical duration prediction with similarity weights, cold-start fallback, and live revision.
- Forecast dependent tasks, parallel work and whole-workflow finish times including failure/retry updates.
- Produce forecast P50/P80/P90 or equivalently labelled quantiles, plus a user-facing probable finish *range* (specify range quantiles in API).
- Basic dashboard showing real stored events and workflow status, not static demonstration data.
- Clearly labelled data source and uncertainty; do not display quantitative confidence unsupported by calibration.
- Data export, run deletion, retention policy, local-only mode for browser observations, opt-in cloud syncing.
- Rights-aware ingestion of public traces and permitted customer instrumentation, with a quality/lineage manifest and a reproducible historical evaluation pipeline (`DATA_INGESTION.md`).

## 9. Explicitly excluded from v1

- Automatic task assignment, provider selection, prompt rewriting, resource provisioning or cancelling agents.
- Promising integration with every proprietary website / desktop app / model without a supported adapter.
- Billing, payment processing, enterprise SSO, multi-region deployments and marketplace.
- Complex deep-learning training pipelines before baseline performance is measured.
- Capturing raw prompt/response content by default; bypassing website security/terms.
- Silent harvesting of other users' conversations, unauthorised Langfuse/LangSmith access, or automatically pooling customer private data into a shared global model.
- Training on research datasets without verifying licences, original timestamp semantics, privacy risks and altered/removed events.

## 10. Milestone-level success criteria

1. A Chrome extension installation works on supported sites without modifying the model provider's code.
2. Backend and SDK can handle arbitrary provider/model identifiers and unknown future model names without code changes in the core engine.
3. Three prediction targets (model call, agent run, workflow) have distinct documented semantics.
4. Five-task demonstration DAG includes parallel tasks, a dependency-delayed task, a retry/failure and a changed critical path.
5. Replaying a deterministic trace twice produces identical task and workflow forecasts (same model version / simulation seed).
6. Running past elapsed time beyond an old estimate does not produce a negative or already-passed finish timestamp; prediction revises or declares uncertainty.
7. Held-out experiments generate MAE, bias and interval coverage reports, even if accuracy is initially modest; experiments include time-separated evaluation and source/model transfer checks where feasible.
8. At least one real instrumented run from each SDK demo and browser adapter can be processed end to end. If an external live website is unavailable in CI, CI uses saved DOM fixtures and requires manual smoke-test checklist before release.
9. All events and forecasts are scoped to an authenticated workspace in cloud mode. Browser telemetry remains local by default.
10. No marketing claim about universal compatibility or prediction accuracy unless verified by tests and actual integrations.
11. Every imported dataset has a pinned source revision, rights status, attribution, privacy filter, data-quality report and reproducible training-snapshot lineage; blocked sources contribute zero training examples.

## 11. Business and licensing posture

Start with a self-hostable open-source core and a proprietary **managed service offering** later (hosting, operational convenience, collaboration and enterprise services). Proposed default repository licence is Apache-2.0 for adoption, subject to a deliberate pre-release licensing review. Apache-2.0 **does not prevent competitors hosting forks**; choose AGPL or another deliberate strategy before launch if reciprocal hosted-source obligations are important. Protect a future product identity separately through trademark/branding, not by assuming an open-source licence grants exclusive cloud rights. Users retain control over their task data. No sale of prompts or telemetry to advertisers.

## 12. Open risks to report (not silently assume away)

- DOM-based task lifecycle detection can be incomplete or break after website updates.
- Provider UI may not expose exact model, tool calls, waiting time or finish status.
- A user-facing range can be very wide for novel or highly variable tasks.
- Coordination estimates depend on completeness of declared dependencies and capacities; unknown external work can dominate duration.
- Prompt similarity and richer complexity analysis can create privacy/consent obligations.
- OpenTelemetry GenAI conventions evolve; keep a versioned mapping rather than binding internal tables to one specific schema version.

## 13. Historical-data growth strategy

The product has **two deliberately different data planes**:

- **Public/research corpus** for bootstrapping and reproducible benchmark evaluation, subject to source-by-source approval. Start by examining FreeInference, SyFI TraceLab, AgentTrace, Trace Commons and Exgentic. Exgentic chat-only filtering changes retry/tool timing; do not treat it as raw failure-history data. See `DATA_INGESTION.md` for source links, caveats and approval gates.
- **Private operational telemetry** from locally observed browser sessions, customer-authorised framework traces, SDK/OpenTelemetry integrations and user-directed imports. Local browser collection remains local without a separate cloud opt-in. Private telemetry is tenant-scoped, not automatically fed into a shared global model.

Success is measured in **qualified comparable task outcomes**, coverage across task/model/source types, and out-of-sample ETA quality—not total token count or total rows. Unknown finish times and right-censored sessions must never be transformed into verified completed durations. Deletion, opt-out, provenance and source rights must work end to end.

Data ingestion and evaluation must be implemented after event ingestion and **before** model fitting (M1.5).
