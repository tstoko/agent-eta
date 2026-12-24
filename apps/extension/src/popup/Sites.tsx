import type { ViewProps } from "./App.tsx";
import type { SiteState } from "../messages.ts";
import { historyBasis, outcomeText, siteStatus } from "./text.ts";

export function Sites({ state, run }: ViewProps) {
  const running = state.tasks.filter((task) => task.status === "running");
  const anyAllowed = state.sites.some((site) => site.granted);
  return (
    <>
      {!anyAllowed && (
        <section className="intro">
          <h2>Choose where to measure</h2>
          <p>
            Agent ETA times responses and learns from your own history. It reads the state of the
            page, not your messages, and keeps everything on this device.
          </p>
        </section>
      )}
      <ul className="sites">
        {state.sites.map((site) => (
          <Site key={site.id} site={site} run={run} />
        ))}
      </ul>
      {running.length > 0 && (
        <section>
          <h2>Running</h2>
          <ul className="plain">
            {running.map((task) => (
              <li key={task.taskId}>
                <strong>{labelOf(state, task.site)}</strong> {outcomeText(task, state.now)}
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="muted">{historyBasis(state)}</p>
      {!state.hasPredictor && (
        <p className="problem">This build has no on-device predictor. Only times are measured.</p>
      )}
    </>
  );
}

export const labelOf = (state: ViewProps["state"], id: string): string =>
  state.sites.find((site) => site.id === id)?.label ?? id;

function Site({ site, run }: { site: SiteState; run: ViewProps["run"] }) {
  const status = siteStatus(site);
  const origins = [site.permission];
  return (
    <li className="site">
      <div className="row">
        <h2>{site.label}</h2>
        {site.granted ? (
          <button
            type="button"
            onClick={() => run(() => chrome.permissions.remove({ origins }))}
            aria-label={`Turn off ${site.label}`}
          >
            Turn off
          </button>
        ) : (
          <button
            type="button"
            className="primary"
            // Must be the first thing the click does, or the browser refuses to ask.
            onClick={() => run(() => chrome.permissions.request({ origins }))}
            aria-label={`Allow ${site.label}`}
          >
            Allow
          </button>
        )}
      </div>
      <p className={status.warn ? "warn" : ""}>{status.text}</p>
      {!site.verifiedOnLiveSite && (
        <p className="muted">
          Adapter {site.adapterVersion}: not verified on the live site, tested on synthetic pages
          only.
        </p>
      )}
    </li>
  );
}
