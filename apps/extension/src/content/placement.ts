import type { PanelCorner } from "../storage/settings.ts";

export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}
interface Size {
  width: number;
  height: number;
}

const SIDE = 16;
const FROM_BOTTOM = 96;
const FROM_TOP = 72;
const GAP = 12;
const EDGE = 8;

/**
 * Distance of the panel from the top of the window, so that it never lies on the message box with its
 * send and stop buttons. `null` if there is no such place.
 */
export function place(
  corner: PanelCorner,
  panel: Size,
  view: Size,
  composer: Box | null,
): number | null {
  const home =
    corner === "top-right" ? FROM_TOP : Math.max(EDGE, view.height - FROM_BOTTOM - panel.height);
  if (composer === null) return home;
  const left = corner === "bottom-left" ? SIDE : view.width - SIDE - panel.width;
  if (composer.right <= left || composer.left >= left + panel.width) return home;
  const isFree = (top: number): boolean =>
    top >= EDGE &&
    top + panel.height <= view.height - EDGE &&
    (top + panel.height + GAP <= composer.top || top >= composer.bottom + GAP);
  const above = composer.top - GAP - panel.height;
  const below = composer.bottom + GAP;
  return [home, above, below].find(isFree) ?? null;
}
