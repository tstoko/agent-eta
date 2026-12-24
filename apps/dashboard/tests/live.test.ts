import { afterEach, describe, expect, it, vi } from "vitest";
import { Api, ApiError } from "../src/api/client.ts";
import { Live, SseParser, type LiveState } from "../src/api/live.ts";
import type { ChangesOut } from "../src/api/types.ts";

const change = (seq: number): ChangesOut => ({
  seq,
  as_of: "2026-12-24T14:00:00Z",
  runs: [{ run_id: "r", workflow_id: null, status: "running", event_count: seq }],
  tasks: [],
  workflows: [],
  truncated: false,
});
const frame = (event: string, data: object, id?: number): string =>
  `${id === undefined ? "" : `id: ${id}\n`}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const ready = (seq: number, resumed = false): string =>
  frame("ready", { as_of: "2026-12-24T14:00:00Z", resumed, heartbeat_seconds: 0.04 }, seq);

describe("the parser", () => {
  it("puts messages together however they were cut", () => {
    const text = `: comment\r\nretry: 5\n${frame("ready", { a: "ä" }, 7)}data: one\ndata: two\n\n`;
    for (let size = 1; size < text.length; size += 1) {
      const parser = new SseParser();
      const found = [];
      for (let i = 0; i < text.length; i += size)
        found.push(...parser.push(text.slice(i, i + size)));
      expect(found).toEqual([
        { id: "7", event: "ready", data: '{"a":"ä"}' },
        { id: null, event: "message", data: "one\ntwo" },
      ]);
    }
  });
});

describe("the live connection", () => {
  const encoder = new TextEncoder();
  let live: Live | undefined;
  afterEach(() => live?.stop());

  /** Answers of the server in order; the last one is repeated. */
  function serve(answers: ((request: Request) => Response | Promise<Response>)[]): Request[] {
    const seen: Request[] = [];
    vi.stubGlobal("fetch", (path: string, init: RequestInit) => {
      const request = new Request(`http://server${path}`, init);
      const answer = answers[Math.min(seen.length, answers.length - 1)];
      seen.push(request);
      return Promise.resolve(answer?.(request) ?? new Response(null, { status: 500 }));
    });
    return seen;
  }
  /** A stream that sends this and then ends, or stays open and silent. */
  const stream =
    (text: string, end: boolean) =>
    (request: Request): Response =>
      new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(text));
            if (end) controller.close();
            request.signal.addEventListener("abort", () => {
              if (!end) controller.error(new Error("aborted"));
            });
          },
        }),
      );
  function connect(rejected = vi.fn()): { told: (number | null)[]; states: LiveState[] } {
    const connection = new Live(new Api("secret", rejected), () => {}, {
      firstRetryMs: 1,
      longestRetryMs: 2,
      pollMs: 5,
      pollingMs: 40,
      helloMs: 100,
      hiddenMs: 1,
    });
    live = connection;
    const told: (number | null)[] = [];
    const states: LiveState[] = [];
    connection.listen((c) => told.push(c === null ? null : c.seq));
    connection.watchStatus(() => states.push(connection.status.state));
    connection.follow({ run_id: "r" });
    return { told, states };
  }

  it("goes on after the last message, with the key in a header only", async () => {
    const seen = serve([
      stream(
        ready(4) + frame("change", change(5), 5) + frame("closing", { reason: "server_shutdown" }),
        true,
      ),
      stream(ready(5, true) + frame("change", change(6), 6), false),
    ]);
    const { told, states } = connect();
    await vi.waitFor(() => expect(told).toEqual([null, 5, 6]));
    expect(states).toEqual(["live", "reconnecting", "live"]);
    expect(seen.map((r) => r.headers.get("last-event-id")).slice(0, 2)).toEqual([null, "5"]);
    expect(seen[0]?.headers.get("authorization")).toBe("Bearer secret");
    expect(seen.map((r) => r.url).join()).not.toContain("secret");
  });

  it("notices a connection that has fallen silent", async () => {
    const seen = serve([stream(ready(1), false)]);
    connect();
    await vi.waitFor(() => expect(seen.length).toBeGreaterThan(1));
  });

  it("asks regularly when no stream can be opened, and goes back to a stream", async () => {
    let polls = 0;
    const seen = serve([
      (request) => {
        if (request.url.includes("/v1/stream")) return new Response(null, { status: 503 });
        polls += 1;
        return Response.json(polls === 1 ? { ...change(8), runs: [] } : change(8 + polls));
      },
    ]);
    const { told, states } = connect();
    await vi.waitFor(() => expect(told.slice(0, 2)).toEqual([null, 10]));
    expect(states).toContain("polling");
    const polled = seen.filter((r) => r.url.includes("/v1/changes"));
    expect(polled[1]?.url).toBe("http://server/v1/changes?run_id=r&since=8");
    const before = seen.length;
    await vi.waitFor(() =>
      expect(seen.slice(before).some((r) => r.url.includes("/v1/stream"))).toBe(true),
    );
  });

  it("stops when the key is revoked or refused", async () => {
    for (const answer of [
      stream(ready(1) + frame("closing", { reason: "key_revoked" }), true),
      () => Response.json({ detail: "invalid API key" }, { status: 401 }),
    ]) {
      const seen = serve([answer]);
      const rejected = vi.fn();
      connect(rejected);
      await vi.waitFor(() => expect(rejected).toHaveBeenCalled());
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(seen).toHaveLength(1);
      live?.stop();
    }
  });

  it("gives its connection back while the page is hidden", async () => {
    const seen = serve([stream(ready(3), false), stream(ready(3, true), false)]);
    const { states } = connect();
    await vi.waitFor(() => expect(states).toContain("live"));
    live?.setHidden(true);
    await vi.waitFor(() => expect(states.at(-1)).toBe("paused"));
    expect(seen[0]?.signal.aborted).toBe(true);
    live?.setHidden(false);
    await vi.waitFor(() => expect(states.at(-1)).toBe("live"));
  });
});

it("errors say what the server said, and never the key", async () => {
  vi.stubGlobal("fetch", () =>
    Promise.resolve(Response.json({ detail: "task 'x' not found" }, { status: 404 })),
  );
  const error = await new Api("secret").get("/v1/tasks/x").catch((e: unknown) => e);
  expect(error).toBeInstanceOf(ApiError);
  expect(error).toMatchObject({ problem: "not_found", message: "task 'x' not found" });
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("failed")));
  await expect(new Api("secret").get("/v1/tasks")).rejects.toMatchObject({
    problem: "unreachable",
  });
});
