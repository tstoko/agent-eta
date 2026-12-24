import type { HealthReport, PageLook, SignalName, SiteProfile } from "./types.ts";

/** A page may take this long to load before something missing means anything. */
const PATIENCE_MS = 10_000;

/** Judges whether the adapter still understands the page. */
export class HealthMonitor {
  readonly #site: SiteProfile;
  #missingSince: number | null = null;
  #weakSince: number | null = null;
  #progressUnseen = false;
  #status: HealthReport = { status: "starting", missing: [] };

  constructor(site: SiteProfile) {
    this.#site = site;
  }

  get report(): HealthReport {
    return this.#status;
  }

  /** Another page was opened; it gets its own time to load. */
  reset(): void {
    this.#missingSince = null;
    this.#weakSince = null;
    if (!this.#progressUnseen) this.#status = { status: "starting", missing: [] };
  }

  /** A request was answered without any sign of progress: finishes would be missed. */
  progressUnseen(): void {
    this.#progressUnseen = true;
    this.#status = { status: "broken", missing: ["stop_control", "streaming"] };
  }

  update(at: number, look: PageLook, conversation: string | null, visible: boolean): HealthReport {
    const { found, reading } = look;
    if (reading.inProgress) this.#progressUnseen = false;
    if (this.#progressUnseen) return this.#status;

    const missing: SignalName[] = [];
    if (found.composer.length === 0) missing.push("composer");
    if (conversation !== null && found.request_turn.length === 0) missing.push("request_turn");
    // A hidden tab may not have rendered yet.
    if (missing.length === 0 || !visible) this.#missingSince = null;
    else this.#missingSince ??= at;
    if (this.#missingSince !== null) {
      if (at - this.#missingSince >= PATIENCE_MS) this.#status = { status: "broken", missing };
      return this.#status;
    }
    if (missing.length > 0) return this.#status;

    const weak: SignalName[] = (["composer", "request_turn", "answer_turn"] as const).filter(
      (name) => {
        const primary = this.#site.signals[name][0];
        return found[name].length > 0 && primary !== undefined && !found[name].includes(primary.id);
      },
    );
    if (!reading.inProgress && conversation !== null) {
      // Harmless for a request that failed, but if it stays, finishes cannot be verified.
      if (found.answer_turn.length === 0) weak.push("answer_turn");
      else if (!reading.finishMarker) weak.push("finished_controls");
    }
    if (weak.length === 0) {
      this.#weakSince = null;
      this.#status = { status: "ok", missing: [] };
    } else {
      this.#weakSince ??= at;
      if (at - this.#weakSince >= PATIENCE_MS) this.#status = { status: "degraded", missing: weak };
    }
    return this.#status;
  }
}
