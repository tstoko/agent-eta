/**
 * Time of one forecast over 5,000 observations. Not a test: run it by hand with
 * `node packages/local_predictor/tests/bench.ts`.
 */

import { forecast, type Observation, type TaskContext } from "../src/index.ts";

const NOW = Date.UTC(2026, 5, 1, 12);
const SIZE = 5000;
const QUANTILES = [0.5, 0.8, 0.9];

function history(models: number, groups: number): Observation[] {
  return Array.from({ length: SIZE }, (_, i) => ({
    observationId: `conversation-${i % groups}:turn-${i}`,
    targetType: "agent_run",
    durationSeconds: 1 + ((i * 7919) % 99_991) / 250,
    outcome: i % 11 === 3 ? "open" : i % 13 === 5 ? "stopped" : "completed",
    availableAt: NOW - ((i * 104_729) % 100_003) * 60_000,
    stratum: "browser_observed",
    taskCategory: "chat",
    provider: "provider",
    modelId: `model-${i % models}`,
    numeric: { input_tokens: (i * 31) % 50_021, input_bytes: (i * 127) % 200_003 },
    categorical: { tool_name: i % 3 === 0 ? "search" : "none" },
    group: `conversation-${i % groups}`,
  }));
}

const task = (modelId: string): TaskContext => ({
  targetType: "agent_run",
  asOf: NOW,
  elapsedActiveSeconds: 30,
  stratum: "browser_observed",
  taskCategory: "chat",
  provider: "provider",
  modelId,
  numeric: { input_tokens: 2000, input_bytes: 9000 },
  categorical: { tool_name: "search" },
  group: "conversation-3",
  excludeId: null,
});

const scenarios: [string, Observation[], TaskContext][] = [
  ["one model (every cohort holds nearly everything)", history(1, 2), task("model-0")],
  ["five models, 200 conversations", history(5, 200), task("model-1")],
  ["200 models, unseen model", history(200, 200), task("new-model")],
];

for (const [name, observations, context] of scenarios) {
  const times: number[] = [];
  let reason: string | null = null;
  for (let run = 0; run < 61; run++) {
    const start = performance.now();
    reason = forecast(context, observations, QUANTILES).detail;
    times.push(performance.now() - start);
  }
  const [first = 0, ...warm] = times;
  warm.sort((a, b) => a - b);
  const at = (share: number) => (warm[Math.floor(share * (warm.length - 1))] ?? 0).toFixed(1);
  console.log(
    `${name}: first ${first.toFixed(1)} ms, median ${at(0.5)} ms, p95 ${at(0.95)} ms` +
      (reason ? ` (${reason})` : ""),
  );
}
