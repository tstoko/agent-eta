import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { beforeEach, describe, expect, test } from "vitest";
import { MAX_ATTEMPTS, SyncEngine, parseEndpoint } from "../src/background/sync.ts";
import type { CanonicalEvent } from "../src/core/events.ts";
import { IndexedDbStore } from "../src/storage/indexeddb.ts";
import {
  DEFAULT_SETTINGS,
  SYNC_OFF,
  readSettings,
  type Settings,
} from "../src/storage/settings.ts";
import { rawEvent, testId } from "./support.ts";

const KEY = "eta_test-key";
const BASE = "http://127.0.0.1:8123";

type Answer = Response | Error;
let store: IndexedDbStore;
let settings: Settings;
let now: number;
let permitted: boolean;
let calls: { url: string; init: RequestInit; events: CanonicalEvent[] }[];
let answer: (events: CanonicalEvent[]) => Answer;
let engine: SyncEngine;

const receipt = (events: CanonicalEvent[], status = "accepted"): Response =>
  Response.json({ items: events.map(({ event_id }) => ({ event_id, status })) });

beforeEach(() => {
  store = new IndexedDbStore(new IDBFactory());
  settings = structuredClone(DEFAULT_SETTINGS);
  now = 1_000_000;
  permitted = true;
  calls = [];
  answer = (events) => receipt(events);
  engine = new SyncEngine({
    store,
    settings: { get: async () => settings, set: async (next) => void (settings = next) },
    allowedOrigins: [],
    now: () => now,
    hasPermission: async () => permitted,
    fetch: async (url, init = {}) => {
      const { events } = JSON.parse(String(init.body)) as { events: CanonicalEvent[] };
      calls.push({ url: String(url), init, events });
      const reply = answer(events);
      if (reply instanceof Error) throw reply;
      return reply;
    },
  });
});

async function queue(count: number, limit = 1000): Promise<string[]> {
  const ids: string[] = [];
  for (let n = 1; n <= count; n += 1) {
    const event = rawEvent({ event_id: testId("evt", n), task_id: testId("task", n) });
    ids.push(event.event_id);
    await store.write(event.task_id, { events: [event], patch: { sync: true } }, limit);
  }
  return ids;
}
async function turnOn(): Promise<void> {
  await engine.consent(BASE, KEY);
  expect(await engine.activate()).toBe(true);
}

describe("consent", () => {
  test("it is off by default, and nothing is sent", async () => {
    await queue(1);
    await engine.flush();
    expect(calls).toEqual([]);
    expect((await engine.status()).state).toBe("off");
  });

  test("consent without the browser permission sends nothing", async () => {
    permitted = false;
    await engine.consent(BASE, KEY);
    expect(await engine.activate()).toBe(false);
    await queue(1);
    await engine.flush();
    expect(calls).toEqual([]);
    expect((await engine.status()).state).toBe("awaiting_permission");
  });

  test("a withdrawn browser permission stops delivery and says so", async () => {
    await turnOn();
    await queue(1);
    permitted = false;
    await engine.flush();
    expect(calls).toEqual([]);
    expect(await engine.status()).toMatchObject({ problem: "permission_missing", waiting: 1 });
  });

  test("consent to an older text no longer counts", () => {
    const sync = { state: "on", endpoint: BASE, consentAt: 1, consentVersion: 0 };
    expect(readSettings({ sync }).sync).toEqual(SYNC_OFF);
  });

  test("turning it off deletes key, address and queue", async () => {
    await turnOn();
    answer = () => new Error("offline");
    await queue(2);
    await engine.turnOff();
    expect(await engine.status()).toMatchObject({ state: "off", hasApiKey: false, waiting: 0 });
    expect(settings.sync).toEqual(SYNC_OFF);
  });
});

