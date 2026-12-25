import type { SiteId } from "../core/events.ts";
import { chatgpt } from "./chatgpt.ts";
import { claude } from "./claude.ts";
import type { SiteProfile } from "./types.ts";

export const SITES: Readonly<Record<SiteId, SiteProfile>> = { chatgpt, claude };

export const siteForOrigin = (origin: string): SiteProfile | null =>
  Object.values(SITES).find((site) => site.origin === origin) ?? null;
