/** Not a test: time from sending an event until the page shows it. `npm run measure -w @agent-eta/dashboard` */
import { expect, open, test } from "./server.ts";

const EVENTS = 40;

test("from an event to the page", async ({ page, server }) => {
  await open(page, server);
  await expect(page.getByRole("status").getByText("Live")).toBeVisible();
  await page.evaluate(() => {
    const seen: Record<string, number> = {};
    Object.assign(window, { seen });
    new MutationObserver(() => {
      // The next frame: what is measured is on the screen.
      requestAnimationFrame(() => {
        for (const link of document.querySelectorAll("tbody th a")) {
          seen[link.textContent ?? ""] ??= Date.now();
        }
      });
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  });
  const delays: number[] = [];
  for (let i = 0; i < EVENTS; i += 1) {
    const name = `step-${i}`;
    const event = server.event("task_started", `r${i}`, `t${i}`, 0, { task_category: name });
    const sent = Date.now();
    await server.send([event]);
    await expect(page.getByRole("link", { name, exact: true })).toBeVisible();
    await page.waitForTimeout(700);
    const shown = await page.evaluate(
      (key) => (window as unknown as { seen: Record<string, number> }).seen[key],
      name,
    );
    delays.push((shown ?? Infinity) - sent);
  }
  delays.sort((a, b) => a - b);
  const at = (share: number): number => delays[Math.ceil(share * delays.length) - 1] ?? NaN;
  console.log(
    `event sent to shown on the page, ${EVENTS} events, SQLite: ` +
      `median ${at(0.5)} ms, P95 ${at(0.95)} ms, max ${at(1)} ms`,
  );
});
