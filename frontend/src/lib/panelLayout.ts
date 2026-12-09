/**
 * Pure sizing helpers for the Workbench right panel.
 *
 * While a superposed pair is active the Objects list gets extra room for the pair summary card:
 * visible = max(stored, min(stored + BONUS, cap)). The splitter drags the *visible* height so the
 * handle stays under the cursor; superposeObjectsStoredHeight is the exact inverse used to commit.
 */

export const SUPERPOSE_OBJECTS_BONUS_PX = 128;
export const SUPERPOSE_OBJECTS_MAX_FRACTION = 0.55;

export function superposeObjectsHeightCap(viewportH: number): number {
  return Math.round((viewportH || 900) * SUPERPOSE_OBJECTS_MAX_FRACTION);
}

export function superposeObjectsVisualHeight(storedHeight: number, viewportH: number): number {
  const cap = superposeObjectsHeightCap(viewportH);
  return Math.max(storedHeight, Math.min(storedHeight + SUPERPOSE_OBJECTS_BONUS_PX, cap));
}

/** Stored height whose visible height equals `visual` (clamped to [lo, hi]). */
export function superposeObjectsStoredHeight(
  visual: number,
  viewportH: number,
  lo: number,
  hi: number
): number {
  const cap = superposeObjectsHeightCap(viewportH);
  const stored = visual < cap ? visual - SUPERPOSE_OBJECTS_BONUS_PX : visual;
  return Math.max(lo, Math.min(hi, stored));
}
