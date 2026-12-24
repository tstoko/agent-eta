/** What every page needs: the server, its changes, its clock, and how to show times. */
import {
  createContext,
  use,
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { ApiError, type Api } from "../api/client.ts";
import type { Live, LiveScope, LiveStatus } from "../api/live.ts";
import type { ChangesOut, SessionOut } from "../api/types.ts";
import type { Zone } from "./time.ts";

/** The server's clock, which all times come from. */
export class ServerClock {
  #ahead = 0;
  learn = (asOf: string): void => {
    const at = Date.parse(asOf);
    if (Number.isFinite(at)) this.#ahead = at - Date.now();
  };
  now = (): number => Date.now() + this.#ahead;
}

export interface Session {
  api: Api;
  live: Live;
  clock: ServerClock;
  info: SessionOut;
  zone: Zone;
}
export const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = use(SessionContext);
  if (session === null) throw new Error("outside of a session");
  return session;
}

export type Scope = SessionOut["scopes"][number];

/** Whether the key may do this. The server decides; this is only for what to offer. */
export function useMay(scope: Scope): boolean {
  return useSession().info.scopes.includes(scope);
}

export function useLiveStatus(): LiveStatus {
  const { live } = useSession();
  return useSyncExternalStore(live.watchStatus, () => live.status);
}

/** Follow a part of the workspace while the calling page is shown. */
export function useFollow(scope: LiveScope | null): void {
  const { live } = useSession();
  const key = scope === null ? null : JSON.stringify(scope);
  useEffect(() => {
    if (key !== null) live.follow(JSON.parse(key) as LiveScope);
  }, [live, key]);
}

/** The server's time, renewed every `ms`. */
export function useNow(ms = 1000): number {
  const { clock } = useSession();
  const [now, setNow] = useState(clock.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(clock.now()), ms);
    return () => clearInterval(timer);
  }, [clock, ms]);
  return now;
}

export interface Resource<T> {
  data: T | undefined;
  /** Of the last attempt. `data` is then what was known before. */
  error: ApiError | undefined;
  /** When `data` was loaded, by the server's clock. */
  loadedAt: number | undefined;
  reload: () => void;
}

/**
 * Loads something and keeps it up to date: after changes that concern it, after an interruption,
 * and every `every` milliseconds if given. The previous data stays until new data is there.
 */
export function useResource<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
  options: { affects?: (change: ChangesOut) => boolean; every?: number | null } = {},
): Resource<T> {
  const { live, clock } = useSession();
  const [state, setState] = useState<{ key: string | null } & Omit<Resource<T>, "reload">>({
    key: null,
    data: undefined,
    error: undefined,
    loadedAt: undefined,
  });
  const latest = useRef({ load, affects: options.affects });
  useEffect(() => {
    latest.current = { load, affects: options.affects };
  });
  const again = useRef<() => void>(() => {});

  useEffect(() => {
    if (key === null) return;
    const stop = new AbortController();
    let busy = false;
    let outdated = false;
    const run = async (): Promise<void> => {
      if (busy) {
        outdated = true; // whatever is on its way may not contain the change yet
        return;
      }
      busy = true;
      do {
        outdated = false;
        try {
          const data = await latest.current.load(stop.signal);
          if (stop.signal.aborted) return;
          setState({ key, data, error: undefined, loadedAt: clock.now() });
        } catch (cause) {
          if (stop.signal.aborted) return;
          const error =
            cause instanceof ApiError
              ? cause
              : new ApiError("server", "The answer was not understood");
          setState((old) =>
            // Gone, for example deleted: then what was known before must not stay on the screen.
            old.key === key && error.problem !== "not_found"
              ? { ...old, error }
              : { key, data: undefined, error, loadedAt: undefined },
          );
        }
      } while (outdated && !stop.signal.aborted);
      busy = false;
    };
    again.current = () => void run();
    void run();
    const stopListening = live.listen((change) => {
      const { affects } = latest.current;
      if (change === null || change.truncated || !affects || affects(change)) void run();
    });
    return () => {
      stop.abort();
      stopListening();
    };
  }, [key, live, clock]);

  const every = options.every ?? null;
  useEffect(() => {
    if (every === null || key === null) return;
    const timer = setInterval(() => {
      if (live.status.state === "live" || live.status.state === "polling") again.current();
    }, every);
    return () => clearInterval(timer);
  }, [every, key, live]);

  const reload = useCallback(() => again.current(), []);
  const current = state.key === key;
  return {
    data: current ? state.data : undefined,
    error: current ? state.error : undefined,
    loadedAt: current ? state.loadedAt : undefined,
    reload,
  };
}

/** Pages that show one run or workflow only care about changes in it. */
export const named = (change: ChangesOut): boolean =>
  change.runs.length + change.tasks.length + change.workflows.length > 0;
