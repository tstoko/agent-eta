// Draws the pictures of the README: a banner, a card for links on other sites, and cut-outs of the
// real screenshots in docs/images. Needs `make web-setup` and Playwright's Chromium.
//
//   make front-page
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const images = join(dirname(fileURLToPath(import.meta.url)), "../../docs/images");
const out = join(images, "readme");

// The dashboard's colours (apps/dashboard/src/styles.css).
const themes = {
  light: {
    plane: "#f6f7f7",
    ink: "#1a2023",
    muted: "#5b666d",
    line: "#dfe3e5",
    accent: "#0b6b61",
    wash: "#b5dad5",
  },
  dark: {
    plane: "#111516",
    ink: "#e9edef",
    muted: "#a2adb4",
    line: "#333b3f",
    accent: "#6fd0c2",
    wash: "#1f4540",
  },
};

const embedded = (path) =>
  `data:image/png;base64,${readFileSync(join(images, path)).toString("base64")}`;

/** The way the product draws time: what has passed, now, and the likely range of the finish.
 *  To scale: a minute is 6%, so the range from 3 to 6 minutes starts 18% after now. */
const card = (c, width, height, scale) => `
  <style>
    * { box-sizing: border-box; margin: 0 }
    body { width: ${width}px; height: ${height}px; background: ${c.plane}; color: ${c.ink};
      font-family: -apple-system, system-ui, sans-serif; -webkit-font-smoothing: antialiased }
    main { zoom: ${scale}; height: ${height / scale}px; padding: 0 72px; display: flex;
      flex-direction: column; justify-content: center }
    h1 { font-size: 76px; line-height: 1; letter-spacing: -.035em; font-weight: 700 }
    p { font-size: 27px; line-height: 1.3; color: ${c.muted}; margin-top: 16px }
    .time { position: relative; height: 30px; margin-top: 52px }
    .time > * { position: absolute }
    .track { inset: 14px 0 auto; height: 2px; background: ${c.line} }
    .passed { left: 0; width: 44%; top: 7px; height: 16px; border-radius: 8px 0 0 8px; background: ${c.accent} }
    .range { left: 62%; width: 18%; top: 0; height: 30px; border-radius: 8px; background: ${c.wash};
      border: 2px solid ${c.accent} }
    .middle { left: 69%; width: 4px; top: 0; height: 30px; background: ${c.accent} }
    .now { left: 44%; width: 3px; top: -9px; height: 48px; background: ${c.ink} }
    .words { position: relative; height: 26px; margin-top: 16px; font-size: 20px; color: ${c.muted} }
    .words span { position: absolute; white-space: nowrap }
    .words b { color: ${c.ink}; font-weight: 600 }
  </style>
  <main>
    <h1>Agent ETA</h1>
    <p>See how long your AI agents still need.</p>
    <div class="time"><i class="track"></i><i class="passed"></i><i class="range"></i><i class="middle"></i><i class="now"></i></div>
    <div class="words"><span style="left:0">started</span><span style="left:44%;transform:translateX(-50%)">now</span>
      <span style="left:62%"><b>3–6 min left</b></span></div>
  </main>`;

/** A part of a screenshot; the numbers are its pixels. */
const cut = (path, { x = 0, y = 0, width, height }) => ({
  width,
  height,
  html: `<style>body { margin: 0; width: ${width}px; height: ${height}px;
    background: url(${embedded(path)}) -${x}px -${y}px no-repeat }</style>`,
});

const browser = await chromium.launch({ channel: "chromium" });
async function draw(name, { html, width, height }, deviceScaleFactor = 1) {
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor });
  await page.setContent(html);
  await page.screenshot({ path: join(out, `${name}.png`) });
  await page.close();
}

const pill = { y: 0, width: 696, height: 696 };
for (const [theme, colours] of Object.entries(themes)) {
  await draw(
    `banner-${theme}`,
    { html: card(colours, 1200, 380, 1), width: 1200, height: 380 },
    2,
  );
  await draw(
    `dashboard-${theme}`,
    cut(`dashboard/demo-running-${theme}.png`, { width: 1280, height: 1106 }),
  );
}
await draw("pill-light", cut("mac/busy.png", pill));
await draw("pill-dark", cut("mac/busy.png", { ...pill, x: 696 }));
// GitHub's size for the picture that other sites show next to a link.
await draw("social", { html: card(themes.dark, 1280, 640, 1.15), width: 1280, height: 640 });
await browser.close();
