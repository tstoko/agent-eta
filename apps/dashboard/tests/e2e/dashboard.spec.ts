/** The built dashboard, served by a real `eta-api`, in Chromium. */
import type { Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { release, reply } from "./scenes.ts";
import { expect, open, test } from "./server.ts";

const row = (page: Page, name: string | RegExp) =>
  page.getByRole("row").filter({ has: page.getByRole("rowheader", { name }) });

/** Nothing may be wider than the window. */
async function fits(page: Page): Promise<void> {
  const [content, room] = await page.evaluate(() => [
    document.documentElement.scrollWidth,
    window.innerWidth,
  ]);
  expect(content, page.url()).toBeLessThanOrEqual(room ?? 0);
}

test("a workflow through an injected failure, its revised forecast and its end", async ({
  dashboard: page,
  server,
}) => {
  await expect(page.getByText("Nothing has been reported yet")).toBeVisible();
  const demo = server.run(
    ...["python", "examples/demo_five_agents/live.py"],
    ...["--url", server.url, "--api-key", server.key],
  );
  let printed = "";
  demo.stdout?.on("data", (text: Buffer) => (printed += text.toString()));
  await expect.poll(() => printed, { timeout: 60_000 }).toContain("earlier runs");
  // The page was open all the time: tasks appeared without reloading it.
  await expect(page.getByRole("rowheader", { name: /^review/ }).first()).toBeVisible();
  await page.getByRole("link", { name: "Workflows", exact: true }).click();
  await page.getByRole("link", { name: /^five-agents/ }).click();

  await expect(page.getByText(/^Likely .* remaining$/)).toBeVisible();
  await expect(row(page, /^write/)).toContainText("Waiting for research");
  await expect(row(page, /^write/)).not.toContainText("Running");

  await expect(row(page, /^research/)).toContainText("Failed");
  await expect(page.getByText("No estimate for the whole run")).toBeVisible();
  await expect(page.getByText("It failed and has not been started again.").first()).toBeVisible();
  await expect(row(page, /^write/)).toContainText("Held up by a failed step");
  await expect(row(page, /^code/)).toContainText("Running");

  await expect(row(page, /^research/)).toContainText("Running attempt 2");
  await expect(page.getByText(/^Likely .* remaining$/)).toBeVisible();
  const feed = page.getByRole("region", { name: "Why the forecast changed" });
  await expect(feed).toContainText("Estimate withdrawn: A step failed");
  await expect(feed).toContainText(/Estimate available again: .*later than before/);

  await expect(page.getByText(/^Finished in/)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("6 of 6")).toBeVisible();
  const chart = page.getByRole("region", { name: "Estimates over time" });
  await chart.getByText("Show as table").click();
  await expect(chart.getByRole("columnheader", { name: /Compared with the actual/ })).toBeVisible();

  // What is shown is what is stored.
  const { items } = await server.call<{ items: { run_id: string }[] }>("GET", "/v1/runs?limit=1");
  const stored = await server.call<{ total: number }>(
    "GET",
    `/v1/runs/${items[0]?.run_id ?? ""}/forecasts`,
  );
  await expect(chart.locator("tbody tr")).toHaveCount(stored.total);
});

test("responses reported by the browser extension, and one whose end was not seen", async ({
  dashboard: page,
  server,
}) => {
  const answer = reply(server);
  await answer.report("task_started", 5);
  await page.getByRole("link", { name: "chat response" }).click();
  await expect(page.getByText("Browser-observed")).toBeVisible();
  await expect(page.getByText("Opus 5.6")).toBeVisible();
  await expect(page.getByText(/^Not enough comparable data yet/)).toBeVisible();
  await answer.report("task_completed", 1);
  await expect(page.getByText("Finished in 4s")).toBeVisible();

  const lost = reply(server, "chatgpt");
  await lost.report("task_started", 100);
  await lost.report("task_progress", 40, {
    status: "unknown",
    attributes: { end_reason: "ended_while_not_observed" },
  });
  await page.getByRole("link", { name: "Tasks", exact: true }).first().click();
  const lostRow = page.getByRole("row").filter({ hasText: "openai" });
  await expect(lostRow).toContainText("Finish not verified");
  await expect(lostRow).toContainText("At least 1m 00s");
  await expect(lostRow).not.toContainText("Running");
  await page.getByLabel("State").selectOption("Open");
  await expect(page.getByText("No task matches these filters")).toBeVisible();
  await page.getByLabel("State").selectOption("Finish not verified");
  await expect(lostRow).toBeVisible();
  expect(new URL(page.url()).search).toBe("?state=unverified");
});

test("a restarted server is found again, with what happened meanwhile", async ({
  dashboard: page,
  server,
}) => {
  const task = { task_type: "agent_run", task_category: "import" };
  await server.send([server.event("task_started", "r", "import-1", 3, task)]);
  await expect(row(page, /^import/)).toContainText("Running");
  await server.stop();
  await expect(page.getByText("No connection to the server.")).toBeVisible();
  await expect(row(page, /^import/)).toBeVisible();
  await server.start();
  await server.send([server.event("task_completed", "r", "import-1", 0, task)]);
  await expect(row(page, /^import/)).toContainText("Finished", { timeout: 20_000 });
  await expect(page.getByText("No connection to the server.")).toHaveCount(0);
  await expect(page.getByRole("status").getByText("Live")).toBeVisible();
});

test("without a stream, changes still arrive by asking for them", async ({ page, server }) => {
  await page.route("**/v1/stream**", (route) => route.fulfill({ status: 502, body: "proxy" }));
  await open(page, server);
  await expect(page.getByText("Checking every few seconds")).toBeVisible({ timeout: 20_000 });
  await server.send([server.event("task_started", "r", "t", 1, { task_category: "late" })]);
  await expect(row(page, /^late/)).toBeVisible();
});

test("the key: refused, kept for this tab only, never in an address, revoked", async ({
  page,
  server,
}) => {
  const addresses: string[] = [];
  page.on("request", (request) => addresses.push(request.url()));
  await page.goto(`${server.url}/dashboard/`);
  const field = page.getByLabel("API key of your workspace");
  await field.fill("eta_wrong");
  await field.press("Enter");
  await expect(page.getByRole("alert")).toContainText("does not accept this key");
  await field.fill(server.key);
  await field.press("Enter");
  await expect(page.getByText("Test workspace")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Test workspace")).toBeVisible();
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(server.key);
  expect(await page.context().cookies()).toEqual([]);
  const other = await page.context().newPage();
  await other.goto(`${server.url}/dashboard/`);
  await expect(other.getByLabel("API key of your workspace")).toBeVisible();

  await expect(page.getByRole("status").getByText("Live")).toBeVisible();
  server.revokeKeys();
  await expect(page.getByRole("alert")).toContainText("does not accept this key", {
    timeout: 15_000,
  });
  expect(await page.evaluate(() => JSON.stringify(sessionStorage))).not.toContain(server.key);
  expect(addresses.join()).not.toContain(server.key);
});

test("32 steps by keyboard and on a narrow screen", async ({ dashboard: page, server }) => {
  const { workflow, run } = await release(server);
  await page.goto(`${server.url}/dashboard/workflows/${workflow}?run=${run}`);
  await expect(page.getByRole("heading", { level: 1, name: "Release train" })).toBeVisible();
  const graph = page.getByRole("group", { name: /^Dependency graph/ });
  await expect(graph.getByRole("button")).toHaveCount(32);
  await graph.getByRole("button", { name: /^review-backend/ }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByText("Waiting for test-unit (running), test-contract (planned)."),
  ).toBeVisible();

  await page.setViewportSize({ width: 380, height: 780 });
  // Rows become blocks, but stay rows with a name for assistive technology.
  await expect(row(page, /^review-backend/)).toContainText("Held up by a failed step");
  for (const path of [
    "",
    "workflows",
    `workflows/${workflow}`,
    `tasks/${run}.build-api`,
    `runs/${run}`,
    "calibration",
    "data",
    "nothing",
  ]) {
    await page.goto(`${server.url}/dashboard/${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(/^Loading/)).toHaveCount(0);
    await fits(page);
  }
});

test("moving between pages keeps focus and title in step, and settings last", async ({
  dashboard: page,
  server,
}) => {
  await server.send([server.event("task_started", "r", "t", 5, { task_category: "one" })]);
  await page.getByRole("link", { name: "one" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await expect(page).toHaveTitle("one · Agent ETA");
  await page.goBack();
  await expect(page).toHaveTitle("Tasks · Agent ETA");
  await page.getByLabel("Times").selectOption("utc");
  await page.getByLabel("Colours").selectOption("dark");
  await page.reload();
  await expect(page.getByLabel("Times")).toHaveValue("utc");
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe(
    "rgb(17, 21, 22)",
  );
});

test("an open page asks only when something changed", async ({ browser, server }) => {
  const task = { task_type: "agent_run", task_category: "import", workflow_id: "w" };
  await server.send([
    server.event("task_started", "r-done", "done.a", 60, task),
    server.event("task_completed", "r-done", "done.a", 30, task),
    server.event("run_completed", "r-done", "r-done.run", 30, { ...task, status: "completed" }),
    server.event("task_started", "r-open", "open.a", 20, task),
  ]);
  const key = server.makeKey("read,admin");
  const look = async (path: string): Promise<void> => {
    // A context of its own: browsers share about six connections between the tabs of one.
    const context = await browser.newContext();
    const page = await context.newPage();
    const asked: string[] = [];
    page.on("request", (request) => {
      const { pathname } = new URL(request.url());
      if (pathname.startsWith("/v1/")) asked.push(`${request.method()} ${pathname}`);
    });
    await open(page, server, path, key);
    await expect(page.getByRole("status").getByText("Live")).toBeVisible();
    await page.waitForTimeout(1_500);
    asked.length = 0;
    await page.waitForTimeout(2_000);
    // Forecasts are renewed once a minute, which can fall into this time.
    expect(asked.length, `${path}: ${asked.slice(0, 5).join(", ")}`).toBeLessThanOrEqual(3);
    await context.close();
  };
  const paths = [
    ["", "runs/r-done", "runs/r-open"],
    ["tasks/done.a", "tasks/open.a", "workflows"],
    ["workflows/w", "calibration", "data"],
  ];
  for (const together of paths) {
    await Promise.all(together.map((path) => look(`/dashboard/${path}`)));
  }
});

const part = (page: Page, name: string) => page.getByRole("region", { name });

test("data and privacy: export, deleting a run while another page shows it, retention", async ({
  page,
  server,
}) => {
  const task = { task_type: "agent_run", task_category: "import" };
  for (const run of ["r-one", "r-two", "r-old"]) {
    await server.send([
      server.event("task_started", run, `${run}.a`, 60, task),
      server.event("task_completed", run, `${run}.a`, 30, task),
    ]);
  }
  await server.call("GET", "/v1/tasks/r-one.a/forecast");
  const admin = server.makeKey("read,admin");
  await open(page, server, "/dashboard/runs/r-one", admin);
  await expect(page.getByRole("status").getByText("Live")).toBeVisible();

  const watcher = await page.context().newPage();
  await open(watcher, server, "/dashboard/runs/r-one", admin);
  await expect(row(watcher, /^import/)).toBeVisible();
  await expect(watcher.getByRole("status").getByText("Live")).toBeVisible();

  // The export can be read, is complete, and has no key in it.
  await page.getByRole("link", { name: "Data & privacy" }).click();
  await expect(part(page, "What is stored")).toContainText("Runs3");
  const saved = page.waitForEvent("download");
  await part(page, "Take it along").getByRole("button").click();
  const file = await saved;
  expect(file.suggestedFilename()).toMatch(/^agent-eta-export-\d{4}-\d\d-\d\d\.ndjson$/);
  const text = readFileSync(await file.path(), "utf8");
  const lines = text
    .trimEnd()
    .split("\n")
    .map((line) => JSON.parse(line) as { type: string });
  expect(lines.filter((line) => line.type === "event")).toHaveLength(6);
  expect(lines.at(-1)?.type).toBe("end");
  expect(text).not.toContain(admin);
  await expect(part(page, "Take it along")).toContainText("Complete.");

  // Deleting needs a look at the run and an answer. Escape and Cancel change nothing.
  await page.goto(`${server.url}/dashboard/runs/r-one`);
  await page.getByRole("link", { name: "Delete this run…" }).click();
  const section = part(page, "Delete a run");
  await expect(section).toContainText("r-one: 1 task, 2 events");
  const start = section.getByRole("button", { name: "Delete this run…" });
  const dialog = page.getByRole("dialog", { name: "Delete this run for good?" });
  await start.click();
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await start.click();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(row(watcher, /^import/)).toBeVisible();
  await start.click();
  await expect(dialog).toContainText("cannot be undone");
  await dialog.getByRole("button", { name: "Delete for good" }).click();
  await expect(section).toContainText("Deleted: 1 task, 2 events");
  // The other page does not go on showing it.
  await expect(watcher.getByText("There is no such run in this workspace.")).toBeVisible();
  await expect(row(watcher, /^import/)).toHaveCount(0);
  await section.getByRole("button", { name: "Look it up" }).click();
  await expect(section.getByRole("alert")).toContainText("not found");
  await watcher.close();

  // Retention says what it will delete before it is saved.
  server.age(50, "r-old");
  const keep = part(page, "How long it is kept");
  await expect(keep.getByLabel("Runs, tasks and events")).toHaveValue("");
  await keep.getByLabel("Runs, tasks and events").selectOption("30 days");
  await keep.getByRole("button", { name: "Save" }).click();
  const older = page.getByRole("dialog", { name: "Delete older data?" });
  await expect(older).toContainText("1 run with 2 events is already older");
  await older.getByRole("button", { name: "Save and delete" }).click();
  await expect(older).toHaveCount(0);
  await page.reload();
  await expect(keep.getByLabel("Runs, tasks and events")).toHaveValue("30");
  expect(JSON.parse(server.cli("retention", "run"))).toMatchObject([{ deleted: { runs: 1 } }]);
  await expect(part(page, "What is stored")).toBeVisible();
  await page.reload();
  await expect(part(page, "What is stored")).toContainText("Runs1");

  // Permission is only given by saying so.
  const shared = part(page, "Use outside of this workspace");
  await expect(shared).toContainText("Not allowed");
  await shared.getByText("Allow it for a later version").click();
  await expect(shared.getByRole("button", { name: "Record the permission" })).toBeDisabled();
  await shared.getByLabel("This workspace agrees").check();
  await shared.getByRole("button", { name: "Record the permission" }).click();
  await expect(shared).toContainText("Allowed since");
  await shared.getByRole("button", { name: "Withdraw the permission" }).click();
  await expect(shared).toContainText("Not allowed since");
});

test("what a key may not do is explained instead of offered", async ({
  dashboard: page,
  server,
}) => {
  await server.send([server.event("task_started", "r", "t", 5, { task_category: "one" })]);
  await page.getByRole("link", { name: "Data & privacy" }).click();
  for (const name of ["Take it along", "Delete a run", "How long it is kept"]) {
    await expect(part(page, name)).toContainText("needs a key with the scope admin");
    await expect(part(page, name).getByRole("button")).toHaveCount(0);
  }
  const scopes = part(page, "Who can do what");
  await expect(row(page, "ingest")).toContainText("Yes");
  await expect(row(page, "admin")).toContainText("No");
  await expect(scopes).toContainText("eta-api keys create wk_e2e --scopes admin");
  await page.goto(`${server.url}/dashboard/runs/r`);
  await expect(row(page, /^one/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Delete this run…" })).toHaveCount(0);

  await page.getByRole("button", { name: "Forget key" }).click();
  await open(page, server, "/dashboard/", server.makeKey("ingest"));
  await expect(page.getByRole("heading", { name: "This key cannot read" })).toBeVisible();
  await page.getByRole("link", { name: "Data & privacy" }).first().click();
  await expect(row(page, "read")).toContainText("No");
  await expect(page.getByRole("alert")).toHaveCount(0);
});
