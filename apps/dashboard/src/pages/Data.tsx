/** What is stored, taking it along, deleting it, for how long it is kept, and who may do that. */
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, segment } from "../api/client.ts";
import type {
  DeletedRunOut,
  RetentionOut,
  RetentionPreview,
  RunDetail,
  SharedTrainingOut,
  StoredData,
} from "../api/types.ts";
import { Confirm, Fact, Heading, Loaded, Notice, Section, Time } from "../components/ui.tsx";
import { paths, useLocation } from "../lib/router.tsx";
import { useFollow, useMay, useResource, useSession, type Scope } from "../lib/session.tsx";
import { exportEnd, periodText } from "../lib/data.ts";
import { hasEnded } from "../lib/state.ts";
import { formatDuration, plural } from "../lib/time.ts";

const count = (n: number): string => n.toLocaleString("en");

/** One request at a time, with what came of it. */
function useAction(): {
  busy: boolean;
  problem: string | null;
  run: (action: () => Promise<void>) => Promise<boolean>;
} {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const run = useCallback(async (action: () => Promise<void>): Promise<boolean> => {
    setBusy(true);
    setProblem(null);
    try {
      await action();
      return true;
    } catch (cause) {
      const known = cause instanceof ApiError || cause instanceof IncompleteError;
      setProblem(known ? `${cause.message}.` : "Something went wrong in this page.");
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, problem, run };
}

class IncompleteError extends Error {}

function Problem({ text }: { text: string | null }): ReactNode {
  return text !== null && <Notice tone="error">{text}</Notice>;
}

function NeedsAdmin({ to }: { to: string }): ReactNode {
  return (
    <p className="muted">
      This key cannot {to}. It needs a key with the scope <code>admin</code>, see below.
    </p>
  );
}

function Stored(): ReactNode {
  const { api } = useSession();
  const stored = useResource<StoredData>("stored", (signal) => api.get("/v1/stored", {}, signal), {
    affects: () => false,
    every: 60_000,
  });
  return (
    <Loaded of={stored} what="stored data">
      {(s) => (
        <dl className="facts">
          <Fact label="Runs">{count(s.runs)}</Fact>
          <Fact label="Tasks">{count(s.tasks)}</Fact>
          <Fact label="Events">{count(s.events)}</Fact>
          <Fact label="Forecasts">{count(s.task_forecasts + s.workflow_forecasts)}</Fact>
          <Fact label="Declared workflows">{count(s.workflows)}</Fact>
          <Fact label="Longest without an event">
            {s.oldest_run_at === null ? "—" : <Time at={s.oldest_run_at} />}
          </Fact>
        </dl>
      )}
    </Loaded>
  );
}

function Export(): ReactNode {
  const { api } = useSession();
  const { busy, problem, run } = useAction();
  const [done, setDone] = useState(false);
  const download = (): void => {
    setDone(false);
    void run(async () => {
      const response = await api.request("/v1/export", {});
      let file: Blob;
      try {
        file = await response.blob();
      } catch {
        throw new IncompleteError("The connection was lost before the export was complete");
      }
      // The last line says that nothing is missing.
      if (!exportEnd(await file.slice(-2_000).text())) {
        throw new IncompleteError("The export is not complete. Try again");
      }
      const name = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "");
      const address = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = address;
      link.download = name?.[1] ?? "agent-eta-export.ndjson";
      link.click();
      setTimeout(() => URL.revokeObjectURL(address), 60_000);
    }).then(setDone);
  };
  return (
    <>
      <p>
        One file with everything stored for this workspace: events, runs, tasks, dependencies,
        workflows, forecasts and settings, one JSON object per line. API keys are not in it. Its
        events can be sent to a server again.
      </p>
      <Problem text={problem} />
      <p className="buttons">
        <button type="button" disabled={busy} onClick={download}>
          {busy ? "Preparing…" : "Download everything"}
        </button>
        <span role="status">{done && "Complete. The file is in your downloads."}</span>
      </p>
    </>
  );
}

function DeleteRun(): ReactNode {
  const { api } = useSession();
  const { params, go } = useLocation();
  const wanted = params.get("run") ?? "";
  const [found, setFound] = useState<RunDetail | null>(null);
  const [gone, setGone] = useState<DeletedRunOut | null>(null);
  const [asking, setAsking] = useState(false);
  const { busy, problem, run } = useAction();
  const status = useRef<HTMLParagraphElement>(null);

  const look = useCallback(
    (id: string): void => {
      setFound(null);
      setGone(null);
      if (id !== "") {
        void run(async () => setFound(await api.get<RunDetail>(`/v1/runs/${segment(id)}`)));
      }
    },
    [api, run],
  );
  useEffect(() => look(wanted), [look, wanted]);

  const submit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const id = String(new FormData(event.currentTarget).get("run") ?? "").trim();
    if (id === wanted) look(id);
    else go(paths.data(id === "" ? undefined : id), { replace: true });
  };
  const remove = (id: string): void => {
    void run(async () => {
      setGone(await api.delete<DeletedRunOut>(`/v1/runs/${segment(id)}`));
      setFound(null);
      status.current?.focus();
    }).then(() => setAsking(false));
  };
  const maybeActive =
    found !== null &&
    !hasEnded(found.status) &&
    (found.started_at !== null ||
      found.tasks.some(
        (t) => t.status !== "unknown" && t.end_reason === null && !hasEnded(t.status),
      ));
  const tasks = found?.tasks.filter((t) => t.status !== "unknown").length ?? 0;
  return (
    <>
      <p>
        Removes a run with its events, tasks and forecasts. Later forecasts do not use it any more.
        Copies in exports and in backups of the database are not affected.
      </p>
      <form className="filters" onSubmit={submit}>
        <label className="field">
          <span>Id of the run</span>
          <input
            key={wanted}
            className="wide"
            name="run"
            defaultValue={wanted}
            spellCheck={false}
            required
          />
        </label>
        <button type="submit" disabled={busy}>
          Look it up
        </button>
      </form>
      <Problem text={problem} />
      {found && (
        <div className="found">
          <p>
            <code>{found.run_id}</code>: {plural(tasks, "task")},{" "}
            {plural(found.event_count, "event")}
            {found.last_event_at !== null && (
              <>
                , last activity <Time at={found.last_event_at} />
              </>
            )}
          </p>
          <button type="button" className="danger" onClick={() => setAsking(true)}>
            Delete this run…
          </button>
        </div>
      )}
      <p ref={status} role="status" tabIndex={-1}>
        {gone &&
          `Deleted: ${plural(gone.tasks, "task")}, ${plural(gone.events, "event")} and ` +
            `${plural(gone.task_forecasts + gone.workflow_forecasts + gone.forecasts_of_other_runs, "forecast")}.` +
            (gone.runs_still_naming_it > 0
              ? ` ${plural(gone.runs_still_naming_it, "other run")} still ${gone.runs_still_naming_it === 1 ? "names" : "name"} one of its tasks as a dependency or parent.`
              : "")}
      </p>
      {asking && found && (
        <Confirm
          title="Delete this run for good?"
          action="Delete for good"
          busy={busy}
          onConfirm={() => remove(found.run_id)}
          onCancel={() => setAsking(false)}
        >
          <p>
            <code>{found.run_id}</code> with {plural(tasks, "task")} and{" "}
            {plural(found.event_count, "event")}. This cannot be undone.
          </p>
          <p>
            Events that arrive for it later are not stored. If it is a browser conversation, that
            also applies to answers still to come in it.
          </p>
          {maybeActive && (
            <p>
              <strong>No end of this run was reported.</strong> An agent may still be at work on it;
              deleting it here does not stop the agent.
            </p>
          )}
        </Confirm>
      )}
    </>
  );
}

