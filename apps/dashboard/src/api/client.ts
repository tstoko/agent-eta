/** Requests to the server this page came from. The key is only ever sent as a header. */

export type Params = Record<string, string | number | boolean | null | undefined>;

export type ApiProblem =
  "unauthorized" | "refused" | "busy" | "not_found" | "unreachable" | "server";

export class ApiError extends Error {
  readonly problem: ApiProblem;
  readonly status: number;
  constructor(problem: ApiProblem, message: string, status = 0) {
    super(message);
    this.name = "ApiError";
    this.problem = problem;
    this.status = status;
  }
}

function problemOf(status: number): ApiProblem {
  if (status === 401) return "unauthorized";
  if (status === 403) return "refused";
  if (status === 429) return "busy";
  return status === 404 ? "not_found" : "server";
}

async function failure(response: Response): Promise<ApiError> {
  let message = `The server answered with status ${response.status}`;
  try {
    const { detail } = (await response.json()) as { detail?: unknown };
    if (typeof detail === "string") message = detail;
  } catch {
    // Not JSON, for example from a proxy.
  }
  return new ApiError(problemOf(response.status), message, response.status);
}

export function query(params: Params): string {
  const set = Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== "");
  return set.length === 0
    ? ""
    : `?${new URLSearchParams(set.map(([k, v]) => [k, String(v)])).toString()}`;
}

export const segment = encodeURIComponent;

export class Api {
  readonly #key: string | null;
  readonly #onUnauthorized: () => void;

  constructor(key: string | null, onUnauthorized: () => void = () => {}) {
    this.#key = key;
    this.#onUnauthorized = onUnauthorized;
  }

  /** The server no longer accepts the key. */
  rejectKey(): void {
    this.#onUnauthorized();
  }

  async request(
    path: string,
    init: {
      method?: string;
      body?: unknown;
      headers?: Record<string, string>;
      signal?: AbortSignal;
    },
  ): Promise<Response> {
    const headers = new Headers(init.headers);
    if (this.#key !== null) headers.set("Authorization", `Bearer ${this.#key}`);
    if (init.body !== undefined) headers.set("Content-Type", "application/json");
    let response: Response;
    try {
      response = await fetch(path, {
        method: init.method ?? "GET",
        headers,
        body: init.body === undefined ? null : JSON.stringify(init.body),
        signal: init.signal ?? null,
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
      });
    } catch (cause) {
      if (init.signal?.aborted) throw cause;
      throw new ApiError("unreachable", "The server could not be reached");
    }
    if (response.ok) return response;
    const error = await failure(response);
    if (error.problem === "unauthorized") this.rejectKey();
    throw error;
  }

  async get<T>(path: string, params: Params = {}, signal?: AbortSignal): Promise<T> {
    const response = await this.request(path + query(params), signal ? { signal } : {});
    return (await response.json()) as T;
  }

  async post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
    const response = await this.request(path, {
      method: "POST",
      body,
      ...(signal ? { signal } : {}),
    });
    return (await response.json()) as T;
  }

  async put<T>(path: string, body: unknown): Promise<T> {
    return (await (await this.request(path, { method: "PUT", body })).json()) as T;
  }

  async delete<T>(path: string): Promise<T> {
    return (await (await this.request(path, { method: "DELETE" })).json()) as T;
  }
}
