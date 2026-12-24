import { JSDOM } from "jsdom";
import { describe, expect, test } from "vitest";
import {
  VOCABULARY,
  captureStructure,
  maskWords,
  type Diagnostics,
} from "../src/adapters/diagnostics.ts";
import { SITES } from "../src/adapters/index.ts";
import { readPage } from "../src/adapters/reading.ts";
import type { SiteId } from "../src/core/events.ts";
import { FakeSite, SECRETS } from "./fixtures/fakeSite.js";

function capture(document: Document, site: SiteId): Diagnostics {
  return captureStructure(document, SITES[site], readPage(document, SITES[site], "key"), {
    health: { status: "ok", missing: [] },
    extensionVersion: "0.1.0",
    hasConversation: true,
  });
}

/** Every string in the structure, except the ones this file's code writes itself. */
function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(strings);
  if (typeof value === "object" && value !== null) return Object.values(value).flatMap(strings);
  return [];
}

describe("maskWords", () => {
  test.each([
    ["stop-button", "stop button"],
    ["conversation-turn-12", "conversation turn #"],
    ["composerSubmitButton", "composer submit button"],
    ["Send message to Bob", "send message to ?"],
    ["Acme merger draft", "?"],
    ["Open the plan to fire Bob and Alice tomorrow", "?"],
    ["send me the stop and copy list now please", "?"],
    ["Antwort stoppen", "?"],
    ["", ""],
  ])("%s becomes %s", (value, masked) => expect(maskWords(value)).toBe(masked));
});

describe.each(["chatgpt", "claude"] as const)("capture on a synthetic %s page", (site) => {
  const page = (): { document: Document; fake: FakeSite } => {
    const { document } = new JSDOM("<!doctype html><body></body>").window;
    const fake = new FakeSite(document, { site });
    fake.load(1);
    fake.submit();
    fake.stream();
    return { document, fake };
  };

  test("contains none of the planted secrets", () => {
    const { document, fake } = page();
    const running = JSON.stringify(capture(document, site));
    fake.fail();
    const failed = JSON.stringify(capture(document, site));
    for (const secret of SECRETS) {
      for (const part of [
        secret,
        ...secret.split(/[-@.]/).filter((p) => /\d|secret|person|example/i.test(p)),
      ]) {
        expect(running.toLowerCase()).not.toContain(part.toLowerCase());
        expect(failed.toLowerCase()).not.toContain(part.toLowerCase());
      }
    }
  });

  test("still shows what detection depends on", () => {
    const text = JSON.stringify(capture(page().document, site));
    expect(text).toContain('"testid":"stop button"');
    expect(text).toContain('"label":"stop ');
    expect(text).toContain("request_turn:");
    expect(text).toContain("composer:");
    expect(capture(page().document, site).reading.in_progress).toBe(true);
  });

  test("other conversations and people are not visited", () => {
    const text = JSON.stringify(capture(page().document, site));
    expect(text).not.toContain("profile");
    expect(text).not.toContain("history");
  });
});

test("whatever a page contains, only listed words come out", () => {
  const { document } = new JSDOM("<!doctype html><body><main></main></body>").window;
  const main = document.querySelector("main") as Element;
  // Deterministic noise in every place an attribute, tag, class or text can carry it.
  let seed = 7;
  const noise = (): string => {
    seed = (seed * 48271) % 2147483647;
    return `zq${seed.toString(36)}`;
  };
  const names = [
    ...["role", "data-testid", "aria-label", "data-state", "aria-busy", "data-turn", "id", "class"],
    ...["title", "href", "data-message-id", "data-is-streaming", "contenteditable", "alt", "value"],
    ...["data-message-author-role", "aria-live", "hidden", "disabled", "placeholder", "name"],
  ];
  const tags = ["div", "button", "textarea", "a", "x-custom", "section", "input", "nav", "form"];
  for (let i = 0; i < 400; i += 1) {
    const element = document.createElement(tags[i % tags.length] ?? "div");
    for (const name of names) {
      if ((i + name.length) % 3 !== 0) element.setAttribute(name, `${noise()} ${noise()}`);
    }
    element.setAttribute(`data-${noise()}`, noise());
    element.append(noise());
    (i % 5 === 0 ? main : (main.lastElementChild ?? main)).append(element);
  }
  for (const site of ["chatgpt", "claude"] as const) {
    const result = capture(document, site);
    expect(JSON.stringify(result)).not.toContain("zq");
    const allowed = /^(\?|#|[a-z0-9_]+)?( (\?|#|[a-z]+))*$|^[a-z_]+:[a-z]+$/;
    for (const value of strings(result.structure)) expect(value).toMatch(allowed);
  }
});

test("the vocabulary has no names, brands or sensitive words", () => {
  for (const word of ["claude", "chatgpt", "email", "password", "key", "name"]) {
    expect(VOCABULARY.has(word)).toBe(false);
  }
});
