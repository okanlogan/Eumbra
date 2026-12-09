/**
 * Pure geometry and dock-state helpers for the detachable / re-dockable Command Console.
 */

export interface FloatingConsoleRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export type FloatingResizeDir = "e" | "w" | "s" | "se" | "sw";

export interface ConsoleDockState {
  detached: boolean;
  dockedHeight: number;
  floatingRect: FloatingConsoleRect;
}

export const MIN_FLOATING_WIDTH = 360;
export const MIN_FLOATING_HEIGHT = 150;
export const HEADER_VISIBLE_MARGIN = 48;
/** Pointer travel (px) before a press on a header/splitter counts as a drag rather than a click. */
export const DRAG_START_THRESHOLD_PX = 3;
/** Gap kept between a resized east/south edge and the window edge. */
export const EDGE_MARGIN = 8;

function clampNum(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v));
}

export function exceedsDragThreshold(dx: number, dy: number): boolean {
  return Math.abs(dx) >= DRAG_START_THRESHOLD_PX || Math.abs(dy) >= DRAG_START_THRESHOLD_PX;
}

export function rectsEqual(a: FloatingConsoleRect, b: FloatingConsoleRect): boolean {
  return a.x === b.x && a.y === b.y && a.width === b.width && a.height === b.height;
}

/**
 * Parse a persisted floating rect (raw localStorage string). Anything that is not a plain
 * object yields null; non-finite fields are dropped so createInitialConsoleDockState falls
 * back to defaults for them.
 */
export function parseStoredFloatingRect(raw: string | null): Partial<FloatingConsoleRect> | null {
  if (!raw) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
  const src = parsed as Record<string, unknown>;
  const out: Partial<FloatingConsoleRect> = {};
  for (const key of ["x", "y", "width", "height"] as const) {
    const v = src[key];
    if (typeof v === "number" && Number.isFinite(v)) out[key] = v;
  }
  return Object.keys(out).length > 0 ? out : null;
}

export function computeDefaultFloatingRect(viewportW: number, viewportH: number): FloatingConsoleRect {
  const safeW = Math.max(MIN_FLOATING_WIDTH + 48, viewportW || 1280);
  const safeH = Math.max(MIN_FLOATING_HEIGHT + 120, viewportH || 800);
  const width = clampNum(Math.round(safeW * 0.5), MIN_FLOATING_WIDTH, 760);
  const height = clampNum(240, MIN_FLOATING_HEIGHT, Math.max(MIN_FLOATING_HEIGHT, safeH - 120));
  const x = clampNum(76, 12, Math.max(12, safeW - width - 24));
  const y = clampNum(safeH - height - 56, 48, Math.max(48, safeH - HEADER_VISIBLE_MARGIN));
  return { x, y, width, height };
}

export function clampFloatingRect(
  rect: FloatingConsoleRect,
  viewportW: number,
  viewportH: number
): FloatingConsoleRect {
  const safeW = Math.max(MIN_FLOATING_WIDTH + 32, viewportW || 1280);
  const safeH = Math.max(MIN_FLOATING_HEIGHT + 72, viewportH || 800);
  const maxWidth = Math.max(MIN_FLOATING_WIDTH, safeW - 24);
  const maxHeight = Math.max(MIN_FLOATING_HEIGHT, safeH - 64);
  const width = clampNum(Math.round(rect.width), MIN_FLOATING_WIDTH, maxWidth);
  const height = clampNum(Math.round(rect.height), MIN_FLOATING_HEIGHT, maxHeight);
  const x = clampNum(Math.round(rect.x), 8, Math.max(8, safeW - Math.min(width, 160)));
  const y = clampNum(Math.round(rect.y), 36, Math.max(36, safeH - HEADER_VISIBLE_MARGIN));
  return { x, y, width, height };
}

/** Persisted detached flag: only an explicit "1" / "true" restores a floating console. */
export function parseStoredDetached(raw: string | null): boolean {
  return raw === "1" || raw === "true";
}

export function createInitialConsoleDockState(
  dockedHeight: number,
  savedRect?: Partial<FloatingConsoleRect> | null,
  viewportW = 1280,
  viewportH = 800,
  detached = false
): ConsoleDockState {
  const fallback = computeDefaultFloatingRect(viewportW, viewportH);
  const candidate: FloatingConsoleRect = {
    x: typeof savedRect?.x === "number" && Number.isFinite(savedRect.x) ? savedRect.x : fallback.x,
    y: typeof savedRect?.y === "number" && Number.isFinite(savedRect.y) ? savedRect.y : fallback.y,
    width:
      typeof savedRect?.width === "number" && Number.isFinite(savedRect.width)
        ? savedRect.width
        : fallback.width,
    height:
      typeof savedRect?.height === "number" && Number.isFinite(savedRect.height)
        ? savedRect.height
        : fallback.height,
  };
  return {
    detached,
    dockedHeight,
    floatingRect: clampFloatingRect(candidate, viewportW, viewportH),
  };
}

export function detachConsole(
  state: ConsoleDockState,
  currentDockedHeight: number,
  viewportW: number,
  viewportH: number
): ConsoleDockState {
  return {
    detached: true,
    dockedHeight: currentDockedHeight,
    floatingRect: clampFloatingRect(state.floatingRect, viewportW, viewportH),
  };
}

export function dockConsole(state: ConsoleDockState): ConsoleDockState {
  return {
    ...state,
    detached: false,
  };
}

export function moveFloatingRect(
  rect: FloatingConsoleRect,
  dx: number,
  dy: number,
  viewportW: number,
  viewportH: number
): FloatingConsoleRect {
  return clampFloatingRect(
    {
      ...rect,
      x: rect.x + dx,
      y: rect.y + dy,
    },
    viewportW,
    viewportH
  );
}

export function resizeFloatingRect(
  rect: FloatingConsoleRect,
  dir: FloatingResizeDir,
  dx: number,
  dy: number,
  viewportW: number,
  viewportH: number
): FloatingConsoleRect {
  let { x, y, width, height } = rect;
  const vw = viewportW || 1280;
  const vh = viewportH || 800;
  const maxWidth = Math.max(MIN_FLOATING_WIDTH, vw - 24);
  const maxHeight = Math.max(MIN_FLOATING_HEIGHT, vh - 64);
  // Growing the east/south edge stops at the window edge so the handle being dragged stays
  // reachable (a rect that was already larger is never shrunk by this cap).
  const eastCap = Math.max(MIN_FLOATING_WIDTH, rect.width, vw - EDGE_MARGIN - rect.x);
  const southCap = Math.max(MIN_FLOATING_HEIGHT, rect.height, vh - EDGE_MARGIN - rect.y);

  if (dir === "e" || dir === "se") {
    width = clampNum(Math.round(rect.width + dx), MIN_FLOATING_WIDTH, Math.min(maxWidth, eastCap));
  }
  if (dir === "w" || dir === "sw") {
    const rightEdge = rect.x + rect.width;
    const nextWidth = clampNum(Math.round(rect.width - dx), MIN_FLOATING_WIDTH, maxWidth);
    x = clampNum(rightEdge - nextWidth, 8, Math.max(8, rightEdge - MIN_FLOATING_WIDTH));
    width = rightEdge - x;
  }
  if (dir === "s" || dir === "se" || dir === "sw") {
    height = clampNum(Math.round(rect.height + dy), MIN_FLOATING_HEIGHT, Math.min(maxHeight, southCap));
  }

  return clampFloatingRect({ x, y, width, height }, viewportW, viewportH);
}
