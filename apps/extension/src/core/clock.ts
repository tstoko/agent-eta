/** One instant on both clocks. The monotonic one does not count sleep on most systems. */
export interface Instant {
  /** Milliseconds since the epoch. */
  at: number;
  /** Milliseconds on a clock that is never adjusted. */
  mono: number;
}

export type Clock = () => Instant;

export const systemClock: Clock = () => ({ at: Date.now(), mono: performance.now() });
