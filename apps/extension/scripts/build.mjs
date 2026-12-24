// @ts-check
/**
 * Builds the unpacked extension into `dist/`.
 *   --out <dir>        other output directory
 *   --predictor <file> replaces the on-device predictor (browser tests only)
 */
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import react from "@vitejs/plugin-react";
import { build } from "vite";
import { createManifest, parseSyncOrigins } from "./manifest.mjs";

const root = fileURLToPath(new URL("..", import.meta.url));
const { values } = parseArgs({
  options: { out: { type: "string", default: "dist" }, predictor: { type: "string" } },
});
const outDir = resolve(root, values.out);
const { version } = JSON.parse(await readFile(resolve(root, "package.json"), "utf8"));

/** @type {import("vite").InlineConfig} */
const shared = {
  root,
  configFile: false,
  logLevel: "warn",
  resolve: values.predictor
    ? { alias: { "@agent-eta/local-predictor": resolve(values.predictor) } }
    : {},
};
/** @param {string} name @param {string} entry @param {"es" | "iife"} format */
const script = (name, entry, format) =>
  build({
    ...shared,
    publicDir: false,
    build: {
      outDir,
      emptyOutDir: false,
      target: "chrome120",
      modulePreload: false,
      rollupOptions: {
        input: resolve(root, entry),
        output: { format, entryFileNames: `${name}.js`, codeSplitting: false },
      },
    },
  });

await build({
  ...shared,
  base: "./",
  plugins: [react()],
  build: {
    outDir,
    emptyOutDir: true,
    target: "chrome120",
    modulePreload: false,
    rollupOptions: { input: resolve(root, "popup.html") },
  },
});
await Promise.all([
  script("background", "src/background/index.ts", "es"),
  // Content scripts cannot be modules, so everything is in one file.
  script("content", "src/content/index.ts", "iife"),
]);
const manifest = createManifest({
  version,
  syncOrigins: parseSyncOrigins(process.env["ETA_SYNC_ORIGINS"] ?? ""),
});
await writeFile(resolve(outDir, "manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);
console.log(`Agent ETA ${version} built in ${outDir}`);
