import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests/e2e",
  outputDir: "test-results",
  fullyParallel: true,
  forbidOnly: Boolean(process.env["CI"]),
  retries: 0,
  // Every test has a server of its own.
  workers: process.env["CI"] ? 2 : 3,
  timeout: 90_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  globalSetup: "./tests/e2e/globalSetup.ts",
  use: { channel: "chromium", viewport: { width: 1280, height: 900 }, timezoneId: "Europe/Berlin" },
  projects: [
    { name: "dashboard", testMatch: "dashboard.spec.ts" },
    /** Not tests: the pictures in the documentation, and the delay until an event is shown. */
    { name: "screenshots", testMatch: "screenshots.spec.ts" },
    { name: "measure", testMatch: "measure.spec.ts" },
  ],
});
