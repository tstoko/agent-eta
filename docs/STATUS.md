# Milestone status

## M0 — Repository and development environment · done (Python scope)
- uv monorepo, ruff, mypy `--strict`, pytest; `make check`.
- `/healthz`, `/readyz`; Dockerfile + `infra/docker-compose.yml` (PostgreSQL 16 + API).
- GitHub Actions: lint, typecheck, tests on SQLite **and** PostgreSQL, OpenAPI drift check, compose smoke test.
- `.env.example` without secrets; no paid services needed.
- TypeScript toolchain: added with M4 (npm workspaces, CI jobs `web` and `extension`).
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
- Local browser event queue: added with M4. **Not yet:** `users`/`memberships`.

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

## M2 — First usable ETA engine · done
Delivered here:

- **Engine** `packages/predictor`: similar-history cohorts with shrinkage, forecasts conditional on
  elapsed active time, explicit refusals. Specified in `docs/predictor.md`. 38 golden cases in
  `tests/fixtures/predictor/` are checked against the engine and an independent stdlib implementation.
- **API:** `GET /v1/tasks/{id}/forecast` and `GET /v1/metrics/calibration`, both scoped to the
  authenticated workspace. Migration `0003` adds immutable `predictions` and per-attempt active,
  waiting and blocked time.
- **Evaluation:** `eta-data evaluate-predictor` compares with the M1.5 baselines on the M1.5 split, at
  the start and at elapsed checkpoints, with leave-one-model-out and leave-one-source-out. Results and
  failure cases: `docs/evaluations/m2_predictor/FINDINGS.md`.
- **Demo:** `examples/forecast_demo/demo.py` (real timed work against a live server) and `latency.py`.

Verification points from `MILESTONES.md`:

| point | evidence |
|---|---|
| Ordered quantiles on known workloads | `packages/predictor/tests/test_engine.py` |
| Correct elapsed conditioning | `test_distribution.py` (equals a refit on survivors), memoryless test |
| No negative ETA, no finish time in the past | random-history tests, `services/api/tests/test_forecast.py` |
| Time and group leakage | `test_predictor_eval.py`, `test_observations_after_forecast_time_are_invisible` |
| Tenant isolation | `test_forecasts_never_use_or_reveal_another_workspace`, calibration test |
| Transfer reports | `docs/evaluations/m2_predictor/*/README.md` |
| One instrumented SDK task with predictions | `examples/sdk_quickstart`, `examples/demo_five_agents/live.py` |

**Limitations**

- A forecast assumes the attempt completes. Failure and retry risk is not estimated.
- Tasks that are waiting, blocked or queued get start and finish times only if a workflow graph determines them (M3).
- Cold-start transfer to an unseen model is weak in evaluation; such forecasts say so in `assumptions`.
- No source records verified agent-session outcomes, so accuracy for whole agent runs is unmeasured.
- `medium` confidence depends on the workspace's own finished forecasts. There is no higher label.
- Every forecast request stores a snapshot, unless a recent one can be reused (M5).
- Forecasts run one at a time per server process. Measured on the development laptop with SQLite,
  1,000 to 2,000 history rows and 100 running tasks: P95 45 ms sequentially and 487 ms with eight
  concurrent clients.

## M3 — Multi-agent workflow forecasting · done
- **Library** `packages/workflow`: graph validation with the actual cycle, and a seeded, resource-aware Monte Carlo
  simulator. Rules: `docs/workflow.md`. Decisions: ADR 0004.
- **API:** workflow graphs with revisions and ETags, workflow forecasts, start times and `waiting_for` in task forecasts,
  immutable snapshots, and the reasons a forecast changed. Migration `0004`.
- **SDK:** `WorkflowGraph`, `declare_workflow`, `get_workflow_forecast`, task options `key` and `pool`.
- **Demo:** `examples/demo_five_agents`, a deterministic simulated scenario and a live one.

