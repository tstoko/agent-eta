import type { SiteProfile } from "./types.ts";

const CONVERSATION = /^\/chat\/([^/]+)\/?$/;

/** Written from public knowledge of the page and synthetic fixtures; not checked on the live site. */
export const claude: SiteProfile = {
  id: "claude",
  label: "Claude",
  origin: "https://claude.ai",
  adapterVersion: "0.1.0",
  verifiedOnLiveSite: false,
  capabilities: ["run_start", "run_finish", "model_identity"],
  signals: {
    composer: [
      { id: "testid", selector: '[data-testid="chat-input"]' },
      { id: "role", selector: 'fieldset [role="textbox"]' },
      { id: "structure", selector: 'fieldset [contenteditable="true"], fieldset textarea' },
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
    streaming: [{ id: "data", selector: '[data-is-streaming="true"]' }],
    request_turn: [
      { id: "testid", selector: '[data-testid="user-message"]' },
      { id: "class", selector: ".font-user-message" },
    ],
    answer_turn: [
      { id: "data", selector: "[data-is-streaming]" },
      { id: "class", selector: ".font-claude-response, .font-claude-message" },
    ],
    finished_controls: [
      { id: "testid", selector: '[data-testid="action-bar-copy"]' },
      { id: "aria", selector: 'button[aria-label="Retry" i]' },
      { id: "data", selector: '[data-is-streaming="false"]' },
    ],
    error: [
      { id: "testid", selector: '[data-testid="message-error"]' },
      { id: "role", selector: 'main [role="alert"]' },
    ],
    regenerate_control: [
      { id: "testid", selector: '[data-testid="action-bar-retry"]' },
      { id: "aria", selector: 'button[aria-label^="Retry" i]' },
    ],
    model: [
      { id: "testid", selector: '[data-testid="model-selector-dropdown"]' },
      { id: "aria", selector: 'button[aria-label^="Model" i]' },
    ],
  },
  isChatPage: (path) =>
    path === "/" || path === "/new" || path.startsWith("/chat/") || path.startsWith("/project/"),
  conversationKey: (path) => CONVERSATION.exec(path)?.[1] ?? null,
};
