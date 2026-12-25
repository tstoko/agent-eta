/** Frame of every page: navigation, connection, and how times and colours are shown. */
import { useEffect, useRef, type ReactNode } from "react";
import { Link, paths, useLocation, type Route } from "../lib/router.tsx";
import { useLiveStatus, useMay, useNow, useSession } from "../lib/session.tsx";
import type { Zone } from "../lib/time.ts";
import { Notice, Time } from "./ui.tsx";

export type Theme = "system" | "light" | "dark";

const STATUS = {
  live: "Live",
  polling: "Checking every few seconds",
  connecting: "Connecting…",
  reconnecting: "Disconnected",
  paused: "Paused",
} as const;
/** Short interruptions are not worth a message. */
const PATIENCE_MS = 2_000;

export function Connection(): ReactNode {
  const { state } = useLiveStatus();
  return (
    <span className={`connection connection-${state}`} role="status">
      <span className="connection-dot" aria-hidden="true" />
      {STATUS[state]}
    </span>
  );
}

function Disconnected(): ReactNode {
  const status = useLiveStatus();
  const { clock } = useSession();
  useNow();
  if (status.state !== "reconnecting" || Date.now() - status.since < PATIENCE_MS) return null;
  return (
    <Notice tone="warning">
      <strong>No connection to the server.</strong> What you see is from{" "}
      <Time at={status.since + clock.now() - Date.now()} seconds /> and may be out of date.
      Reconnecting…
    </Notice>
  );
}

export function Shell({
  route,
  theme,
  onTheme,
  onZone,
  onForgetKey,
  children,
}: {
  route: Route;
  theme: Theme;
  onTheme: (theme: Theme) => void;
  onZone: (zone: Zone) => void;
  onForgetKey: (() => void) | null;
  children: ReactNode;
}): ReactNode {
  const { info, zone } = useSession();
  const { path } = useLocation();
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  useEffect(() => {
    // A new page: assistive technology continues at its heading. Not on the first load.
    if (first.current) first.current = false;
    else main.current?.querySelector("h1")?.focus({ preventScroll: true });
  }, [path]);

  const nav = [
    { to: paths.tasks, label: "Tasks", on: ["tasks", "task", "run"] },
    { to: paths.workflows, label: "Workflows", on: ["workflows", "workflow"] },
    { to: paths.calibration, label: "Calibration", on: ["calibration"] },
    { to: paths.data(), label: "Data & privacy", on: ["data"] },
  ];
  const reads = useMay("read");
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="top">
        <div className="top-row">
          <span className="brand">Agent ETA</span>
          <nav aria-label="Main">
            {nav.map(({ to, label, on }) => (
              <Link key={to} to={to} aria-current={on.includes(route.page) ? "page" : undefined}>
                {label}
              </Link>
            ))}
          </nav>
          {reads && <Connection />}
        </div>
      </header>
      <main id="main" ref={main}>
        {reads && <Disconnected />}
        {children}
      </main>
      <footer>
        <span>
          Workspace <strong>{info.workspace_name}</strong>
          {info.auth_mode === "local" && " (local mode, no key)"}
        </span>
        <label className="field inline">
          <span>Times</span>
          <select value={zone} onChange={(e) => onZone(e.target.value as Zone)}>
            <option value="local">
              Local ({Intl.DateTimeFormat().resolvedOptions().timeZone})
            </option>
            <option value="utc">UTC</option>
          </select>
        </label>
        <label className="field inline">
          <span>Colours</span>
          <select value={theme} onChange={(e) => onTheme(e.target.value as Theme)}>
            <option value="system">Like the system</option>
            <option value="light">Light</option>
            <option value="dark">Dark</option>
          </select>
        </label>
        {onForgetKey && (
          <button type="button" className="quiet" onClick={onForgetKey}>
            Forget key
          </button>
        )}
      </footer>
    </>
  );
}