const KEEP = "";
/** Offered periods; one set by other means is added to them. */
const PERIODS = [7, 30, 90, 180, 365];

function Period({
  name,
  label,
  value,
  onChange,
}: {
  name: string;
  label: string;
  value: number | null;
  onChange: (days: number | null) => void;
}): ReactNode {
  const days = [...new Set([...PERIODS, ...(value === null ? [] : [value])])].sort((a, b) => a - b);
  return (
    <label className="field">
      <span>{label}</span>
      <select
        name={name}
        value={value ?? KEEP}
        onChange={(e) => onChange(e.target.value === KEEP ? null : Number(e.target.value))}
      >
        <option value={KEEP}>{periodText(null)}</option>
        {days.map((d) => (
          <option key={d} value={d}>
            {periodText(d)}
          </option>
        ))}
      </select>
    </label>
  );
}

function RetentionForm({
  saved,
  onSaved,
}: {
  saved: RetentionOut;
  onSaved: () => void;
}): ReactNode {
  const { api } = useSession();
  const [runs, setRuns] = useState(saved.run_days);
  const [forecasts, setForecasts] = useState(saved.forecast_days);
  const [preview, setPreview] = useState<RetentionPreview | null>(null);
  const [stored, setStored] = useState(false);
  const { busy, problem, run } = useAction();
  const wanted = { run_days: runs, forecast_days: forecasts };
  const same = runs === saved.run_days && forecasts === saved.forecast_days;

  const save = (): void => {
    void run(async () => {
      await api.put<RetentionOut>("/v1/settings/retention", wanted);
      setStored(true);
      onSaved();
    }).then(() => setPreview(null));
  };
  const submit = (event: FormEvent): void => {
    event.preventDefault();
    setStored(false);
    void run(async () => {
      const found = await api.get<RetentionPreview>("/v1/settings/retention/preview", wanted);
      if (found.runs + found.forecasts > 0) setPreview(found);
      else save();
    });
  };
  const when =
    saved.checked_every_seconds === null
      ? "when somebody runs `eta-api retention run`, because this server does not check by itself"
      : `at the next check, within ${formatDuration(saved.checked_every_seconds)}`;
  return (
    <>
      <form className="filters" onSubmit={submit}>
        <Period name="runs" label="Runs, tasks and events" value={runs} onChange={setRuns} />
        <Period name="forecasts" label="Forecasts" value={forecasts} onChange={setForecasts} />
        <button type="submit" disabled={busy || same}>
          Save
        </button>
      </form>
      <Problem text={problem} />
      <p role="status">{stored && same && "Saved."}</p>
      <p className="muted small">
        Runs count from the last event received; those still open are never deleted. Forecasts are
        deleted with their run in any case; without older ones, calibration has less to go by.
        {saved.last_checked_at !== null && (
          <>
            {" "}
            Last check: <Time at={saved.last_checked_at} />.
          </>
        )}
      </p>
      {preview && (
        <Confirm
          title="Delete older data?"
          action="Save and delete"
          busy={busy}
          onConfirm={save}
          onCancel={() => setPreview(null)}
        >
          <p>
            {preview.runs > 0 && (
              <>
                <strong>{plural(preview.runs, "run")}</strong> with{" "}
                {plural(preview.events, "event")}
                {preview.forecasts > 0 ? " and " : " "}
              </>
            )}
            {preview.forecasts > 0 && <strong>{plural(preview.forecasts, "forecast")} </strong>}
            {preview.runs + preview.forecasts === 1 ? "is" : "are"} already older and will be
            deleted {when}. This cannot be undone.
          </p>
          {preview.open_runs_kept > 0 && (
            <p>
              {plural(preview.open_runs_kept, "older run")} still open{" "}
              {preview.open_runs_kept === 1 ? "stays" : "stay"}.
            </p>
          )}
        </Confirm>
      )}
    </>
  );
}

