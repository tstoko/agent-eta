/** Renews `docs/images/dashboard`. `npm run screenshots -w @agent-eta/dashboard` */
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Page } from "@playwright/test";
import { release, reply, scoredReplies } from "./scenes.ts";
import { expect, open, test } from "./server.ts";

const folder = fileURLToPath(new URL("../../../../docs/images/dashboard/", import.meta.url));
mkdirSync(folder, { recursive: true });

async function picture(page: Page, name: string): Promise<void> {
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${folder}${name}-${theme}.png`, fullPage: true });
  }
}

test("workflow of 32 steps, tasks and a narrow screen", async ({ page, server }) => {
  const { workflow, run } = await release(server);
  const running = reply(server);
  await running.report("task_started", 14);
  const lost = reply(server, "chatgpt");
  await lost.report("task_started", 400);
  await lost.report("task_progress", 340, {
    status: "unknown",
    attributes: { end_reason: "observation_gap" },
  });
  await open(page, server);
  await expect(page.getByRole("cell", { name: "Finish not verified" })).toBeVisible();
  await expect(page.getByText("Estimating…")).toHaveCount(0);
  await picture(page, "tasks");
  await page.goto(`${server.url}/dashboard/workflows/${workflow}`);
  await expect(page.getByText("No estimate for the whole run")).toBeVisible();
  await page.getByRole("button", { name: /review-backend/ }).click();
  await picture(page, "workflow");
  // The failed step is started again.
  const fields = { workflow_id: workflow, task_type: "agent_run", task_category: "build" };
  const again = { attributes: { task_key: "build-docs", attempt: 2 } };
  await server.send([
    server.event("task_started", run, `${run}.build-docs`, 0, { ...fields, ...again }),
  ]);
  await expect(page.getByText(/^Likely .* remaining$/)).toBeVisible();
  await page.setViewportSize({ width: 380, height: 800 });
  await picture(page, "workflow-narrow");
  await page.goto(`${server.url}/dashboard/`);
  await expect(page.getByText("Estimating…")).toHaveCount(0);
  await picture(page, "tasks-narrow");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto(`${server.url}/dashboard/tasks/${lost.task}`);
  await expect(page.getByText(/Last seen in progress/)).toBeVisible();
  await picture(page, "task-not-verified");
  await page.goto(`${server.url}/dashboard/workflows`);
  await expect(page.getByRole("link", { name: "Release train" })).toBeVisible();
  await picture(page, "workflows");
});

test("calibration and a finished task", async ({ page, server }) => {
  await scoredReplies(server, 40);
  await open(page, server, "/dashboard/calibration");
  await expect(page.getByText("Average error of the median")).toBeVisible();
  await picture(page, "calibration");
  const { items } = await server.call<{ items: { task_id: string }[] }>("GET", "/v1/tasks?limit=1");
  await page.goto(`${server.url}/dashboard/tasks/${items[0]?.task_id ?? ""}`);
  await expect(page.getByText(/^Finished in/)).toBeVisible();
  await picture(page, "task-finished");
});

test("the five-agent demo, with its injected failure", async ({ page, server }) => {
  await open(page, server);
  const demo = server.run(
    "python",
    "examples/demo_five_agents/live.py",
    "--url",
    server.url,
    "--api-key",
    server.key,
  );
  let printed = "";
  demo.stdout?.on("data", (text: Buffer) => (printed += text.toString()));
  await expect.poll(() => printed, { timeout: 40_000 }).toContain("earlier runs");
  await page.getByRole("link", { name: "Workflows", exact: true }).click();
  await page.getByRole("link", { name: /^five-agents/ }).click();
  await expect.poll(() => printed).toContain("2. Research and code");
  await expect(page.getByText(/^Likely .* remaining$/)).toBeVisible();
  await picture(page, "demo-running");
  await expect(page.getByText("No estimate for the whole run")).toBeVisible();
  await picture(page, "demo-failure");
  await expect(page.getByText(/^Estimate available again/)).toBeVisible();
  await picture(page, "demo-revised");
  await expect(page.getByText(/^Finished in/)).toBeVisible({ timeout: 20_000 });
  await picture(page, "demo-finished");
});

test("data and privacy", async ({ page, server }) => {
  await scoredReplies(server, 12);
  const { items } = await server.call<{ items: { run_id: string }[] }>("GET", "/v1/runs?limit=1");
  const path = `/dashboard/data?run=${items[0]?.run_id ?? ""}`;
  await open(page, server, path, server.makeKey("read,admin"));
  await expect(page.getByText("Not allowed")).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete this run…" })).toBeVisible();
  await picture(page, "data");
  await page.getByRole("button", { name: "Delete this run…" }).click();
  await picture(page, "data-delete");
});

test("key form, empty workspace and lost connection", async ({ page, server }) => {
  await page.goto(`${server.url}/dashboard/`);
  await expect(page.getByLabel("API key of your workspace")).toBeVisible();
  await picture(page, "key");
  await open(page, server);
  await expect(page.getByText("Nothing has been reported yet")).toBeVisible();
  await picture(page, "empty");
  await server.stop();
  await expect(page.getByText("No connection to the server.")).toBeVisible();
  await picture(page, "disconnected");
});
