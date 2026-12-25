/**
 * Theme-aware Plotly chrome.
 *
 * Every Eumbra chart builds its layout with the dark umber chrome colours below (paper, plot area,
 * text, grid, axis lines). Instead of threading a theme through each chart, `installPlotTheme()`
 * wraps `Plotly.newPlot` / `Plotly.react` once: in light mode those exact chrome hex values are
 * swapped for their parchment counterparts, and on a theme switch every live chart is re-themed in
 * place. Only these chrome colours are mapped (bijectively), so scientific data palettes (pLDDT,
 * B-factor, SS tracks, category series, colour scales) are never touched.
 */
import Plotly from "plotly.js-dist-min";
import { getTheme, subscribeTheme } from "./theme";
import { themePlotValue } from "./plotChrome";

export { PLOT_CHROME, plotChromeRole, themePlotValue } from "./plotChrome";

type PlotFn = (el: unknown, data?: unknown, layout?: unknown, config?: unknown) => unknown;

let installed = false;
// The caller's config per chart, so a re-theme keeps `responsive`, `displaylogo`, etc.
const configs = new WeakMap<object, unknown>();

/** Install once (main.tsx), before any chart renders. Safe to call repeatedly. */
export function installPlotTheme(): void {
  if (installed) return;
  installed = true;
  const P = Plotly as unknown as Record<string, unknown> & { react: PlotFn; newPlot: PlotFn };
  const origReact = P.react.bind(Plotly) as PlotFn;
  const origNewPlot = P.newPlot.bind(Plotly) as PlotFn;
  const wrap =
    (orig: PlotFn): PlotFn =>
    (el, data, layout, config) => {
      const theme = getTheme();
      if (el && typeof el === "object") configs.set(el, config);
      return orig(el, themePlotValue(data, theme), themePlotValue(layout, theme), config);
    };
  try {
    P.react = wrap(origReact);
    P.newPlot = wrap(origNewPlot);
  } catch {
    return; // frozen module object: charts keep the dark chrome
  }

  subscribeTheme(() => {
    if (typeof document === "undefined") return;
    const theme = getTheme();
    document.querySelectorAll<HTMLElement>(".js-plotly-plot").forEach((gd) => {
      const g = gd as HTMLElement & { data?: unknown; layout?: unknown };
      if (!g.data || !g.layout || !configs.has(g)) return;
      try {
        void origReact(g, themePlotValue(g.data, theme), themePlotValue(g.layout, theme), configs.get(g));
      } catch {
        // a chart being torn down: ignore
      }
    });
  });
}
