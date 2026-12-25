/** User settings in `chrome.storage.local`. Nothing secret: the sync key is kept in IndexedDB. */
import { SITE_IDS, type SiteId } from "../core/events.ts";

export type PanelCorner = "bottom-right" | "top-right" | "bottom-left";
export const PANEL_CORNERS: readonly PanelCorner[] = ["bottom-right", "top-right", "bottom-left"];

/** Raised when the consent text changes in substance; an older consent then no longer counts. */
export const CONSENT_VERSION = 1;

export interface SyncSettings {
  state: "off" | "awaiting_permission" | "on";
  /** Base address without a trailing slash. */
  endpoint: string | null;
  consentAt: number | null;
  consentVersion: number | null;
}

export interface Settings {
  panel: Record<SiteId, boolean>;
  corner: PanelCorner;
  sync: SyncSettings;
}

export const SYNC_OFF: SyncSettings = {
  state: "off",
  endpoint: null,
  consentAt: null,
  consentVersion: null,
};

export const DEFAULT_SETTINGS: Settings = {
  panel: { chatgpt: true, claude: true },
  corner: "bottom-right",
  sync: SYNC_OFF,
};

export interface SettingsStore {
  get(): Promise<Settings>;
  set(settings: Settings): Promise<void>;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;

/** Anything missing or unreadable becomes the default, which for sync means off. */
export function readSettings(raw: unknown): Settings {
  if (!isRecord(raw)) return DEFAULT_SETTINGS;
  const panel = isRecord(raw["panel"]) ? raw["panel"] : {};
  const sync = isRecord(raw["sync"]) ? raw["sync"] : {};
  const { state, endpoint, consentAt, consentVersion } = sync;
  const consented =
    (state === "on" || state === "awaiting_permission") &&
    typeof endpoint === "string" &&
    typeof consentAt === "number" &&
    consentVersion === CONSENT_VERSION;
  return {
    panel: Object.fromEntries(SITE_IDS.map((id) => [id, panel[id] !== false])) as Settings["panel"],
    corner: PANEL_CORNERS.find((corner) => corner === raw["corner"]) ?? DEFAULT_SETTINGS.corner,
    sync: consented ? { state, endpoint, consentAt, consentVersion } : SYNC_OFF,
  };
}

export class ChromeSettingsStore implements SettingsStore {
  async get(): Promise<Settings> {
    return readSettings((await chrome.storage.local.get("settings"))["settings"]);
  }
  async set(settings: Settings): Promise<void> {
    await chrome.storage.local.set({ settings });
  }
}
