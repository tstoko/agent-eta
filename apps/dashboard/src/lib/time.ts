/** Times and durations as text (`PRODUCT_SPEC.md` §7). Ranges are coarse on purpose. */

export type Zone = "local" | "utc";

const pad = (n: number): string => String(n).padStart(2, "0");

/** `42s`, `12m 03s`, `1h 04m`, `3d 02h`. */
export function formatDuration(seconds: number): string {
  if (seconds > 0 && seconds < 1) return "<1s";
  const total = Math.max(0, Math.floor(seconds));
  if (total < 60) return `${total}s`;
  if (total < 3600) return `${Math.floor(total / 60)}m ${pad(total % 60)}s`;
  if (total < 86_400)
    return `${Math.floor(total / 3600)}h ${pad(Math.floor((total % 3600) / 60))}m`;
  return `${Math.floor(total / 86_400)}d ${pad(Math.floor((total % 86_400) / 3600))}h`;
}

type Unit = "sec" | "min" | "h" | "days";

function coarse(seconds: number, round: (n: number) => number): { value: number; unit: Unit } {
  const inSteps = (n: number, step: number): number => round(n / step) * step;
  const inSeconds = Math.max(0, inSteps(seconds, seconds < 10 ? 1 : 5));
  if (inSeconds < 60) return { value: inSeconds, unit: "sec" };
  if (seconds < 5400) return { value: Math.max(1, round(seconds / 60)), unit: "min" };
  if (seconds < 172_800) return { value: inSteps(seconds / 3600, 0.5), unit: "h" };
  return { value: inSteps(seconds / 86_400, 0.5), unit: "days" };
}

const show = ({ value, unit }: { value: number; unit: Unit }): string => `${value} ${unit}`;

/** `6–11 min`, `40 sec–2 min`, `up to 5 sec`. Rounded outwards, so it contains the exact range. */
export function formatRange(low: number, high: number): string {
  const from = coarse(Math.max(0, low), Math.floor);
  const to = coarse(Math.max(0, high), Math.ceil);
  if (from.value === 0) return `up to ${show(to.value === 0 ? { value: 1, unit: "sec" } : to)}`;
  if (from.unit !== to.unit) return `${show(from)}–${show(to)}`;
  return from.value === to.value ? show(to) : `${from.value}–${to.value} ${to.unit}`;
}

export const formatAtLeast = (seconds: number): string => show(coarse(seconds, Math.floor));

/** `about 3 min`: one coarse number, for things that are not estimates of a finish. */
export const formatAbout = (seconds: number): string => show(coarse(Math.abs(seconds), Math.round));

const zoneOption = (zone: Zone): { timeZone?: string } =>
  zone === "utc" ? { timeZone: "UTC" } : {};

export function formatClock(at: number, zone: Zone, seconds = false): string {
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    ...(seconds ? { second: "2-digit" } : {}),
    hourCycle: "h23",
    ...zoneOption(zone),
  }).format(at);
}

export function formatDay(at: number, zone: Zone): string {
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    ...zoneOption(zone),
  }).format(at);
}

/** Time of day, with the date when it is not today. */
export function formatMoment(at: number, now: number, zone: Zone, seconds = false): string {
  const clock = formatClock(at, zone, seconds);
  const day = formatDay(at, zone);
  return day === formatDay(now, zone) ? clock : `${day}, ${clock}`;
}

export function formatFull(at: number, zone: Zone): string {
  const text = new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeStyle: "medium",
    ...zoneOption(zone),
  }).format(at);
  return `${text} ${zone === "utc" ? "UTC" : "local time"}`;
}

const MINUTE = 60_000;

/**
 * `14:30–14:35`. Seconds only for a narrow range within the next minutes; otherwise whole minutes,
 * rounded outwards, so that the range shown contains the computed one.
 */
export function formatWindow(from: number, to: number, now: number, zone: Zone): string {
  const seconds = to - from < 2 * MINUTE && Math.abs(to - now) < 3 * MINUTE;
  if (!seconds) {
    from = Math.floor(from / MINUTE) * MINUTE;
    to = Math.ceil(to / MINUTE) * MINUTE;
  }
  const start = formatMoment(from, now, zone, seconds);
  const sameDay = formatDay(from, zone) === formatDay(to, zone);
  const end = sameDay ? formatClock(to, zone, seconds) : formatMoment(to, now, zone, seconds);
  return start === end ? start : `${start}–${end}`;
}

export const parseTime = (value: string | null | undefined): number | null =>
  value === null || value === undefined ? null : Date.parse(value);

export const plural = (n: number, one: string, many = `${one}s`): string =>
  `${n.toLocaleString("en")} ${n === 1 ? one : many}`;
