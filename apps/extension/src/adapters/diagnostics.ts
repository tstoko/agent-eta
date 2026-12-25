/**
 * Page structure for making test fixtures, captured only when the user asks for it. Text, addresses,
 * identifiers and classes are left out. Every string in the result comes from a fixed list in this
 * file, so nothing the user or the site wrote can appear in it.
 */
import { isShown } from "./reading.ts";
import type { HealthReport, PageLook, SignalName, SiteProfile, Strategy } from "./types.ts";

const words = (list: string): ReadonlySet<string> => new Set(list.trim().split(/\s+/));

/** Words of interface labels and test ids that may be kept. Everything else becomes `?`. */
export const VOCABULARY = words(`
  a action actions activity add alert an answer answers app area as assistant attach attachment auto bar
  bottom box busy button cancel chat close code composer content continue conversation copy create current
  dictate dictation disabled down dropdown edit editor enabled error extended feedback file files footer
  form generating generation good group header in input instant is label list log main menu message messages
  microphone mode model more new next of open options panel pause play plus preview previous progress prompt
  prompts regenerate reply report research response responses resume retry role root row run running scroll
  search section select selector send sending share show side sidebar skip speech start state status step
  stop stopped stream streaming submit switch switcher tab text textarea textbox thinking thread to toggle
  tool tools top turn turns upload user view voice wait waiting web with write you your bad
`);
const ROLES = words(`
  alert alertdialog application article banner button checkbox combobox complementary contentinfo dialog
  document feed figure form group heading img link list listbox listitem log main menu menubar menuitem
  menuitemradio navigation none note option paragraph presentation progressbar radio radiogroup region
  search separator slider status switch tab tablist tabpanel textbox timer toolbar tooltip
`);
const TAGS = words(`
  main header footer section article div span form fieldset button textarea input label svg p ul ol li h1 h2
  h3 h4 h5 h6 dialog details summary output progress
`);
const STATES = words(`
  true false open closed active inactive on off checked unchecked idle loading busy submitting streaming
  mixed page step polite assertive user assistant system tool
`);
/** Attributes with a small set of possible values. */
const STATE_ATTRIBUTES = [
  "aria-busy",
  "aria-checked",
  "aria-disabled",
  "aria-expanded",
  "aria-hidden",
  "aria-live",
  "aria-pressed",
  "contenteditable",
  "data-is-streaming",
  "data-message-author-role",
  "data-state",
  "data-turn",
] as const;
const PRESENCE_ATTRIBUTES = ["disabled", "hidden"] as const;
const CONTROL_ROLES = words("button textbox alert status log progressbar group region toolbar");
/** Places that list other conversations or people. */
const SKIPPED = "nav, aside, a, [role='navigation'], [role='complementary'], iframe, script, style";
const MAX_ELEMENTS = 1_500;
const MAX_WORDS = 6;

/**
 * Words from the list, `#` for numbers, `?` for the rest. If fewer than half of the words are known,
 * the text was probably not written by the site and is dropped as a whole.
 */
export function maskWords(value: string): string {
  const parts = value
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .toLowerCase()
    .split(/[^\p{L}\p{N}]+/u)
    .filter((part) => part !== "");
  const known = parts.filter((part) => VOCABULARY.has(part)).length;
  if (parts.length === 0) return "";
  if (parts.length > MAX_WORDS || known * 2 < parts.length) return "?";
  const masked = parts.map((part) =>
    VOCABULARY.has(part) ? part : /^\p{N}+$/u.test(part) ? "#" : "?",
  );
  return masked.join(" ");
}

export interface StructureNode {
  tag: string;
  role?: string;
  testid?: string;
  label?: string;
  states?: Record<string, string>;
  shown?: false;
  /** Signals this element was found for, with the strategy. */
  matches?: string[];
  children?: StructureNode[];
}

export interface Diagnostics {
  format: "agent-eta-page-structure";
  version: 1;
  site: string;
  adapter_version: string;
  extension_version: string;
  verified_on_live_site: boolean;
  has_conversation_address: boolean;
  health: HealthReport;
  found: PageLook["found"];
  reading: {
    in_progress: boolean;
    finish_marker: boolean;
    errors: number;
    turn: number;
    answers: number;
    model_label_recognised: boolean;
  };
  truncated: boolean;
  structure: StructureNode[];
}

function describeElement(element: Element, matches: string[]): StructureNode {
  const tag = element.localName;
  const node: StructureNode = { tag: TAGS.has(tag) ? tag : "other" };
  const role = element.getAttribute("role");
  if (role !== null) node.role = ROLES.has(role) ? role : "?";
  const testid = element.getAttribute("data-testid");
  if (testid !== null) node.testid = maskWords(testid);
  const isControl =
    ["button", "textarea", "input"].includes(tag) || (role !== null && CONTROL_ROLES.has(role));
  const label = element.getAttribute("aria-label");
  if (label !== null && isControl) node.label = maskWords(label);
  const states: Record<string, string> = {};
  for (const name of STATE_ATTRIBUTES) {
    const value = element.getAttribute(name);
    if (value !== null) states[name] = value === "" ? "" : STATES.has(value) ? value : "?";
  }
  for (const name of PRESENCE_ATTRIBUTES) if (element.hasAttribute(name)) states[name] = "";
  if (Object.keys(states).length > 0) node.states = states;
  if (!isShown(element)) node.shown = false;
  if (matches.length > 0) node.matches = matches;
  return node;
}

export function captureStructure(
  document: Document,
  site: SiteProfile,
  look: PageLook,
  context: { health: HealthReport; extensionVersion: string; hasConversation: boolean },
): Diagnostics {
  const matches = new Map<Element, string[]>();
  for (const [name, strategies] of Object.entries(site.signals) as [
    SignalName,
    readonly Strategy[],
  ][]) {
    for (const { id, selector } of strategies) {
      for (const element of document.querySelectorAll(selector)) {
        matches.set(element, [...(matches.get(element) ?? []), `${name}:${id}`]);
      }
    }
  }

  let count = 0;
  let truncated = false;
  /** Keeps elements that say something, and drops the plain ones between them. */
  const visit = (parent: Element): StructureNode[] => {
    const nodes: StructureNode[] = [];
    for (const element of parent.children) {
      const own = matches.get(element) ?? [];
      if (own.length === 0 && element.matches(SKIPPED)) continue;
      if (count >= MAX_ELEMENTS) {
        truncated = true;
        break;
      }
      const node = describeElement(element, own);
      const telling =
        own.length > 0 ||
        node.role !== undefined ||
        node.testid !== undefined ||
        node.label !== undefined ||
        node.states !== undefined ||
        ["main", "form", "fieldset", "button", "textarea"].includes(node.tag);
      if (telling) count += 1;
      const children = visit(element);
      if (!telling) {
        nodes.push(...children);
        continue;
      }
      if (children.length > 0) node.children = children;
      nodes.push(node);
    }
    return nodes;
  };

  const { reading, found } = look;
  return {
    format: "agent-eta-page-structure",
    version: 1,
    site: site.id,
    adapter_version: site.adapterVersion,
    extension_version: context.extensionVersion,
    verified_on_live_site: site.verifiedOnLiveSite,
    has_conversation_address: context.hasConversation,
    health: context.health,
    found,
    reading: {
      in_progress: reading.inProgress,
      finish_marker: reading.finishMarker,
      errors: reading.errors,
      turn: reading.turn,
      answers: reading.answers,
      model_label_recognised: reading.modelLabel !== null,
    },
    structure: document.body ? visit(document.body) : [],
    truncated,
  };
}
