import { useState } from "react";
import type { ViewProps } from "./App.tsx";
import { ask } from "./client.ts";
import { queueText, syncText } from "./text.ts";
import { parseEndpoint } from "../background/sync.ts";

export function Sync(props: ViewProps) {
  const { state } = props.state.sync;
  return (
    <section>
      <h2>Send to a server</h2>
      {state === "off" ? <Consent {...props} /> : <Active {...props} />}
    </section>
  );
}

function Consent({ state, run }: ViewProps) {
  const [open, setOpen] = useState(false);
  const [address, setAddress] = useState("http://127.0.0.1:8000");
  const [key, setKey] = useState("");
  const [agreed, setAgreed] = useState(false);
  const endpoint = parseEndpoint(address, state.sync.allowedOrigins);
  const problem = typeof endpoint === "string" ? endpoint : null;

  if (!open) {
    return (
      <>
        <p>Off. Nothing leaves this device, and estimates do not need it.</p>
        <button type="button" onClick={() => setOpen(true)}>
          Set up…
        </button>
      </>
    );
  }
  const turnOn = () => {
    if (typeof endpoint === "string") return;
    // Both start inside the click: the browser only asks then, and may close this window to ask.
    const saved = ask({ type: "ui/sync-consent", endpoint: address, apiKey: key });
    const asked = chrome.permissions.request({ origins: [endpoint.permission] });
    run(async () => {
      const [reply, granted] = await Promise.all([saved, asked]);
      if ("problem" in reply) throw new Error(reply.problem);
      if (granted) await ask({ type: "ui/sync-activate" });
      else await ask({ type: "ui/sync-off" });
    });
  };
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        turnOn();
      }}
    >
      <p>
        <strong>Sent for every response that starts from now on:</strong> start and end time, how it
        ended, how long the page was visible, the site, the visible model name, its position in the
        conversation, extension versions, and random identifiers for the response and its
        conversation.
      </p>
      <p>
        <strong>Never sent:</strong> messages, titles, addresses, attachments, account details, or
        earlier history.
      </p>
      <label className="field column">
        Server address
        <input
          type="url"
          required
          spellCheck={false}
          value={address}
          aria-invalid={problem !== null}
          aria-describedby="address-problem"
          onChange={(event) => setAddress(event.currentTarget.value)}
        />
      </label>
      <p id="address-problem" className="warn">
        {problem}
      </p>
      <label className="field column">
        Server key, if it needs one
        <input
          type="password"
          autoComplete="off"
          value={key}
          onChange={(event) => setKey(event.currentTarget.value)}
        />
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={agreed}
          onChange={(event) => setAgreed(event.currentTarget.checked)}
        />
        I agree to send this to {typeof endpoint === "string" ? "this server" : endpoint.base}
      </label>
      <div className="actions">
        <button type="submit" className="primary" disabled={!agreed || problem !== null}>
          Turn on
        </button>
        <button type="button" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Active({ state, run }: ViewProps) {
  const { sync } = state;
  const endpoint = parseEndpoint(sync.endpoint ?? "", sync.allowedOrigins);
  const needsPermission =
    sync.state === "awaiting_permission" || sync.problem === "permission_missing";
  const turnOff = () =>
    run(async () => {
      const { permission } = await ask({ type: "ui/sync-off" });
      if (permission) await chrome.permissions.remove({ origins: [permission] });
    });
  return (
    <>
      <p>
        {sync.state === "on" ? "On, sending to " : "Waiting for the browser permission for "}
        <strong>{sync.endpoint}</strong>
        {sync.hasApiKey ? " with a key." : " without a key."}
      </p>
      {sync.state === "on" && (
        <>
          <p className={sync.problem ? "warn" : ""}>{syncText(sync)}</p>
          <p className="muted">{queueText(sync)}</p>
        </>
      )}
      <div className="actions">
        {needsPermission && typeof endpoint !== "string" && (
          <button
            type="button"
            className="primary"
            onClick={() => {
              const asked = chrome.permissions.request({ origins: [endpoint.permission] });
              run(async () => {
                if (!(await asked)) return;
                await ask({ type: "ui/sync-activate" });
                await ask({ type: "ui/sync-retry" });
              });
            }}
          >
            Give permission
          </button>
        )}
        {sync.state === "on" && !needsPermission && sync.waiting > 0 && (
          <button type="button" onClick={() => run(() => ask({ type: "ui/sync-retry" }))}>
            Send now
          </button>
        )}
        <button type="button" onClick={turnOff}>
          Turn off
        </button>
      </div>
      <p className="muted">
        Turning it off deletes the key and what is waiting. What was sent stays on the server.
      </p>
    </>
  );
}
