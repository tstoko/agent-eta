import { describe, expect, test } from "vitest";
import { place, type Box } from "../src/content/placement.ts";

const VIEW = { width: 1200, height: 800 };
const PANEL = { width: 292, height: 200 };
const box = (left: number, top: number, right: number, bottom: number): Box => ({
  left,
  top,
  right,
  bottom,
});

/** The panel's box for a placement. */
function boxOf(top: number, corner: "right" | "left" = "right"): Box {
  const left = corner === "right" ? VIEW.width - 16 - PANEL.width : 16;
  return box(left, top, left + PANEL.width, top + PANEL.height);
}
const overlaps = (a: Box, b: Box): boolean =>
  a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

describe("place", () => {
  test("stays in its corner when nothing is in the way", () => {
    expect(place("bottom-right", PANEL, VIEW, null)).toBe(504);
    expect(place("bottom-right", PANEL, VIEW, box(200, 700, 800, 780))).toBe(504);
    expect(place("top-right", PANEL, VIEW, box(200, 700, 1190, 780))).toBe(72);
  });

  test.each([
    ["a wide message box at the bottom", "bottom-right", box(200, 640, 1190, 790)],
    ["a message box in the middle of a new chat", "bottom-right", box(200, 380, 1190, 520)],
    ["a tall message box", "bottom-left", box(10, 300, 900, 790)],
    ["a message box at the top", "top-right", box(200, 60, 1190, 160)],
  ] as const)("moves away from %s", (_name, corner, composer) => {
    const top = place(corner, PANEL, VIEW, composer) ?? -1;
    const panel = boxOf(top, corner === "bottom-left" ? "left" : "right");
    expect(overlaps(panel, composer)).toBe(false);
    expect(panel.top).toBeGreaterThanOrEqual(0);
    expect(panel.bottom).toBeLessThanOrEqual(VIEW.height);
  });

  test("without room above or below it asks not to be shown in full", () => {
    expect(place("bottom-right", PANEL, VIEW, box(0, 100, 1200, 720))).toBeNull();
  });
});
