/** Forecasts of the open tasks on a page. One request for all; the server reuses recent ones. */
import { useEffect } from "react";
import type { CurrentTaskForecast, TaskForecastBatch, TaskListItem } from "../api/types.ts";
import { useResource, useSession } from "./session.tsx";
import { hasEnded } from "./state.ts";

/** A forecast shared with other viewers may be this old if nothing was reported since. */
const MAX_AGE_SECONDS = 55;
const RENEW_MS = 60_000;
/** Always the same object: pages load again when what this hook returns has changed. */
const NONE: Record<string, CurrentTaskForecast> = {};

export function useTaskForecasts(
  tasks: readonly TaskListItem[] | undefined,
): Record<string, CurrentTaskForecast> {
  const { api } = useSession();
  const ids = (tasks ?? [])
    .filter((t) => !hasEnded(t.status) && !t.end_reason)
    .map((t) => t.task_id)
    .sort();
  const key = ids.length === 0 ? null : ids.join(" ");
  const forecasts = useResource<TaskForecastBatch>(
    key,
    (signal) =>
      api.post("/v1/tasks/forecasts", { task_ids: ids, max_age_seconds: MAX_AGE_SECONDS }, signal),
    { affects: () => false, every: RENEW_MS },
  );
  // After every reading of the list: it shows states the last forecasts may not know about.
  const { reload } = forecasts;
  useEffect(() => {
    if (tasks !== undefined) reload();
  }, [tasks, reload]);
  return forecasts.data?.forecasts ?? NONE;
}
