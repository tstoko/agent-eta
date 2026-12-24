import type { CanonicalEvent } from "../core/events.ts";
import { applyEvents, type TaskRecord } from "../core/tasks.ts";
import type { MetaValues, QueueEntry, Store, Write } from "./store.ts";

const VERSION = 1;
const HISTORY = ["events", "tasks", "queue", "conversations"] as const;

/** Queue rows are numbered, so that events leave in the order in which they were stored. */
type QueueRow = QueueEntry & { position?: number; taskId: string };

const result = <T>(request: IDBRequest<T>): Promise<T> =>
  new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

const finished = (transaction: IDBTransaction): Promise<void> =>
  new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onabort = () => reject(transaction.error);
    transaction.onerror = () => reject(transaction.error);
  });

export class IndexedDbStore implements Store {
  readonly #factory: IDBFactory;
  readonly #name: string;
  #opening: Promise<IDBDatabase> | null = null;

  constructor(factory: IDBFactory = indexedDB, name = "agent-eta") {
    this.#factory = factory;
    this.#name = name;
  }

  #open(): Promise<IDBDatabase> {
    this.#opening ??= new Promise<IDBDatabase>((resolve, reject) => {
      const request = this.#factory.open(this.#name, VERSION);
      request.onupgradeneeded = () => {
        const db = request.result;
        db.createObjectStore("events", { keyPath: "event_id" }).createIndex("task", "task_id");
        const tasks = db.createObjectStore("tasks", { keyPath: "taskId" });
        tasks.createIndex("status", "status");
        const queue = db.createObjectStore("queue", { keyPath: "position", autoIncrement: true });
        queue.createIndex("event", "eventId", { unique: true });
        queue.createIndex("state", "state");
        queue.createIndex("task", "taskId");
        db.createObjectStore("conversations");
        db.createObjectStore("meta");
      };
      request.onsuccess = () => {
        const db = request.result;
        // A newer version of the extension wants to upgrade, or the browser closed the database.
        const forget = (): void => {
          this.#opening = null;
        };
        db.onversionchange = () => {
          db.close();
          forget();
        };
        db.onclose = forget;
        resolve(db);
      };
      request.onerror = () => {
        this.#opening = null;
        reject(request.error);
      };
    });
    return this.#opening;
  }

  async #run<T>(
    stores: readonly string[],
    mode: IDBTransactionMode,
    work: (store: (name: string) => IDBObjectStore) => Promise<T>,
  ): Promise<T> {
    const transaction = (await this.#open()).transaction([...stores], mode);
    const done = finished(transaction);
    try {
      const value = await work((name) => transaction.objectStore(name));
      await done;
      return value;
    } catch (error) {
      done.catch(() => undefined);
      try {
        transaction.abort();
      } catch {
        // Already over.
      }
      throw error;
    }
  }

  write(taskId: string, { events, patch }: Write, queueLimit: number): Promise<TaskRecord | null> {
    return this.#run(["events", "tasks", "queue", "meta"], "readwrite", async (store) => {
      const previous = (await result<TaskRecord | undefined>(store("tasks").get(taskId))) ?? null;
      const fresh: CanonicalEvent[] = [];
      for (const event of events) {
        if (event.task_id !== taskId) throw new Error("event of another task");
        const known = await result(store("events").count(event.event_id));
        const isNext = event.sequence > (previous?.lastSequence ?? -1);
        if (known === 0 && isNext && (previous === null || previous.status === "running")) {
          fresh.push(event);
        }
      }
      const reduced = applyEvents(previous, fresh);
      if (reduced === null) return null;
      const record = { ...reduced, ...patch };
      store("tasks").put(record);
      for (const event of fresh) store("events").add(event);
      if (record.sync && fresh.length > 0) {
        const size = await result(store("queue").count());
        if (size + fresh.length <= queueLimit) {
          for (const event of fresh) {
            const row: QueueRow = {
              eventId: event.event_id,
              taskId,
              state: "waiting",
              reason: null,
            };
            store("queue").add(row);
          }
        } else {
          // The rest of the task would be a torso on the server, so it is no longer sent.
          store("tasks").put({ ...record, sync: false });
          const lost = (await result<number | undefined>(store("meta").get("queueOverflow"))) ?? 0;
          store("meta").put(lost + fresh.length, "queueOverflow");
        }
      }
      return record;
    });
  }

  async task(taskId: string): Promise<TaskRecord | null> {
    return this.#run(
      ["tasks"],
      "readonly",
      async (store) => (await result<TaskRecord | undefined>(store("tasks").get(taskId))) ?? null,
    );
  }

  tasks(): Promise<TaskRecord[]> {
    return this.#run(["tasks"], "readonly", (store) => result(store("tasks").getAll()));
  }

  openTasks(): Promise<TaskRecord[]> {
    return this.#run(["tasks"], "readonly", (store) =>
      result(store("tasks").index("status").getAll("running")),
    );
  }

  async events(): Promise<CanonicalEvent[]> {
    const events = await this.#run(["events"], "readonly", (store) =>
      result<CanonicalEvent[]>(store("events").getAll()),
    );
    return events.sort(
      (a, b) =>
        a.occurred_at.localeCompare(b.occurred_at) ||
        a.sequence - b.sequence ||
        a.event_id.localeCompare(b.event_id),
    );
  }

  deleteTask(taskId: string): Promise<void> {
    return this.#run(["events", "tasks", "queue"], "readwrite", async (store) => {
      for (const name of ["events", "queue"]) {
        const keys = await result(store(name).index("task").getAllKeys(taskId));
        for (const key of keys) store(name).delete(key);
      }
      store("tasks").delete(taskId);
    });
  }

  deleteHistory(): Promise<void> {
    return this.#run([...HISTORY, "meta"], "readwrite", async (store) => {
      for (const name of HISTORY) store(name).clear();
      // A new salt cuts the last link between old and new conversations.
      store("meta").delete("salt");
      store("meta").delete("queueOverflow");
    });
  }

  runOf(conversation: string): Promise<string | null> {
    return this.#run(
      ["conversations"],
      "readonly",
      async (store) =>
        (await result<string | undefined>(store("conversations").get(conversation))) ?? null,
    );
  }

  linkRun(conversation: string, runId: string): Promise<void> {
    return this.#run(["conversations"], "readwrite", async (store) => {
      store("conversations").put(runId, conversation);
    });
  }

  waiting(limit: number): Promise<CanonicalEvent[]> {
    return this.#run(["queue", "events"], "readonly", async (store) => {
      const rows = await result<QueueRow[]>(store("queue").index("state").getAll("waiting", limit));
      const events = await Promise.all(
        rows.map((row) => result<CanonicalEvent | undefined>(store("events").get(row.eventId))),
      );
      return events.filter((event) => event !== undefined);
    });
  }

  settle(delivered: readonly string[], rejected: ReadonlyMap<string, string>): Promise<void> {
    return this.#run(["queue"], "readwrite", async (store) => {
      const queue = store("queue");
      for (const eventId of delivered) {
        const key = await result(queue.index("event").getKey(eventId));
        if (key !== undefined) queue.delete(key);
      }
      for (const [eventId, reason] of rejected) {
        const row = await result<QueueRow | undefined>(queue.index("event").get(eventId));
        if (row) queue.put({ ...row, state: "rejected", reason });
      }
    });
  }

  queueCounts(): Promise<{ waiting: number; rejected: number }> {
    return this.#run(["queue"], "readonly", async (store) => {
      const state = store("queue").index("state");
      const [waiting, rejected] = await Promise.all([
        result(state.count("waiting")),
        result(state.count("rejected")),
      ]);
      return { waiting, rejected };
    });
  }

  clearQueue(): Promise<void> {
    return this.#run(["queue", "tasks", "meta"], "readwrite", async (store) => {
      store("queue").clear();
      store("meta").delete("queueOverflow");
      // Tasks that were only partly sent must not continue if sync is turned on again.
      const open = await result<TaskRecord[]>(store("tasks").index("status").getAll("running"));
      for (const record of open) if (record.sync) store("tasks").put({ ...record, sync: false });
    });
  }

  getMeta<K extends keyof MetaValues>(key: K): Promise<MetaValues[K] | null> {
    return this.#run(
      ["meta"],
      "readonly",
      async (store) => (await result<MetaValues[K] | undefined>(store("meta").get(key))) ?? null,
    );
  }

  setMeta<K extends keyof MetaValues>(key: K, value: MetaValues[K] | null): Promise<void> {
    return this.#run(["meta"], "readwrite", async (store) => {
      if (value === null) store("meta").delete(key);
      else store("meta").put(value, key);
    });
  }
}
