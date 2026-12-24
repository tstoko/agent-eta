// @ts-check
/**
 * SYNTHETIC fixtures. Hand-written approximations of how ChatGPT and Claude mark up a conversation,
 * not recordings of the live sites. They contain planted secrets that must never be captured.
 * Used in jsdom and, served over HTTP, in Chromium.
 */

/** Text that must never leave the page. */
export const SECRETS = [
  "SECRET-PROMPT-7f3a",
  "SECRET-ANSWER-91bc",
  "SECRET-TITLE-44de",
  "secret.person@example.com",
  "SECRET-ERROR-08aa",
  "3f0c9a52-7d1e-4c55-9b1f-0a1b2c3d4e5f",
];
const [PROMPT, ANSWER, TITLE, EMAIL, ERROR, MESSAGE_ID] =
  /** @type {[string, string, string, string, string, string]} */ (SECRETS);

/** @typedef {{ streaming: boolean, finished: boolean, chunks: number, error: boolean }} Answer */
/** @typedef {{ answer: Answer | null }} Turn */
/**
 * @typedef {object} FakeOptions
 * @property {"chatgpt" | "claude"} site
 * @property {string[]} [drop] signals the page no longer offers
 * @property {string} [model] text of the model control
 * @property {boolean} [plain] neutral text instead of planted secrets, for pictures
 */

export class FakeSite {
  /** @param {Document} document @param {FakeOptions} options */
  constructor(document, options) {
    this.document = document;
    this.site = options.site;
    this.drop = new Set(options.drop ?? []);
    this.model =
      options.model ?? (options.site === "chatgpt" ? "ChatGPT 5.2 Thinking" : "Opus 5.6");
    this.text = options.plain
      ? {
          prompt: "Synthetic request",
          answer: "Synthetic answer",
          title: "Synthetic chat",
          email: "Account",
        }
      : { prompt: PROMPT, answer: ANSWER, title: TITLE, email: EMAIL };
    /** @type {Turn[]} */
    this.turns = [];
    this.generating = false;
    this.busyMenu = false;
    this.render();
  }

  /** Whole conversations, for opening an existing one. @param {number} count */
  load(count) {
    this.turns = Array.from({ length: count }, () => ({
      answer: { streaming: false, finished: true, chunks: 2, error: false },
    }));
    this.generating = false;
    this.render();
  }
  submit() {
    this.turns.push({ answer: null });
    this.generating = true;
    this.render();
  }
  regenerate() {
    const turn = this.turns.at(-1);
    if (turn) turn.answer = null;
    this.generating = true;
    this.render();
  }
  stream() {
    const turn = this.turns.at(-1);
    if (!turn) return;
    turn.answer ??= { streaming: true, finished: false, chunks: 0, error: false };
    turn.answer.chunks += 1;
    const body = this.document.querySelector("[data-fake-answer-body]");
    if (body) body.append(this.element("p", {}, `${this.text.answer} chunk`));
    else this.render();
  }
  finish() {
    const turn = this.turns.at(-1);
    if (turn) {
      turn.answer ??= { streaming: false, finished: true, chunks: 1, error: false };
      turn.answer.streaming = false;
      turn.answer.finished = true;
    }
    this.generating = false;
    this.render();
  }
  fail() {
    const turn = this.turns.at(-1);
    if (turn) turn.answer = { streaming: false, finished: false, chunks: 1, error: true };
    this.generating = false;
    this.render();
  }

  /** Replaces every node, as a framework may do at any time. */
  render() {
    const { document } = this;
    const page = this.element("div", { id: "fake-page" });
    page.append(this.sidebar(), this.site === "chatgpt" ? this.chatgpt() : this.claude());
    document.body.replaceChildren(page);
  }

