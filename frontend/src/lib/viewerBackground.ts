import type { Theme } from "./theme";

export const DEFAULT_VIEWER_BACKGROUND = "#000000";

/** Each theme's backdrop for the untouched default ("#000000") 3D background. */
export const THEME_VIEWER_BACKGROUND: Readonly<Record<Theme, string>> = {
  dark: "#000000",
  slate: "#c5cad1",
  sage: "#c4cac2",
  clay: "#c2bab0",
};

/**
 * The background actually painted by the viewer. The stored value (sessions, undo, `bg_color`)
 * never changes with the theme; only the untouched default black is swapped by daylight themes.
 */
export function themedViewerBackground(stored: string, theme: Theme, explicit: boolean): string {
  if (!explicit && stored.toLowerCase() === DEFAULT_VIEWER_BACKGROUND) {
    return THEME_VIEWER_BACKGROUND[theme] ?? DEFAULT_VIEWER_BACKGROUND;
  }
  return stored;
}

/** Relative-luminance test for a #rgb / #rrggbb colour (non-hex values count as dark). */
export function isLightBackground(hex: string): boolean {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return false;
  let h = m[1];
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  const n = parseInt(h, 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.5;
}

/** True for a daylight theme backdrop (some, like clay's, sit just under the luminance cut). */
export function isThemeBackdrop(hex: string): boolean {
  const clean = hex.trim().toLowerCase();
  return clean !== DEFAULT_VIEWER_BACKGROUND && Object.values(THEME_VIEWER_BACKGROUND).includes(clean);
}

/** Light-background test used for viewer overlays: luminance, or any daylight theme backdrop. */
export function isLightViewerBackground(hex: string): boolean {
  return isLightBackground(hex) || isThemeBackdrop(hex);
}
