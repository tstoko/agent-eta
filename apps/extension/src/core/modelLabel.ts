/**
 * A model control can also show text the user wrote, for example the name of a custom GPT. A label is
 * therefore kept only if every word is a version number or a known model word. A new product name is
 * reported as unknown until it is added here.
 */
const MODEL_WORDS = new Set([
  "chatgpt",
  "gpt",
  "claude",
  "opus",
  "sonnet",
  "haiku",
  "fable",
  "auto",
  "instant",
  "thinking",
  "extended",
  "deep",
  "research",
  "pro",
  "max",
  "mini",
  "nano",
  "turbo",
  "high",
  "medium",
  "low",
  "light",
  "heavy",
  "standard",
  "fast",
  "legacy",
  "preview",
]);
/** Without one of these or a version, a label such as "ChatGPT" or "Auto" names no model. */
const FAMILIES = new Set(["opus", "sonnet", "haiku", "fable"]);
const VERSION_WORD = /^(gpt-?)?\d{1,2}(\.\d{1,2})?o?$|^o\d(-mini|-pro)?$/;

export function cleanModelLabel(text: string): string | null {
  const label = text.replace(/\s+/g, " ").trim();
  if (label.length === 0 || label.length > 40) return null;
  const words = label.toLowerCase().split(" ");
  if (words.length > 6) return null;
  if (!words.every((word) => MODEL_WORDS.has(word) || VERSION_WORD.test(word))) return null;
  return words.some((word) => FAMILIES.has(word) || VERSION_WORD.test(word)) ? label : null;
}
