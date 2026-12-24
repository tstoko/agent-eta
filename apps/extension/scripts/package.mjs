// @ts-check
/**
 * Makes the zip for the Chrome Web Store in `dist/release/` at the root of the repository. It builds
 * twice into empty directories, refuses if the two differ, and checks what is in the zip.
 * It uploads nothing. Servers named in `ETA_SYNC_ORIGINS` are part of the package.
 */
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readFile, readdir, rm, stat, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join, relative } from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { LEGAL_FILES } from "../../../infra/release/notices.mjs";
import { parseSyncOrigins } from "./manifest.mjs";
import { checkPackage, unzip, zip } from "./package-lib.mjs";

const root = fileURLToPath(new URL("..", import.meta.url));
const workspace = join(root, "../..");

/** @param {string} path */
const readJson = async (path) => JSON.parse(await readFile(path, "utf8"));

/** A build into an empty directory. */
async function build() {
  const temporary = await mkdtemp(join(tmpdir(), "agent-eta-package-"));
  try {
    const dist = join(temporary, "dist");
    const modules = join(temporary, "modules.json");
    execFileSync(process.execPath, ["scripts/build.mjs", "--out", dist, "--modules", modules], {
      cwd: root,
      stdio: ["ignore", "ignore", "inherit"],
    });
    const files = new Map();
    for (const name of await readdir(dist, { recursive: true })) {
      const path = join(dist, name);
      if ((await stat(path)).isFile()) {
        files.set(name.replaceAll("\\", "/"), await readFile(path));
      }
    }
    return { files, bundled: /** @type {string[]} */ (await readJson(modules)) };
  } finally {
    await rm(temporary, { recursive: true, force: true });
  }
}

/** @param {string} message */
function fail(message) {
  process.stderr.write(`${message}\n`);
  process.exit(1);
}

const { version } = await readJson(join(root, "package.json"));
const lock = await readJson(join(workspace, "package-lock.json"));
const locked = lock.packages["apps/extension"].version;
if (locked !== version) {
  fail(`package.json says ${version}, package-lock.json says ${locked}: run npm install`);
}
const syncOrigins = parseSyncOrigins(process.env["ETA_SYNC_ORIGINS"] ?? "");

const first = await build();
const packed = zip(first.files);
if (!packed.equals(zip((await build()).files))) fail("two builds of the same source differ");

const files = unzip(packed);
const problems = checkPackage(files, {
  version,
  syncOrigins,
  bundled: first.bundled,
  legal: new Map(
    await Promise.all(
      LEGAL_FILES.map(
        async (name) => /** @type {const} */ ([name, await readFile(join(workspace, name))]),
      ),
    ),
  ),
  localPaths: [workspace, homedir()],
});
if (problems.length > 0) fail(`The package is not fit for release:\n- ${problems.join("\n- ")}`);

const name = `agent-eta-extension-${version}${syncOrigins.length > 0 ? "-own-server" : ""}.zip`;
const directory = join(workspace, "dist/release");
await mkdir(directory, { recursive: true });
await writeFile(join(directory, name), packed);

const manifest = JSON.parse(files.get("manifest.json")?.toString("utf8") ?? "{}");
const lines = [
  "",
  ...[...files].map(([file, content]) => `  ${String(content.length).padStart(8)}  ${file}`),
  "",
  `permissions:               ${manifest.permissions.join(", ")}`,
  `optional host permissions: ${manifest.optional_host_permissions.join(", ")}`,
  `bundled third parties:     ${first.bundled.join(", ")}`,
  `${relative(workspace, join(directory, name))} (${packed.length} bytes)`,
  `sha256 ${createHash("sha256").update(packed).digest("hex")}`,
  "Checked, not uploaded. See docs/store-listing.md before publishing.",
  "",
];
process.stdout.write(lines.join("\n"));
