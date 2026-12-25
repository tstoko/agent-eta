/** Small decisions of the page about data and privacy. */

/** Whether a file that ends like this is a complete export: its last line says so. */
export function exportEnd(tail: string): boolean {
  const last = tail.trimEnd().split("\n").at(-1) ?? "";
  try {
    return (JSON.parse(last) as { type?: unknown }).type === "end";
  } catch {
    return false;
  }
}

export function periodText(days: number | null): string {
  if (days === null) return "Until somebody deletes them";
  if (days === 365) return "1 year";
  return days === 1 ? "1 day" : `${days} days`;
}
