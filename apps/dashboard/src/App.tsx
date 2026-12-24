import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Api, ApiError } from "./api/client.ts";
import { Live } from "./api/live.ts";
import type { SessionOut } from "./api/types.ts";
import { Shell, type Theme } from "./components/Shell.tsx";
import { Empty, Heading, Notice } from "./components/ui.tsx";
import { Link, Router, parseRoute, paths, useLocation, type Route } from "./lib/router.tsx";
import { ServerClock, SessionContext, useMay } from "./lib/session.tsx";
import type { Zone } from "./lib/time.ts";
import { CalibrationPage } from "./pages/Calibration.tsx";
import { DataPage } from "./pages/Data.tsx";
import { RunPage } from "./pages/Run.tsx";
import { TaskPage } from "./pages/Task.tsx";
import { TasksPage } from "./pages/Tasks.tsx";
import { WorkflowPage } from "./pages/Workflow.tsx";
import { WorkflowsPage } from "./pages/Workflows.tsx";

/** `sessionStorage` ends with the tab and is not shared with others. Never in an address. */
const KEY = "agent-eta.key";

/** Storage can be switched off; then a preference or key lasts until the page is reloaded. */
function read(storage: () => Storage, name: string): string | null {
  try {
    return storage().getItem(name);
  } catch {
    return null;
  }
}
function write(storage: () => Storage, name: string, value: string | null): void {
  try {
    if (value === null) storage().removeItem(name);
    else storage().setItem(name, value);
  } catch {
    // See above.
  }
}
const perTab = (): Storage => window.sessionStorage;
const lasting = (): Storage => window.localStorage;

type Access =
  | { state: "checking" }
  | { state: "key_needed"; refused: boolean }
  | { state: "failed"; error: ApiError }
  | { state: "open"; info: SessionOut };

export function App(): ReactNode {
  const [key, setKey] = useState(() => read(perTab, KEY));
  const [access, setAccess] = useState<Access>({ state: "checking" });
  const forget = useCallback((refused: boolean) => {
    write(perTab, KEY, null);
    setKey(null);
    setAccess({ state: "key_needed", refused });
  }, []);
  const tools = useMemo(() => {
    const clock = new ServerClock();
    const api = new Api(key, () => forget(key !== null));
    return { api, clock, live: new Live(api, clock.learn) };
  }, [key, forget]);

  const checking = access.state === "checking";
  useEffect(() => {
    if (!checking) return;
    const stop = new AbortController();
    tools.api.get<SessionOut>("/v1/session", {}, stop.signal).then(
      (info) => {
        if (stop.signal.aborted) return;
        tools.clock.learn(info.as_of);
        setAccess({ state: "open", info });
      },
      (error: unknown) => {
        if (stop.signal.aborted) return;
        const known = error instanceof ApiError ? error : new ApiError("server", String(error));
        // A missing or refused key was already reported by the client.
        if (known.problem !== "unauthorized") setAccess({ state: "failed", error: known });
      },
    );
    return () => stop.abort();
  }, [tools, checking]);

  useEffect(() => {
    const { live } = tools;
    const update = (): void => live.setHidden(document.visibilityState === "hidden");
    document.addEventListener("visibilitychange", update);
    return () => {
      document.removeEventListener("visibilitychange", update);
      live.stop();
    };
  }, [tools]);

  const [zone, setZone] = useState<Zone>(() =>
    read(lasting, "agent-eta.zone") === "utc" ? "utc" : "local",
  );
  const [theme, setTheme] = useState<Theme>(() => {
    const kept = read(lasting, "agent-eta.theme");
    return kept === "light" || kept === "dark" ? kept : "system";
  });
  useEffect(() => {
    if (theme === "system") delete document.documentElement.dataset["theme"];
    else document.documentElement.dataset["theme"] = theme;
  }, [theme]);

  const session = useMemo(
    () => (access.state === "open" ? { ...tools, info: access.info, zone } : null),
    [tools, access, zone],
  );

  if (access.state === "key_needed") {
    return (
      <KeyForm
        refused={access.refused}
        onKey={(entered) => {
          write(perTab, KEY, entered);
          setKey(entered);
          setAccess({ state: "checking" });
        }}
      />
    );
  }
  if (access.state === "failed") {
    return (
      <main className="alone">
        <h1>Agent ETA</h1>
        <Notice tone="error">
          <p>{access.error.message}.</p>
          <button type="button" onClick={() => setAccess({ state: "checking" })}>
            Try again
          </button>
        </Notice>
      </main>
    );
  }
  if (session === null) {
    return (
      <main className="alone">
        <p role="status">Connecting to the server…</p>
      </main>
    );
  }
  return (
    <SessionContext value={session}>
      <Router>
        <Pages
          theme={theme}
          onTheme={(next) => {
            write(lasting, "agent-eta.theme", next === "system" ? null : next);
            setTheme(next);
          }}
          onZone={(next) => {
            write(lasting, "agent-eta.zone", next === "utc" ? next : null);
            setZone(next);
          }}
          onForgetKey={key === null ? null : () => forget(false)}
        />
      </Router>
    </SessionContext>
  );
}

