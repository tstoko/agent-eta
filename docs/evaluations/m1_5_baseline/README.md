# Baseline evaluation — snapshot `fbb5f1ddd7ab`

- Snapshot: **m1.5 model_call baseline** (318,089 records, target `model_call`)
- Evaluator: `baseline-eval-1.0.0`; train fraction 0.7 (time-ordered sessions); min cohort size 30
- Split: sessions ordered by first record time; earliest sessions train, later sessions test; train records at/after the cutoff dropped. Sources are evaluated separately, never pooled.
- Quantiles are empirical P10/P20/P50/P80/P90 of training durations per cohort. Point metrics use P50. **No accuracy target is implied; these are measured results.**
- Forecasts are at task start only. Elapsed-time conditional evaluation arrives with M2.

## Excluded from snapshot

None at snapshot level. (Rows rejected or quarantined at import never become records; see each import batch's quality report.)

## Source `harvard_freeinference`

Known limitations:
- Timing is measured at the inference gateway, not inside the agent harness.
- Session start/end is first request start to last request end; includes tool and human-wait gaps; no session success flag.
- Tool latency_ms is the gap until the next LLM request, not isolated tool execution time.
- Providers are anonymised letters; model names are requested-model strings.
- Nested subagents are trace nesting, not finish-to-start scheduling dependencies.
- Sessions crossing a week boundary are split upstream.

383 records / 17 sessions; cutoff `2026-05-20T20:01:08.588000+00:00`; train 314 (12 sessions), test 69 (5 sessions); dropped 0 train rows after cutoff.

| baseline | n pred | abstain | MAE s | MedAE s | median bias s | pinball P50 | pinball P90 | cover P10-P90 | cover P20-P80 | width P10-P90 s |
|---|---|---|---|---|---|---|---|---|---|---|
| global_quantiles | 69 | 0.000 | 6.056 | 2.836 | 1.187 | 3.028 | 2.708 | 0.797 | 0.522 | 14.1 |
| per_model | 69 | 0.000 | 6.093 | 3.025 | 0.415 | 3.046 | 2.711 | 0.667 | 0.435 | 13.5 |
| model_x_input_bucket | 69 | 0.000 | 6.310 | 3.412 | 0.562 | 3.155 | 2.896 | 0.609 | 0.362 | 13.5 |
| per_harness | 69 | 0.000 | 5.996 | 3.059 | 0.320 | 2.998 | 2.742 | 0.652 | 0.449 | 12.7 |

- `global_quantiles`: Empirical train quantiles, all records; cohort levels {'global': 69}
- `per_model`: Per model_id quantiles; global fallback below min_n; cohort levels {'global': 17, 'level0': 52}
- `model_x_input_bucket`: Per (model_id, log2 input-token bucket) -> model -> global backoff; cohort levels {'global': 17, 'level0': 36, 'level1': 16}
- `per_harness`: Per harness quantiles; global fallback below min_n; cohort levels {'level0': 69}

## Source `uw_syfi_tracelab`

Known limitations:
- Timestamps come from local Claude Code / Codex session logs (client clock), not provider servers.
- LLM round duration is a proxy: latest input event before first output event to last output event.
- No explicit round finish flag; completion is 'observed' from output events.
- Coding-agent workload from 43 pseudonymous developers; not representative of consumer chat.
- Website aggregate counts differ from this pinned release; only measured counts are reported.

317,706 records / 4,258 sessions; cutoff `2026-05-15T08:32:01.144000+00:00`; train 231,235 (2981 sessions), test 79,936 (1277 sessions); dropped 6,535 train rows after cutoff.

| baseline | n pred | abstain | MAE s | MedAE s | median bias s | pinball P50 | pinball P90 | cover P10-P90 | cover P20-P80 | width P10-P90 s |
|---|---|---|---|---|---|---|---|---|---|---|
| global_quantiles | 79936 | 0.000 | 9.390 | 2.785 | 0.040 | 4.695 | 5.441 | 0.807 | 0.597 | 18.9 |
| per_model | 79936 | 0.000 | 9.321 | 2.988 | 0.325 | 4.661 | 5.416 | 0.810 | 0.601 | 23.5 |
| model_x_input_bucket | 79936 | 0.000 | 9.272 | 2.892 | 0.087 | 4.636 | 5.319 | 0.808 | 0.605 | 22.4 |
| per_harness | 79936 | 0.000 | 9.386 | 2.668 | -0.137 | 4.693 | 5.394 | 0.826 | 0.607 | 21.8 |

- `global_quantiles`: Empirical train quantiles, all records; cohort levels {'global': 79936}
- `per_model`: Per model_id quantiles; global fallback below min_n; cohort levels {'global': 10869, 'level0': 69067}
- `model_x_input_bucket`: Per (model_id, log2 input-token bucket) -> model -> global backoff; cohort levels {'global': 10869, 'level0': 69022, 'level1': 45}
- `per_harness`: Per harness quantiles; global fallback below min_n; cohort levels {'level0': 79936}
