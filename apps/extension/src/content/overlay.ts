/**
 * The panel on the page. It lives in a closed shadow root, so neither the page's styles nor its
 * scripts reach it. It is the only thing the extension adds to a page.
 */
import type { PanelView } from "../core/panel.ts";
import type { PanelCorner } from "../storage/settings.ts";
import { place, type Box } from "./placement.ts";

const HOST = "agent-eta-panel";

const STYLE = `
:host { all: initial; }
.panel {
  --ink: #1d2327; --muted: #586069; --paper: #ffffff; --line: #d5dade; --accent: #0b6b61;
  --warn: #8a4b00; --hover: #eef1f3;
  position: fixed; z-index: 2147483000; box-sizing: border-box; width: 292px;
  max-width: calc(100vw - 24px); padding: 10px 12px 11px; color: var(--ink);
  background: var(--paper); border: 1px solid var(--line); border-radius: 10px;
  box-shadow: 0 2px 10px rgb(0 0 0 / 14%);
  font: 13px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; text-align: start;
}
@media (prefers-color-scheme: dark) {
  .panel {
    --ink: #eceff1; --muted: #a9b2ba; --paper: #1f2427; --line: #434b51; --accent: #6fd0c2;
    --warn: #f0b36a; --hover: #2f363b; box-shadow: 0 2px 12px rgb(0 0 0 / 50%);
  }
}
.panel[hidden] { display: none; }
.bottom-right, .top-right { right: 16px; }
.bottom-left { left: 16px; }
.aside { visibility: hidden; }
header { display: flex; align-items: center; gap: 8px; min-height: 24px; }
.dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--accent); }
.tone-quiet .dot, .tone-warning .dot { background: var(--warn); }
.tone-unknown .dot { background: transparent; border: 2px solid var(--muted); box-sizing: border-box; }
.time { flex: 1; color: var(--muted); font-variant-numeric: tabular-nums; }
h2 { margin: 4px 0 0; font-size: 15px; line-height: 1.35; font-weight: 600; }
.tone-warning h2 { color: var(--warn); }
p { margin: 2px 0 0; }
.notes { margin-top: 8px; padding-top: 7px; border-top: 1px solid var(--line); }
.notes p { color: var(--muted); font-size: 11.5px; }
button {
  flex: none; display: grid; place-items: center; width: 24px; height: 24px; margin: 0; padding: 0;
  color: var(--muted); background: none; border: 0; border-radius: 5px; font: inherit; cursor: pointer;
}
button:hover { color: var(--ink); background: var(--hover); }
button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }
.collapsed { width: auto; max-width: min(340px, calc(100vw - 24px)); padding: 5px 8px 5px 12px; }
.collapsed h2, .collapsed .lines, .collapsed .notes { display: none; }
.collapsed .short { display: inline; }
.collapsed [aria-expanded] svg { transform: rotate(180deg); }
.short { display: none; flex: 1; min-width: 0; font-weight: 600; }
.collapsed .time { flex: none; }
.said { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (prefers-reduced-motion: no-preference) {
  .tone-measuring .dot, .tone-estimate .dot { animation: pulse 2s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: 0.35; } }
}
`;

export interface OverlayEvents {
  onDismiss: () => void;
  /** Folded or unfolded: it may need another place. */
  onResize: () => void;
}

export class Overlay {
  readonly #document: Document;
  readonly #host: HTMLElement;
  readonly #panel: HTMLElement;
  readonly #parts: Record<"time" | "short" | "headline" | "lines" | "notes" | "said", HTMLElement>;
  #collapsed = false;

