/**
 * App theme: "dark" (Dark Espresso, the default) or one of three low-glare daylight themes
 * ("slate", "sage", "clay").
 *
 * The choice lives in localStorage (`eumbra_theme`) and on `<html data-theme>`, with
 * `<html data-theme-tone="light|dark">` for rules shared by every daylight theme; index.css swaps
 * the colour tokens. Every Eumbra window (main Workbench, pop-out Console, Fovea Plots) follows a change
 * live: same-origin windows get the `storage` event, and a BroadcastChannel covers hosts where
 * storage events do not cross native windows.
 */
import { useSyncExternalStore } from "react";

export type Theme = "dark" | "slate" | "sage" | "clay";

export interface ThemeOption {
  id: Theme;
  label: string;
  swatch: string;
  isLight: boolean;
}

export const THEME_OPTIONS: readonly ThemeOption[] = [
  { id: "dark", label: "Dark Espresso", swatch: "#161210", isLight: false },
  { id: "slate", label: "Studio Slate", swatch: "#cfd4da", isLight: true },
  { id: "sage", label: "Soft Sage", swatch: "#d0d5ce", isLight: true },
  { id: "clay", label: "Warm Clay", swatch: "#cdc5bc", isLight: true },
];

export const THEMES: readonly Theme[] = THEME_OPTIONS.map((o) => o.id);

export function isLightTheme(theme: Theme): boolean {
  return theme !== "dark";
}

export const THEME_STORAGE_KEY = "eumbra_theme";
const CHANNEL_NAME = "eumbra-theme-sync";

/** Unknown / missing values give "dark"; the legacy binary "light" maps to "slate". */
export function parseTheme(raw: string | null | undefined): Theme {
  if (raw === "light") return "slate";
  return (THEMES as readonly string[]).includes(raw ?? "") ? (raw as Theme) : "dark";
}

function readStoredTheme(): Theme {
  try {
    return parseTheme(localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    return "dark";
  }
}

let current: Theme = typeof window === "undefined" ? "dark" : readStoredTheme();
const listeners = new Set<() => void>();
let channel: BroadcastChannel | null = null;
let installed = false;

function applyToDocument(theme: Theme): void {
  if (typeof document === "undefined") return;
  const tone = isLightTheme(theme) ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.themeTone = tone;
  document.documentElement.style.colorScheme = tone;
}

function commit(theme: Theme): void {
  if (theme === current) {
    applyToDocument(theme);
    return;
  }
  current = theme;
  applyToDocument(theme);
  listeners.forEach((fn) => fn());
}

export function getTheme(): Theme {
  return current;
}

/** Apply the stored theme and start cross-window sync. Call once, before the first render. */
export function installTheme(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  current = readStoredTheme();
  applyToDocument(current);
  window.addEventListener("storage", (e) => {
    if (e.key === THEME_STORAGE_KEY) commit(parseTheme(e.newValue));
  });
  try {
    channel = new BroadcastChannel(CHANNEL_NAME);
    channel.onmessage = (e: MessageEvent) => {
      const t = (e.data as { theme?: string } | null)?.theme;
      if (typeof t === "string") commit(parseTheme(t));
    };
  } catch {
    channel = null;
  }
}

export function setTheme(theme: Theme): void {
  const next = parseTheme(theme);
  try {
    localStorage.setItem(THEME_STORAGE_KEY, next);
  } catch {
    // ignore storage errors
  }
  commit(next);
  try {
    channel?.postMessage({ theme: next });
  } catch {
    // ignore
  }
}


export function subscribeTheme(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** React hook: the active theme; re-renders on any change, including from other windows. */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribeTheme, getTheme, () => "dark");
}
