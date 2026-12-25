// Generated from docs/openapi.json by `npm run types`. Do not edit.

export interface BlockerOut {
  task_id: string | null;
  task_key: string | null;
  status: string;
}

export interface BottleneckOut {
  task_id: string | null;
  task_key: string | null;
  criticality: number;
  critical_seconds: number;
}

export interface CalibrationExclusions {
  still_open: number;
  not_successful: number;
  superseded_by_retry: number;
  generated_after_finish: number;
}

export interface CalibrationOut {
  workspace_id: string;
  selection: "first" | "last" | "all";
  truncated: boolean;
  definitions: Record<string, string>;
  target_types: Record<string, TargetCalibration>;
}

export interface ChangedRun {
  run_id: string;
  workflow_id: string | null;
  status: string;
  event_count: number;
}

export interface ChangedTask {
  task_id: string;
  run_id: string;
  status: string;
  attempt: number;
  end_reason: string | null;
}

export interface ChangedWorkflow {
  workflow_id: string;
  revision: number;
}

export interface ChangesOut {
  seq: number;
  as_of: string;
  runs: (ChangedRun)[];
  tasks: (ChangedTask)[];
  workflows: (ChangedWorkflow)[];
  truncated: boolean;
}

export interface CohortLevelOut {
  level: string;
  n_completed: number;
  n_stopped: number;
  n_unfinished: number;
  effective_sample_size: number;
  share: number;
}

export interface CohortOut {
  level: string | null;
  n_completed: number;
  n_stopped: number;
  n_unfinished: number;
  n_groups: number;
  levels: (CohortLevelOut)[];
  nearest_models: (string)[];
}

export interface CriticalPathOut {
  tasks: (TaskRef)[];
  share: number;
}

export interface CurrentTaskForecast {
  forecast_id: string;
  basis: "task" | "workflow";
  as_of: string;
  attempt: number;
  status: string;
  predicted_start_at: Record<string, string | null>;
  predicted_finish_at: Record<string, string | null>;
  remaining_seconds: Record<string, number | null>;
  active_remaining_seconds: Record<string, number | null> | null;
  elapsed_active_seconds: number | null;
  waiting_for: (UpstreamOut)[];
  limited_by: (LimitOut)[];
  reason: "insufficient_history" | "unknown" | "blocked" | "finished" | null;
  reason_detail: string | null;
  confidence_label: "none" | "limited_history" | "medium";
  confidence_reason: string | null;
  assumptions: (string)[];
  effective_sample_size: number;
  cohort_level: string | null;
  cohort: CohortOut | null;
  method: string;
  predictor_version: string;
  up_to_date: boolean;
}

export interface CurrentWorkflowForecast {
  forecast_id: string;
  run_id: string;
  as_of: string;
  graph_revision: number;
  remaining_seconds: Record<string, number | null>;
  predicted_finish_at: Record<string, string | null>;
  reason: "insufficient_history" | "unknown" | "blocked" | "finished" | null;
  reason_detail: string | null;
  up_to_date: boolean;
}

export interface DeletedRunOut {
  run_id: string;
  runs: number;
  tasks: number;
  events: number;
  task_forecasts: number;
  workflow_forecasts: number;
  forecasts_of_other_runs: number;
  runs_still_naming_it: number;
}

export interface DependencyOut {
  upstream_task_id: string;
  downstream_task_id: string;
  type: "finish_to_start";
}

export interface EventList {
  items: (EventOut)[];
  limit: number;
  offset: number;
  total: number;
}

export interface EventOut {
  event_id: string;
  event_type: string;
  occurred_at: string;
  observed_at: string;
  received_at: string;
  sequence: number | null;
  payload: Record<string, unknown>;
}

export interface ForecastChange {
  task_id: string | null;
  task_key: string | null;
  kind: "first_forecast" | "time_elapsed" | "task_added" | "task_removed" | "task_reported" | "task_status" | "task_overtaken" | "pool_changed" | "dependency_added" | "dependency_removed" | "capacity_changed" | "graph_revised" | "history_changed" | "version_changed";
  detail: string;
}