function Retention(): ReactNode {
  const { api } = useSession();
  const settings = useResource<RetentionOut>(
    "retention",
    (signal) => api.get("/v1/settings/retention", {}, signal),
    { affects: () => false },
  );
  return (
    <Loaded of={settings} what="settings">
      {(saved) => (
        <RetentionForm
          key={`${saved.run_days} ${saved.forecast_days} ${saved.updated_at !== null}`}
          saved={saved}
          onSaved={settings.reload}
        />
      )}
    </Loaded>
  );
}

function SharedTraining(): ReactNode {
  const { api } = useSession();
  const { busy, problem, run } = useAction();
  const [agreed, setAgreed] = useState(false);
  const permission = useResource<SharedTrainingOut>(
    "shared training",
    (signal) => api.get("/v1/settings/shared-training", {}, signal),
    { affects: () => false },
  );
  const decide = (allowed: boolean, statement_version: string): void => {
    void run(async () => {
      await api.put("/v1/settings/shared-training", { allowed, statement_version });
      setAgreed(false);
      permission.reload();
    });
  };
  return (
    <Loaded of={permission} what="permission">
      {(p) => (
        <>
          <p role="status">
            <strong>{p.allowed ? "Allowed" : "Not allowed"}</strong>
            {p.decided_at !== null && (
              <>
                {" "}
                since <Time at={p.decided_at} />
              </>
            )}
            . This version of the server uses no data outside of its workspace, with or without this
            permission.
          </p>
          <Problem text={problem} />
          {p.allowed ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => decide(false, p.statement_version)}
            >
              Withdraw the permission
            </button>
          ) : (
            <details>
              <summary>Allow it for a later version</summary>
              <p className="lead">{p.statement}</p>
              <label className="check">
                <input
                  type="checkbox"
                  checked={agreed}
                  onChange={(event) => setAgreed(event.target.checked)}
                />
                <span>This workspace agrees</span>
              </label>
              <button
                type="button"
                disabled={busy || !agreed}
                onClick={() => decide(true, p.statement_version)}
              >
                Record the permission
              </button>
            </details>
          )}
        </>
      )}
    </Loaded>
  );
}

