import type { LocalExport } from "../../src/messages.ts";
import { SECRETS } from "../fixtures/fakeSite.js";
import { expect, test, type Extension } from "./browser.ts";
import { RELEASE } from "./globalSetup.ts";

const CHAT = {
  chatgpt: "https://chatgpt.com/",
  claude: "https://claude.ai/new",
} as const;
const OLD_CHAT = {
  chatgpt: "https://chatgpt.com/c/3f0c9a52-7d1e-4c55-9b1f-0a1b2c3d4e5f",
  claude: "https://claude.ai/chat/3f0c9a52-7d1e-4c55-9b1f-0a1b2c3d4e5f",
} as const;

/** Everything stored, asked for in the way the popup does. */
async function exported(extension: Extension): Promise<LocalExport> {
  const popup = await extension.popup();
  const file = await popup.evaluate(
    async () =>
      ((await chrome.runtime.sendMessage({ type: "ui/export" })) as { value: LocalExport }).value,
  );
  await popup.close();
  return file;
}
const statuses = async (extension: Extension): Promise<string[]> =>
  (await exported(extension)).tasks.map((task) => task.status);

test.describe("as installed", () => {
  test.use({ build: RELEASE });

  test("nothing is observed before the user allows a site", async ({ extension }) => {
    const chat = await extension.open(CHAT.chatgpt);
    await chat.send();
    await chat.page.waitForTimeout(2_000);
    expect((await chat.panel()).shown).toBe(false);
    expect(await statuses(extension)).toEqual([]);

    const popup = await extension.popup();
    await expect(popup.getByText("Choose where to measure")).toBeVisible();
    await expect(popup.getByRole("button", { name: /^Allow/ })).toHaveCount(2);
    await expect(popup.getByText("not verified on the live site")).toHaveCount(2);
  });
});

for (const site of ["chatgpt", "claude"] as const) {
  test(`${site}: first use has no estimate, and one appears after enough local responses`, async ({
    extension,
    sites,
  }) => {
    const chat = await extension.open(CHAT[site]);
    expect((await chat.panel()).shown).toBe(false);

    await chat.send();
    await expect.poll(() => chat.headline()).toBe("Not enough comparable data yet");
    const first = await chat.panel();
    expect(first.elapsed).toMatch(/^\d+s elapsed$/);
    expect(first.text).toContain("0 responses timed so far");
    expect(first.text).toContain("Browser-observed");
    expect(first.text).toContain("not verified on the live site");
    expect(first.text).not.toMatch(/Likely|Estimated finish/);
    await chat.page.locator("#fake-main-button").click(); // stops it
    await expect.poll(() => chat.headline()).toMatch(/^Stopped after/);

    for (let i = 0; i < 6; i += 1) await chat.send(1_800 + i * 150);

    await chat.send();
    await expect.poll(() => chat.headline()).toMatch(/^Likely .+ remaining$/);
    const panel = await chat.panel();
    expect(panel.text).toMatch(/Based on \d+ comparable responses in 1 conversation/);
    expect(panel.text).toContain("20th to 80th percentile");
    expect(panel.text).toContain("Early estimate (low confidence)");
    expect(panel.text).toMatch(/Estimated finish \d\d:\d\d/);

    // Cloud is off: the pages loaded their own files, and nothing else was requested anywhere.
    const popup = await extension.popup("Settings");
    await expect(popup.getByText("Nothing leaves this device")).toBeVisible();
    expect(sites.requests.every((line) => line.startsWith("GET "))).toBe(true);
  });

  test(`${site}: a page that cannot be read shows a timer and a warning only`, async ({
    extension,
  }) => {
    const chat = await extension.open(`${CHAT[site]}?drop=composer`);
    await expect.poll(() => chat.headline(), { timeout: 20_000 }).toMatch(/page not recognised$/);
    await chat.page.locator("[contenteditable]").press("Enter");
    await expect.poll(async () => (await chat.panel()).elapsed).toMatch(/^\d+s elapsed$/);
    const panel = await chat.panel();
    expect(panel.className).toContain("tone-warning");
    expect(panel.text).toContain("The finish cannot be detected");
    expect(panel.text).toContain("Not found: composer");
    await chat.page.evaluate(() => window.page.fake.finish());
    await chat.page.waitForTimeout(3_000);
    expect(await chat.headline()).toMatch(/page not recognised$/);
    expect(await statuses(extension)).toEqual([]);

    const popup = await extension.popup();
    await expect(popup.getByText("Page not recognised. Not found: composer.")).toBeVisible();
  });

  test(`${site}: reloading while a response runs keeps the task`, async ({ extension }) => {
    const chat = await extension.open(`${OLD_CHAT[site]}?turns=1`);
    await chat.send();
    await expect.poll(() => chat.headline()).toBe("Not enough comparable data yet");
    await chat.page.waitForTimeout(2_000);
    await chat.page.reload();
    await chat.page.evaluate(() => window.page.fake.submit()); // the page restores the running answer
    await expect.poll(() => chat.headline()).toBe("Not enough comparable data yet");
    await chat.page.waitForTimeout(6_000);
    await chat.page.evaluate(() => window.page.fake.finish());
    await expect.poll(() => chat.headline()).toMatch(/^Finished in \d+s$/);
    const { tasks, events } = await exported(extension);
    expect(tasks).toHaveLength(1);
    expect(events.at(-1)?.event_type).toBe("task_completed");
    expect((tasks[0]?.endedAt ?? 0) - (tasks[0]?.startedAt ?? 0)).toBeGreaterThan(7_900);
  });

  test(`${site}: closing the tab never counts as a finish`, async ({ extension }) => {
    const chat = await extension.open(`${OLD_CHAT[site]}?turns=1`);
    await chat.send();
    await expect.poll(() => chat.headline()).toBe("Not enough comparable data yet");
    await chat.page.close();
    await expect
      .poll(async () => (await exported(extension)).tasks.map((t) => [t.status, t.detached]))
      .toEqual([["running", "page_closed"]]);
    const again = await extension.open(`${OLD_CHAT[site]}?turns=2`);
    await expect.poll(() => again.headline(), { timeout: 20_000 }).toBe("Finish time not verified");
    expect(await statuses(extension)).toEqual(["unknown"]);
  });

  test(`${site}: nothing readable is stored, exported or captured`, async ({ extension }) => {
    const chat = await extension.open(`${OLD_CHAT[site]}?turns=2`);
    await chat.send(1_500);
    await chat.send();
    const popup = await extension.popup("Settings");
    await popup
      .getByRole("button", { name: /^Capture/ })
      .first()
      .waitFor();
    const label = site === "chatgpt" ? "Capture ChatGPT page" : "Capture Claude page";
    await popup.getByRole("button", { name: label }).click();
    const structure = await popup.getByLabel("Captured structure").inputValue();
    expect(structure).toContain('"testid": "stop button"');
    const stored = await popup.evaluate(async () => {
      const databases = await indexedDB.databases();
      const rows: unknown[] = [await chrome.storage.local.get(null)];
      for (const { name } of databases) {
        const db = await new Promise<IDBDatabase>((resolve) => {
          const request = indexedDB.open(name ?? "");
          request.onsuccess = () => resolve(request.result);
        });
        for (const store of db.objectStoreNames) {
          const source = db.transaction(store).objectStore(store);
          for (const request of [source.getAll(), source.getAllKeys()]) {
            rows.push(
              await new Promise((resolve) => (request.onsuccess = () => resolve(request.result))),
            );
          }
        }
        db.close();
      }
      return JSON.stringify(rows);
    });
    expect(stored).toContain("task_started");
    const all = [stored, structure, JSON.stringify(await exported(extension))].join("\n");
    for (const secret of SECRETS) expect(all).not.toContain(secret);
    expect(all).not.toMatch(/https:\/\/(chatgpt\.com|claude\.ai)\/./);
  });
}