export interface ForecastMetrics {
  n: number;
  mae_seconds: number;
  median_ae_seconds: number;
  mean_bias_seconds: number;
  median_bias_seconds: number;
  quantiles: Record<string, QuantileScore>;
  intervals: Record<string, IntervalScore>;
}

export interface GraphDependency {
  upstream: string;
  downstream: string;
}

export interface GraphPool {
  name: string;
  capacity: number;
}

export interface GraphTask {
  key: string;
  agent_id: string | null;
  task_type: TaskType | null;
  task_category: string | null;
  source_type: SourceType | null;
  source_name: string | null;
  provider: string | null;
  model_id: string | null;
  resource_pool: string | null;
  input_tokens: number | null;
  input_bytes: number | null;
  tool_name: string | null;
  complexity_bucket: "small" | "medium" | "large" | "xlarge" | null;
}

export interface IntervalScore {
  n: number;
  coverage: number;
  mean_width_seconds: number;
}

export interface LimitOut {
  task_id: string | null;
  task_key: string | null;
  reason: "insufficient_history" | "unknown" | "blocked";
  reason_detail: string;
  share: number;
}

export interface PreviousForecast {
  forecast_id: string;
  as_of: string;
  predicted_finish_at: Record<string, string | null>;
}

export interface QuantileScore {
  n: number;
  coverage: number;
  pinball: number;
}

export interface RetentionOut {
  run_days: number | null;
  forecast_days: number | null;
  updated_at: string | null;
  checked_every_seconds: number | null;
  last_checked_at: string | null;
}

export interface RetentionPreview {
  runs: number;
  events: number;
  forecasts: number;
  open_runs_kept: number;
}

export interface RunDetail {
  run_id: string;
  workflow_id: string | null;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  last_event_at: string | null;
  event_count: number;
  tasks: (TaskOut)[];
  dependencies: (DependencyOut)[];
}

export interface RunForecast {
  forecast_id: string;
  run_id: string;
  as_of: string;
  graph_revision: number;
  remaining_seconds: Record<string, number | null>;
  predicted_finish_at: Record<string, string | null>;
  reason: "insufficient_history" | "unknown" | "blocked" | "finished" | null;
  reason_detail: string | null;
  changes: (ForecastChange)[];
  p50_shift_seconds: number | null;
}

export interface RunForecastHistory {
  items: (RunForecast)[];
  total: number;
  status: string;
  actual_finished_at: string | null;
}

export interface RunList {
  items: (RunOut)[];
  limit: number;
  offset: number;
  total: number;
}

export interface RunOut {
  run_id: string;
  workflow_id: string | null;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  last_event_at: string | null;
  event_count: number;
}

export interface SessionOut {
  workspace_id: string;
  workspace_name: string;
  auth_mode: "local" | "api_key";
  scopes: ("ingest" | "read" | "admin")[];
  server_version: string;
  as_of: string;
}

export interface SharedTrainingOut {
  allowed: boolean;
  decided_at: string | null;
  statement: string;
  statement_version: string;
  in_use: false;
}

export type SourceType = "browser_observed" | "sdk_instrumented" | "otel_imported" | "manual" | "public_dataset" | "customer_import" | "benchmark_run";

export interface StoredData {
  workspace_id: string;
  as_of: string;
  runs: number;
  tasks: number;
  events: number;
  workflows: number;
  task_forecasts: number;
  workflow_forecasts: number;
  deleted_runs: number;
  oldest_run_at: string | null;
}

export interface StoredTaskForecast {
  forecast_id: string;
  basis: "task" | "workflow";
  as_of: string;
  attempt: number;
  status: string;
  predicted_start_at: Record<string, string | null>;
  predicted_finish_at: Record<string, string | null>;
  remaining_seconds: Record<string, number | null>;
  active_remaining_seconds: Record<string, number | null> | null;
  elapsed_active_seconds: number | null;
  waiting_for: (UpstreamOut)[];
  limited_by: (LimitOut)[];
  reason: "insufficient_history" | "unknown" | "blocked" | "finished" | null;
  reason_detail: string | null;
  confidence_label: "none" | "limited_history" | "medium";
  confidence_reason: string | null;
  assumptions: (string)[];
  effective_sample_size: number;
  cohort_level: string | null;
  cohort: CohortOut | null;
  method: string;
  predictor_version: string;
}

