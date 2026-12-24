import { useRef, useState, type KeyboardEvent } from "react";
import { useLiveState, type Live } from "./client.ts";
import { History } from "./History.tsx";
import { SettingsView } from "./Settings.tsx";
import { Sites } from "./Sites.tsx";
import type { UiState } from "../messages.ts";

const TABS = [
  { id: "sites", label: "Sites" },
  { id: "history", label: "History" },
  { id: "settings", label: "Settings" },
] as const;
type TabId = (typeof TABS)[number]["id"];

export interface ViewProps {
  state: UiState;
  run: Live["run"];
}

export function App() {
  const { state, error, run } = useLiveState();
  const [tab, setTab] = useState<TabId>("sites");
  const buttons = useRef(new Map<TabId, HTMLButtonElement>());

  const move = (event: KeyboardEvent) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step === undefined) return;
    const index = TABS.findIndex(({ id }) => id === tab);
    const next = TABS[(index + step + TABS.length) % TABS.length];
    if (!next) return;
    setTab(next.id);
    buttons.current.get(next.id)?.focus();
  };

  const View = { sites: Sites, history: History, settings: SettingsView }[tab];
  return (
    <>
      <header className="top">
        <h1>Agent ETA</h1>
        <div role="tablist" aria-label="Sections" onKeyDown={move}>
          {TABS.map(({ id, label }) => (
            <button
              key={id}
              ref={(element) => {
                if (element) buttons.current.set(id, element);
              }}
              type="button"
              role="tab"
              id={`tab-${id}`}
              aria-selected={tab === id}
              aria-controls="view"
              tabIndex={tab === id ? 0 : -1}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </div>
      </header>
      {error && (
        <p className="problem" role="alert">
          {error}
        </p>
      )}
      <main id="view" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {state ? <View state={state} run={run} /> : !error && <p className="muted">Loading…</p>}
      </main>
    </>
  );
}
