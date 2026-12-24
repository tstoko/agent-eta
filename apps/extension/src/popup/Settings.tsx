import { useState } from "react";
import type { ViewProps } from "./App.tsx";
import { ask, saveJson } from "./client.ts";
import { Sync } from "./Sync.tsx";
import type { Diagnostics } from "../adapters/diagnostics.ts";
import { plural } from "../core/format.ts";
import { PANEL_CORNERS, type PanelCorner } from "../storage/settings.ts";

const CORNER_LABELS: Readonly<Record<PanelCorner, string>> = {
  "bottom-right": "Bottom right",
  "top-right": "Top right",
  "bottom-left": "Bottom left",
};

const today = (now: number): string => new Date(now).toISOString().slice(0, 10);

export function SettingsView({ state, run }: ViewProps) {
  return (
    <>
      <section>
        <h2>Panel on the page</h2>
        {state.sites.map((site) => (
          <label key={site.id} className="check">
            <input
              type="checkbox"
              // Uncontrolled, so that it does not flip back until the worker has answered.
              defaultChecked={site.panel}
              onChange={(event) => {
                const shown = event.currentTarget.checked;
                run(() => ask({ type: "ui/panel", site: site.id, shown }));
              }}
            />
            Show on {site.label}
          </label>
        ))}
        <label className="field">
          Position
          <select
            defaultValue={state.corner}
            onChange={(event) => {
              const corner = event.currentTarget.value as PanelCorner;
              run(() => ask({ type: "ui/corner", corner }));
            }}
          >
            {PANEL_CORNERS.map((corner) => (
              <option key={corner} value={corner}>
                {CORNER_LABELS[corner]}
              </option>
            ))}
          </select>
        </label>
        <p className="muted">Responses are timed even while the panel is hidden.</p>
      </section>
      <Data state={state} run={run} />
      <Sync state={state} run={run} />
      <PageStructure state={state} run={run} />
    </>
  );
}

function Data({ state, run }: ViewProps) {
  const [confirming, setConfirming] = useState(false);
  return (
    <section>
      <h2>Your data</h2>
      <p>
        {plural(state.taskCount, "response")} stored on this device: times, outcome, site and
        visible model name. No messages, titles or addresses.
      </p>
      <div className="actions">
        <button
          type="button"
          onClick={() =>
            run(async () =>
              saveJson(`agent-eta-${today(state.now)}.json`, await ask({ type: "ui/export" })),
            )
          }
        >
          Export as JSON
        </button>
        {!confirming && (
          <button type="button" onClick={() => setConfirming(true)}>
            Delete all…
          </button>
        )}
      </div>
      {confirming && (
        <div className="confirm" role="group" aria-label="Confirm deletion">
          <p>
            Delete all responses on this device? Estimates start from zero. This cannot be undone.
            Anything already sent to your server stays there.
          </p>
          <div className="actions">
            <button
              type="button"
              className="danger"
              onClick={() => {
                setConfirming(false);
                run(() => ask({ type: "ui/delete-all" }));
              }}
            >
              Delete all responses
            </button>
            <button type="button" onClick={() => setConfirming(false)}>
              Keep
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function PageStructure({ state, run }: ViewProps) {
  const [captured, setCaptured] = useState<Diagnostics | null>(null);
  const [missing, setMissing] = useState<string | null>(null);
  const allowed = state.sites.filter((site) => site.granted);
  return (
    <section>
      <h2>Page structure for troubleshooting</h2>
      <p>
        Captures which buttons and areas the page has, so that detection can be repaired. Text,
        addresses and identifiers are removed. Nothing is sent; you decide what to do with the file.
      </p>
      {allowed.length === 0 && <p className="muted">Allow a site first.</p>}
      <div className="actions">
        {allowed.map((site) => (
          <button
            key={site.id}
            type="button"
            onClick={() =>
              run(async () => {
                const result = await ask({ type: "ui/capture", site: site.id });
                setCaptured(result);
                setMissing(result ? null : site.label);
              })
            }
          >
            Capture {site.label} page
          </button>
        ))}
      </div>
      {missing && (
        <p className="warn" role="status">
          No open {missing} conversation answered. Open or reload one and try again.
        </p>
      )}
      {captured && (
        <>
          <label className="field column">
            Captured structure
            <textarea readOnly rows={8} value={JSON.stringify(captured, null, 2)} />
          </label>
          <div className="actions">
            <button
              type="button"
              onClick={() =>
                saveJson(
                  `agent-eta-structure-${captured.site}-${captured.reading.in_progress ? "running" : "idle"}.json`,
                  captured,
                )
              }
            >
              Save file
            </button>
            <button type="button" onClick={() => setCaptured(null)}>
              Discard
            </button>
          </div>
        </>
      )}
    </section>
  );
}
