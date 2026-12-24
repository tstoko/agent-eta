import type { SiteProfile } from "./types.ts";

const CONVERSATION = /^(?:\/g\/[^/]+)?\/c\/([^/]+)\/?$/;

/** Written from public knowledge of the page and synthetic fixtures; not checked on the live site. */
export const chatgpt: SiteProfile = {
  id: "chatgpt",
  label: "ChatGPT",
  origin: "https://chatgpt.com",
  adapterVersion: "0.1.0",
  verifiedOnLiveSite: false,
  capabilities: ["run_start", "run_finish", "model_identity"],
  signals: {
    composer: [
      { id: "id", selector: "#prompt-textarea" },
      { id: "role", selector: 'form [role="textbox"]' },
      { id: "structure", selector: 'form textarea, form [contenteditable="true"]' },
    ],
    send_control: [
      { id: "testid", selector: '[data-testid="send-button"]' },
      { id: "aria", selector: 'button[aria-label^="Send" i]' },
    ],
    stop_control: [
      { id: "testid", selector: '[data-testid="stop-button"]' },
      {
        id: "aria",
        // Not every "Stop …": dictation and screen sharing have such buttons as well.
        selector:
          'button:is([aria-label="Stop" i], [aria-label="Stop streaming" i], [aria-label="Stop generating" i], [aria-label="Stop response" i], [aria-label="Stop answering" i])',
      },
    ],
    streaming: [
      { id: "class", selector: ".result-streaming" },
      { id: "aria", selector: '[data-message-author-role="assistant"][aria-busy="true"]' },
    ],
    request_turn: [
      { id: "data", selector: '[data-message-author-role="user"]' },
      { id: "structure", selector: '[data-testid^="conversation-turn-"][data-turn="user"]' },
    ],
    answer_turn: [
      { id: "data", selector: '[data-message-author-role="assistant"]' },
      { id: "structure", selector: '[data-testid^="conversation-turn-"][data-turn="assistant"]' },
    ],
    finished_controls: [
      { id: "testid", selector: '[data-testid="copy-turn-action-button"]' },
      {
        id: "aria",
        selector: 'button[aria-label="Good response" i], button[aria-label="Bad response" i]',
      },
    ],
    error: [
      { id: "testid", selector: '[data-testid="regenerate-thread-error-button"]' },
      { id: "role", selector: 'main [role="alert"]' },
    ],
    regenerate_control: [
      { id: "testid", selector: '[data-testid*="regenerate"]' },
      {
        id: "aria",
        selector: 'button[aria-label^="Regenerate" i], button[aria-label^="Try again" i]',
      },
    ],
    model: [
      { id: "testid", selector: '[data-testid="model-switcher-dropdown-button"]' },
      { id: "aria", selector: 'button[aria-label^="Model selector" i]' },
    ],
  },
  isChatPage: (path) => path === "/" || path.startsWith("/c/") || path.startsWith("/g/"),
  conversationKey(path) {
    const key = CONVERSATION.exec(path)?.[1] ?? null;
    // Placeholder that the page replaces once the conversation has its real identifier.
    return key?.startsWith("WEB:") || key?.startsWith("WEB%3A") ? null : key;
  },
  turnPosition(turn) {
    const box = turn.closest('[data-testid^="conversation-turn-"]');
    const position = /^conversation-turn-(\d{1,6})$/.exec(box?.getAttribute("data-testid") ?? "");
    return position ? Number(position[1]) : null;
  },
};
