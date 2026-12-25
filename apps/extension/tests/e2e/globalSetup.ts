/** Builds the extension, and a copy whose site permissions are already granted. */
import { execFileSync } from "node:child_process";
import { cpSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../..", import.meta.url));
export const RELEASE = `${root}dist`;
export const GRANTED = `${root}dist-e2e`;

export default async function globalSetup(): Promise<void> {
  const real: object = await import("@agent-eta/local-predictor");
  const standIn = !("forecast" in real);
  if (standIn)
    console.log("The workspace has no predictor yet: using a stand-in for browser tests");
  const build = (...args: string[]): void => {
    execFileSync(process.execPath, ["scripts/build.mjs", ...args], { cwd: root, stdio: "pipe" });
  };
  build();
  if (standIn) build("--out", "dist-e2e", "--predictor", "tests/fixtures/testPredictor.ts");
  else {
    rmSync(GRANTED, { recursive: true, force: true });
    cpSync(RELEASE, GRANTED, { recursive: true });
  }
  // The browser's own permission question cannot be answered by a test. Only this copy skips it.
  const path = `${GRANTED}/manifest.json`;
  const manifest = JSON.parse(readFileSync(path, "utf8")) as Record<string, unknown>;
  manifest["host_permissions"] = manifest["optional_host_permissions"];
  delete manifest["optional_host_permissions"];
  writeFileSync(path, JSON.stringify(manifest, null, 2));
}
