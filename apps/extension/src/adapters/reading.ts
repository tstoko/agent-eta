/** Turns a page into a `PageReading`. Looks at controls and structure, never at message text. */
import { cleanModelLabel } from "../core/modelLabel.ts";
import { SIGNAL_NAMES, type PageLook, type SignalName, type SiteProfile } from "./types.ts";

/** An open menu may mark the whole page as `aria-hidden`, so only the element's own mark counts. */
export function isShown(element: Element): boolean {
  if (element.closest("[hidden]") || element.getAttribute("aria-hidden") === "true") return false;
  return typeof element.checkVisibility === "function" ? element.checkVisibility() : true;
}

/** Elements of the first strategy that finds any. Strategies are never mixed when counting. */
export function findAll(root: ParentNode, site: SiteProfile, signal: SignalName): Element[] {
  for (const { selector } of site.signals[signal]) {
    const found = [...root.querySelectorAll(selector)];
    if (found.length > 0) return found;
  }
  return [];
}

const isAfter = (reference: Node, node: Node): boolean =>
  (reference.compareDocumentPosition(node) & reference.DOCUMENT_POSITION_FOLLOWING) !== 0;

/** Text of the model control only. A name that is not a known model is dropped. */
function readModelLabel(root: ParentNode, site: SiteProfile): string | null {
  for (const control of findAll(root, site, "model")) {
    if (!isShown(control)) continue;
    const spoken = /(?:current model is|^model:)\s*(.+)$/i.exec(
      control.getAttribute("aria-label") ?? "",
    )?.[1];
    const label = cleanModelLabel(spoken ?? "") ?? cleanModelLabel(control.textContent ?? "");
    if (label !== null) return label;
  }
  return null;
}

export interface Turns {
  lastRequest: Element | null;
  lastAnswer: Element | null;
}

export function readPage(
  root: ParentNode,
  site: SiteProfile,
  conversation: string | null,
): PageLook & { turns: Turns; composer: Element | null } {
  const found = Object.fromEntries(
    SIGNAL_NAMES.map((name) => [
      name,
      site.signals[name]
        .filter(({ selector }) => root.querySelector(selector) !== null)
        .map(({ id }) => id),
    ]),
  ) as PageLook["found"];

  const composer = findAll(root, site, "composer")[0] ?? null;
  const requests = findAll(root, site, "request_turn");
  const answers = findAll(root, site, "answer_turn");
  const lastRequest = requests.at(-1) ?? null;
  const lastAnswer = answers.at(-1) ?? null;
  const answered =
    lastAnswer !== null && (lastRequest === null || isAfter(lastRequest, lastAnswer));

  // Any strategy counts here: a finish needs this evidence and no sign of progress.
  const finishMarker =
    answered &&
    site.signals.finished_controls.some(({ selector }) =>
      [...root.querySelectorAll(selector)].some(
        (control) => (control === lastAnswer || isAfter(lastAnswer, control)) && isShown(control),
      ),
    );
  const inProgress = (["stop_control", "streaming"] as const).some((name) =>
    site.signals[name].some(({ selector }) => [...root.querySelectorAll(selector)].some(isShown)),
  );
  const errors = new Set(
    site.signals.error.flatMap(({ selector }) =>
      // Pages keep empty alert containers around.
      [...root.querySelectorAll(selector)].filter((e) => e.childNodes.length > 0 && isShown(e)),
    ),
  ).size;

  const position = lastRequest === null ? 0 : (site.turnPosition?.(lastRequest) ?? null);
  return {
    reading: {
      ready: requests.length > 0 || (composer !== null && conversation === null),
      inProgress,
      finishMarker,
      errors,
      turn: position ?? requests.length,
      answers: answers.length,
      modelLabel: readModelLabel(root, site),
      broken: false,
    },
    found,
    turns: { lastRequest, lastAnswer },
    composer,
  };
}
