/** Addresses below `/dashboard`. */
import {
  createContext,
  use,
  useCallback,
  useEffect,
  useState,
  type AnchorHTMLAttributes,
  type MouseEvent,
  type ReactNode,
} from "react";

const BASE = "/dashboard";

export type Route =
  | { page: "tasks" }
  | { page: "task"; id: string }
  | { page: "run"; id: string }
  | { page: "workflows" }
  | { page: "workflow"; id: string }
  | { page: "calibration" }
  | { page: "data" }
  | { page: "missing" };

export function parseRoute(path: string): Route {
  const [first = "", second, ...rest] = path
    .slice(path.startsWith(BASE) ? BASE.length : 0)
    .split("/")
    .filter((part) => part !== "");
  let id: string | undefined;
  try {
    id = second === undefined ? undefined : decodeURIComponent(second);
  } catch {
    return { page: "missing" };
  }
  if (rest.length > 0) return { page: "missing" };
  if (id === undefined) {
    if (first === "" || first === "tasks") return { page: "tasks" };
    if (first === "workflows" || first === "calibration" || first === "data") {
      return { page: first };
    }
    return { page: "missing" };
  }
  if (first === "tasks") return { page: "task", id };
  if (first === "runs") return { page: "run", id };
  return first === "workflows" ? { page: "workflow", id } : { page: "missing" };
}

export const paths = {
  tasks: `${BASE}/`,
  task: (id: string) => `${BASE}/tasks/${encodeURIComponent(id)}`,
  run: (id: string) => `${BASE}/runs/${encodeURIComponent(id)}`,
  workflows: `${BASE}/workflows`,
  workflow: (id: string, run?: string) =>
    `${BASE}/workflows/${encodeURIComponent(id)}${run === undefined ? "" : `?run=${encodeURIComponent(run)}`}`,
  calibration: `${BASE}/calibration`,
  data: (runToDelete?: string) =>
    `${BASE}/data${runToDelete === undefined ? "" : `?run=${encodeURIComponent(runToDelete)}`}`,
};

interface Location {
  path: string;
  params: URLSearchParams;
  go: (to: string, options?: { replace?: boolean }) => void;
}
const LocationContext = createContext<Location | null>(null);

export function Router({ children }: { children: ReactNode }): ReactNode {
  const read = (): string => window.location.pathname + window.location.search;
  const [at, setAt] = useState(read);
  useEffect(() => {
    const update = (): void => setAt(read());
    window.addEventListener("popstate", update);
    return () => window.removeEventListener("popstate", update);
  }, []);
  const go = useCallback((to: string, options?: { replace?: boolean }) => {
    if (options?.replace) window.history.replaceState(null, "", to);
    else window.history.pushState(null, "", to);
    setAt(read());
  }, []);
  const [path = "", search = ""] = at.split("?");
  return (
    <LocationContext value={{ path, params: new URLSearchParams(search), go }}>
      {children}
    </LocationContext>
  );
}

export function useLocation(): Location {
  const location = use(LocationContext);
  if (location === null) throw new Error("outside of the router");
  return location;
}

export function Link({
  to,
  onClick,
  ...rest
}: { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>): ReactNode {
  const { go } = useLocation();
  const click = (event: MouseEvent<HTMLAnchorElement>): void => {
    onClick?.(event);
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    go(to);
    window.scrollTo(0, 0);
  };
  return <a href={to} onClick={click} {...rest} />;
}
