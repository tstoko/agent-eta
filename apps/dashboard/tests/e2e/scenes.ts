/** Workloads reported as events, for tests and pictures. The durations are made up; forecasts are the server's. */
import { sanitizeEvent } from "../../../extension/src/core/events.ts";
import type { EventFields, Server } from "./server.ts";

const spread = (i: number, n: number): number => 0.8 + (0.45 * ((i * 7) % n)) / n;

/** A graph of 32 steps in six stages. Earlier runs are history; one run is in progress. */
export async function release(
  server: Server,
  history = 12,
): Promise<{ workflow: string; run: string }> {
  const workflow = "release-train";
  const stages: [string, string[], number][] = [
    ["plan", ["scope", "risks"], 60],
    ["build", ["api", "worker", "web", "mobile", "docs", "schema", "sdk-python", "sdk-js"], 240],
    [
      "test",
      ["unit", "contract", "browser", "load", "security", "accessibility", "upgrade", "restore"],
      420,
    ],
    ["review", ["backend", "frontend", "copy", "privacy", "legal", "design"], 180],
    ["publish", ["images", "packages", "notes", "site", "status-page"], 90],
    ["after", ["smoke", "monitor", "announce"], 120],
  ];
  const steps = stages.flatMap(([stage, names, seconds], level) =>
    names.map((name, i) => {
      const above = stages[level - 1];
      const needs = above
        ? [above[1][i % above[1].length], above[1][(i * 3 + 1) % above[1].length]].map(
            (n) => `${above[0]}-${n}`,
          )
        : [];
      return { key: `${stage}-${name}`, stage, level, seconds, needs: [...new Set(needs)] };
    }),
  );
  await server.call("PUT", `/v1/workflows/${workflow}/graph`, {
    name: "Release train",
    tasks: steps.map((s) => ({
      key: s.key,
      agent_id: `${s.stage}-agent`,
      task_type: "agent_run",
      task_category: s.stage,
      source_type: "sdk_instrumented",
    })),
    dependencies: steps.flatMap((s) =>
      s.needs.map((upstream) => ({ upstream, downstream: s.key })),
    ),
  });
  const fields = (s: (typeof steps)[number]): EventFields => ({
    workflow_id: workflow,
    task_type: "agent_run",
    task_category: s.stage,
    agent_id: `${s.stage}-agent`,
    provider: "acme",
    model_id: "acme-large-2",
    attributes: { task_key: s.key },
  });
  const events: unknown[] = [];
  for (let r = 0; r < history; r += 1) {
    const run = `past-${r}`;
    let ago = 86_400 - r * 3_000;
    events.push(server.event("run_started", run, `${run}.run`, ago, { workflow_id: workflow }));
    for (const [stage, , seconds] of stages) {
      steps
        .filter((s) => s.stage === stage)
        .forEach((s, i) => {
          const took = seconds * spread(r + i, 12);
          events.push(server.event("task_started", run, `${run}.${s.key}`, ago, fields(s)));
          events.push(
            server.event("task_completed", run, `${run}.${s.key}`, ago - took, fields(s)),
          );
        });
      ago -= seconds * 1.3;
    }
    events.push(
      server.event("run_completed", run, `${run}.run`, ago, {
        workflow_id: workflow,
        status: "completed",
      }),
    );
  }
  const run = "current";
  events.push(server.event("run_started", run, `${run}.run`, 460, { workflow_id: workflow }));
  steps.forEach((s, i) => {
    const id = `${run}.${s.key}`;
    if (s.level === 0) {
      events.push(server.event("task_started", run, id, 455, fields(s)));
      events.push(server.event("task_completed", run, id, 390, fields(s)));
    } else if (s.level === 1) {
      events.push(server.event("task_started", run, id, 385, fields(s)));
      if (s.key === "build-docs") events.push(server.event("task_failed", run, id, 300, fields(s)));
      else if (i % 4 !== 1)
        events.push(server.event("task_completed", run, id, 385 - 240 * spread(i, 12), fields(s)));
    } else if (["test-unit", "test-security"].includes(s.key)) {
      events.push(server.event("task_started", run, id, 60, fields(s)));
    }
  });
  await server.send(events);
  return { workflow, run };
}

let ids = 0;
const uuid = (kind: string): string =>
  `${kind}_00000000-0000-4000-8000-${String((ids += 1)).padStart(12, "0")}`;

export interface Reply {
  run: string;
  task: string;
  report: (
    type: string,
    secondsAgo: number,
    extra?: { status?: string; attributes?: object },
  ) => Promise<void>;
}

/** A response in a chat, reported exactly as the browser extension does: through its own filter. */
export function reply(
  server: Server,
  site: "claude" | "chatgpt" = "claude",
  run = uuid("run"),
): Reply {
  const task = uuid("task");
  let sequence = 0;
  const states: Record<string, string> = {
    task_started: "running",
    task_progress: "running",
    task_completed: "completed",
    task_failed: "failed",
    task_cancelled: "cancelled",
  };
  return {
    run,
    task,
    report: async (type, secondsAgo, extra = {}) => {
      const at = new Date(Date.now() - secondsAgo * 1000).toISOString();
      const event = sanitizeEvent({
        event_id: uuid("evt"),
        run_id: run,
        task_id: task,
        source_name: `browser-extension/${site}`,
        model_id: site === "claude" ? "Opus 5.6" : "GPT-5",
        event_type: type,
        status: extra.status ?? states[type],
        occurred_at: at,
        observed_at: at,
        sequence: (sequence += 1),
        attributes: {
          adapter_version: "0.1.0",
          extension_version: "0.1.0",
          start_basis: "user_gesture",
          conversation_turn: 1,
          ...extra.attributes,
        },
      });
      if (event === null) throw new Error("the extension would not send this event");
      await server.send([event]);
    },
  };
}

const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

/** Finished responses with an estimate stored while each was running, for the calibration page. */
export async function scoredReplies(server: Server, n: number): Promise<void> {
  for (let i = 0; i < 12; i += 1) {
    const past = reply(server);
    await past.report("task_started", 9_000 - i * 60);
    await past.report("task_completed", 9_000 - i * 60 - 3 * spread(i, 12));
  }
  for (let i = 0; i < n; i += 10) {
    const some = Array.from({ length: Math.min(10, n - i) }, () => reply(server));
    await Promise.all(some.map((r) => r.report("task_started", 0)));
    await server.call("POST", "/v1/tasks/forecasts", { task_ids: some.map((r) => r.task) });
    await sleep(2_000);
    for (const r of some) {
      await sleep(100);
      await r.report("task_completed", 0);
    }
  }
}
