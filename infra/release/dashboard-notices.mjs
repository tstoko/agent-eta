// @ts-check
/**
 * Writes the licence texts of what the built dashboard contains, and the project's own, next to its files:
 * `node infra/release/dashboard-notices.mjs apps/dashboard/dist`. They are served as
 * `/dashboard/assets/THIRD_PARTY_NOTICES.txt`.
 */
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import process from "node:process";
import { fileURLToPath, URL } from "node:url";
import { NOTICES_FILE, copyLegalFiles, noticesFor } from "./notices.mjs";

const workspace = fileURLToPath(new URL("../..", import.meta.url));
const [dist] = process.argv.slice(2);
if (dist === undefined) throw new Error("usage: dashboard-notices.mjs <built dashboard>");

/** The dashboard's runtime dependencies and theirs, plus the bundler's own helper code. */
const names = new Set(["rolldown"]);
const waiting = ["apps/dashboard"];
for (const directory of waiting) {
  const manifest = JSON.parse(await readFile(join(workspace, directory, "package.json"), "utf8"));
  for (const name of Object.keys(manifest.dependencies ?? {})) {
    if (names.has(name)) continue;
    names.add(name);
    waiting.push(join("node_modules", name));
  }
}
await writeFile(join(dist, "assets", NOTICES_FILE), await noticesFor(names, workspace));
await copyLegalFiles(workspace, join(dist, "assets"));
