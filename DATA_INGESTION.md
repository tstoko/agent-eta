# Data ingestion, provenance and training-data strategy — Universal AI ETA

**Document version:** 1.1 | **Updated:** 2026-11-16 | **Status:** Implementation contract; sources researched, no data imported yet.

## 1. Goal and ordering

Maximise the **useful, lawful, correctly labelled and representative execution history** available to the ETA and workflow engines, not raw record count. Bootstrap with public research traces, then acquire fresh, consented real-world traces from our SDK, browser extension, telemetry integrations and reproducible benchmarks.

**Priority order:** (1) defensible outcomes with known start/end and target type, (2) breadth of models/tasks, (3) subtask and dependency timings, (4) freshness, (5) volume. A source with one million model calls is not necessarily one million complete agent runs. Do not concatenate unlike labels or assume benchmark execution times generalise to consumer-chat background agents.

Public datasets form *offline training/evaluation corpora*, not a warrant to collect anyone's private sessions. Hosted customer data remains isolated by default; cross-customer learning requires separate, affirmative opt-in and a privacy/security design review.

## 2. Verified source catalogue (checked 2026-11-16)

The table identifies candidates, not datasets already downloaded. Record precise **upstream revision, licence, count, format, acquisition date and transformations at import time**: public dataset pages can change.

| Source | Access | Useful observations | Risks, caveats and permitted use status | Priority |
|---|---|---|---|---|
| Harvard MaDSys **FreeInference Agentic Trace** | https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace | 12,002 agent sessions, 1,186,582 LLM requests, 1,213,347 tool calls (published card); timing, token usage, models, tool structure, some nested subagents | Dataset card states CC BY 4.0; no message text. Validate start/end definitions, nesting, source's anonymisation and attribution. A nested subagent is not automatically an explicit workflow dependency edge. | P0 |
| **Exgentic Agent LLM Traces v2** (chat-only) | https://huggingface.co/datasets/Exgentic/agent-llm-traces-v2 | ~10,056 benchmark agent sessions; 241,674 chat spans; model, harness, benchmark, execution_time, tokens | **Do not train retry rates, tool timing or unaltered wall-clock timelines from this filtered set**: the dataset card says it removes tool/agent spans, drops failed retry spans and shifts subsequent timestamps. Contains message content in some attributes: do not ingest that by default. Confirm dataset redistribution/commercial licence before import; no licence assumed. | P0, gated |
| **Exgentic full traces v2** | https://huggingface.co/datasets/Exgentic/traces-v2 | Potentially fuller tool/agent/retry context than the chat-only derivative | Inspect actual schema, rights and provenance; do not assume every missing span or relationship is restored. Treat separately from filtered v2. | P1, gated |
| University of Washington **SyFI TraceLab** | https://github.com/uw-syfi/TraceLab and https://tracelab.cs.washington.edu/ | Coding-agent step/response and tool-call timings, session behaviour and human waits; site currently reports 8,058 sessions, 665,453 steps, 743,819 calls | Repository states **CC BY 4.0 data**, Apache-2.0 code. The pinned v0.0.1 release has different, smaller counts; **never substitute website aggregate counts for a particular downloaded release**. Pin release asset and SHA256. | P0 |
| **AgentTrace** | https://huggingface.co/datasets/pagarsky/agent-trace | 1,400 traces; end-to-end duration, spans, local model/hardware/resource timings | Dataset card states Apache-2.0. Contains prompts, tool I/O and reasoning: use metadata-only projection unless explicit rights/consent permit content processing. Small, narrow local-model workload; don't generalise without stratification. | P1 |
| **Trace Commons — Agent Traces** | https://huggingface.co/datasets/trace-commons/agent-traces | Voluntarily contributed raw coding-agent sessions across several harnesses; tool and event structure | Dataset card states CC BY 4.0, contributor-side anonymisation; files still may contain sensitive material. Very small corpus at verification (~30 viewer rows). Not proof of cross-model duration accuracy. | P1 |

**Source-selection gates:** verify terms of use, dataset card, licence, whether modifications/redistribution are allowed, whether personal data could remain, how timestamps are defined, and whether deriving embeddings from content is permitted. Maintain `source_status = approved | metadata_only | review_required | rejected`. A published licence is not a privacy waiver or proof that the uploader owned all data. Record attribution for CC BY releases. Never bypass login, paywalls, quotas or site controls to gather traces.

### Practical acquisition

- Public Hugging Face: use pinned repository revisions and `hf download` / `datasets` / Parquet readers as appropriate; stream samples before attempting the full download. Exclude raw text columns before persisting to our derived store, and use secure temporary storage if reading originals.
- SyFI: use **pinned GitHub Release assets** with upstream SHA256; store release ID and hashes. Do not silently follow `latest` for reproducible training data.
- Only run scripted downloads after a manual rights review. Avoid committing bulk datasets to Git; keep local cache outside the repository, controlled by manifest and `.gitignore`.
- Do not infer sample counts or labels from card summaries; assert actual row counts and schema on ingest and report deviations.

