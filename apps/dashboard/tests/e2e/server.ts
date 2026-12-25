/** A real `eta-api` with a database of its own, and helpers to report events to it. */
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { request } from "node:http";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { fileURLToPath } from "node:url";
import { expect, test as base, type Page } from "@playwright/test";

const repo = fileURLToPath(new URL("../../../..", import.meta.url));
const pythonPath = /^export PYTHONPATH := (.+)$/m.exec(
  readFileSync(`${repo}Makefile`, "utf8"),
)?.[1];

export interface EventFields {
  source_type?: string;
  task_type?: string;
  task_category?: string;
  workflow_id?: string;
  model_id?: string;
  provider?: string;
  agent_id?: string;
  status?: string;
  attributes?: Record<string, unknown>;
}

export class Server {
  readonly folder = mkdtempSync(join(tmpdir(), "agent-eta-dashboard-"));
  readonly #env = {
    ...process.env,
    PYTHONPATH: pythonPath,
    PYTHONUNBUFFERED: "1",
    ETA_AUTH_MODE: "api_key",
    ETA_DATABASE_URL: `sqlite:///${this.folder}/eta.db`,
  };
  key = "";
  #port = 0;
  #process: ChildProcess | null = null;
  #events = 0;

  get url(): string {
    return `http://127.0.0.1:${this.#port}`;
  }

  async prepare(): Promise<void> {
    this.cli("migrate");
    const created = JSON.parse(this.cli("create-workspace", "wk_e2e", "--name", "Test workspace"));
    this.key = (created as { api_key: string }).api_key;
    this.#port = await new Promise((resolve) => {
      const probe = createServer().listen(0, "127.0.0.1", () => {
        const { port } = probe.address() as AddressInfo;
        probe.close(() => resolve(port));
      });
    });
    await this.start();
  }

  cli(...args: string[]): string {
    return execFileSync("uv", ["run", "--no-sync", "eta-api", ...args], {
      cwd: repo,
      env: this.#env,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    });
  }

  async start(): Promise<void> {
    // Its own process group, so that stopping it also stops what `uv` started.
    this.#process = this.run("eta-api", "serve", "--port", String(this.#port));
    const status = (): Promise<number> =>
      fetch(`${this.url}/readyz`).then(
        (r) => r.status,
        () => 0,
      );
    await expect.poll(status, { timeout: 30_000 }).toBe(200);
  }

  run(...command: string[]): ChildProcess {
    return spawn("uv", ["run", "--no-sync", ...command], {
      cwd: repo,
      env: this.#env,
      stdio: ["ignore", "pipe", "ignore"],
      detached: true,
    });
  }

  async stop(): Promise<void> {
    const running = this.#process;
    this.#process = null;
    if (!running?.pid || running.exitCode !== null) return;
    const ended = new Promise((resolve) => running.once("exit", resolve));
    process.kill(-running.pid, "SIGTERM");
    await ended;
  }

  async dispose(): Promise<void> {
    await this.stop();
    rmSync(this.folder, { recursive: true, force: true });
  }

  /**
   * With `node:http`, not `fetch`: in Node 26 on macOS, `fetch` waits up to seconds before it uses a
   * connection again, whatever the server, which would be measured as our delay.
   */
  call<T>(method: string, path: string, body?: unknown): Promise<T> {
    return new Promise((resolve, reject) => {
      const headers = {
        Authorization: `Bearer ${this.key}`,
        "Content-Type": "application/json",
        Connection: "close",
      };
      const sent = request(this.url + path, { method, headers }, (response) => {
        let text = "";
        response.setEncoding("utf8");
        response.on("data", (part: string) => (text += part));
        response.on("end", () => {
          if (response.statusCode === 200) resolve(JSON.parse(text) as T);
          else reject(new Error(`${response.statusCode} ${text}`));
        });
      });
      sent.on("error", reject);
      sent.end(body === undefined ? undefined : JSON.stringify(body));
    });
  }

  /** An event `secondsAgo` before now. */
  event(
    kind: string,
    run: string,
    task: string,
    secondsAgo: number,
    fields: EventFields = {},
  ): unknown {
    const at = new Date(Date.now() - secondsAgo * 1000).toISOString();
    this.#events += 1;
    return {
      schema_version: "1.0",
      event_id: `evt_${this.#events}`,
      run_id: run,
      task_id: task,
      source_type: "sdk_instrumented",
      source_name: "e2e",
      event_type: kind,
      occurred_at: at,
      observed_at: at,
      sequence: this.#events,
      ...fields,
    };
  }

  async send(events: unknown[]): Promise<void> {
    for (let i = 0; i < events.length; i += 500) {
      await this.call("POST", "/v1/events", { events: events.slice(i, i + 500) });
    }
  }

  /** Another key of the same workspace, for example `admin,read`. */
  makeKey(scopes: string): string {
    const made = this.cli("keys", "create", "wk_e2e", "--scopes", scopes);
    return (JSON.parse(made) as { api_key: string }).api_key;
  }

  revokeKeys(): void {
    for (const { key_id } of JSON.parse(this.cli("keys", "list")) as { key_id: number }[]) {
      this.cli("keys", "revoke", String(key_id));
    }
  }

  /** Let runs look as if their last event had been received some days ago. */
  age(days: number, ...runs: string[]): void {
    const db = new DatabaseSync(`${this.folder}/eta.db`);
    const at = new Date(Date.now() - days * 86_400_000).toISOString();
    const change = db.prepare("UPDATE runs SET updated_at = ? WHERE run_id = ?");
    for (const run of runs) change.run(at.replace("T", " ").replace("Z", "000"), run);
    db.close();
  }
}

/** The server of one test, and a page that must not break any rule of the content policy. */
export const test = base.extend<{ server: Server; dashboard: Page }>({
  // eslint-disable-next-line no-empty-pattern -- Playwright reads the names from this pattern.
  server: async ({}, use) => {
    const server = new Server();
    await server.prepare();
    await use(server);
    await server.dispose();
  },
  dashboard: async ({ page, server }, use) => {
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(error.message));
    page.on("console", (message) => {
      // Failed requests are expected in tests that take the server away.
      if (message.type() === "error" && !message.text().startsWith("Failed to load resource")) {
        problems.push(message.text());
      }
    });
    await open(page, server);
    await use(page);
    expect(problems).toEqual([]);
  },
});

/** Enter the key, as a user does. */
export async function open(
  page: Page,
  server: Server,
  path = "/dashboard/",
  key = server.key,
): Promise<void> {
  await page.goto(server.url + path);
  await page.getByLabel("API key of your workspace").fill(key);
  await page.getByRole("button", { name: "Open workspace" }).click();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

export { expect };
