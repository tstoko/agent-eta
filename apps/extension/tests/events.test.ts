import { describe, expect, test } from "vitest";
import { sanitizeEvent } from "../src/core/events.ts";
import { cleanModelLabel } from "../src/core/modelLabel.ts";
import { rawEvent } from "./support.ts";

describe("sanitizeEvent", () => {
  test("keeps a valid event unchanged", () => {
    expect(sanitizeEvent(rawEvent())).toEqual(rawEvent());
  });

  test("drops every field that is not listed", () => {
    const leaky = {
      ...rawEvent(),
      prompt: "SECRET",
      url: "https://chatgpt.com/c/SECRET",
      attributes: { ...rawEvent().attributes, title: "SECRET", content: "SECRET", input_bytes: 5 },
    };
    expect(sanitizeEvent(leaky)).toEqual(rawEvent());
  });

  test("known fields cannot carry free text either", () => {
    const event = sanitizeEvent({
      ...rawEvent(),
      model_id: "Merger with Contoso 2",
      provider: "SECRET",
      task_category: "SECRET",
      workflow_id: "SECRET",
      attributes: {
        ...rawEvent().attributes,
        end_reason: "SECRET",
        start_basis: "SECRET",
        conversation_turn: "SECRET",
        page_visible_seconds: "SECRET",
      },
    });
    expect(event).not.toBeNull();
    expect(event?.model_id).toBeNull();
    expect(JSON.stringify(event)).not.toMatch(/SECRET|Contoso/);
  });

  test.each([
    ["an id that is not one of ours", { task_id: "task_SECRET" }],
    ["a site identifier as run", { run_id: "6720f0c1-1111-4111-8111-111111111111" }],
    ["an unknown event type", { event_type: "run_completed" }],
    ["a status that contradicts the type", { event_type: "task_progress", status: "completed" }],
    ["an unknown source", { source_name: "browser-extension/other" }],
    ["a broken time", { occurred_at: "yesterday" }],
    ["a missing sequence", { sequence: null }],
    [
      "a version with text",
      { attributes: { ...rawEvent().attributes, adapter_version: "1 SECRET" } },
    ],
  ])("rejects %s", (_name, change) => {
    expect(sanitizeEvent({ ...rawEvent(), ...change })).toBeNull();
  });
});

describe("cleanModelLabel", () => {
  test.each([
    "ChatGPT 5.2 Thinking",
    "GPT-4o",
    "o3-mini",
    "Claude Opus 5.6",
    "Sonnet 5.6",
    "5 Pro",
  ])("keeps %s", (label) => expect(cleanModelLabel(label)).toBe(label));

  test.each([
    ["the product alone", "ChatGPT"],
    ["a mode alone", "Auto"],
    ["a custom GPT name", "Contract Reviewer 2"],
    ["nothing", "  "],
    ["a long text", "Claude ".repeat(20)],
  ])("does not take %s for a model", (_name, label) => expect(cleanModelLabel(label)).toBeNull());

  test("normalises white space", () => expect(cleanModelLabel(" Opus\n 5.6 ")).toBe("Opus 5.6"));
});