## 3. Continuous data acquisition (opt-in or customer-authorised)

| Adapter / collector | Input & access | Expected value | Boundaries |
|---|---|---|---|
| Browser extension: ChatGPT, Claude, later Gemini, Grok and others | User-permissioned, narrowly scoped DOM observation; IndexedDB local | Real consumer-task elapsed/wall time, source/app, visible lifecycle and timing; optionally on-device task-type features | Unknown provider internals, hidden model and inactive-tab completion cannot be invented. Local-only default; no cookies/session tokens, private API interception or blanket website scraping. |
| Coding-agent local session adapters: Claude Code, Codex, OpenCode, etc. | Explicit user-directed file import or documented hooks | Long-running agent spans, subagents and tool timing | Session files may contain secrets, prompts, outputs or source code. Preview, redact, metadata-extract locally, require explicit consent before uploads. |
| Instrumented API/agent frameworks | Python SDK, future TS SDK, HTTP event API, OpenTelemetry export | Accurate task/run/tool spans, model/provider IDs, retries, dependencies and status | Minimal overhead; scoped service credentials; unknown fields remain unknown. Framework-specific APIs may change. |
| Customer-authorised Langfuse | API v2 observations on supported versions; https://langfuse.com/docs/api-and-data-platform/features/public-api | Spans, model, tokens, start/end, parent-child trace structure | Use user's own credentials, read scope and date-bounded cursor pagination; never collect raw I/O by default; do not treat parent-child spans as finish-to-start dependencies. |
| Customer-authorised LangSmith / similar telemetry systems | Documented supported export/API through customer authorisation | Trace tree and outcome history across frameworks | Adapter per provider/version and plan; no unapproved third-party data extraction. |
| Ollama / local inference and developer-run workers | Official logs/SDK hooks with user permission | Local inference throughput, hardware, queue and runtime | Hardware variation makes simple cross-user pooling unreliable; bucket by environment. |
| Our benchmark harness | Repeatable instrumented runs with fixed tasks/seeds/configurations | Controlled cross-model comparisons, cold-start calibration | Benchmark latency is not the same as production latency; tag sampling environment and resource contention. |

A provider integration is **not** universal monitoring: list exactly what each adapter can observe and whether its detection has been tested. Prefer OpenTelemetry GenAI semantic conventions for spans and preserve upstream convention version, but our internal schema is stable and versioned independently.

## 4. Data contracts and provenance

Each raw-import manifest entry includes:

```json
{
  "source_id": "harvard_freeinference_2026",
  "source_kind": "public_dataset",
  "source_uri": "https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace",
  "source_revision": "REQUIRED_PINNED_REVISION",
  "licence": "CC-BY-4.0",
  "rights_status": "review_required",
  "accessed_at": "ACTUAL_IMPORT_TIMESTAMP_UTC",
  "dataset_version": "universal-eta-normalised-v1",
  "sha256": "REQUIRED_FILE_HASH",
  "transform_version": "freeinference_mapper_v1",
  "extraction_mode": "metadata_only",
  "time_semantics": "documented_by_mapper",
  "rows_read": 0,
  "rows_accepted": 0,
  "rows_quarantined": 0
}
```

All placeholder values above **must** be filled from the actual import; don't save them as if they were measurements. Store row-level `source_id`, `source_revision`, `original_record_id` or stable hash, `transform_version`, `import_batch_id`, `target_type`, `time_semantics`, `timestamp_quality`, `field_availability`, `data_rights_scope`, and `observation_scope`.

Recommended canonical `source_type` enum extension:

- `browser_observed`, `sdk_instrumented`, `otel_imported`, `public_dataset`, `customer_import`, `benchmark_run`, `manual`.

Distinguish source **type** from observation **reliability** (`instrumented`, `observer_inferred`, `self_reported`, `unknown`). Preserve `measured_duration_seconds`, `active_seconds`, `wait_seconds`, `queue_seconds`, and `tool_seconds` only if definitions are trustworthy; otherwise null with a missingness reason. Preserve event parent span IDs and task/dependency IDs separately; **nesting is not automatically scheduling dependency**.

Canonical fields for history/training:

