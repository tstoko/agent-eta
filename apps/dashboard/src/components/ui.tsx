/** Small pieces used everywhere. */
import { useEffect, useId, useRef, type ReactNode } from "react";
import type { ApiError } from "../api/client.ts";
import { useNow, useSession, type Resource } from "../lib/session.tsx";
import type { StateView } from "../lib/state.ts";
import { formatFull, formatMoment, parseTime } from "../lib/time.ts";

const ICONS: Readonly<Record<StateView["icon"], ReactNode>> = {
  running: <path d="M5.5 3.8v8.4L12.3 8z" fill="currentColor" stroke="none" />,
  queued: <circle cx="8" cy="8" r="5" />,
  waiting: <path d="M5 3h6M5 13h6M5.5 3c0 3 5 4 5 5s-5 2-5 5M10.5 3c0 3-5 4-5 5s5 2 5 5" />,
  blocked: <path d="M4.2 4.2l7.6 7.6M8 2.6a5.4 5.4 0 100 10.8A5.4 5.4 0 008 2.6z" />,
  retry: <path d="M12.6 8A4.6 4.6 0 118 3.4h3M8.8 1.2L11 3.4 8.8 5.6" />,
  done: <path d="M3 8.6l3.2 3.2L13 4.8" />,
  failed: <path d="M4 4l8 8M12 4l-8 8" />,
  cancelled: <path d="M3.5 8h9" />,
  unknown: <path d="M5.8 6a2.3 2.3 0 113.3 2.1c-.8.4-1.1.8-1.1 1.6M8 12.3v.1" />,
  planned: <circle cx="8" cy="8" r="5" strokeDasharray="2.4 2.4" />,
};

export function StateIcon({ name }: { name: StateView["icon"] }): ReactNode {
  return (
    <svg className="icon" viewBox="0 0 16 16" aria-hidden="true">
      {ICONS[name]}
    </svg>
  );
}

export function StateBadge({ state, note }: { state: StateView; note?: string }): ReactNode {
  return (
    <span className={`state tone-${state.tone}`}>
      <StateIcon name={state.icon} />
      <span>
        {state.label}
        {note && <span className="muted"> {note}</span>}
      </span>
    </span>
  );
}

/** A time of day, with the full date and zone on hover and for assistive technology. */
export function Time({ at, seconds }: { at: string | number; seconds?: boolean }): ReactNode {
  const { zone, clock } = useSession();
  const ms = typeof at === "number" ? at : (parseTime(at) ?? 0);
  return (
    <time dateTime={new Date(ms).toISOString()} title={formatFull(ms, zone)}>
      {formatMoment(ms, clock.now(), zone, seconds)}
    </time>
  );
}

/** Name of the page, also in the window's title. Takes the focus after moving to a new page. */
export function Heading({ children }: { children: string }): ReactNode {
  useEffect(() => {
    document.title = `${children} · Agent ETA`;
  }, [children]);
  return <h1 tabIndex={-1}>{children}</h1>;
}

export function Section({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
}): ReactNode {
  const id = useId();
  return (
    <section className="card" aria-labelledby={id}>
      <div className="card-head">
        <h2 id={id}>{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function Notice({
  tone = "info",
  children,
}: {
  tone?: "info" | "warning" | "error";
  children: ReactNode;
}): ReactNode {
  return (
    <div className={`notice notice-${tone}`} role={tone === "error" ? "alert" : undefined}>
      <svg className="icon" viewBox="0 0 16 16" aria-hidden="true">
        <path d={tone === "info" ? "M8 7v4.5M8 4.4v.1" : "M8 4v5M8 11.6v.1"} />
        <circle cx="8" cy="8" r="6.4" />
      </svg>
      <div>{children}</div>
    </div>
  );
}

/** A question that has to be answered before anything happens. Escape means no. */
export function Confirm({
  title,
  action,
  busy,
  onConfirm,
  onCancel,
  children,
}: {
  title: string;
  action: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children: ReactNode;
}): ReactNode {
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const shown = dialog.current;
    shown?.showModal();
    return () => shown?.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onCancel();
      }}
    >
      <h2 id={id}>{title}</h2>
      {children}
      <div className="buttons">
        <button type="button" autoFocus disabled={busy} onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="danger" disabled={busy} onClick={onConfirm}>
          {action}
        </button>
      </div>
    </dialog>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }): ReactNode {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {children}
    </div>
  );
}

function problemText(error: ApiError, what: string): string {
  if (error.problem === "unreachable") return "The server cannot be reached.";
  if (error.problem === "not_found") {
    return `There is no such ${what} in this workspace.`;
  }
  return `The server could not answer: ${error.message}.`;
}

/** Loading, missing, failed or out of date: said once, the same way everywhere. */
export function Loaded<T>({
  of,
  what,
  children,
}: {
  of: Resource<T>;
  what: string;
  children: (data: T) => ReactNode;
}): ReactNode {
  if (of.data === undefined) {
    if (of.error === undefined) {
      return (
        <p className="loading" role="status">
          Loading {what}…
        </p>
      );
    }
    return (
      <Notice tone="error">
        <p>{problemText(of.error, what)}</p>
        {of.error.problem !== "not_found" && (
          <button type="button" onClick={of.reload}>
            Try again
          </button>
        )}
      </Notice>
    );
  }
  return (
    <>
      {of.error !== undefined && of.loadedAt !== undefined && (
        <Notice tone="warning">
          {problemText(of.error, what)} Showing what was known at <Time at={of.loadedAt} seconds />.
        </Notice>
      )}
      {children(of.data)}
    </>
  );
}

export function Fact({ label, children }: { label: string; children: ReactNode }): ReactNode {
  return (
    <div className="fact">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** Renders with the present time, so that only this part is redrawn every second. */
export function Ticking({
  every = 1000,
  children,
}: {
  every?: number;
  children: (now: number) => ReactNode;
}): ReactNode {
  return children(useNow(every));
}

export function Pager({
  total,
  limit,
  offset,
  onMove,
}: {
  total: number;
  limit: number;
  offset: number;
  onMove: (offset: number) => void;
}): ReactNode {
  if (total <= limit && offset === 0) return null;
  const last = Math.min(offset + limit, total);
  return (
    <nav className="pager" aria-label="Pages">
      <button
        type="button"
        disabled={offset === 0}
        onClick={() => onMove(Math.max(0, offset - limit))}
      >
        Previous
      </button>
      <span>
        {total === 0 ? 0 : Math.min(offset + 1, total)}–{last} of {total.toLocaleString("en")}
      </span>
      <button type="button" disabled={last >= total} onClick={() => onMove(offset + limit)}>
        Next
      </button>
    </nav>
  );
}
