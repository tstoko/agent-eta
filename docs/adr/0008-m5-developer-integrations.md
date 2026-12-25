# ADR 0008: M5 developer integrations (OpenTelemetry and OpenAI Agents SDK)

**Status:** accepted · **Date:** 2026-12-24

## Context
`MILESTONES.md` M5 and `TECHNICAL_SPEC.md` §2 call for an OpenTelemetry GenAI mapper and a first framework
integration, each declaring what it can observe. This records how the open points were settled. How to use them
is in [`docs/developer-guide.md`](../developer-guide.md).

## Decisions

### OpenTelemetry
1. **The mapping is pinned to the GenAI semantic conventions release v0.1.0** (commit `d0e74ba`), not to the
   repository's main branch, which has unreleased breaking changes. Events carry `otel_mapping_version` and
   `otel_semconv_version`.
2. **A separate package, `universal-eta-otel`.** Mapping and file import need no OpenTelemetry library; only the
   live processor does (extra `sdk`). The SDK stays dependency-free.
3. **Only named attributes are read.** Content cannot be copied by a new attribute appearing. Span names, status
   descriptions and exception messages are never read.
4. **Ids come from the spans**, so a re-import is all duplicates. **A span's end has one event id whatever the
   outcome**: a later report that disagrees (a file cannot show a cancellation that live capture saw) is a
   conflict and the first is kept. With one id per outcome both were stored, and a hash order decided the state.
5. **`observed_at` equals `occurred_at`.** A span has no second time, and the importing machine's clock would
   turn every re-import into a conflict. The server's `received_at` holds when the data arrived. Anything that
   needs "when was this known", such as a backtest, must use `received_at` for imported events.
6. **Nesting and links are not dependencies.** Only a link with `eta.dependency = true` within the trace is one.
7. **A file is sent on the calling thread** (`Client.send_events`), so a large import does not overflow the
   SDK's bounded queue.
8. **The live processor takes cancellation from the exception ending the span**, because OpenTelemetry records
   nothing for it. It takes errors only from what the span records, so live capture and file import agree.

### OpenAI Agents SDK
9. **A tracing processor added beside the existing ones.** It never replaces them and sends only to the ETA
   server. Events are `sdk_instrumented` with `source_name` `openai-agents`.
10. **Outcomes come from the exception ending a span**, because most spans of a failed or cancelled run carry no
    error. The exception already being handled when the span began is ignored.
11. **A function tool is started by the runner's tool-start callback**, so a wait for approval is not timed as
    work. A tool span that ends with no start, no error and no output means the run is paused: its agents become
    `waiting`. Whether there is an output is the only thing looked at; it is never read or sent.
12. **A resumed run continues the same tasks**, matched by kind and name within the trace. The runner span is
    matched by kind alone, because the SDK renames it after the trace when a run paused inside a user's trace is
    resumed.

## Consequences
- Some failures look like successes, where the source records nothing: a tool that returns its error, the SDK's
  default tool timeout, a span ended by hand without a status, and an unrecorded cancellation in a file. They are
  declared in `CAPABILITIES` and in the guide, not guessed.
- Approval state lives in the process. A run resumed elsewhere leaves its waiting tasks waiting.
- A trace whose root span is elsewhere has tasks but no run start or finish.
- With `trace_include_sensitive_data=False`, a call refused by a tool input guardrail in the last turn looks like
  a pause.
- The integrations were tested with openai-agents 0.30.0, opentelemetry-sdk 1.46.2 and local fake models. No
  provider model was called.
