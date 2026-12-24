/** Messages between the content script, the popup and the background worker. */
import type { Conversation, Detached } from "./adapters/browserAdapter.ts";
import type { Diagnostics } from "./adapters/diagnostics.ts";
import type { HealthReport } from "./adapters/types.ts";
import type { SyncStatus } from "./background/sync.ts";
import type { Interruption } from "./core/detector.ts";
import type { CanonicalEvent, SiteId } from "./core/events.ts";
import type { ForecastReply } from "./core/panel.ts";
import type { StoredForecast, TaskRecord } from "./core/tasks.ts";
import type { PanelCorner } from "./storage/settings.ts";

/** What a content script may know. Sync settings are not part of it. */
export interface PageSettings {
  panel: boolean;
  corner: PanelCorner;
}

/** Sent by content scripts. The site is taken from the sender, not from the message. */
export type PageRequest = { pageId: string } & (
  | { type: "page/hello" }
  | { type: "page/open"; key: string | null; runId: string | null }
  | { type: "page/events"; events: CanonicalEvent[] }
  | {
      type: "page/seen";
      taskId: string;
      lastObservedAt: number;
      visibleSeconds: number;
      interrupted: Interruption | null;
    }
  | { type: "page/detached"; detached: Detached }
  | { type: "page/forecast"; taskId: string }
  | { type: "page/health"; health: HealthReport }
);

export interface PageReplies {
  "page/hello": PageSettings;
  "page/open": Conversation;
  /** `gone`: the task was deleted. `elsewhere`: another tab reports it. */
  "page/events": { result: "stored" | "gone" | "elsewhere" };
  "page/seen": null;
  "page/detached": null;
  "page/forecast": { reply: ForecastReply; first: StoredForecast | null };
  "page/health": null;
}

/** Sent to content scripts. */
export type PageCommand =
  | { type: "settings"; settings: PageSettings }
  | { type: "forget"; taskId: string | null }
  | { type: "capture" }
  /** The user withdrew the permission for this site. */
  | { type: "stop"; site: SiteId };

export interface SiteState {
  id: SiteId;
  label: string;
  permission: string;
  granted: boolean;
  verifiedOnLiveSite: boolean;
  adapterVersion: string;
  panel: boolean;
  health: HealthReport | null;
  healthAt: number | null;
}

export interface UiState {
  now: number;
  extensionVersion: string;
  hasPredictor: boolean;
  corner: PanelCorner;
  sites: SiteState[];
  /** Newest first, limited. */
  tasks: TaskRecord[];
  taskCount: number;
  /** Responses with a verified duration: what forecasts are made from. */
  timedCount: number;
  ranges: { inside: number; total: number };
  sync: SyncStatus;
}

export type UiRequest =
  | { type: "ui/state" }
  | { type: "ui/panel"; site: SiteId; shown: boolean }
  | { type: "ui/corner"; corner: PanelCorner }
  | { type: "ui/delete-task"; taskId: string }
  | { type: "ui/delete-all" }
  | { type: "ui/export" }
  | { type: "ui/capture"; site: SiteId }
  | { type: "ui/sync-consent"; endpoint: string; apiKey: string }
  | { type: "ui/sync-activate" }
  | { type: "ui/sync-off" }
  | { type: "ui/sync-retry" };

export interface LocalExport {
  format: "agent-eta-local-export";
  version: 1;
  exported_at: string;
  extension_version: string;
  events: CanonicalEvent[];
  tasks: ExportedTask[];
}
export type ExportedTask = Omit<TaskRecord, "owner" | "sync">;

export interface UiReplies {
  "ui/state": UiState;
  "ui/panel": null;
  "ui/corner": null;
  "ui/delete-task": null;
  "ui/delete-all": null;
  "ui/export": LocalExport;
  /** `null`: no open conversation of this site was found. */
  "ui/capture": Diagnostics | null;
  "ui/sync-consent": { problem: string } | { permission: string };
  "ui/sync-activate": boolean;
  "ui/sync-off": { permission: string | null };
  "ui/sync-retry": null;
}

export type Reply<T> = { ok: true; value: T } | { ok: false; error: string };