| point | evidence |
|---|---|
| A=4 and B=7 in parallel, then C=3, makes 10 | `packages/workflow/tests/test_simulate.py` |
| Schedules, capacity limits, criticality | same file, against an independent event loop and a perturbation oracle on random graphs |
| Coverage on known distributions | same file: 1,500 random workflows, P10/P50/P80/P90 within sampling error |
| Seeded and reproducible, input order irrelevant | same file; `test_identical_state_gives_an_identical_forecast` |
| Parallel work, waiting starts, failure and rerun, changed critical path | `services/api/tests/test_workflows.py`, both demos |
| Run scoping, tenant isolation, stale revision, cycles | `services/api/tests/test_workflows.py` |
| 100 concurrent tasks, latency | `examples/demo_five_agents/load_smoke.py` |

Measured on the development laptop with PostgreSQL 16, 1,000 history rows and a 20-step workflow: P95 100 to 116 ms with
one client without pool limits. With a pool limit it was 111 ms, and 216 ms while other work kept the machine busy. With four
clients P95 was 295 to 950 ms, because forecasts run one at a time per process. 100 concurrent tasks through one SDK client,
and 100 separate reporters into one run, lost no events.

**Limitations**

- Failures and retries are not predicted, and task durations are treated as independent.
- A pool's capacity counts only the tasks of the same run.
- Accuracy of workflow forecasts on real workflows is unmeasured, so their confidence label is never above `limited_history`.
- At most 200 open tasks per forecast.
- A snapshot of 20 steps takes about 7 KB.
- A single task with thousands of events still slows down its own ingestion.

## M4 — Browser extension · done except for the live-site check
`apps/extension`: Chrome Manifest V3, ChatGPT and Claude. Use and design: [`extension.md`](extension.md), ADR 0006.

| point | evidence |
|---|---|
| Submit, start, finish, cancel, error, navigation, regeneration, two tabs, re-render, missing selectors on both sites | `apps/extension/tests/adapters.test.ts` on synthetic pages |
| No completion without evidence; sleep, frozen and hidden tabs | `tests/detector.test.ts` |
| Events, tasks and queue across restarts of the worker | `tests/background.test.ts`, `tests/e2e/extension.spec.ts` |
| First use without history, estimate after enough local responses with sync off, broken adapter | `tests/e2e/extension.spec.ts`, built extension in Chromium |
| Consent, bounded retries, visible queue; stored states equal local ones | `tests/sync.test.ts`, `tests/e2e/sync.spec.ts` against a real `eta-api` |
| No text, address or identifier stored, exported, sent or captured | leakage tests in all of the above and `tests/diagnostics.test.ts` |
| No blanket host access, no remote code, no network in the content script | `tests/manifest.test.ts` on the built files |

**Not verified**

- **Neither adapter has been tried on its live site.** The fixtures are hand-written approximations. The manual test is
  [`extension-smoke-test.md`](extension-smoke-test.md); until then code, panel and popup say so.
- Chrome's permission question itself. Browser tests use a copy of the build with the permissions granted.
- Real sleep of a computer (simulated clocks only), and browsers other than Playwright's Chromium.

**Limitations**

- Interface languages other than English are recognised only in part.
- Ranges are not calibrated. The popup counts how often the first range was right once there are ten.
- Sync reaches this computer, or servers named at build time.
- Local history has no retention limit. It can be exported and deleted.

## M5 — Dashboard and developer experience · done
Dashboard and live API: [`dashboard.md`](dashboard.md), ADR 0007. OpenTelemetry mapper, OpenAI Agents SDK processor, examples and
[`developer-guide.md`](developer-guide.md): ADR 0008, tested with a local fake model only; no real provider model was called.

| point | evidence |
|---|---|
| Five-agent demo, injected failure, revised workflow forecast, end | `apps/dashboard/tests/e2e/dashboard.spec.ts`, built dashboard against a real server |
| Browser-observed responses and their timing, an end that was not seen | same file, with events passed through the extension's own filter |
| Server restart, no stream possible, wrong and revoked key | same file |
| Streams: tenants, scopes, two server processes, resuming, bursts, 60 idle streams | `services/api/tests/test_stream.py` |
| Lists, shared snapshots, reads that store nothing, unverified endings as censored history | `services/api/tests/test_listing.py` |
| Graph of 5 to 50 steps without overlaps; wording of ranges, reasons and states | `apps/dashboard/tests/lib.test.ts` |
| Every page at 380 px, keyboard, focus and title | `dashboard.spec.ts` |

