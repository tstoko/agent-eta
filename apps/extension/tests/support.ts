import type { CanonicalEvent } from "../src/core/events.ts";

const hex = (n: number, length: number): string => n.toString(16).padStart(length, "0");
export const testId = (prefix: string, n: number): string =>
  `${prefix}_00000000-0000-4000-8000-${hex(n, 12)}`;

/** Deterministic ids: evt_…1, evt_…2 and so on. */
export function idFactory(): (prefix: "evt" | "run" | "task") => string {
  let n = 0;
  return (prefix) => testId(prefix, (n += 1));
}

export function rawEvent(change: Partial<CanonicalEvent> = {}): CanonicalEvent {
  return {
    schema_version: "1.0",
    event_id: testId("evt", 1),
    run_id: testId("run", 1),
    task_id: testId("task", 1),
    source_type: "browser_observed",
    source_name: "browser-extension/chatgpt",
    source_confidence: "observed",
    provider: "openai",
    model_id: null,
    task_type: "model_call",
    task_category: "chat_response",
    event_type: "task_started",
    status: "running",
    occurred_at: "2026-12-24T10:00:00.000Z",
    observed_at: "2026-12-24T10:00:00.200Z",
    sequence: 0,
    attributes: {
      adapter_version: "0.1.0",
      extension_version: "0.1.0",
      start_basis: "user_gesture",
    },
    ...change,
  };
}
