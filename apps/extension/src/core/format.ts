/** Wording and number formats of the interface (`PRODUCT_SPEC.md` §7). */

const pad = (n: number): string => String(n).padStart(2, "0");

/** `42s`, `12m 03s`, `1h 04m`. */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  if (total < 60) return `${total}s`;
  if (total < 3600) return `${Math.floor(total / 60)}m ${pad(total % 60)}s`;
  return `${Math.floor(total / 3600)}h ${pad(Math.floor((total % 3600) / 60))}m`;
}

type Unit = "sec" | "min" | "h";

/** Coarse on purpose: a range must not suggest precision that it does not have. */
function coarse(seconds: number, round: (n: number) => number): { value: number; unit: Unit } {
  const inSteps = (n: number, step: number): number => round(n / step) * step;
  const inSeconds = Math.max(1, inSteps(seconds, seconds < 10 ? 1 : 5));
  if (inSeconds < 60) return { value: inSeconds, unit: "sec" };
  if (seconds < 5400) return { value: round(seconds / 60), unit: "min" };
  return { value: inSteps(seconds / 3600, 0.5), unit: "h" };
}

const show = ({ value, unit }: { value: number; unit: Unit }): string => `${value} ${unit}`;

/** `6–11 min`, `40 sec–2 min`. Rounded outwards, so the shown range contains the computed one. */
export function formatRange(low: number, high: number): string {
  const from = coarse(low, Math.floor);
  const to = coarse(high, Math.ceil);
  if (from.unit !== to.unit) return `${show(from)}–${show(to)}`;
  return from.value === to.value ? show(to) : `${from.value}–${to.value} ${to.unit}`;
}

export const formatAtLeast = (seconds: number): string => show(coarse(seconds, Math.floor));
export const formatAtMost = (seconds: number): string => show(coarse(seconds, Math.ceil));

export function formatClock(at: number, withSeconds = false, timeZone?: string): string {
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    ...(withSeconds ? { second: "2-digit" } : {}),
    hourCycle: "h23",
    ...(timeZone === undefined ? {} : { timeZone }),
  }).format(at);
}

export const plural = (n: number, one: string, many = `${one}s`): string =>
  `${n} ${n === 1 ? one : many}`;
