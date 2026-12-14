/**
 * Pure dock-state helpers for the docked / native-pop-out Command Console and layout splitters.
 */

export interface ConsoleDockState {
  /** True while the console is open in its dedicated native / browser pop-out window. */
  detached: boolean;
  /** Height (px) of the docked bottom console pane when docked. */
  dockedHeight: number;
  /** Remembered Always-on-Top preference for the native pop-out console window. */
  onTop: boolean;
}

export const MIN_DOCKED_CONSOLE_HEIGHT = 90;
export const MAX_DOCKED_CONSOLE_HEIGHT = 420;
export const DEFAULT_DOCKED_CONSOLE_HEIGHT = 150;

/** Pointer travel (px) before a press on a splitter counts as a drag rather than a click. */
export const DRAG_START_THRESHOLD_PX = 3;

export function exceedsDragThreshold(dx: number, dy: number): boolean {
  return Math.abs(dx) >= DRAG_START_THRESHOLD_PX || Math.abs(dy) >= DRAG_START_THRESHOLD_PX;
}

export function clampDockedConsoleHeight(height: number): number {
  if (!Number.isFinite(height)) return DEFAULT_DOCKED_CONSOLE_HEIGHT;
  return Math.max(
    MIN_DOCKED_CONSOLE_HEIGHT,
    Math.min(MAX_DOCKED_CONSOLE_HEIGHT, Math.round(height))
  );
}

/** Persisted boolean flag ("1" / "true") from localStorage. */
export function parseStoredConsoleFlag(raw: string | null): boolean {
  return raw === "1" || raw === "true";
}

export function createInitialConsoleDockState(
  dockedHeight = DEFAULT_DOCKED_CONSOLE_HEIGHT,
  onTop = false,
  detached = false
): ConsoleDockState {
  return {
    detached: Boolean(detached),
    dockedHeight: clampDockedConsoleHeight(dockedHeight),
    onTop: Boolean(onTop),
  };
}

export function detachConsole(
  state: ConsoleDockState,
  currentDockedHeight = state.dockedHeight
): ConsoleDockState {
  return {
    ...state,
    detached: true,
    dockedHeight: clampDockedConsoleHeight(currentDockedHeight),
  };
}

export function dockConsole(state: ConsoleDockState): ConsoleDockState {
  if (!state.detached) return state;
  return {
    ...state,
    detached: false,
  };
}

export function setConsoleOnTopPref(
  state: ConsoleDockState,
  onTop: boolean
): ConsoleDockState {
  const next = Boolean(onTop);
  if (state.onTop === next) return state;
  return {
    ...state,
    onTop: next,
  };
}
