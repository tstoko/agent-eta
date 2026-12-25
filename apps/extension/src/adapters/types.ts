import type { CanonicalEvent, SiteId } from "../core/events.ts";
import type { PageReading } from "../core/detector.ts";

export type Capability =
  | "model_identity"
  | "run_start"
  | "run_finish"
  | "tool_spans"
  | "agent_spans"
  | "dependencies"
  | "tokens"
  | "costs";

/** `TECHNICAL_SPEC.md` §2. */
export interface SourceAdapter {
  id: string;
  capabilities: Capability[];
  start(): Promise<void>;
  stop(): Promise<void>;
  onEvent(handler: (event: CanonicalEvent) => void): () => void;
}

/** What an adapter looks for. Each one has several independent ways to be found. */
export const SIGNAL_NAMES = [
  "composer",
  "send_control",
  "stop_control",
  "streaming",
  "request_turn",
  "answer_turn",
  "finished_controls",
  "error",
  "regenerate_control",
  "model",
] as const;
export type SignalName = (typeof SIGNAL_NAMES)[number];

export interface Strategy {
  /** Kind of evidence, shown in diagnostics. */
  id: "testid" | "aria" | "role" | "data" | "id" | "class" | "structure";
  selector: string;
}

export interface SiteProfile {
  id: SiteId;
  label: string;
  /** The only host this profile applies to. */
  origin: string;
  adapterVersion: string;
  /** Turns true only after the manual smoke test in `docs/extension-smoke-test.md`. */
  verifiedOnLiveSite: boolean;
  capabilities: Capability[];
  signals: Record<SignalName, readonly Strategy[]>;
  /** Whether this address shows a conversation or an empty one. */
  isChatPage(path: string): boolean;
  /** Identifier in the address, or `null` for a conversation without one. Never stored as is. */
  conversationKey(path: string): string | null;
  /** Position of a request turn, if the page numbers its turns. */
  turnPosition?(turn: Element): number | null;
}

export const HEALTH_STATUSES = ["starting", "ok", "degraded", "broken"] as const;
export type HealthStatus = (typeof HEALTH_STATUSES)[number];

export interface HealthReport {
  status: HealthStatus;
  /** Signals that should be there and are not, or are only found by a fallback. */
  missing: SignalName[];
}

export interface PageLook {
  reading: PageReading;
  /** Which strategies found something, by signal. For health and diagnostics. */
  found: Record<SignalName, Strategy["id"][]>;
}