**Not verified**
- The Docker image and Compose (no Docker on the development machine). CI builds them and asks for the dashboard.
- Browsers other than Chromium, a real screen reader, and a reverse proxy in front of the stream.
- Browser responses come from the extension's event code, not from a live chat site.

**Limitations**
- Forecasts are stored only while somebody looks or asks, so calibration covers those moments only.
- An earlier attempt of a retried step is not drawn, because its times are not kept.

## M6 — Privacy, security, packaging and beta
### Data control and security · done
Decisions: ADR 0009. Threats, evidence, what was found and what is open: [`security-review.md`](security-review.md). Migration `0006`.

| point | evidence |
|---|---|
| Export of everything, streamed, from one moment; events can be sent back | `services/api/tests/test_export.py`, [`export-format.md`](export-format.md) |
| Deleting a run or a workspace leaves nothing, and nothing comes back | `test_erasure.py`, `test_erasure_races.py` (simultaneous ingestion and forecasting, PostgreSQL) |
| Retention: off by default, open runs kept, one server process at a time | `test_retention.py` |
| Keys with scopes, expiry and last use; keys from before keep working | `test_keys.py` |
| Every route against missing, revoked and expired keys, wrong scopes and another workspace | `test_authorisation.py`, routes read from the application |
| Limits, logs and errors | `test_hardening.py`, partly against a server started as in the container |
| Permission for shared training, off by default; withdrawal of a source reaches snapshots and evaluations | `packages/data_pipeline/tests/test_rights.py`, `eta-data ledger` |
| Privacy review of every imported source | [`source-privacy-review.md`](source-privacy-review.md) |
| Dashboard page for data and privacy | `apps/dashboard/tests/e2e/dashboard.spec.ts` |

Measured on the development laptop with 20,000 events in 40 runs: export of 24 MB in about 1 s with 7 to 10 MB more memory in the server;
deleting a run of 500 events 0.05 s (PostgreSQL) and 0.16 s (SQLite). Storing 1,000 events takes about 10% longer than before M6.

**Not verified**
- An independent security audit, a deployment, and any reverse proxy in front.
- Known vulnerabilities in Python packages.
- Large workspaces: deletion and export were tried with 20,000 events, not with millions.

**Limitations**
- Access belongs to keys; there are no user accounts.
- Limits are counted per server process, and there is no storage quota.
- Declared workflows and the graphs of past revisions can only be removed with the whole workspace.
- The open risks are listed in the security review.

### Packaging and release
Decisions in ADR 0010. Extension package (`make extension-package`), [privacy policy](privacy-policy.md), [self-hosting guide](self-hosting.md),
[capability matrix](capabilities.md) (checked against the code), [versioning](versioning.md), [release notes](releases/0.1.0-beta.md),
[licence inventory](licences.md), `make audit`, `make links`. Licence: Apache-2.0.

**Verified in CI only:** the container image, the Compose file and the TLS proxy (the `compose` job); there is no Docker on the development machine.
**Waits for the owner:** the smoke test on the live sites, the blanks in the privacy policy, and everything that needs an account.

## After M6 — Mac pill · done, in first use
- `apps/mac`: a floating pill with the time left of everything the local server knows, and `eta-claude-hook`, which
  reports Claude Code requests (metadata only). Decisions in [ADR 0011](adr/0011-mac-pill.md), guide in [mac.md](mac.md).
- **Tried for real:** `claude -p` 2.1.316 and 2.1.358 with tools, a failing tool, a refused permission, two at once and
  the server off; installed and updated on one Mac (macOS 26).
- **Not verified:** several displays, being above full-screen apps, VoiceOver, macOS 14 and 15, a long interactive
  session, and the accuracy of forecasts for Claude Code requests.