const SCOPES: readonly { scope: Scope; may: string }[] = [
  { scope: "ingest", may: "Send events and declare workflows" },
  {
    scope: "read",
    may: "See runs, tasks, workflows and forecasts, follow changes and ask for forecasts",
  },
  {
    scope: "admin",
    may: "Download everything, delete runs, set how long data is kept, and decide about its use outside",
  },
];

function Access(): ReactNode {
  const { info } = useSession();
  const local = info.auth_mode === "local";
  return (
    <>
      <p>
        {local
          ? "This server runs in local mode: without a key, and only for programs on this computer. All of them may do everything."
          : "A key belongs to one workspace and can do only what it was made for. Nobody can see another workspace with it."}
      </p>
      <table className="stack">
        <caption className="visually-hidden">What keys can do</caption>
        <thead>
          <tr>
            <th scope="col">Scope</th>
            <th scope="col">Allows to</th>
            <th scope="col">{local ? "You" : "This key"}</th>
          </tr>
        </thead>
        <tbody>
          {SCOPES.map(({ scope, may }) => (
            <tr key={scope}>
              <th scope="row" data-label="Scope">
                <code>{scope}</code>
              </th>
              <td data-label="Allows to">{may}</td>
              <td data-label={local ? "You" : "This key"}>
                {info.scopes.includes(scope) ? <strong>Yes</strong> : "No"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Whoever runs the server makes, lists and revokes keys on its command line, for example{" "}
        <code>eta-api keys create {info.workspace_id} --scopes admin --expires-days 30</code>.
        Whoever can read the server&apos;s database can read everything in it.
      </p>
    </>
  );
}

export function DataPage(): ReactNode {
  const admin = useMay("admin");
  const reads = useMay("read");
  useFollow(reads ? {} : null);
  return (
    <>
      <Heading>Data &amp; privacy</Heading>
      <Section title="What is stored">
        {reads ? <Stored /> : <p className="muted">Counting it needs a key with the scope read.</p>}
        <div className="columns">
          <div>
            <h3>Stored</h3>
            <p>
              Times and states of runs and tasks, names of models, providers, tools, agents and
              steps as they were reported, sizes such as token counts, and every forecast that was
              made.
            </p>
          </div>
          <div>
            <h3>Not stored</h3>
            <p>
              Prompts, answers, reasoning, and what goes into or comes out of tools: the server
              refuses events with fields for them. Of keys it only keeps a digest. A name or label
              that somebody puts personal text into is stored as it was sent.
            </p>
          </div>
        </div>
      </Section>
      <Section title="Take it along">
        {admin ? <Export /> : <NeedsAdmin to="download the data" />}
      </Section>
      <Section title="Delete a run">
        {admin && reads ? <DeleteRun /> : <NeedsAdmin to="delete anything" />}
      </Section>
      <Section title="How long it is kept">
        {admin ? <Retention /> : <NeedsAdmin to="see or change this" />}
      </Section>
      <Section title="Use outside of this workspace">
        {admin ? (
          <SharedTraining />
        ) : (
          <p className="muted">
            Not used outside of this workspace. Permission for a later version can only be given
            with the scope <code>admin</code>.
          </p>
        )}
      </Section>
      <Section title="Who can do what">
        <Access />
      </Section>
    </>
  );
}
