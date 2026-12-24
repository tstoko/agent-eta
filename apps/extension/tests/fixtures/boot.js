// @ts-check
/**
 * SYNTHETIC page for Chromium: makes a `FakeSite` react to the user roughly like a chat page.
 * Query: `turns` = existing turns, `drop` = missing signals, `plain` = neutral text and slower
 * output, for pictures.
 */
import { FakeSite } from "./fakeSite.js";

const query = new URLSearchParams(location.search);
const plain = query.has("plain");
const site = location.hostname === "claude.ai" ? "claude" : "chatgpt";
const fake = new FakeSite(document, { site, drop: query.get("drop")?.split(",") ?? [], plain });
if (query.has("turns")) fake.load(Number(query.get("turns")));

const page = { fake, answerMs: 0 };
Object.assign(window, { page });

function submit() {
  fake.submit();
  if (["/", "/new"].includes(location.pathname)) {
    const id = crypto.randomUUID();
    setTimeout(
      () => history.pushState({}, "", site === "claude" ? `/chat/${id}` : `/c/${id}`),
      150,
    );
  }
  const from = performance.now();
  const timer = setInterval(
    () => {
      if (!fake.generating) clearInterval(timer);
      else if (page.answerMs > 0 && performance.now() - from >= page.answerMs) fake.finish();
      else fake.stream();
    },
    plain ? 900 : 100,
  );
}
document.addEventListener("click", (event) => {
  if (!(event.target instanceof Element) || !event.target.closest("#fake-main-button")) return;
  if (fake.generating) fake.finish();
  else submit();
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || !(event.target instanceof Element)) return;
  if (!event.target.closest("[contenteditable]")) return;
  event.preventDefault();
  submit();
});
