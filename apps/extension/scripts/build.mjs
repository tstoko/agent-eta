// @ts-check
/**
 * Builds the unpacked extension into `dist/`.
 *   --out <dir>        other output directory
 *   --predictor <file> replaces the on-device predictor (browser tests only)
 *   --modules <file>   writes the names of the bundled third-party packages there
 */
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import react from "@vitejs/plugin-react";
import { build } from "vite";
import {
  NOTICES_FILE,
  copyLegalFiles,
  noticesFor,
  packageOf,
} from "../../../infra/release/notices.mjs";
import { createManifest, parseSyncOrigins } from "./manifest.mjs";

// Always a production build: with NODE_ENV=development or test in the shell, React's development
// code would be bundled, which contains the paths of the source files on this machine.
process.env["NODE_ENV"] = "production";

const root = fileURLToPath(new URL("..", import.meta.url));
const { values } = parseArgs({
  options: {
    out: { type: "string", default: "dist" },
    predictor: { type: "string" },
    modules: { type: "string" },
  },
});
const outDir = resolve(root, values.out);
const { version } = JSON.parse(await readFile(resolve(root, "package.json"), "utf8"));
/** Third-party packages that ended up in any of the three bundles. */
const bundled = new Set();
/** @type {import("vite").Plugin} */
const recordPackages = {
  name: "agent-eta-record-packages",
  generateBundle(_, output) {
    for (const file of Object.values(output)) {
      if (file.type !== "chunk") continue;
      for (const id of file.moduleIds) {
        const name = packageOf(id);
        if (name !== null) bundled.add(name);
      }
    }
  },
};

/** @type {import("vite").InlineConfig} */
const shared = {
  root,
  configFile: false,
  logLevel: "warn",
  plugins: [recordPackages],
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
  plugins: [react(), recordPackages],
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
const workspaceRoot = resolve(root, "../..");
await writeFile(resolve(outDir, NOTICES_FILE), await noticesFor(bundled, workspaceRoot));
await copyLegalFiles(workspaceRoot, outDir);
if (values.modules) {
  await writeFile(resolve(values.modules), `${JSON.stringify([...bundled].sort())}\n`);
}
console.log(`Agent ETA ${version} built in ${outDir}`);
