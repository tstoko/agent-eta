/**
 * Site-independent lifecycle of one conversation page: a state machine without I/O. It is fed with
 * what an adapter saw, each signal carrying its own time, and returns canonical events.
 *
 * Rule of the whole module: an ending that was not observed is never reported as a completion.
 */
import type { Instant } from "./clock.ts";
import {
  PROVIDERS,
  SOURCE_TYPE,
  TASK_CATEGORY,
  TASK_TYPE,
  sourceName,
  type CanonicalEvent,
  type EndReason,
  type EventAttributes,
  type EventStatus,
  type EventType,
  type SiteId,
  type StartBasis,
} from "./events.ts";

/** One look at the page. Contains no text except a model label that passed `cleanModelLabel`. */
export interface PageReading {
  /** The conversation area exists, so absence of something means something. */
  ready: boolean;
  /** The page shows that an answer is being produced. */
  inProgress: boolean;
  /** The newest turn is an answer, and the page shows it as finished. */
  finishMarker: boolean;
  /** Number of error messages shown. */
  errors: number;
  /** Position of the newest request; 0 without one. */
  turn: number;
  /** Number of answers shown. */
  answers: number;
  modelLabel: string | null;
  /** The adapter no longer recognises the page. */
  broken: boolean;
}

export const INTERRUPTIONS = ["observation_gap", "clock_changed"] as const;
export type Interruption = (typeof INTERRUPTIONS)[number];
export type LeaveReason = "navigated_away" | "page_closed";
export const DETACH_REASONS = ["navigated_away", "page_closed", "conversation_not_shown"] as const;
export type DetachReason = (typeof DETACH_REASONS)[number];

/** A task that was left open and may still be in progress. */
export interface ResumableTask {
  taskId: string;
  startedAt: number | null;
  turn: number | null;
  modelId: string | null;
  lastSequence: number;
  lastObservedAt: number;
  visibleSeconds: number;
  interrupted: Interruption | null;
}

export type Signal = Instant &
  (
    | {
        kind: "enter";
        runId: string;
        openTask: ResumableTask | null;
        /** Another tab reports the open task; this one only shows it. */
        passive: boolean;
        visible: boolean;
      }
    | { kind: "leave"; reason: LeaveReason }
    /** `activity`: the conversation changed since the last look. */
    | { kind: "page"; reading: PageReading; activity: boolean }
    | { kind: "submit" | "stop" | "escape" }
    | { kind: "visibility"; visible: boolean }
  );

export type Effect =
  | { kind: "event"; event: CanonicalEvent }
  | {
      kind: "detached";
      taskId: string;
      reason: DetachReason;
      lastObservedAt: number;
      visibleSeconds: number;
      interrupted: Interruption | null;
    }
  /** An answer was requested, but the page never showed it in progress. */
  | { kind: "progress_signal_missing" };

export type Outcome = "completed" | "failed" | "cancelled" | "unknown";

export interface TaskView {
  taskId: string;
  startedAt: number | null;
  firstSeenAt: number;
  /** Set once ended. For an unknown ending: the last moment it was seen in progress. */
  endedAt: number | null;
  outcome: Outcome | null;
  endReason: EndReason | null;
  lastObservedAt: number;
  visibleSeconds: number;
  interrupted: Interruption | null;
  /** Since when nothing has changed although the page was visible. */
  quietSince: number;
  modelId: string | null;
  turn: number | null;
}

export interface DetectorView {
  phase: "idle" | "submitted" | "running" | "resuming" | "ended";
  runId: string | null;
  passive: boolean;
  task: TaskView | null;
}

export interface DetectorOptions {
  site: SiteId;
  adapterVersion: string;
  extensionVersion: string;
  newId: (prefix: "evt" | "task") => string;
}

/** Longest time a recognised gesture waits for the page to confirm it. */
const CONFIRM_MS = 8_000;
/** Without a new request on the page, a press explains a start only this soon after it. */
const PRESS_MS = 2_000;
/** An idle page must have been watched this long before a start without a gesture is dated. */
const IDLE_WATCH_MS = 3_000;
/** The in-progress sign flickers between phases; an ending must hold this long. */
const SETTLE_MS = 1_500;
/** How long to wait for evidence of a finish once the answer is no longer in progress. */
const EVIDENCE_MS = 10_000;
const START_SIGNAL_MS = 30_000;
/** A stop press explains an ending that follows this soon. */
const STOP_MS = 10_000;
const ESCAPE_MS = 2_000;
const PROGRESS_EVERY_MS = 60_000;
/** The page is read every second; browsers slow hidden tabs down to once a minute. */
const MAX_GAP_VISIBLE_MS = 15_000;
const MAX_GAP_HIDDEN_MS = 90_000;
/** Drift between the clocks: positive after sleep, negative when the time was set back. */
const MAX_DRIFT_MS = 5_000;
/** A page may repaint only once it is shown again; what appears this soon after is not dated. */
const REPAINT_MS = 3_000;
const MAX_UNDATED_MS = 5_000;
/** The position of the request may still be rendered this long after the start. */
const TURN_FIXED_MS = 5_000;
const RESUME_MS = 8_000;
const RESUME_LOADING_MS = 30_000;