  constructor(document: Document, events: OverlayEvents) {
    this.#document = document;
    // Left behind by an earlier version of the extension that was replaced while the page was open.
    for (const old of document.querySelectorAll(HOST)) old.remove();
    const make = (tag: string, className = ""): HTMLElement => {
      const element = document.createElement(tag);
      if (className) element.className = className;
      return element;
    };
    this.#host = make(HOST);
    const root = this.#host.attachShadow({ mode: "closed" });
    // A constructed sheet is not subject to the page's content security policy.
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(STYLE);
    root.adoptedStyleSheets = [sheet];

    this.#panel = make("section", "panel");
    this.#panel.setAttribute("aria-label", "Agent ETA");
    this.#panel.hidden = true;
    const header = make("header");
    const dot = make("span", "dot");
    dot.setAttribute("aria-hidden", "true");
    this.#parts = {
      time: make("span", "time"),
      short: make("span", "short"),
      headline: make("h2"),
      lines: make("div", "lines"),
      notes: make("div", "notes"),
      said: make("div", "said"),
    };
    this.#parts.said.setAttribute("role", "status");
    const fold = this.#button("Collapse Agent ETA", "M3 5l4 4 4-4");
    fold.setAttribute("aria-expanded", "true");
    fold.addEventListener("click", () => {
      this.#collapsed = !this.#collapsed;
      fold.setAttribute("aria-expanded", String(!this.#collapsed));
      fold.setAttribute("aria-label", this.#collapsed ? "Expand Agent ETA" : "Collapse Agent ETA");
      this.#panel.classList.toggle("collapsed", this.#collapsed);
      events.onResize();
    });
    const close = this.#button(
      "Hide Agent ETA until the next response",
      "M3.5 3.5l7 7M10.5 3.5l-7 7",
    );
    close.addEventListener("click", () => events.onDismiss());
    header.append(dot, this.#parts.short, this.#parts.time, fold, close);
    const { headline, lines, notes, said } = this.#parts;
    this.#panel.append(header, headline, lines, notes, said);
    root.append(this.#panel);
    // Keys used in the panel must not trigger shortcuts of the page.
    for (const type of ["keydown", "keyup", "keypress"]) {
      this.#panel.addEventListener(type, (event) => event.stopPropagation());
    }
  }

  #button(label: string, path: string): HTMLButtonElement {
    const button = this.#document.createElement("button");
    button.type = "button";
    button.setAttribute("aria-label", label);
    button.title = label;
    const svg = this.#document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 14 14");
    svg.setAttribute("aria-hidden", "true");
    const line = this.#document.createElementNS("http://www.w3.org/2000/svg", "path");
    line.setAttribute("d", path);
    svg.append(line);
    button.append(svg);
    return button;
  }

  /** `composer`: the message box, which the panel must leave free. */
  show(view: PanelView | null, corner: PanelCorner, composer: Box | null): void {
    if (view === null) {
      this.#panel.hidden = true;
      this.#parts.said.textContent = "";
      return;
    }
    // Pages replace their content; the panel sits next to it, but may still be removed.
    if (!this.#host.isConnected) this.#document.documentElement.append(this.#host);
    const collapsed = this.#collapsed ? " collapsed" : "";
    setClass(this.#panel, `panel ${corner} tone-${view.tone}${collapsed}`);
    this.#panel.hidden = false;
    const { time, short, headline, lines, notes, said } = this.#parts;
    setText(time, view.elapsed === null ? "" : `${view.elapsed} elapsed`);
    setText(short, view.headline);
    setText(headline, view.headline);
    setParagraphs(lines, view.lines);
    setParagraphs(notes, view.notes);
    setText(said, view.announcement);
    this.#position(corner, composer);
  }

  #position(corner: PanelCorner, composer: Box | null): void {
    const { innerWidth: width, innerHeight: height } = this.#document.defaultView ?? window;
    const top = place(corner, this.#panel.getBoundingClientRect(), { width, height }, composer);
    // Better no panel than one on the send button. It returns as soon as there is room.
    this.#panel.classList.toggle("aside", top === null);
    if (top !== null) this.#panel.style.top = `${Math.round(top)}px`;
  }

  remove(): void {
    this.#host.remove();
  }
}

function setClass(element: HTMLElement, value: string): void {
  if (element.className !== value) element.className = value;
}

function setText(element: HTMLElement, value: string): void {
  if (element.textContent !== value) element.textContent = value;
}

function setParagraphs(box: HTMLElement, texts: readonly string[]): void {
  while (box.childElementCount > texts.length) box.lastElementChild?.remove();
  texts.forEach((text, index) => {
    let line = box.children[index] as HTMLElement | undefined;
    if (!line) {
      line = box.ownerDocument.createElement("p");
      box.append(line);
    }
    setText(line, text);
  });
}
