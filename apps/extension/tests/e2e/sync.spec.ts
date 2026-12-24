/** Consent, delivery and a server that is away, against a real `eta-api` with a scratch database. */
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import type { LocalExport } from "../../src/messages.ts";
import { SECRETS } from "../fixtures/fakeSite.js";
import { expect, test } from "./browser.ts";

const repo = fileURLToPath(new URL("../../../..", import.meta.url));
const pythonPath = /^export PYTHONPATH := (.+)$/m.exec(
  readFileSync(`${repo}Makefile`, "utf8"),
)?.[1];

interface ServerTask {
  status: string;
  started_at: string | null;
  finished_at: string | null;
  active_duration_seconds: number | null;
  model_id: string | null;
  source_type: string;
  run_id: string;
  anomalies: string[];
  events: { event_id: string; payload: unknown }[];
}

class Api {
  readonly folder = mkdtempSync(join(tmpdir(), "agent-eta-api-"));
  readonly env = {
    ...process.env,
    PYTHONPATH: pythonPath,
    ETA_AUTH_MODE: "api_key",
    ETA_DATABASE_URL: `sqlite:///${this.folder}/sync.db`,
  };
  key = "";
  port = 0;
  #process: ChildProcess | null = null;

  async prepare(): Promise<void> {
    this.#cli("migrate");
    this.key = (JSON.parse(this.#cli("create-workspace", "wk_e2e")) as { api_key: string }).api_key;
    this.port = await new Promise((resolve) => {
      const probe = createServer().listen(0, "127.0.0.1", () => {
        const { port } = probe.address() as AddressInfo;
        probe.close(() => resolve(port));
      });
    });
  }
  #cli(...args: string[]): string {
    return execFileSync("uv", ["run", "--no-sync", "eta-api", ...args], {
      cwd: repo,
      env: this.env,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    });
  }
  async start(): Promise<void> {
    const args = ["run", "--no-sync", "eta-api", "serve", "--port", String(this.port)];
    // Its own process group, so that stopping it also stops what `uv` started.
    this.#process = spawn("uv", args, {
      cwd: repo,
      env: this.env,
      stdio: "ignore",
      detached: true,
    });
    await expect
      .poll(
        () =>
          fetch(`${this.url}/readyz`).then(
            (r) => r.status,
            () => 0,
          ),
        { timeout: 30_000 },
      )
      .toBe(200);
  }
  async stop(): Promise<void> {
    const running = this.#process;
    this.#process = null;
    if (!running?.pid || running.exitCode !== null) return;
    const ended = new Promise((resolve) => running.once("exit", resolve));
    process.kill(-running.pid, "SIGTERM");
    await ended;
  }
  get url(): string {
    return `http://127.0.0.1:${this.port}`;
  }
  async task(id: string): Promise<{ status: number; task: ServerTask }> {
    const response = await fetch(`${this.url}/v1/tasks/${id}`, {
      headers: { Authorization: `Bearer ${this.key}` },
    });
    return { status: response.status, task: (await response.json()) as ServerTask };
  }
}

const api = new Api();
test.beforeAll(async () => {
  await api.prepare();
  await api.start();
});
test.afterAll(async () => {
  await api.stop();
  rmSync(api.folder, { recursive: true, force: true });
});

test("stored task states equal the local ones, and nothing else is sent", async ({ extension }) => {
  const chat = await extension.open("https://claude.ai/new");
  await chat.send(1_000); // before consent

  const popup = await extension.popup("Settings");
  await popup.getByRole("button", { name: "Set up…" }).click();
  await popup.getByLabel("Server address").fill(api.url);
  await popup.getByLabel(/^Server key/).fill(api.key);
  await popup.getByLabel(/^I agree/).check();
  await popup.getByRole("button", { name: "Turn on" }).click();
  await expect(popup.getByText("On, sending to")).toBeVisible();

  await chat.page.bringToFront();
  await chat.send(2_000);
  await chat.send(); // stopped
  await chat.page.waitForTimeout(1_000);
  await chat.page.locator("#fake-main-button").click();
  await expect.poll(() => chat.headline()).toMatch(/^Stopped/);
  await chat.send(); // fails
  await chat.page.waitForTimeout(1_000);
  await chat.page.evaluate(() => window.page.fake.fail());
  await expect.poll(() => chat.headline()).toMatch(/^Ended with an error/);
  await chat.send(); // its end is not seen
  await chat.page.waitForTimeout(1_500);
  await chat.page.evaluate(() => {
    window.page.fake.drop.add("finished_controls");
    window.page.fake.finish();
  });
  await expect.poll(() => chat.headline(), { timeout: 20_000 }).toBe("Finish time not verified");

  await expect(popup.getByText("0 events waiting")).toBeVisible({ timeout: 15_000 });
  await expect(popup.getByText(/^Last sent at/)).toBeVisible();

  const local = await popup.evaluate(
    async () =>
      ((await chrome.runtime.sendMessage({ type: "ui/export" })) as { value: LocalExport }).value,
  );
  const tasks = local.tasks.sort((a, b) => a.firstSeenAt - b.firstSeenAt);
  expect(tasks.map((task) => task.status)).toEqual([
    "completed",
    "completed",
    "cancelled",
    "failed",
    "unknown",
  ]);
  const [before, ...sent] = tasks;
  expect((await api.task(before?.taskId ?? "")).status).toBe(404);

  for (const task of sent) {
    const { task: stored } = await api.task(task.taskId);
    const known = task.status !== "unknown";
    // An unknown end is not an event of its own: the server keeps the task open.
    expect(stored.status).toBe(known ? task.status : "running");
    expect(stored.anomalies).toEqual([]);
    expect(stored.run_id).toBe(task.runId);
    expect(stored.source_type).toBe("browser_observed");
    expect(stored.model_id).toBe("Opus 5.6");
    expect(Date.parse(stored.started_at ?? "")).toBe(task.startedAt);
    if (known) {
      const seconds = ((task.endedAt ?? 0) - (task.startedAt ?? 0)) / 1000;
      expect(stored.active_duration_seconds).toBeCloseTo(seconds, 3);
    } else {
      expect(stored.finished_at).toBeNull();
      expect(stored.active_duration_seconds).toBeNull();
    }
    const ids = local.events.filter((e) => e.task_id === task.taskId).map((e) => e.event_id);
    expect(stored.events.map((event) => event.event_id)).toEqual(ids);
    for (const secret of SECRETS) expect(JSON.stringify(stored)).not.toContain(secret);
  }

  // The server goes away: timing continues, the queue is visible, and delivery resumes on request.
  await api.stop();
  await chat.page.evaluate(() => window.page.fake.drop.clear());
  await chat.send(1_000);
  await popup.bringToFront();
  await expect(popup.getByText(/The server could not be reached/)).toBeVisible();
  await expect(popup.getByText("2 events waiting")).toBeVisible();
  await api.start();
  await popup.getByRole("button", { name: "Send now" }).click();
  await expect(popup.getByText("0 events waiting")).toBeVisible();
  const latest = await popup.evaluate(
    async () =>
      ((await chrome.runtime.sendMessage({ type: "ui/export" })) as { value: LocalExport }).value
        .tasks,
  );
  const last = latest.sort((a, b) => b.firstSeenAt - a.firstSeenAt)[0];
  expect((await api.task(last?.taskId ?? "")).task.status).toBe("completed");

  await popup.getByRole("button", { name: "Turn off" }).click();
  await expect(popup.getByText("Nothing leaves this device")).toBeVisible();
});