interface Baseline {
  turn: number;
  answers: number;
  errors: number;
}

interface EndedCandidate {
  at: number;
  dated: boolean;
  visibleSeconds: number;
}

interface ActiveTask extends TaskView {
  confirmedAt: number;
  sequence: number;
  basis: StartBasis | null;
  baseline: Baseline;
  sawInProgress: boolean;
  lastProgressAt: number;
  stopAt: number | null;
  escapeAt: number | null;
  submitAt: number | null;
  mismatchSince: number | null;
  /** First moment the answer was no longer in progress. */
  endedCandidate: EndedCandidate | null;
}

export class LifecycleDetector {
  readonly #options: DetectorOptions;
  #runId: string | null = null;
  #phase: DetectorView["phase"] = "idle";
  #passive = false;
  #task: ActiveTask | null = null;
  #visible = true;
  #visibleSince = 0;
  #previous: Instant | null = null;
  #lastGap: { at: number; kind: Interruption } | null = null;
  #baseline: Baseline = { turn: 0, answers: 0, errors: 0 };
  #modelLabel: string | null = null;
  #idleSince: number | null = null;
  #joinSince: number | null = null;
  /** The answer in progress was deleted by the user and must not be recorded again. */
  #ignoring = false;
  #submitAt: number | null = null;
  #resumeSince = 0;
  #resumeIdleSince: number | null = null;
  #effects: Effect[] = [];

  constructor(options: DetectorOptions) {
    this.#options = options;
  }

