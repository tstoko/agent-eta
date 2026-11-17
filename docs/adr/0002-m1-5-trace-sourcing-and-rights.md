# ADR 0002 — M1.5 trace sourcing, rights gate and baseline evaluation

**Status:** accepted · **Date:** 2026-11-17

## Context
`DATA_INGESTION.md` requires a rights-aware source catalogue, reproducible pinned imports,
metadata-only projection, quarantine reporting, immutable training snapshots and a time-separated
baseline evaluation before any M2 predictor is fitted.

## Decisions

1. **Packages.** `eta_data_sources` (catalogue + pure parsers), `eta_data_pipeline` (import,
   quality, snapshots, fixtures, CLI `eta-data`), `eta_evaluation` (pure metrics/baselines).
   The canonical history record (`HistoryRecord`) lives in `eta_schemas`. Storage tables live in
   `eta_api.models` so there is one Alembic chain (migration `0002`).
2. **Catalogue is a versioned TOML file in the package**, synced into `data_sources`, with an
   append-only `dataset_rights` history keyed by a rights digest. Deny by default: `review_required`
   and `rejected` sources fail every `require(use)` call; clearing a source needs a reviewer, a date
   and a known licence (validated). Uses are explicit (`local_research`, `derived_model_training`,
   `redistributed_sample`, `hosted_production`, `cross_tenant_pooling`).
3. **Rights decisions recorded on 2026-11-17** (project owner, in chat): FreeInference, SyFI
   TraceLab v0.0.1 and AgentTrace → `metadata_only` for local research, derived-model training
   and redistributed metadata-only samples. **Not** approved for hosted production or
   cross-tenant pooling. Exgentic (no licence stated), Exgentic full and Trace Commons stay
   `review_required`.
4. **Third mapper = AgentTrace** (not Trace Commons): it has a clear licence and structured
   timing, whereas Trace Commons is raw session files needing a privacy review.
5. **Whitelist projection.** Parsers construct records from named fields only; upstream content
   cannot be copied by accident. Categorical strings > 80 chars are dropped, and a secret/PII
   pattern guard quarantines suspicious values. Quarantine rows hold reason + hash only.
6. **Target semantics are explicit per record** (`time_semantics`), and outcome/completion are
   separate: `outcome ∈ {success, failure, cancelled, timeout, unknown}`,
   `completion_verification ∈ {confirmed, observed, inferred, unverified}`. Only
   `success` + `confirmed|observed` + measured duration is a success-duration label. Sessions in
   all three approved sources have no finish/success signal and are therefore kept as
   `unknown` (censoring/survival work later) but never used as success labels.
7. **Features vs post-hoc.** Values known only after completion (output tokens, tool counts,
   TTFT, exit codes) go to `post_hoc` and are never forecast features.
8. **Determinism & resume.** `record_id = sha256(source|revision|record_key)`; batch ID from
   (source, input hash, parser, version). Chunks commit records + quarantine rows + line
   checkpoint atomically. Parsers needing whole-file aggregates (SyFI sessions) re-stream from
   the start on resume but nothing before the checkpoint is written again. A batch is marked
   completed only together with its quality report.
9. **Fixtures.** Committed fixtures are deterministic subsets (first N groups in file order) of
   pinned artifacts with content fields stripped, each with `FIXTURE.json` lineage and hash, plus
   a generated `ATTRIBUTION.md`. Full upstream files stay in the git-ignored `.data/source_cache`.
10. **Evaluation.** Sources are evaluated separately (never pooled). Split by time over sessions
    (group-level); train rows at/after the cutoff are dropped. Baselines: global, per-model,
    model×log2-input-token bucket with backoff, per-harness; empirical quantiles with
    `min_n` cohort threshold and abstention. No accuracy target exists anywhere.

## Deviations / deferred
- `POST /v1/imports`, `/v1/datasets`, `/v1/evaluations` endpoints are **CLI-only** for M1.5,
  as the spec allows; no public upload endpoints.
- Encrypted staging for sensitive raw files is not needed yet: no approved source requires
  retaining content; the raw cache holds only the pinned public artifacts.
- Leave-one-model-out / leave-one-source-out and elapsed-checkpoint evaluation are deferred to
  M2 together with the conditional predictor.
- macOS: this uv version leaves `.venv` (and its `.pth` files) flagged hidden, which Python
  skips. The Makefile exports `PYTHONPATH` for all workspace `src/` dirs and pytest sets
  `pythonpath`, so commands work regardless.