export interface TargetCalibration {
  n_forecasts: number;
  abstention_rate: number;
  n_scored: number;
  excluded: CalibrationExclusions;
  metrics: ForecastMetrics | null;
  segments: Record<string, Record<string, ForecastMetrics>>;
}

export interface TaskDetail {
  task_id: string;
  run_id: string;
  workflow_id: string | null;
  parent_task_id: string | null;
  agent_id: string | null;
  status: string;
  attempt: number;
  queued_at: string | null;
  first_started_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  last_event_at: string | null;
  active_duration_seconds: number | null;
  waiting_seconds: number | null;
  blocked_seconds: number | null;
  source_type: string | null;
  source_name: string | null;
  provider: string | null;
  model_id: string | null;
  task_type: string | null;
  task_category: string | null;
  event_count: number;
  task_key: string | null;
  resource_pool: string | null;
  active_seconds: number | null;
  active_since: string | null;
  idle_since: string | null;
  end_reason: string | null;
  upstream_task_ids: (string)[];
  anomalies: (string)[];
  events: (EventOut)[];
}

export interface TaskFilterValues {
  source_types: (string)[];
  providers: (string)[];
  model_ids: (string)[];
  task_types: (string)[];
}

export interface TaskForecastBatch {
  as_of: string;
  forecasts: Record<string, CurrentTaskForecast>;
  computed: number;
}

export interface TaskForecastHistory {
  items: (StoredTaskForecast)[];
  total: number;
  status: string;
  attempt: number;
  actual_finished_at: string | null;
}

export interface TaskList {
  items: (TaskListItem)[];
  limit: number;
  offset: number;
  total: number;
  as_of: string;
}

export interface TaskListItem {
  task_id: string;
  run_id: string;
  workflow_id: string | null;
  parent_task_id: string | null;
  agent_id: string | null;
  status: string;
  attempt: number;
  queued_at: string | null;
  first_started_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  last_event_at: string | null;
  active_duration_seconds: number | null;
  waiting_seconds: number | null;
  blocked_seconds: number | null;
  source_type: string | null;
  source_name: string | null;
  provider: string | null;
  model_id: string | null;
  task_type: string | null;
  task_category: string | null;
  event_count: number;
  task_key: string | null;
  resource_pool: string | null;
  active_seconds: number | null;
  active_since: string | null;
  idle_since: string | null;
  end_reason: string | null;
  upstream_task_ids: (string)[];
  anomalies: (string)[];
  workflow_name: string | null;
  waiting_for: (BlockerOut)[];
  forecast: CurrentTaskForecast | null;
}

export interface TaskOut {
  task_id: string;
  run_id: string;
  workflow_id: string | null;
  parent_task_id: string | null;
  agent_id: string | null;
  status: string;
  attempt: number;
  queued_at: string | null;
  first_started_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  last_event_at: string | null;
  active_duration_seconds: number | null;
  waiting_seconds: number | null;
  blocked_seconds: number | null;
  source_type: string | null;
  source_name: string | null;
  provider: string | null;
  model_id: string | null;
  task_type: string | null;
  task_category: string | null;
  event_count: number;
  task_key: string | null;
  resource_pool: string | null;
  active_seconds: number | null;
  active_since: string | null;
  idle_since: string | null;
  end_reason: string | null;
  upstream_task_ids: (string)[];
  anomalies: (string)[];
}

export interface TaskRef {
  task_id: string | null;
  task_key: string | null;
}

export type TaskType = "model_call" | "agent_run" | "tool_call" | "user_defined";

