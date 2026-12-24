import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests/e2e",
  outputDir: "test-results",
  fullyParallel: true,
  forbidOnly: Boolean(process.env["CI"]),
  retries: 0,
  workers: process.env["CI"] ? 2 : 6,
  timeout: 90_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  globalSetup: "./tests/e2e/globalSetup.ts",
  projects: [
    { name: "extension", testMatch: "extension.spec.ts" },
    /** Needs the Python workspace (`make setup`): starts a real `eta-api`. */
    { name: "sync", testMatch: "sync.spec.ts" },
    /** Not a test: renews the pictures in the documentation. */
    { name: "screenshots", testMatch: "screenshots.spec.ts" },
  ],
});
