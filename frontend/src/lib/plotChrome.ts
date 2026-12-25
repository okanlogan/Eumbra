/** Pure Plotly chrome colour mapping (no Plotly import, so it runs in the Node self-tests). */
import type { Theme } from "./theme";

export type PlotChromeRole =
  | "paper"
  | "plotArea"
  | "bodyText"
  | "titleText"
  | "secondaryText"
  | "tickText"
  | "grid"
  | "axisLine"
  | "zeroLine";

/**
 * Chart chrome per theme, by role. Every chart is authored with the dark values; any chrome hex
 * from any theme maps back to its role, so a chart can move freely between all four themes.
 * Every hex must belong to exactly one role (the self-tests check this).
 */
export const PLOT_CHROME: Readonly<Record<Theme, Readonly<Record<PlotChromeRole, string>>>> = {
  dark: {
    paper: "#120e0c",
    plotArea: "#0c0908",
    bodyText: "#ece3dc",
    titleText: "#f2eae4",
    secondaryText: "#d6c8bd",
    tickText: "#b0a195",
    grid: "#29201b",
    axisLine: "#362b24",
    zeroLine: "#4a3b31",
  },
  slate: {
    paper: "#cfd4da",
    plotArea: "#e2e6eb",
    bodyText: "#2c333d",
    titleText: "#111418",
    secondaryText: "#3a424d",
    tickText: "#4f5866",
    grid: "#c3c9d1",
    axisLine: "#818b98",
    zeroLine: "#6b7582",
  },
  sage: {
    paper: "#d0d5ce",
    plotArea: "#e2e6e0",
    bodyText: "#2e3832",
    titleText: "#121714",
    secondaryText: "#3c4740",
    tickText: "#505c54",
    grid: "#c3c9c1",
    axisLine: "#828c80",
    zeroLine: "#6c766a",
  },
  clay: {
    paper: "#cdc5bc",
    plotArea: "#dfd9d1",
    bodyText: "#302721",
    titleText: "#14100d",
    secondaryText: "#3e342d",
    tickText: "#52453c",
    grid: "#c1b8ae",
    axisLine: "#807569",
    zeroLine: "#6a5f54",
  },
};

/** Any theme's chrome hex (lower-case) -> its role. */
const ROLE_BY_HEX: ReadonlyMap<string, PlotChromeRole> = (() => {
  const m = new Map<string, PlotChromeRole>();
  for (const table of Object.values(PLOT_CHROME)) {
    for (const [role, hex] of Object.entries(table) as [PlotChromeRole, string][]) {
      m.set(hex.toLowerCase(), role);
    }
  }
  return m;
})();

/** Role of a chrome colour (any theme), or undefined for non-chrome colours (data palettes). */
export function plotChromeRole(hex: string): PlotChromeRole | undefined {
  return ROLE_BY_HEX.get(hex.toLowerCase());
}

/** Deep copy of `value` with chrome hex strings mapped to `theme`. Other values are kept as-is. */
export function themePlotValue<T>(value: T, theme: Theme): T {
  const table = PLOT_CHROME[theme] ?? PLOT_CHROME.dark;
  const walk = (v: unknown, depth: number): unknown => {
    if (typeof v === "string") {
      const role = ROLE_BY_HEX.get(v.toLowerCase());
      return role ? table[role] : v;
    }
    if (depth > 12 || v === null || typeof v !== "object") return v;
    if (ArrayBuffer.isView(v)) return v; // typed arrays (heatmap z) are data, never chrome
    if (Array.isArray(v)) {
      // Large numeric arrays are data: skip them cheaply.
      if (v.length > 64 && typeof v[0] === "number") return v;
      return v.map((x) => walk(x, depth + 1));
    }
    const out: Record<string, unknown> = {};
    for (const [k, x] of Object.entries(v as Record<string, unknown>)) {
      // Trace data / colour scales are scientific encodings: pass through untouched.
      if (k === "x" || k === "y" || k === "z" || k === "colorscale" || k === "customdata") {
        out[k] = x;
      } else {
        out[k] = walk(x, depth + 1);
      }
    }
    return out;
  };
  return walk(value, 0) as T;
}