function pageOf(route: Route): ReactNode {
  switch (route.page) {
    case "tasks":
      return <TasksPage />;
    case "task":
      return <TaskPage key={route.id} id={route.id} />;
    case "run":
      return <RunPage key={route.id} id={route.id} />;
    case "workflows":
      return <WorkflowsPage />;
    case "workflow":
      return <WorkflowPage key={route.id} id={route.id} />;
    case "calibration":
      return <CalibrationPage />;
    case "data":
      return <DataPage />;
    case "missing":
      return (
        <>
          <Heading>Page not found</Heading>
          <Empty title="There is nothing at this address">
            <Link to={paths.tasks}>All tasks</Link>
          </Empty>
        </>
      );
  }
}

function Pages(settings: {
  theme: Theme;
  onTheme: (theme: Theme) => void;
  onZone: (zone: Zone) => void;
  onForgetKey: (() => void) | null;
}): ReactNode {
  const { path } = useLocation();
  const route = parseRoute(path);
  const reads = useMay("read");
  return (
    <Shell route={route} {...settings}>
      {reads || route.page === "data" ? pageOf(route) : <NothingToRead />}
    </Shell>
  );
}

function NothingToRead(): ReactNode {
  return (
    <>
      <Heading>This key cannot read</Heading>
      <Empty title="Tasks and workflows need a key with the scope read">
        <p>
          <Link to={paths.data()}>Data &amp; privacy</Link> says what this one may do and how to get
          another.
        </p>
      </Empty>
    </>
  );
}

function KeyForm({
  refused,
  onKey,
}: {
  refused: boolean;
  onKey: (key: string) => void;
}): ReactNode {
  const [missing, setMissing] = useState(false);
  const submit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const entered = String(new FormData(event.currentTarget).get("key") ?? "").trim();
    // Anything else cannot be sent as a header.
    if (/^[\x21-\x7e]+$/.test(entered)) onKey(entered);
    else setMissing(true);
  };
  return (
    <main className="alone">
      <h1>Agent ETA</h1>
      <form className="card" onSubmit={submit}>
        {refused && (
          <Notice tone="error">
            The server does not accept this key. It may have been revoked.
          </Notice>
        )}
        <label className="field">
          <span>API key of your workspace</span>
          <input
            name="key"
            type="password"
            autoComplete="off"
            spellCheck={false}
            autoFocus
            required
            aria-invalid={missing || refused}
            aria-describedby="key-note"
          />
        </label>
        {missing && <p role="alert">Enter the key exactly as it was shown when it was created.</p>}
        <p id="key-note" className="muted small">
          Kept in this tab until you close it, and sent only to this server.
        </p>
        <button type="submit" className="primary">
          Open workspace
        </button>
      </form>
    </main>
  );
}
