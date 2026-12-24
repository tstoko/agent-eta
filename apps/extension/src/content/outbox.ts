/**
 * Delivers messages to the background worker one after the other. The worker may be asleep or just
 * starting, so a failed message is repeated; repeating is harmless because events have stable ids.
 */
const RETRY_MS = [500, 2_000, 5_000, 15_000, 60_000];
const LIMIT = 500;

export class Outbox<Message> {
  readonly #send: (message: Message) => Promise<void>;
  readonly #queue: Message[] = [];
  #running: Promise<void> | null = null;

  constructor(send: (message: Message) => Promise<void>) {
    this.#send = send;
  }

  get size(): number {
    return this.#queue.length;
  }

  push(message: Message): void {
    this.#queue.push(message);
    if (this.#queue.length > LIMIT) this.#queue.shift();
    this.#running ??= this.#run().finally(() => {
      this.#running = null;
    });
  }

  /** Resolves when everything pushed so far was delivered or given up. */
  async settled(): Promise<void> {
    while (this.#running) await this.#running;
  }

  /** The page is about to disappear: hand over everything at once, without waiting. */
  hurry(): void {
    for (const message of this.#queue.splice(0)) this.#send(message).catch(() => undefined);
  }

  async #run(): Promise<void> {
    let failures = 0;
    for (let head = this.#queue[0]; head !== undefined; head = this.#queue[0]) {
      try {
        await this.#send(head);
        failures = 0;
      } catch {
        const delay = RETRY_MS[failures];
        failures += 1;
        if (delay !== undefined) {
          await new Promise((resolve) => setTimeout(resolve, delay));
          continue;
        }
        failures = 0;
      }
      if (this.#queue[0] === head) this.#queue.shift();
    }
  }
}
