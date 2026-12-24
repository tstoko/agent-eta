/** Chromium with the unpacked extension; the two sites are served by this process. */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:https";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  test as base,
  chromium,
  expect,
  type BrowserContext,
  type CDPSession,
  type Page,
} from "@playwright/test";
import type { FakeSite } from "../fixtures/fakeSite.js";
import { GRANTED } from "./globalSetup.ts";

export { expect };

declare global {
  interface Window {
    page: { fake: FakeSite; answerMs: number };
  }
}

const HTML =
  '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Synthetic chat page</title>' +
  '<link rel="stylesheet" href="/page.css"><script type="module" src="/boot.js"></script></head><body></body></html>';
const FILES: Readonly<Record<string, string>> = {
  "/boot.js": "text/javascript",
  "/fakeSite.js": "text/javascript",
  "/page.css": "text/css",
};

interface Sites {
  port: number;
  requests: string[];
}

export class Extension {
  constructor(
    readonly context: BrowserContext,
    readonly id: string,
  ) {}

  /** The popup, opened as a page. */
  async popup(tab?: "Sites" | "History" | "Settings"): Promise<Page> {
    const page = await this.context.newPage();
    await page.setViewportSize({ width: 392, height: 600 });
    await page.goto(`chrome-extension://${this.id}/popup.html`);
    if (tab) await page.getByRole("tab", { name: tab }).click();
    return page;
  }

  async open(url: string): Promise<Chat> {
    const page = await this.context.newPage();
    const chat = new Chat(page, await this.context.newCDPSession(page));
    await page.goto(url);
    await page.locator("#fake-main-button").waitFor();
    // Lets the content script look at the idle page first.
    await page.waitForTimeout(1_500);
    return chat;
  }
}

interface DomNode {
  localName: string;
  nodeName: string;
  nodeValue: string;
  backendNodeId: number;
  attributes?: string[];
  children?: DomNode[];
  shadowRoots?: DomNode[];
}

export interface Panel {
  shown: boolean;
  headline: string;
  elapsed: string;
  text: string;
  className: string;
}

/** A chat page and the panel on it. The panel's shadow root is closed, so it is read over CDP. */
export class Chat {
  constructor(
    readonly page: Page,
    private readonly cdp: CDPSession,
  ) {}

  async #find(match: (node: DomNode, attributes: Map<string, string>) => boolean) {
    const { root } = (await this.cdp.send("DOM.getDocument", { depth: -1, pierce: true })) as {
      root: DomNode;
    };
    const search = (node: DomNode, inside: boolean): DomNode | null => {
      const list = node.attributes ?? [];
      const attributes = new Map<string, string>();
      for (let i = 0; i < list.length; i += 2) attributes.set(list[i] ?? "", list[i + 1] ?? "");
      if (inside && match(node, attributes)) return node;
      const within = inside || node.localName === "agent-eta-panel";
      for (const child of [...(node.shadowRoots ?? []), ...(node.children ?? [])]) {
        const found = search(child, within);
        if (found) return found;
      }
      return null;
    };
    return search(root, false);
  }

  async panel(): Promise<Panel> {
    const text = (node: DomNode | null): string =>
      node === null
        ? ""
        : node.nodeName === "#text"
          ? node.nodeValue
          : (node.children ?? []).map(text).join(node.localName === "div" ? "\n" : "");
    const byClass = (name: string) =>
      this.#find((_, attributes) => attributes.get("class")?.split(" ").includes(name) ?? false);
    const panel = await byClass("panel");
    const attributes = panel?.attributes ?? [];
    return {
      shown: panel !== null && !attributes.includes("hidden"),
      className: attributes[attributes.indexOf("class") + 1] ?? "",
      headline: text(await this.#find((node) => node.localName === "h2")),
      elapsed: text(await byClass("time")),
      text: `${text(await byClass("lines"))}\n${text(await byClass("notes"))}`,
    };
  }

  async headline(): Promise<string> {
    const { shown, headline } = await this.panel();
    return shown ? headline : "";
  }

  async pressPanelButton(label: RegExp): Promise<void> {
    const button = await this.#find(
      (node, attributes) =>
        node.localName === "button" && label.test(attributes.get("aria-label") ?? ""),
    );
    if (!button) throw new Error(`no panel button ${label}`);
    const { model } = await this.cdp.send("DOM.getBoxModel", {
      backendNodeId: button.backendNodeId,
    });
    const [x1 = 0, y1 = 0, , , x2 = 0, y2 = 0] = model.content;
    await this.page.mouse.click((x1 + x2) / 2, (y1 + y2) / 2);
  }

  /** Sends a message; with `ms`, waits until the answer was recognised as finished. */
  async send(ms = 0): Promise<void> {
    await this.page.evaluate((value) => (window.page.answerMs = value), ms);
    await this.page.locator("#fake-main-button").click();
    if (ms === 0) return;
    // The previous result stays on the panel until the new response is recognised.
    await expect.poll(async () => (await this.panel()).elapsed).toMatch(/elapsed$/);
    await expect.poll(() => this.headline(), { timeout: ms + 15_000 }).toMatch(/^Finished in/);
  }
}

export const test = base.extend<
  { build: string; colors: "light" | "dark"; extension: Extension },
  { sites: Sites }
>({
  build: [GRANTED, { option: true }],
  colors: ["light", { option: true }],
  sites: [
    // eslint-disable-next-line no-empty-pattern
    async ({}, use) => {
      const folder = mkdtempSync(join(tmpdir(), "agent-eta-tls-"));
      const [key, cert] = [join(folder, "key.pem"), join(folder, "cert.pem")];
      const subject = ["-subj", "/CN=synthetic.test", "-days", "2"];
      execFileSync(
        "openssl",
        ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, ...subject],
        { stdio: "pipe" },
      );
      const requests: string[] = [];
      const server = createServer(
        { key: readFileSync(key), cert: readFileSync(cert) },
        (request, response) => {
          const { pathname } = new URL(request.url ?? "/", "https://x");
          requests.push(`${request.method} ${request.headers.host}${pathname}`);
          const type = FILES[pathname];
          response.writeHead(200, {
            "Content-Type": type ?? "text/html",
            // As strict as the real sites or stricter: the panel must not depend on the page.
            "Content-Security-Policy":
              "default-src 'none'; script-src 'self'; style-src 'self'; base-uri 'none'",
          });
          response.end(
            type ? readFileSync(new URL(`../fixtures${pathname}`, import.meta.url)) : HTML,
          );
        },
      );
      await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
      await use({ port: (server.address() as AddressInfo).port, requests });
      server.closeAllConnections();
      server.close();
      rmSync(folder, { recursive: true });
    },
    { scope: "worker" },
  ],
  extension: async ({ build, colors, sites }, use) => {
    const profile = mkdtempSync(join(tmpdir(), "agent-eta-profile-"));
    const here = `127.0.0.1:${sites.port}`;
    const context = await chromium.launchPersistentContext(profile, {
      channel: "chromium",
      headless: true,
      colorScheme: colors,
      ignoreHTTPSErrors: true,
      args: [
        `--disable-extensions-except=${build}`,
        `--load-extension=${build}`,
        // Only in this browser: the two sites are this process, and nothing else can be reached.
        `--host-resolver-rules=MAP chatgpt.com ${here}, MAP claude.ai ${here}, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost`,
      ],
    });
    const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"));
    await use(new Extension(context, new URL(worker.url()).host));
    await context.close();
    rmSync(profile, { recursive: true, force: true });
  },
});