  handle(signal: Signal): Effect[] {
    this.#effects = [];
    this.#passTime(signal);
    switch (signal.kind) {
      case "enter":
        this.#enter(signal);
        break;
      case "leave":
        this.#leave(signal.reason);
        break;
      case "page":
        this.#page(signal.at, signal.reading, signal.activity);
        break;
      case "submit":
        if ((this.#phase === "running" || this.#phase === "resuming") && this.#task) {
          this.#task.submitAt = signal.at;
        } else {
          this.#submitAt = signal.at;
          this.#phase = "submitted";
        }
        break;
      case "stop":
        if (this.#task) this.#task.stopAt = signal.at;
        break;
      case "escape":
        if (this.#task) this.#task.escapeAt = signal.at;
        break;
      case "visibility":
        if (signal.visible && !this.#visible) {
          this.#visibleSince = signal.at;
          if (this.#task) this.#task.quietSince = signal.at;
        }
        this.#visible = signal.visible;
        break;
    }
    return this.#effects;
  }

  /** The user deleted the stored task: stop reporting it. */
  forget(): void {
    this.#ignoring = this.#phase === "running" || this.#phase === "resuming";
    this.#task = null;
    this.#passive = false;
    this.#phase = "idle";
    this.#submitAt = null;
    this.#idleSince = null;
  }

  /** Another tab already reports the current task. */
  yieldTask(): void {
    this.#passive = true;
  }

  view(): DetectorView {
    const task = this.#task;
    return {
      phase: this.#phase,
      runId: this.#runId,
      passive: this.#passive,
      task: task && {
        taskId: task.taskId,
        startedAt: task.startedAt,
        firstSeenAt: task.firstSeenAt,
        endedAt: task.endedAt,
        outcome: task.outcome,
        endReason: task.endReason,
        lastObservedAt: task.lastObservedAt,
        visibleSeconds: task.visibleSeconds,
        interrupted: task.interrupted,
        quietSince: task.quietSince,
        modelId: task.modelId,
        turn: task.turn,
      },
    };
  }

  #passTime(now: Instant): void {
    const previous = this.#previous;
    this.#previous = { at: now.at, mono: now.mono };
    if (!previous) return;
    const wall = now.at - previous.at;
    const drift = wall - (now.mono - previous.mono);
    const longest = this.#visible ? MAX_GAP_VISIBLE_MS : MAX_GAP_HIDDEN_MS;
    let kind: Interruption | null = null;
    if (drift < -MAX_DRIFT_MS || wall < -1_000) kind = "clock_changed";
    else if (drift > MAX_DRIFT_MS || wall > longest) kind = "observation_gap";
    const task = this.#running();
    if (kind) {
      this.#lastGap = { at: previous.at, kind };
      this.#idleSince = null;
      this.#submitAt = null;
      if (this.#phase === "submitted") this.#phase = "idle";
      if (task) {
        task.interrupted ??= kind;
        task.quietSince = now.at;
      }
    } else if (task && this.#visible) {
      task.visibleSeconds += Math.max(0, wall) / 1000;
    }
  }

  #running(): ActiveTask | null {
    return this.#phase === "running" ? this.#task : null;
  }

  #enter(signal: Extract<Signal, { kind: "enter" }>): void {
    this.#runId = signal.runId;
    this.#ignoring = false;
    this.#visible = signal.visible;
    this.#visibleSince = signal.at;
    this.#baseline = { turn: 0, answers: 0, errors: 0 };
    this.#modelLabel = null;
    this.#idleSince = null;
    this.#joinSince = null;
    this.#submitAt = null;
    this.#task = null;
    this.#phase = "idle";
    this.#passive = signal.passive;
    const open = signal.openTask;
    if (!open) return;
    const gap = this.#lastGap;
    const missed = gap && open.startedAt !== null && gap.at >= open.startedAt ? gap.kind : null;
    this.#phase = "resuming";
    this.#resumeSince = signal.at;
    this.#resumeIdleSince = null;
    this.#task = {
      ...this.#newTask(open.taskId, open.startedAt, open.lastObservedAt),
      confirmedAt: open.startedAt ?? open.lastObservedAt,
      lastObservedAt: open.lastObservedAt,
      quietSince: signal.at,
      modelId: open.modelId,
      turn: open.turn,
      sequence: open.lastSequence,
      visibleSeconds: open.visibleSeconds,
      interrupted: open.interrupted ?? missed,
      sawInProgress: true,
    };
  }

  #leave(reason: LeaveReason): void {
    if (this.#phase === "running" || this.#phase === "resuming") this.#detach(reason);
    this.#task = null;
    this.#phase = "idle";
    this.#submitAt = null;
    this.#runId = null;
  }

  #detach(reason: DetachReason): void {
    const task = this.#task;
    if (!task || this.#passive) return;
    this.#effects.push({
      kind: "detached",
      taskId: task.taskId,
      reason,
      lastObservedAt: task.lastObservedAt,
      visibleSeconds: task.visibleSeconds,
      interrupted: task.interrupted,
    });
  }

  #page(at: number, reading: PageReading, activity: boolean): void {
    if (this.#runId === null) return;
    if (reading.broken) {
      if (this.#phase === "running") this.#endUnknown(at, "page_not_recognised");
      return;
    }
    if (!reading.ready) return;
    if (this.#phase === "resuming") this.#resume(at, reading);
    if (this.#phase === "running") this.#observe(at, reading, activity);
    if (this.#phase === "submitted") this.#confirm(at, reading);
    if (this.#phase === "idle" || this.#phase === "ended") this.#watch(at, reading);
  }

  #watch(at: number, reading: PageReading): void {
    if (!reading.inProgress) {
      this.#ignoring = false;
      this.#idleSince ??= at;
      this.#joinSince = null;
      this.#remember(reading);
      return;
    }
    if (this.#ignoring) return;
    if (this.#idleSince !== null && at - this.#idleSince >= IDLE_WATCH_MS) {
      this.#start(at, at, "observed_transition", reading);
      return;
    }
    // Leftovers of the previous conversation can be on screen for a moment.
    this.#joinSince ??= at;
    if (at - this.#joinSince >= SETTLE_MS) this.#start(at, null, "not_observed", reading);
  }

  #remember(reading: PageReading): void {
    this.#baseline = { turn: reading.turn, answers: reading.answers, errors: reading.errors };
    this.#modelLabel = reading.modelLabel;
  }

  #confirm(at: number, reading: PageReading): void {
    const submitted = this.#submitAt;
    if (submitted === null) {
      this.#phase = "idle";
    } else if (reading.inProgress || reading.turn > this.#baseline.turn) {
      const isItsEffect = reading.turn > this.#baseline.turn || at - submitted <= PRESS_MS;
      if (isItsEffect) this.#start(at, submitted, "user_gesture", reading);
      else this.#start(at, at, "observed_transition", reading);
      this.#observe(at, reading, true);
    } else if (at - submitted > CONFIRM_MS) {
      this.#submitAt = null;
      this.#phase = "idle";
    }
  }

  #newTask(taskId: string, startedAt: number | null, seenAt: number): ActiveTask {
    return {
      taskId,
      startedAt,
      firstSeenAt: startedAt ?? seenAt,
      confirmedAt: seenAt,
      endedAt: null,
      outcome: null,
      endReason: null,
      lastObservedAt: startedAt ?? seenAt,
      visibleSeconds: 0,
      interrupted: null,
      quietSince: seenAt,
      modelId: null,
      turn: null,
      sequence: -1,
      basis: null,
      baseline: this.#baseline,
      sawInProgress: false,
      lastProgressAt: seenAt,
      stopAt: null,
      escapeAt: null,
      submitAt: null,
      mismatchSince: null,
      endedCandidate: null,
    };
  }

  #start(at: number, startedAt: number | null, basis: StartBasis, reading: PageReading): void {
    this.#passive = false;
    this.#ignoring = false;
    this.#phase = "running";
    this.#submitAt = null;
    this.#idleSince = null;
    this.#joinSince = null;
    const task = this.#newTask(this.#options.newId("task"), startedAt, at);
    task.basis = basis;
    task.modelId = this.#modelLabel ?? reading.modelLabel;
    task.turn = reading.turn > 0 ? reading.turn : null;
    task.sawInProgress = reading.inProgress;
    if (startedAt !== null && this.#visible) task.visibleSeconds = (at - startedAt) / 1000;
    this.#task = task;
    if (startedAt === null) this.#emit("task_progress", "running", at, at);
    else this.#emit("task_started", "running", startedAt, at);
  }

  #observe(at: number, reading: PageReading, activity: boolean): void {
    const task = this.#task;
    if (!task) return;
    if (this.#isOtherRequest(task, at, reading)) return;
    if (activity) task.quietSince = Math.max(task.quietSince, at);
    if (reading.inProgress) {
      task.sawInProgress = true;
      task.endedCandidate = null;
      // A retry removes the old message; the next one is new even if the number is the same.
      const errors = Math.min(task.baseline.errors, reading.errors);
      task.baseline = { ...task.baseline, errors };
      const live = this.#visible ? at - this.#visibleSince >= REPAINT_MS : activity;
      if (!live || task.interrupted) return;
      task.lastObservedAt = Math.max(task.lastObservedAt, at);
      if (activity && at - task.lastProgressAt >= PROGRESS_EVERY_MS) {
        task.lastProgressAt = at;
        this.#emit("task_progress", "running", at, at);
      }
      return;
    }
    if (!task.sawInProgress) {
      const answered = reading.finishMarker && reading.answers > task.baseline.answers;
      if (!answered && reading.errors <= task.baseline.errors) {
        if (at - task.confirmedAt >= START_SIGNAL_MS) {
          this.#endUnknown(at, "no_progress_signal");
          if (!this.#passive) this.#effects.push({ kind: "progress_signal_missing" });
        }
        return;
      }
    }
    task.endedCandidate ??= {
      at,
      dated: this.#isDated(task, at),
      visibleSeconds: task.visibleSeconds,
    };
    this.#decide(at, task, task.endedCandidate, reading);
  }

  /** Whether an ending first seen now can also be said to have happened now. */
  #isDated(task: ActiveTask, at: number): boolean {
    const repainting = this.#visible && at - this.#visibleSince < REPAINT_MS;
    return !repainting || this.#visibleSince - task.lastObservedAt <= MAX_UNDATED_MS;
  }

  #isOtherRequest(task: ActiveTask, at: number, reading: PageReading): boolean {
    if (task.turn === null || at - task.confirmedAt < TURN_FIXED_MS) {
      const next = task.submitAt !== null && task.turn !== null && reading.turn > task.turn;
      if (!next) {
        if (reading.turn > 0) task.turn = Math.max(task.turn ?? 0, reading.turn);
        return false;
      }
    }
    if (reading.turn === task.turn) {
      task.mismatchSince = null;
      return false;
    }
    if (reading.turn > (task.turn ?? 0)) {
      const submitted = task.submitAt;
      const superseded = submitted !== null && at - submitted <= CONFIRM_MS;
      this.#endUnknown(at, superseded ? "superseded" : "conversation_changed");
      if (superseded) this.#start(at, submitted, "user_gesture", reading);
      return true;
    }
    // Fewer requests than before: the page is probably still rendering.
    task.mismatchSince ??= at;
    if (at - task.mismatchSince >= EVIDENCE_MS) this.#endUnknown(at, "conversation_changed");
    return true;
  }

  #decide(at: number, task: ActiveTask, candidate: EndedCandidate, reading: PageReading): void {
    if (at - candidate.at < SETTLE_MS) return;
    const within = (then: number | null, ms: number): boolean =>
      then !== null && candidate.at - then <= ms;
    const stopped = within(task.stopAt, STOP_MS);
    const failed = reading.errors > task.baseline.errors;
    // An error next to a finished answer is contradictory, and so is neither of them.
    if (!stopped && failed === reading.finishMarker) {
      if (at - candidate.at >= EVIDENCE_MS) this.#endUnknown(at, "no_finish_evidence");
      return;
    }
    if (task.interrupted) this.#endUnknown(at, task.interrupted);
    else if (!candidate.dated) this.#endUnknown(at, "finish_time_not_verified");
    else if (stopped) this.#end(at, candidate.at, "cancelled", null);
    else if (failed) this.#end(at, candidate.at, "failed", null);
    else if (within(task.escapeAt, ESCAPE_MS)) this.#endUnknown(at, "possibly_stopped");
    else this.#end(at, candidate.at, "completed", null);
    this.#idleSince = candidate.at;
    this.#remember(reading);
  }

  #resume(at: number, reading: PageReading): void {
    const task = this.#task;
    if (!task) return;
    const known = task.turn;
    if (known !== null && reading.turn > known) {
      const submitted = task.submitAt;
      this.#endUnknown(at, "superseded");
      if (submitted !== null && at - submitted <= CONFIRM_MS) {
        this.#start(at, submitted, "user_gesture", reading);
      }
      return;
    }
    const loading = reading.turn === 0 || (known !== null && reading.turn < known);
    if (loading) {
      if (at - this.#resumeSince >= RESUME_LOADING_MS) {
        this.#detach("conversation_not_shown");
        this.#task = null;
        this.#phase = "idle";
      }
      return;
    }
    if (reading.inProgress) {
      this.#phase = "running";
      this.#visibleSince = at;
      task.quietSince = at;
      task.baseline = { turn: 0, answers: 0, errors: 0 };
      task.lastProgressAt = at;
      return;
    }
    this.#resumeIdleSince ??= at;
    if (at - this.#resumeIdleSince >= RESUME_MS) {
      this.#endUnknown(at, "ended_while_not_observed");
      this.#idleSince = this.#resumeIdleSince;
      this.#remember(reading);
    }
  }

  #endUnknown(at: number, reason: EndReason): void {
    const task = this.#task;
    if (task) this.#end(at, task.lastObservedAt, "unknown", reason);
  }

  #end(at: number, endedAt: number, outcome: Outcome, reason: EndReason | null): void {
    const task = this.#task;
    if (!task) return;
    task.endedAt = endedAt;
    task.visibleSeconds = task.endedCandidate?.visibleSeconds ?? task.visibleSeconds;
    task.outcome = outcome;
    task.endReason = reason;
    if (outcome !== "unknown") task.lastObservedAt = endedAt;
    this.#phase = "ended";
    this.#idleSince = null;
    // There is no canonical event for an unknown ending. The task stays open for every reader.
    const type = outcome === "unknown" ? "task_progress" : (`task_${outcome}` as const);
    this.#emit(type, outcome, endedAt, at);
  }

  #emit(type: EventType, status: EventStatus, occurredAt: number, observedAt: number): void {
    const task = this.#task;
    if (!task || this.#passive || this.#runId === null) return;
    const { site, adapterVersion, extensionVersion, newId } = this.#options;
    task.sequence += 1;
    const attributes: EventAttributes = {
      adapter_version: adapterVersion,
      extension_version: extensionVersion,
    };
    if (task.sequence === 0 && task.basis) attributes.start_basis = task.basis;
    if (task.endReason) attributes.end_reason = task.endReason;
    if (task.turn !== null) attributes.conversation_turn = task.turn;
    if (task.sequence > 0) {
      attributes.page_visible_seconds = Math.round(task.visibleSeconds * 10) / 10;
    }
    if (task.modelId !== null) attributes.model_id_basis = "visible_label";
    this.#effects.push({
      kind: "event",
      event: {
        schema_version: "1.0",
        event_id: newId("evt"),
        run_id: this.#runId,
        task_id: task.taskId,
        source_type: SOURCE_TYPE,
        source_name: sourceName(site),
        source_confidence: "observed",
        provider: PROVIDERS[site],
        model_id: task.modelId,
        task_type: TASK_TYPE,
        task_category: TASK_CATEGORY,
        event_type: type,
        status,
        occurred_at: new Date(occurredAt).toISOString(),
        observed_at: new Date(observedAt).toISOString(),
        sequence: task.sequence,
        attributes,
      },
    });
  }
}
