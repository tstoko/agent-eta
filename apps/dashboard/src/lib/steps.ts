/** One run of a workflow as it is now, combined with its last forecast. */
import type {
  ForecastChange,
  UpstreamOut,
  WorkflowDetail,
  WorkflowForecastOut,
  WorkflowTaskForecast,
  WorkflowTaskState,
} from "../api/types.ts";
import { stateOf } from "./state.ts";

interface Ref {
  task_id: string | null;
  task_key: string | null;
}
/** Stays the same while a declared step has not been reported; then the task has an id. */
export const refId = (r: Ref): string => r.task_id ?? `planned/${r.task_key ?? ""}`;
export const refName = (r: Ref): string => r.task_key ?? r.task_id ?? "unnamed";

export interface Step extends WorkflowTaskState {
  id: string;
  name: string;
  /** Null while the last forecast was made for another state of this step. */
  forecast: WorkflowTaskForecast | null;
  onPath: boolean;
}
export interface StepEdge {
  from: string;
  to: string;
  constrains: boolean;
  onPath: boolean;
}

export function combine(
  detail: Pick<WorkflowDetail, "tasks" | "dependencies">,
  forecast: WorkflowForecastOut | null | undefined,
): { steps: Step[]; edges: StepEdge[] } {
  const byId = new Map((forecast?.tasks ?? []).map((t) => [refId(t), t]));
  const path = new Set((forecast?.critical_path.tasks ?? []).map(refId));
  const steps = detail.tasks.map((task): Step => {
    const id = refId(task);
    const f = byId.get(id);
    const same = f !== undefined && f.status === task.status && f.attempt === task.attempt;
    return {
      ...task,
      id,
      name: refName(task),
      forecast: same ? f : null,
      onPath: path.has(id) && !["completed", "cancelled"].includes(task.status),
    };
  });
  const active = new Set(steps.filter((s) => s.onPath).map((s) => s.id));
  const edges = detail.dependencies.map((d): StepEdge => {
    const [from, to] = [refId(d.upstream), refId(d.downstream)];
    return {
      from,
      to,
      constrains: d.constrains,
      onPath: d.constrains && active.has(from) && active.has(to),
    };
  });
  return { steps, edges };
}

/** Unfinished steps a step depends on, as they are now. */
export function waitsFor(step: Step, steps: readonly Step[], edges: readonly StepEdge[]): Step[] {
  if (!["pending", "waiting", "blocked", "retrying"].includes(step.status)) return [];
  const needed = new Set(edges.filter((e) => e.to === step.id && e.constrains).map((e) => e.from));
  return steps.filter((s) => needed.has(s.id) && s.status !== "completed");
}

export const upstreamNames = (up: readonly UpstreamOut[]): string => up.map(refName).join(", ");

const KINDS: Readonly<Record<ForecastChange["kind"], string | null>> = {
  first_forecast: "First forecast of this run",
  time_elapsed: null,
  history_changed: null,
  task_added: "was added",
  task_removed: "is no longer part of the run",
  task_reported: "was reported",
  task_status: "",
  task_overtaken: "was skipped: a step depending on it began",
  pool_changed: "changed its resource pool",
  dependency_added: "New dependency",
  dependency_removed: "Dependency removed",
  capacity_changed: "Capacity changed",
  graph_revised: "The declared graph was revised",
  version_changed: "The forecasting software was updated",
};

function statusWords(detail: string): string {
  return detail
    .replace(
      /\b(pending|running|waiting|blocked|retrying|completed|failed|cancelled)\b/g,
      (status) => stateOf({ status }).label.toLowerCase(),
    )
    .replaceAll("->", "→");
}

/** A change in words, or null if it says nothing by itself. */
export function changeText(change: ForecastChange): { step: string | null; text: string } | null {
  const text = KINDS[change.kind];
  if (text === null || text === undefined) return null;
  const detail = statusWords(change.detail);
  switch (change.kind) {
    case "task_status":
      return { step: refName(change), text: detail };
    case "task_added":
    case "task_removed":
    case "task_overtaken":
      return { step: refName(change), text };
    case "task_reported":
      return { step: refName(change), text: detail.split(": ").at(-1) ?? text };
    case "pool_changed":
      return { step: refName(change), text: `${text}: ${detail}` };
    case "first_forecast":
    case "version_changed":
      return { step: null, text };
    default:
      return { step: null, text: `${text}: ${detail}` };
  }
}
