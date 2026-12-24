/** Checks on what `npm run build` produced. */
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, test } from "vitest";
import { createManifest, parseSyncOrigins } from "../scripts/manifest.mjs";

const dist = fileURLToPath(new URL("../dist/", import.meta.url));
if (!existsSync(`${dist}manifest.json`)) throw new Error("run `npm run build` first");
const manifest = JSON.parse(
  readFileSync(`${dist}manifest.json`, "utf8"),
) as chrome.runtime.ManifestV3;
const files = readdirSync(dist, { recursive: true, encoding: "utf8" });
const scripts = files.filter((name) => name.endsWith(".js"));
const read = (name: string): string => readFileSync(dist + name, "utf8");

describe("permissions of the built extension", () => {
  test("installation grants no website", () => {
    expect(manifest.manifest_version).toBe(3);
    expect(manifest.host_permissions).toBeUndefined();
    expect(manifest.content_scripts).toBeUndefined();
    expect(manifest.permissions).toEqual(["storage", "scripting", "alarms"]);
    expect(manifest.optional_permissions).toBeUndefined();
  });

  test("only the two sites and this computer can be asked for", () => {
    expect(manifest.optional_host_permissions).toEqual([
      "https://chatgpt.com/*",
      "https://claude.ai/*",
      "http://127.0.0.1/*",
      "http://localhost/*",
    ]);
  });

  test("pages cannot load or message anything of the extension", () => {
    expect(manifest.web_accessible_resources).toBeUndefined();
    expect(manifest.externally_connectable).toBeUndefined();
  });

  test("no remote code: scripts come from the package only", () => {
    const policy = manifest.content_security_policy?.extension_pages ?? "";
    expect(policy).toContain("default-src 'none'");
    expect(policy).toContain("script-src 'self';");
    expect(policy).not.toMatch(/unsafe|https:|\*(?! |;|$)/);
    expect(read("popup.html")).not.toMatch(/(src|href)="(https?:)?\/\//);
  });
});

describe("the built code", () => {
  test.each(scripts)("%s contains nothing that the limits forbid", (name) => {
    const code = read(name);
    expect(code).not.toMatch(/\beval\(|new Function\(|importScripts/);
    expect(code).not.toMatch(/chrome\.(cookies|webRequest|debugger|declarativeNetRequest|history)/);
    expect(code).not.toMatch(/document\.cookie|XMLHttpRequest|world:\s*["'`]MAIN/);
  });

  test("the content script has no network access and cannot act on the page", () => {
    const code = read("content.js");
    expect(code).not.toMatch(/\bfetch\(|sendBeacon|WebSocket|EventSource/);
    expect(code).not.toMatch(/\.click\(\)|\.submit\(\)|requestSubmit|dispatchEvent|execCommand/);
    expect(code).not.toMatch(/innerText|innerHTML|outerHTML/);
    expect(code).not.toMatch(/chrome\.storage|indexedDB|apiKey/);
  });

  test("stays small", () => {
    expect(read("content.js").length).toBeLessThan(60_000);
    expect(read("background.js").length).toBeLessThan(80_000);
  });
});

describe("servers named at build time", () => {
  test("are added one by one", () => {
    const syncOrigins = parseSyncOrigins("https://eta.example.org, https://b.example.org");
    const built = createManifest({ version: "1.0.0", syncOrigins });
    expect(built.optional_host_permissions.slice(-2)).toEqual([
      "https://eta.example.org/*",
      "https://b.example.org/*",
    ]);
    expect(built.content_security_policy.extension_pages).toContain("https://eta.example.org");
  });

  test.each(["http://eta.example.org", "https://*", "https://*.example.org", "https://a.org/x"])(
    "%s is refused",
    (origin) => expect(() => parseSyncOrigins(origin)).toThrow(),
  );
});
