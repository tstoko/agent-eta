import type { ReactNode } from "react";
import type { TaskFilterValues, TaskList } from "../api/types.ts";
import { TaskTable } from "../components/TaskTable.tsx";
import { Heading, Empty, Loaded, Pager } from "../components/ui.tsx";
import { useTaskForecasts } from "../lib/forecasts.ts";
import { paths, useLocation } from "../lib/router.tsx";
import { useFollow, useResource, useSession } from "../lib/session.tsx";
import { sourceLabel, typeLabel } from "../lib/state.ts";
import { plural } from "../lib/time.ts";

const LIMIT = 50;
const STATES = [
  ["", "All"],
  ["open", "Open"],
  ["running", "Running"],
  ["waiting", "Not started, waiting or blocked"],
  ["completed", "Finished"],
  ["unsuccessful", "Failed or cancelled"],
  ["unverified", "Finish not verified"],
] as const;
const FILTERS = ["state", "source_type", "provider", "model_id", "task_type"] as const;

function Choice({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly (readonly [string, string])[];
  onChange: (value: string) => void;
}): ReactNode {
  // A value from the address that no longer occurs must stay visible, or the list looks wrong.
  const missing = value !== "" && !options.some(([v]) => v === value);
  return (
    <label className="field">
      <span>{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map(([v, text]) => (
          <option key={v} value={v}>
            {text}
          </option>
        ))}
        {missing && <option value={value}>{value}</option>}
      </select>
    </label>
  );
}

export function TasksPage(): ReactNode {
  const { api } = useSession();
  const { params, go } = useLocation();
  useFollow({});
  const chosen = Object.fromEntries(FILTERS.map((name) => [name, params.get(name) ?? ""]));
  const offset = Math.max(0, Number.parseInt(params.get("offset") ?? "0", 10) || 0);
  const request = { ...chosen, limit: LIMIT, offset };
  const list = useResource<TaskList>(
    `tasks ${JSON.stringify(request)}`,
    (signal) => api.get("/v1/tasks", request, signal),
    { affects: () => true },
  );
  const values = useResource<TaskFilterValues>(
    "task filters",
    (signal) => api.get("/v1/task-filters", {}, signal),
    { affects: () => false, every: 60_000 },
  );
  const forecasts = useTaskForecasts(list.data?.items);
  const filtered = Object.values(chosen).some((v) => v !== "");

  const show = (change: Record<string, string>): void => {
    const next = new URLSearchParams();
    const all: Record<string, string> = { ...chosen, offset: "", ...change };
    for (const [name, value] of Object.entries(all)) if (value !== "") next.set(name, value);
    const search = next.toString();
    go(paths.tasks + (search === "" ? "" : `?${search}`), { replace: true });
  };
  const options = (
    all: string,
    from: readonly string[] | undefined,
    text: (v: string) => string = (v) => v,
  ): (readonly [string, string])[] => [
    ["", all],
    ...(from ?? []).map((v) => [v, text(v)] as const),
  ];

  return (
    <>
      <Heading>Tasks</Heading>
      <form className="filters" aria-label="Filters" onSubmit={(event) => event.preventDefault()}>
        <Choice
          label="State"
          value={chosen["state"] ?? ""}
          options={STATES}
          onChange={(state) => show({ state })}
        />
        <Choice
          label="Source"
          value={chosen["source_type"] ?? ""}
          options={options("Any source", values.data?.source_types, sourceLabel)}
          onChange={(source_type) => show({ source_type })}
        />
        <Choice
          label="Provider"
          value={chosen["provider"] ?? ""}
          options={options("Any provider", values.data?.providers)}
          onChange={(provider) => show({ provider })}
        />
        <Choice
          label="Model"
          value={chosen["model_id"] ?? ""}
          options={options("Any model", values.data?.model_ids)}
          onChange={(model_id) => show({ model_id })}
        />
        <Choice
          label="Type"
          value={chosen["task_type"] ?? ""}
          options={options("Any type", values.data?.task_types, typeLabel)}
          onChange={(task_type) => show({ task_type })}
        />
        {filtered && (
          <button
            type="button"
            className="quiet"
            onClick={() => show(Object.fromEntries(FILTERS.map((f) => [f, ""])))}
          >
            Clear filters
          </button>
        )}
      </form>
      <Loaded of={list} what="tasks">
        {({ items, total }) => (
          <section className="card flush" aria-label="Tasks">
            {items.length === 0 ? (
              filtered || offset > 0 ? (
                <Empty title="No task matches these filters">
                  <p>Tasks appear here as soon as one does.</p>
                </Empty>
              ) : (
                <Empty title="Nothing has been reported yet">
                  <p>
                    Tasks appear here when the SDK, the browser extension with sending turned on, or
                    a request to <code>/v1/events</code> reports them to this workspace.
                  </p>
                </Empty>
              )
            ) : (
              <>
                <p className="count">
                  {plural(total, "task")}
                  {filtered ? " match" : ""}, latest activity first
                </p>
                <TaskTable tasks={items} forecasts={forecasts} caption="Tasks" />
              </>
            )}
            <Pager
              total={total}
              limit={LIMIT}
              offset={offset}
              onMove={(to) => show({ offset: to === 0 ? "" : String(to) })}
            />
          </section>
        )}
      </Loaded>
    </>
  );
}
