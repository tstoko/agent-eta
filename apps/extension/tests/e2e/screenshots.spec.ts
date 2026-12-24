/** Writes the pictures in `docs/images/extension`. Run with `npm run screenshots`. */
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test, type Chat } from "./browser.ts";
import { RELEASE } from "./globalSetup.ts";

const folder = fileURLToPath(new URL("../../../../docs/images/extension/", import.meta.url));
mkdirSync(folder, { recursive: true });
const VIEW = { width: 860, height: 520 };

const shoot = (chat: Chat, name: string) =>
  chat.page.screenshot({ path: `${folder}${name}.png`, animations: "disabled" });

for (const colors of ["light", "dark"] as const) {
  test.describe(colors, () => {
    test.use({ colors });

    test("panel and popup", async ({ extension }) => {
      const chat = await extension.open("https://chatgpt.com/?plain");
      await chat.page.setViewportSize(VIEW);
      await chat.send();
      await expect.poll(() => chat.headline()).toBe("Not enough comparable data yet");
      await shoot(chat, `panel-no-data-${colors}`);
      await chat.page.locator("#fake-main-button").click();
      await expect.poll(() => chat.headline()).toMatch(/^Stopped/);
      for (let i = 0; i < 6; i += 1) await chat.send(1_800 + (i % 3) * 900);
      await shoot(chat, `panel-finished-${colors}`);
      await chat.send();
      await expect.poll(() => chat.headline()).toMatch(/^Likely/);
      await shoot(chat, `panel-estimate-${colors}`);
      await chat.pressPanelButton(/^Collapse/);
      await shoot(chat, `panel-collapsed-${colors}`);

      const popup = await extension.popup();
      for (const tab of ["Sites", "History", "Settings"]) {
        await popup.getByRole("tab", { name: tab }).click();
        await popup.screenshot({
          path: `${folder}popup-${tab.toLowerCase()}-${colors}.png`,
          fullPage: true,
        });
      }
      await popup.getByRole("button", { name: "Set up…" }).click();
      await popup.screenshot({ path: `${folder}popup-sync-consent-${colors}.png`, fullPage: true });
    });

    test("page not recognised", async ({ extension }) => {
      const chat = await extension.open("https://claude.ai/new?drop=composer&plain");
      await chat.page.setViewportSize(VIEW);
      await expect.poll(() => chat.headline(), { timeout: 20_000 }).toMatch(/not recognised$/);
      await chat.page.locator("[contenteditable]").press("Enter");
      await expect.poll(async () => (await chat.panel()).elapsed).toMatch(/elapsed$/);
      await shoot(chat, `panel-not-recognised-${colors}`);
    });
  });
}

test.describe("first start", () => {
  test.use({ build: RELEASE });
  test("popup", async ({ extension }) => {
    const popup = await extension.popup();
    await popup.getByText("Choose where to measure").waitFor();
    await popup.screenshot({ path: `${folder}popup-first-start.png`, fullPage: true });
  });
});
