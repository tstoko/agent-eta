/** Background worker: connects the browser's events with `Background`. */
import * as predictor from "@agent-eta/local-predictor";
import type { ForecastFunction } from "@agent-eta/local-predictor";
import type { Diagnostics } from "../adapters/diagnostics.ts";
import { SITES, siteForOrigin } from "../adapters/index.ts";
import { SITE_IDS, type SiteId } from "../core/events.ts";
import type { PageCommand, PageRequest, Reply, UiRequest } from "../messages.ts";
import { IndexedDbStore } from "../storage/indexeddb.ts";
import { ChromeSettingsStore } from "../storage/settings.ts";
import { Background } from "./service.ts";
import { SyncEngine } from "./sync.ts";

const CONTENT_SCRIPT = "content.js";
const TIDY = "tidy";
const SYNC = "sync";

const patternOf = (site: SiteId): string => `${SITES[site].origin}/*`;
const scriptId = (site: SiteId): string => `site-${site}`;

/** Servers named when the extension was built; everything else is refused before it is asked for. */
const { optional_host_permissions: optionalHosts = [] } =
  chrome.runtime.getManifest() as chrome.runtime.ManifestV3;
const syncOrigins = optionalHosts
  .filter((pattern) => pattern.startsWith("https://"))
  .map((pattern) => pattern.replace(/\/\*$/, ""))
  .filter((origin) => siteForOrigin(origin) === null);

const store = new IndexedDbStore();
const settings = new ChromeSettingsStore();
const hasPermission = (pattern: string): Promise<boolean> =>
  chrome.permissions.contains({ origins: [pattern] });

const sync = new SyncEngine({
  store,
  settings,
  allowedOrigins: syncOrigins,
  fetch: (...args) => fetch(...args),
  now: () => Date.now(),
  hasPermission,
});

const background = new Background(store, settings, sync, {
  now: () => Date.now(),
  newId: (prefix) => `${prefix}_${crypto.randomUUID()}`,
  extensionVersion: chrome.runtime.getManifest().version,
  forecast: (predictor as { forecast?: ForecastFunction }).forecast ?? null,
  tabExists: (tabId) =>
    chrome.tabs.get(tabId).then(
      () => true,
      () => false,
    ),
  sitePermission: (site) => hasPermission(patternOf(site)),
  tellPages: async (site, command) => {
    if (await hasPermission(patternOf(site))) await tell(await tabsOf(site), command);
  },
  capture: async (site) => {
    if (!(await hasPermission(patternOf(site)))) return null;
    const tabs = await tabsOf(site);
    tabs.sort((a, b) => (b.lastAccessed ?? 0) - (a.lastAccessed ?? 0));
    for (const { id } of tabs) {
      if (id === undefined) continue;
      const command: PageCommand = { type: "capture" };
      const captured = await chrome.tabs
        .sendMessage<PageCommand, Diagnostics | null | undefined>(id, command)
        .catch(() => null);
      if (captured) return captured;
    }
    return null;
  },
});

const tabsOf = (site: SiteId): Promise<chrome.tabs.Tab[]> =>
  chrome.tabs.query({ url: patternOf(site) });

async function tell(tabs: chrome.tabs.Tab[], command: PageCommand): Promise<void> {
  await Promise.all(
    tabs.map(({ id }) =>
      // Tabs without our script do not answer.
      id === undefined ? null : chrome.tabs.sendMessage(id, command).catch(() => null),
    ),
  );
}

// --- which sites are observed ---------------------------------------------------------------------

let arranging: Promise<void> = Promise.resolve();
/** Registers the content script for exactly the sites the user has allowed. */
function arrangeSites(injectNow: boolean): Promise<void> {
  arranging = arranging.then(async () => {
    const registered = new Set(
      (await chrome.scripting.getRegisteredContentScripts()).map(({ id }) => id),
    );
    for (const site of SITE_IDS) {
      const allowed = await hasPermission(patternOf(site));
      const id = scriptId(site);
      if (allowed && !registered.has(id)) {
        await chrome.scripting.registerContentScripts([
          { id, matches: [patternOf(site)], js: [CONTENT_SCRIPT], runAt: "document_idle" },
        ]);
      }
      if (!allowed && registered.has(id)) {
        await chrome.scripting.unregisterContentScripts({ ids: [id] });
      }
      if (allowed && injectNow) {
        for (const tab of await tabsOf(site)) {
          if (tab.id === undefined || tab.discarded) continue;
          await chrome.scripting
            .executeScript({ target: { tabId: tab.id }, files: [CONTENT_SCRIPT] })
            .catch(() => undefined);
        }
      }
    }
  });
  arranging = arranging.catch(() => undefined);
  return arranging;
}

chrome.permissions.onAdded.addListener(() => {
  void arrangeSites(true);
  // The popup closes when the browser shows its question, so the answer is handled here.
  void background.ui({ type: "ui/sync-activate" });
});
chrome.permissions.onRemoved.addListener(({ origins = [] }) => {
  void arrangeSites(false);
  // Without the permission, addresses of tabs are hidden. Only our own scripts hear this.
  const lost = SITE_IDS.filter((site) => origins.includes(patternOf(site)));
  for (const site of lost) {
    void chrome.tabs.query({}).then((tabs) => tell(tabs, { type: "stop", site }));
  }
});

// --- life of the browser --------------------------------------------------------------------------

chrome.runtime.onInstalled.addListener(() => void arrangeSites(true));
chrome.runtime.onStartup.addListener(() => {
  void arrangeSites(false);
  void background.browserStarted();
});
chrome.tabs.onRemoved.addListener((tabId) => void background.tabClosed(tabId));

chrome.alarms.onAlarm.addListener(({ name }) => {
  if (name === TIDY) void background.tidy();
  if (name === SYNC) void sync.flush();
});
void (async () => {
  // Content scripts get what they need by message; they cannot read the settings themselves.
  await chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });
  if (!(await chrome.alarms.get(TIDY))) await chrome.alarms.create(TIDY, { periodInMinutes: 60 });
  if (!(await chrome.alarms.get(SYNC))) await chrome.alarms.create(SYNC, { periodInMinutes: 1 });
})();

// --- messages -------------------------------------------------------------------------------------

const ownOrigin = chrome.runtime.getURL("").replace(/\/$/, "");

async function answer(
  message: PageRequest | UiRequest,
  sender: chrome.runtime.MessageSender,
): Promise<unknown> {
  if (sender.id !== chrome.runtime.id) throw new Error("unknown sender");
  if (message.type.startsWith("ui/")) {
    // A content script runs in a page and must not reach history, settings or sync.
    if (sender.origin !== ownOrigin) throw new Error("not allowed from a page");
    return background.ui(message as UiRequest);
  }
  const site = siteForOrigin(sender.origin ?? "");
  const tabId = sender.tab?.id;
  if (site === null || tabId === undefined || sender.frameId !== 0) throw new Error("unknown page");
  return background.page(message as PageRequest, { site: site.id, tabId });
}

chrome.runtime.onMessage.addListener((message: PageRequest | UiRequest, sender, respond) => {
  answer(message, sender).then(
    (value) => respond({ ok: true, value } satisfies Reply<unknown>),
    (error: unknown) =>
      respond({
        ok: false,
        error: error instanceof Error ? error.message : "failed",
      } satisfies Reply<unknown>),
  );
  return true;
});