test("two tabs are timed independently", async ({ extension }) => {
  const one = await extension.open(CHAT.chatgpt);
  const two = await extension.open(CHAT.claude);
  await two.send();
  await one.page.bringToFront();
  await one.send(3_000);
  expect((await statuses(extension)).sort()).toEqual(["completed", "running"]);
  const { tasks } = await exported(extension);
  expect(new Set(tasks.map((task) => task.runId)).size).toBe(2);
});

test("the worker can be stopped at any time", async ({ extension }) => {
  const chat = await extension.open(CHAT.chatgpt);
  await chat.send();
  await expect.poll(() => chat.headline()).toBe("Not enough comparable data yet");
  const browser = extension.context.browser();
  const cdp = browser
    ? await browser.newBrowserCDPSession()
    : await extension.context.newCDPSession(chat.page);
  const { targetInfos } = await cdp.send("Target.getTargets");
  const worker = targetInfos.find((target) => target.type === "service_worker");
  expect(worker).toBeDefined();
  await cdp.send("Target.closeTarget", { targetId: worker?.targetId ?? "" });
  await chat.page.waitForTimeout(1_000);
  await chat.page.evaluate(() => window.page.fake.finish());
  await expect.poll(() => chat.headline()).toMatch(/^Finished in/);
  await expect.poll(() => statuses(extension)).toEqual(["completed"]);
});

test("turning a site off and on again works in an open page", async ({ extension }) => {
  const chat = await extension.open(CHAT.chatgpt);
  const [worker] = extension.context.serviceWorkers();
  // What the worker does when the permission is withdrawn and given again.
  await worker?.evaluate(async () => {
    for (const { id = 0 } of await chrome.tabs.query({ url: "https://chatgpt.com/*" })) {
      await chrome.tabs.sendMessage(id, { type: "stop", site: "chatgpt" }).catch(() => null);
    }
  });
  await chat.send();
  await chat.page.waitForTimeout(2_500);
  expect((await chat.panel()).shown).toBe(false);
  await chat.page.locator("#fake-main-button").click();
  await worker?.evaluate(async () => {
    for (const { id = 0 } of await chrome.tabs.query({ url: "https://chatgpt.com/*" })) {
      await chrome.scripting.executeScript({ target: { tabId: id }, files: ["content.js"] });
    }
  });
  await chat.page.waitForTimeout(1_500);
  await chat.send(1_500);
  expect(await statuses(extension)).toEqual(["completed"]);
});