export interface UpstreamOut {
  task_id: string | null;
  task_key: string | null;
  status: string;
  predicted_finish_at: Record<string, string | null>;
}

export interface WorkflowDependencyOut {
  upstream: TaskRef;
  downstream: TaskRef;
  type: "finish_to_start";
  source: "graph" | "event";
  provenance: "declared" | "framework_trace" | "inferred_low_confidence";
  constrains: boolean;
}

export interface WorkflowDetail {
  workflow_id: string;
  name: string;
  graph: WorkflowGraphOut | null;
  run: RunOut | null;
  tasks: (WorkflowTaskState)[];
  dependencies: (WorkflowDependencyOut)[];
  omitted_finished_tasks: number;
  latest_forecast: WorkflowForecastOut | null;
}

export interface WorkflowForecastOut {
  forecast_id: string | null;
  target_type: "workflow";
  workflow_id: string;
  run_id: string | null;
  status: string | null;
  as_of: string;
  graph_revision: number;
  predicted_finish_at: Record<string, string | null>;
  remaining_seconds: Record<string, number | null>;
  support: number;
  reason: "insufficient_history" | "unknown" | "blocked" | "finished" | null;
  reason_detail: string | null;
  limited_by: (LimitOut)[];
  actual_finished_at: string | null;
  tasks: (WorkflowTaskForecast)[];
  dependencies: (WorkflowDependencyOut)[];
  omitted_finished_tasks: number;
  bottlenecks: (BottleneckOut)[];
  critical_path: CriticalPathOut;
  changes: (ForecastChange)[];
  affected_tasks: (TaskRef)[];
  previous: PreviousForecast | null;
  p50_shift_seconds: number | null;
  confidence_label: "none" | "limited_history";
  confidence_reason: string;
  assumptions: (string)[];
  simulated_runs: number;
  seed: number | null;
  method: string;
  duration_method: string;
  simulator_version: string;
  predictor_version: string;
}

export interface WorkflowGraphOut {
  workflow_id: string;
  name: string;
  revision: number;
  tasks: (GraphTask)[];
  dependencies: (GraphDependency)[];
  pools: (GraphPool)[];
  created_at: string | null;
}

export interface WorkflowList {
  items: (WorkflowListItem)[];
  limit: number;
  offset: number;
  total: number;
  as_of: string;
}

export interface WorkflowListItem {
  workflow_id: string;
  name: string | null;
  revision: number;
  runs: number;
  open_runs: number;
  last_event_at: string | null;
  latest_run: RunOut | null;
  forecast: CurrentWorkflowForecast | null;
}

export interface WorkflowTaskForecast {
  task_id: string | null;
  task_key: string | null;
  planned: boolean;
  target_type: string | null;
  status: string;
  attempt: number;
  agent_id: string | null;
  parent_task_id: string | null;
  resource_pool: string | null;
  started_at: string | null;
  finished_at: string | null;
  counts_towards_completion: boolean;
  source_type: string | null;
  source_name: string | null;
  provider: string | null;
  model_id: string | null;
  end_reason: string | null;
  predicted_start_at: Record<string, string | null>;
  predicted_finish_at: Record<string, string | null>;
  remaining_seconds: Record<string, number | null>;
  waiting_for: (UpstreamOut)[];
  slot_wait_share: number;
  criticality: number;
  critical_seconds: number;
  support: number;
  reason: "insufficient_history" | "unknown" | "blocked" | "finished" | null;
  reason_detail: string | null;
  limited_by: (LimitOut)[];
  effective_sample_size: number;
  cohort_level: string | null;
}

export interface WorkflowTaskState {
  task_id: string | null;
  task_key: string | null;
  planned: boolean;
  target_type: string | null;
  status: string;
  attempt: number;
  agent_id: string | null;
  parent_task_id: string | null;
  resource_pool: string | null;
  started_at: string | null;
  finished_at: string | null;
  counts_towards_completion: boolean;
  source_type: string | null;
  source_name: string | null;
  provider: string | null;
  model_id: string | null;
  end_reason: string | null;
}
