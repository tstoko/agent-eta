// @ts-check
/** Host patterns the extension may ask for, one by one. None is granted at installation. */
export const SITE_PATTERNS = ["https://chatgpt.com/*", "https://claude.ai/*"];
export const LOCAL_SYNC_PATTERNS = ["http://127.0.0.1/*", "http://localhost/*"];

/**
 * Servers of self-hosters, as `https://host` origins separated by commas in `ETA_SYNC_ORIGINS`.
 * They have to be named at build time, because the alternative is a pattern for every website.
 * @param {string} list
 */
export function parseSyncOrigins(list) {
  return list
    .split(",")
    .map((entry) => entry.trim())
    .filter((entry) => entry !== "")
    .map((entry) => {
      const url = new URL(entry);
      if (url.protocol !== "https:" || url.origin !== entry || url.port !== "") {
        throw new Error(`ETA_SYNC_ORIGINS: "${entry}" is not of the form https://host`);
      }
      if (url.hostname.includes("*")) throw new Error("ETA_SYNC_ORIGINS: no wildcards");
      return url.origin;
    });
}

/** @param {{ version: string, syncOrigins: string[] }} options */
export function createManifest({ version, syncOrigins }) {
  const connect = ["http://127.0.0.1:*", "http://localhost:*", ...syncOrigins].join(" ");
  return {
    manifest_version: 3,
    name: "Agent ETA",
    version,
    description:
      "Times responses in ChatGPT and Claude and estimates the remaining time from your own history, on your device.",
    minimum_chrome_version: "120",
    // Nothing here gives access to a website.
    permissions: ["storage", "scripting", "alarms"],
    optional_host_permissions: [
      ...SITE_PATTERNS,
      ...LOCAL_SYNC_PATTERNS,
      ...syncOrigins.map((origin) => `${origin}/*`),
    ],
    background: { service_worker: "background.js", type: "module" },
    action: {
      default_popup: "popup.html",
      default_title: "Agent ETA",
      default_icon: { 16: "icons/16.png", 32: "icons/32.png" },
    },
    icons: { 16: "icons/16.png", 32: "icons/32.png", 48: "icons/48.png", 128: "icons/128.png" },
    content_security_policy: {
      extension_pages: `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self' ${connect}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`,
    },
  };
}