- Identity/provenance: workspace/dataset partition, source, upstream revision, run/session/task/attempt IDs, parent ID, model/provider/harness, schema version.
- Time: queued/start/first-token/end/completion/observation times, clock precision, timezone, clock skew, wall/active/wait/queue/tool times, right-censor time.
- Task features: target type, task category, context length, input tokens/bytes, on-device similarity signature if consented, complexity, expected subtask count, model context/capabilities where measured.
- During execution: observable stage, tool type and duration, retries, error category, child-agent creation, dependency state, changing pool capacity.
- Environment: framework/version, serving tier/region (when known), local hardware/accelerator, concurrency, cache hits where observed.
- Outcome: success/failure/cancelled/timeout/unknown, confirmed vs inferred completion, data-quality flags.
- Prediction: prediction timestamp, forecast horizon and quantiles, method/version, cohort and effective sample size, provenance, later realised outcome, calibration metrics.

**Do not label `execution_time` as successful end-to-end wall duration until upstream semantics are checked.** Don't use total output tokens, final number of tools or future status as a feature at task-start forecast time. Model version/platform, source quality, task type and hardware must be used for distribution-shift checks.

## 5. Ingestion pipeline

```text
Approved source / opt-in event stream
  -> Source adapter & versioned parser
  -> Rights/consent and source-scope enforcement
  -> Metadata projection / sensitive-data redaction
  -> Schema, timestamp and lifecycle validation
  -> Deduplication and lineage assignment
  -> Raw metadata-only staging / quarantine (no training yet)
  -> Canonical events + task/attempt aggregates + dependency graph
  -> Quality reports / distribution & drift checks
  -> Versioned eligible training & evaluation snapshots
  -> Similarity / survival predictor + workflow simulator
```

Implementation details:

1. **Repeatability:** files pinned by hash/revision; source-specific adapters are deterministic, idempotent and resumable. Streaming/batched import with checkpoints and bounded memory.
2. **Rights:** deny by default pending licence/consent verification; manifest records approved uses (local research, redistributed sample, derived-model training, hosted production, cross-tenant pooling). Do not assume a Creative Commons label waives privacy obligations.
3. **Quarantine:** unknown timestamps, implausible negative durations, inconsistent nesting, impossible events, duplicate sessions across sources, missing identity, ambiguous completion/cancelled sessions. Produce counts and reasons, not quiet corrections.
4. **Deduplication:** namespace record IDs by upstream source and revision; canonical event ID deterministically derived from source + record ID + event path. Correlate suspected cross-dataset duplicates but do not merge on prompt resemblance alone.
5. **Clock semantics:** UTC timestamps, explicit precision, monotonic within process when available. Use source-specific handling of clock skew and observed-vs-occurred timing; preserve uncorrected values in safe audit metadata.
6. **Sampling:** preserve original source/workload proportions in source-level stats. For fitting, use explicit weights to avoid giant coding corpora drowning out sparse research and consumer chat cases.
7. **Data minimisation:** no raw content/credentials in system logs or training tables by default. Encrypt approved sensitive import staging, enforce short TTL and delete after projection. Source-specific previews and opt-out/delete mechanics.
8. **Separation:** public dataset namespace is not automatically equivalent to customer workspace data. Tenant-private data cannot enter a global shared model without distinct opted-in governance; never disclose identifiable traces via prediction examples or API.
9. **Versioning:** `schema_version`, `source_revision`, `parser_version`, `feature_version`, `training_snapshot_id` and `predictor_version` must be recorded. Rebuild snapshots from manifests.
10. **Lifecycle:** historical successful observations are not the entire training population. Retain failure, retry, timeout and unfinished/censored examples for separately defined failure-rate and survival models; do not treat them as success-duration labels.

## 6. Cross-model similarity and cold starts

- Use **task-type-first** comparisons, with features actually present at forecast time: input length, task category, observed environment and tool mix if known. Use model- and source-specific effects when enough examples exist.
- Unseen model: back off to similar observed model profiles based on **measured** latency/throughput/capability context, then category/source cohorts. Do not assume models from the same brand are statistically equivalent.
- Keep source-context strata separate by default: browser-observed chat, instrumented agent frameworks, benchmarks and local inference have different latency and censoring behaviour. Learn transfer adjustments only when out-of-sample evidence supports them.
- Conditional ETA must model survival given `T > elapsed`; maintain status-specific handling of blocked/queued/waiting time and unknown completion.
- Prefer transparent weighted cohort quantiles initially. A learned quantile predictor is optional only if it beats baselines on held-out future data without degrading calibration.

## 7. Workflow / agent-coordination training signals

Collect task dependency edges from explicit SDK/workflow metadata; store edge provenance (`declared`, `framework_trace`, `inferred_low_confidence`). In v1 only **declared/verified** edges may impose finish-to-start scheduling constraints. A tool-spawned subagent or a parent-child span is not necessarily an independent scheduled task, nor proof of a mandatory dependency.

