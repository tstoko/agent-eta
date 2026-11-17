# M1.5 data findings (2026-11-17)

Hand-written notes accompanying the generated [`README.md`](README.md), [`results.json`](results.json)
and [`imports.json`](imports.json). All numbers are measured from the pinned artifacts listed in
the source catalogue; reproduce with the commands in the top-level README.

## Imports

| Source / artifact | Upstream lines | Records accepted | Quarantined |
|---|---|---|---|
| FreeInference, day 2026-05-20 @ `bb26cf7` | 17 sessions | 775 | 0 |
| AgentTrace, nl2bash Qwen3-0.6B @ `4b05b2f` | 200 runs | 665 | 0 |
| SyFI TraceLab `v0.0.1` (full release) | 357,161 rounds | 704,008 | 38,947 |

SyFI quarantine reasons: `no_input_event_before_output` 36,476 · `zero_duration` 2,465 ·
`implausible_duration` (> 30 days) 6. Cross-source duplicate check: 0 suspected matches.

## Selection bias (DATA_INGESTION.md rule 18)

- **SyFI model-call rejections are almost entirely Codex.** 36,404 of 216,823 Codex rounds
  (16.8%) have no `user_message`/`tool_result` event at or before their first output event, against
  72 of 140,338 Claude rounds (0.05%). Most of those Codex rounds (29,501) list `tool_result` as
  their first input, timestamped after the output started. The observable-generation proxy is
  therefore undefined for a sixth of Codex rounds, and the accepted Codex rounds may not be
  representative. Do not compare Codex vs Claude round latency from this data without
  correcting for it.
- **Session outcomes are censored everywhere.** None of the three approved sources records a
  session/run success or finish signal, so 0 `agent_session` records qualify as success-duration
  labels (19 + 4,252 + 200 kept as `unknown`). M2 must treat sessions with survival/censoring
  methods or abstain.
- **SyFI round durations are heavy-tailed.** P50 5.8 s, P90 22.4 s, P99 85.6 s, maximum ~41 h. The
  extreme tail is consistent with client-log gaps (idle or sleep) rather than generation; it is
  kept, not silently trimmed, and dominates MAE. Prefer median/pinball metrics.
- **FreeInference here is one day and 17 sessions.** Its baseline numbers (69 test calls) are too
  small to support conclusions; they demonstrate the pipeline, not model quality.

## Baseline observations (task-start only)

- SyFI: global P10–P90 coverage on later sessions is 0.807 (nominal 0.8); P50 MedAE 2.8 s. Per-model
  and model×input-size cohorts barely change pinball loss against global quantiles.
- SyFI test period contains a model absent from training (10,869 rounds fall back to global):
  an observed cold-start case for M2.
- FreeInference: per-model cohorts reduce coverage to 0.67 (from 0.80 global) on 69 test calls —
  likely sample-size noise; not evidence either way.

No accuracy target is set or implied. These are baselines for M2 to beat under the same split.