  /** @param {string} tag @param {Record<string, string>} attributes @param {...(string | Node)} children */
  element(tag, attributes, ...children) {
    const node = this.document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...children);
    return node;
  }

  sidebar() {
    return this.element(
      "nav",
      { "aria-label": "Chat history" },
      this.element(
        "a",
        { href: "/other", "aria-label": `Open ${this.text.title}`, title: this.text.title },
        this.text.title,
      ),
      this.element(
        "button",
        { "data-testid": `profile-${this.text.email}`, "aria-label": this.text.email },
        this.text.email,
      ),
    );
  }

  composer() {
    const chatgpt = this.site === "chatgpt";
    const send = chatgpt ? "Send prompt" : "Send message";
    const stop = chatgpt ? "Stop streaming" : "Stop response";
    const box = this.element(
      "div",
      {
        contenteditable: "true",
        tabindex: "0",
        ...(this.drop.has("composer")
          ? {}
          : {
              role: "textbox",
              "aria-label": chatgpt ? "Chat with ChatGPT" : "Write your prompt to Claude",
              ...(chatgpt ? { id: "prompt-textarea" } : { "data-testid": "chat-input" }),
            }),
      },
      `${this.text.prompt} draft`,
    );
    const label = this.generating ? stop : send;
    const testid = this.generating ? "stop-button" : "send-button";
    const dropped = this.drop.has(this.generating ? "stop_control" : "send_control");
    const button = this.element(
      "button",
      dropped ? { type: "button" } : { type: "button", "data-testid": testid, "aria-label": label },
      this.generating ? "■" : "↑",
    );
    button.id = "fake-main-button";
    const wrapper = this.drop.has("composer") ? "div" : chatgpt ? "form" : "fieldset";
    return this.element(wrapper, {}, box, button);
  }

  modelControl() {
    if (this.drop.has("model")) return "";
    return this.site === "chatgpt"
      ? this.element(
          "button",
          { type: "button", "data-testid": "model-switcher-dropdown-button" },
          this.model,
        )
      : this.element(
          "button",
          { type: "button", "data-testid": "model-selector-dropdown" },
          this.model,
        );
  }

  chatgpt() {
    const main = this.element("main", {}, this.element("header", {}, this.modelControl()));
    this.turns.forEach(({ answer }, index) => {
      const last = index === this.turns.length - 1;
      main.append(this.turn(index * 2 + 1, "user", this.element("div", {}, this.text.prompt)));
      if (!answer) return;
      const body = this.element("div", answer.streaming ? { class: "result-streaming" } : {});
      if (this.drop.has("streaming")) body.removeAttribute("class");
      if (last) body.setAttribute("data-fake-answer-body", "");
      for (let i = 0; i < answer.chunks; i += 1)
        body.append(this.element("p", {}, this.text.answer));
      const turn = this.turn(index * 2 + 2, "assistant", body);
      if (answer.finished && !this.drop.has("finished_controls")) {
        turn.append(
          this.element("button", {
            "data-testid": "copy-turn-action-button",
            "aria-label": "Copy",
          }),
          this.element("button", { "aria-label": "Good response" }),
          this.element("button", {
            "data-testid": "regenerate-turn-button",
            "aria-label": "Regenerate",
          }),
        );
      }
      if (answer.error) turn.append(this.element("div", { role: "alert" }, ERROR));
      main.append(turn);
    });
    main.append(this.composer());
    return main;
  }

  /** @param {number} position @param {string} role @param {Node} body */
  turn(position, role, body) {
    const drop = this.drop.has("turns");
    return this.element(
      "article",
      drop ? {} : { "data-testid": `conversation-turn-${position}`, "data-turn": role },
      this.element(
        "div",
        drop ? {} : { "data-message-author-role": role, "data-message-id": MESSAGE_ID },
        body,
      ),
    );
  }

  claude() {
    const main = this.element("main", {});
    const turns = this.drop.has("turns");
    this.turns.forEach(({ answer }, index) => {
      const last = index === this.turns.length - 1;
      main.append(
        this.element("div", turns ? {} : { "data-testid": "user-message" }, this.text.prompt),
      );
      if (!answer) return;
      const streaming = answer.streaming && !this.drop.has("streaming");
      const body = this.element("div", { class: turns ? "" : "font-claude-response" });
      if (last) body.setAttribute("data-fake-answer-body", "");
      for (let i = 0; i < answer.chunks; i += 1)
        body.append(this.element("p", {}, this.text.answer));
      const bare = turns || (this.drop.has("finished_controls") && !answer.streaming);
      const box = this.element("div", bare ? {} : { "data-is-streaming": String(streaming) }, body);
      if (answer.error) {
        box.removeAttribute("data-is-streaming");
        box.append(this.element("div", { "data-testid": "message-error", role: "alert" }, ERROR));
      }
      main.append(box);
      if (answer.finished && !this.drop.has("finished_controls")) {
        main.append(
          this.element(
            "div",
            { role: "group", "aria-label": "Message actions" },
            this.element("button", { "data-testid": "action-bar-copy", "aria-label": "Copy" }),
            this.element("button", { "data-testid": "action-bar-retry", "aria-label": "Retry" }),
          ),
        );
      }
    });
    const composer = this.composer();
    composer.append(this.modelControl());
    main.append(composer);
    return main;
  }
}
