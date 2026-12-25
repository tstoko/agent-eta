import { useCallback, useEffect, useState } from "react";
import type { Reply, UiReplies, UiRequest, UiState } from "../messages.ts";

export async function ask<R extends UiRequest>(request: R): Promise<UiReplies[R["type"]]> {
  const reply = await chrome.runtime.sendMessage<R, Reply<UiReplies[R["type"]]> | undefined>(
    request,
  );
  if (!reply) throw new Error("The extension did not answer. Close and open this window again.");
  if (!reply.ok) throw new Error(reply.error);
  return reply.value;
}

const REFRESH_MS = 2_000;

export interface Live {
  state: UiState | null;
  error: string | null;
  refresh: () => Promise<void>;
  /** Runs an action, shows its failure and then the new state. */
  run: (action: () => Promise<unknown>) => void;
}

export function useLiveState(): Live {
  const [state, setState] = useState<UiState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => setState(await ask({ type: "ui/state" })), []);
  const run = useCallback(
    (action: () => Promise<unknown>) => {
      setError(null);
      action()
        .then(refresh)
        .catch((problem: unknown) =>
          setError(problem instanceof Error ? problem.message : "Something went wrong"),
        );
    },
    [refresh],
  );
  useEffect(() => {
    run(refresh);
    const timer = setInterval(() => refresh().catch(() => undefined), REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh, run]);
  return { state, error, refresh, run };
}

/** Saves through the page itself, so that no download permission is needed. */
export function saveJson(name: string, content: unknown): void {
  const url = URL.createObjectURL(
    new Blob([`${JSON.stringify(content, null, 2)}\n`], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