describe("delivery", () => {
  test("events leave in order with stable ids, without cookies and without following redirects", async () => {
    await turnOn();
    const ids = await queue(3);
    await engine.flush();
    expect(calls).toHaveLength(1);
    expect(calls[0]?.url).toBe(`${BASE}/v1/events`);
    expect(calls[0]?.events.map((event) => event.event_id)).toEqual(ids);
    expect(calls[0]?.init).toMatchObject({
      credentials: "omit",
      redirect: "error",
      referrerPolicy: "no-referrer",
      headers: { Authorization: `Bearer ${KEY}` },
    });
    expect(await engine.status()).toMatchObject({ waiting: 0, lastSuccessAt: now });
  });

  test("a lost answer leads to the same ids again, and duplicates count as delivered", async () => {
    await turnOn();
    const ids = await queue(2);
    answer = () => new Error("connection lost");
    await engine.flush();
    expect(await engine.status()).toMatchObject({ waiting: 2, problem: "unreachable" });
    now += 60_000;
    answer = (events) => receipt(events, "duplicate");
    await engine.flush();
    expect(calls[1]?.events.map((event) => event.event_id)).toEqual(ids);
    expect((await engine.status()).waiting).toBe(0);
  });

  test("attempts are spaced out and end after a fixed number", async () => {
    await turnOn();
    await queue(1);
    answer = () => new Response("", { status: 503 });
    await engine.flush();
    await engine.flush();
    expect(calls).toHaveLength(1);
    for (let i = 0; i < 30; i += 1) {
      now += 2 * 3_600_000;
      await engine.flush();
    }
    expect(calls).toHaveLength(MAX_ATTEMPTS);
    expect(await engine.status()).toMatchObject({ stopped: true, waiting: 1 });
    answer = (events) => receipt(events);
    await engine.retry();
    expect(await engine.status()).toMatchObject({ stopped: false, waiting: 0, problem: null });
  });

  test("a refused key stops at once", async () => {
    await turnOn();
    await queue(1);
    answer = () => new Response("", { status: 401 });
    await engine.flush();
    now += 24 * 3_600_000;
    await engine.flush();
    expect(calls).toHaveLength(1);
    expect(await engine.status()).toMatchObject({ problem: "unauthorized", stopped: true });
  });

  test("one bad event is found and set aside, the rest is delivered", async () => {
    await turnOn();
    const ids = await queue(9);
    const bad = ids[4] as string;
    answer = (events) =>
      events.some((event) => event.event_id === bad)
        ? new Response("{}", { status: 422 })
        : receipt(events);
    await engine.flush();
    expect(await engine.status()).toMatchObject({ waiting: 0, rejected: 1, problem: null });
  });

  test("a conflict is visible and not repeated", async () => {
    await turnOn();
    await queue(1);
    answer = (events) => receipt(events, "conflict");
    await engine.flush();
    await engine.flush();
    expect(calls).toHaveLength(1);
    expect(await engine.status()).toMatchObject({ waiting: 0, rejected: 1 });
  });

  test("an answer that is not a receipt does not count as delivery", async () => {
    await turnOn();
    await queue(1);
    answer = () => new Response("<html>login</html>", { status: 200 });
    await engine.flush();
    expect(await engine.status()).toMatchObject({ waiting: 1, problem: "refused" });
  });

  test("a full queue drops whole tasks visibly instead of growing", async () => {
    await turnOn();
    await queue(5, 3);
    expect(await engine.status()).toMatchObject({ waiting: 3, overflow: 2 });
  });

  test("turning it off while a request is running keeps it off", async () => {
    await turnOn();
    await queue(1);
    answer = (events) => {
      settings = { ...settings, sync: SYNC_OFF };
      return receipt(events);
    };
    await engine.flush();
    expect(await store.getMeta("syncProgress")).toBeNull();
  });

  test("the key is not part of the settings that content scripts could read", async () => {
    await turnOn();
    expect(JSON.stringify(settings)).not.toContain(KEY);
    expect(JSON.stringify(await engine.status())).not.toContain(KEY);
  });
});

describe("parseEndpoint", () => {
  test.each([
    ["http://127.0.0.1:8000", "http://127.0.0.1:8000", "http://127.0.0.1/*"],
    ["http://localhost:9/eta/", "http://localhost:9/eta", "http://localhost/*"],
    ["https://eta.example.org", "https://eta.example.org", "https://eta.example.org/*"],
  ])("accepts %s", (input, base, permission) => {
    expect(parseEndpoint(input, ["https://eta.example.org"])).toEqual({ base, permission });
  });

  test.each([
    "nonsense",
    "http://example.org",
    "https://other.example.org",
    "http://127.0.0.1.example.org",
    "http://user:pw@127.0.0.1:8000",
    "http://127.0.0.1:8000/?key=1",
    "javascript:alert(1)",
  ])("refuses %s", (input) => {
    expect(typeof parseEndpoint(input, ["https://eta.example.org"])).toBe("string");
  });
});