test("in a narrow window the panel leaves the message box free", async ({ extension }) => {
  const chat = await extension.open(`${OLD_CHAT.claude}?turns=1`);
  await chat.page.setViewportSize({ width: 520, height: 560 });
  await chat.send(1_500);
  await chat.send();
  await expect.poll(async () => (await chat.panel()).elapsed).toMatch(/elapsed$/);
  // Playwright refuses to click if anything lies on top of the button.
  await chat.page.locator("#fake-main-button").click({ timeout: 5_000 });
  await expect.poll(() => chat.headline()).toMatch(/^Stopped/);
});

test("the panel can be collapsed, hidden and reached with the keyboard", async ({ extension }) => {
  const chat = await extension.open(CHAT.claude);
  await chat.send();
  await expect.poll(async () => (await chat.panel()).shown).toBe(true);
  await chat.pressPanelButton(/^Collapse/);
  expect((await chat.panel()).className).toContain("collapsed");

  // From the message box, Tab leads through the page's own controls into the panel.
  await chat.page.locator("[contenteditable]").focus();
  const focused = () => chat.page.evaluate(() => document.activeElement?.localName);
  for (let i = 0; i < 8 && (await focused()) !== "agent-eta-panel"; i += 1) {
    await chat.page.keyboard.press("Tab");
  }
  expect(await focused()).toBe("agent-eta-panel");
  await chat.page.keyboard.press("Tab");
  await chat.page.keyboard.press("Enter");
  await expect.poll(async () => (await chat.panel()).shown).toBe(false);
  expect(await chat.page.evaluate(() => window.page.fake.generating)).toBe(true);

  await chat.page.locator("#fake-main-button").click();
  await chat.page.waitForTimeout(3_000);
  expect((await chat.panel()).shown).toBe(false);
  await chat.send();
  await expect.poll(async () => (await chat.panel()).shown).toBe(true);
});

test("a page cannot see the panel's content or talk to the extension", async ({ extension }) => {
  const chat = await extension.open(CHAT.chatgpt);
  await chat.send();
  await expect.poll(async () => (await chat.panel()).shown).toBe(true);
  const seen = await chat.page.evaluate(() => ({
    shadow: document.querySelector("agent-eta-panel")?.shadowRoot ?? null,
    text: document.querySelector("agent-eta-panel")?.textContent,
    messaging: typeof (window as { chrome?: { runtime?: unknown } }).chrome?.runtime,
  }));
  expect(seen).toEqual({ shadow: null, text: "", messaging: "undefined" });
});

test("history, settings and deletion in the popup", async ({ extension }) => {
  const chat = await extension.open(CHAT.chatgpt);
  await chat.send(2_000);
  await chat.send(2_000);
  const popup = await extension.popup("History");
  await expect(popup.getByText(/^Finished in \d+s$/)).toHaveCount(2);
  await expect(popup.getByText(/ChatGPT 5\.2 Thinking/).first()).toBeVisible();
  await popup
    .getByRole("button", { name: /^Delete ChatGPT response/ })
    .first()
    .click();
  await expect(popup.getByText(/^Finished in \d+s$/)).toHaveCount(1);

  await popup.getByRole("tab", { name: "Settings" }).click();
  await popup.getByLabel("Show on ChatGPT").uncheck();
  await expect.poll(async () => (await chat.panel()).shown).toBe(false);
  await popup.getByLabel("Show on ChatGPT").check();

  const download = popup.waitForEvent("download");
  await popup.getByRole("button", { name: "Export as JSON" }).click();
  expect((await download).suggestedFilename()).toMatch(/^agent-eta-\d{4}-\d\d-\d\d\.json$/);

  await popup.getByRole("button", { name: "Delete all…" }).click();
  await popup.getByRole("button", { name: "Delete all responses" }).click();
  await popup.getByRole("tab", { name: "History" }).click();
  await expect(popup.getByText("No responses yet")).toBeVisible();
  expect(await exported(extension)).toMatchObject({ events: [], tasks: [] });
});

test("sync asks for consent and refuses other servers", async ({ extension }) => {
  const popup = await extension.popup("Settings");
  await popup.getByRole("button", { name: "Set up…" }).click();
  await expect(popup.getByText("Never sent:")).toBeVisible();
  const turnOn = popup.getByRole("button", { name: "Turn on" });
  await expect(turnOn).toBeDisabled();
  await popup.getByLabel("Server address").fill("https://example.org");
  await popup.getByLabel(/^I agree/).check();
  await expect(turnOn).toBeDisabled();
  await expect(popup.getByText(/can only send to a server on this computer/)).toBeVisible();
});