Measure queue start, worker availability, parallel overlap, fork/join points, retry overhead, handoff latency, human-wait status and shared-resource contention when available. Separate `predicted_start_at` from `predicted_execution_duration`, then `predicted_finish_at` = simulated start + runtime. For downstream agents, their ETA includes upstream waiting plus their own runtime; aggregate workflow forecasts via stochastic DAG/resource-aware simulation, not arithmetic sums of per-task P90s. Label all unverified capacity assumptions.

## 8. Evaluation and quality gates

- Split by **time**, group session/participant/tenant to prevent related executions leaking across splits, and perform **leave-one-model-out**, **leave-one-source-out** and browser-vs-instrumented tests to quantify cold-start transfer.
- Compare global median, task-type median, model-specific median, similarity-weighted quantiles, elapsed-conditional survival, and learned model (if implemented).
- Metrics: MAE (seconds), median absolute error, median signed error/bias, pinball loss at P50/P80/P90, P20–P80 and P10–P90 coverage, interval width, fraction abstained, and absolute error by task type, source, model, duration decile and observed status.
- Evaluate at **task start and throughout execution** using only events that were available at the forecast timestamp. Report first 10/25/50/75% observed-time checkpoints where feasible, and forecasts at status changes.
- Workflow tests: deterministic 4m/7m parallel + 3m dependent = 10m; latency distributions under parallelism; blocked/retry downstream revision; criticality and resource constraints; test unobservable dependencies honestly.
- Set no made-up accuracy threshold. **M2 gate** is reproducible evaluation with baselines, reported confidence/coverage and documented failure cases; deployment of an ML estimator requires a measured improvement under time-separated evaluation.
- Maintain a dataset card for each training snapshot: provenance/licences, filtering, missingness, case mix, limits on transfer, and model validation results.

## 9. New endpoints and storage

Recommended API additions (read/write governed by tenant/source rights):

```text
POST /v1/imports                    start an authorised manifest-based import
GET  /v1/imports/{id}               stage, counts, errors and provenance
GET  /v1/datasets                   available datasets and rights/quality state
GET  /v1/datasets/{id}/quality      schema, missingness, distributions, exclusions
POST /v1/evaluations                launch a reproducible evaluation job (admin/dev)
GET  /v1/evaluations/{id}           metrics and artefact pointers
```

For M1.5, these may first be **CLI-only**, with persistent import manifest and report files. Do **not** expose public upload endpoints before tenant auth, quotas, file validation, size limits, scanning and rate limits exist.

Storage additions to `TECHNICAL_SPEC.md`: `data_sources`, `import_batches`, `import_errors`, `dataset_records`, `training_snapshots`, `dataset_rights`, `data_quality_reports`, `evaluation_runs`. Raw public source assets belong outside transactional PostgreSQL (encrypted/local object cache if needed); keep only canonical metadata rows, lineage and small manifests in Postgres. IndexedDB remains the browser's local-only store.

## 10. Milestone M1.5 acceptance (before ETA model training)

1. Source registry with licence/rights status; a source with `review_required` cannot be trained on or published.
2. Reproducible, pinned import for **FreeInference** and **SyFI** using small, downloadable approved fixtures; counts, hashes and upstream provenance recorded.
3. Pluggable Exgentic mapper demonstrated with a **synthetic/schema-only fixture** while licence review remains open; no accidental raw-message retention.
4. A third import mapper for AgentTrace or Trace Commons, metadata-only; dataset-specific limitations documented.
5. Validation and quarantine report for corrupt rows, duplicate records, zero/negative/impossible timestamps and unverified terminal states.
6. Tests proving replay/idempotency, stage resume, no cross-workspace leakage, no training on censored/unknown outcomes as completed success cases.
7. Correct content redaction and negative tests for secrets/prompt/body fields ending up in canonical data or logs.
8. One reproducible time-separated baseline evaluation over a curated imported subset, with **reported results, not a mandated performance number**.
9. Dataset rights and attribution manifest included with any downloadable derived examples.
10. No automatic, unsolicited download or upload of a user's conversation history.

## 11. References

- FreeInference card: https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace
- Exgentic v2 card and filtering disclosure: https://huggingface.co/datasets/Exgentic/agent-llm-traces-v2
- SyFI TraceLab release and licence: https://github.com/uw-syfi/TraceLab
- AgentTrace dataset and schema: https://huggingface.co/datasets/pagarsky/agent-trace
- Trace Commons: https://huggingface.co/datasets/trace-commons/agent-traces
- Hugging Face agent session trace caveats: https://huggingface.co/docs/hub/agent-traces
- Langfuse Observations API v2: https://langfuse.com/docs/api-and-data-platform/features/public-api
- OpenTelemetry GenAI: https://github.com/open-telemetry/semantic-conventions-genai
- Chrome Web Store privacy policy: https://developer.chrome.com/docs/webstore/program-policies
