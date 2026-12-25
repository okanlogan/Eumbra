/** Pure helpers for resolving active global color legends / scale bars from visible layers. */

import type { BfactorInfo, ColorMethod, RepMethod, WorkbenchRepLayer } from "../types/api";
import { COULOMB_GRADIENT_CSS } from "./coulomb";

export type ActiveLegendKind = "plddt" | "bfactor_thermal" | "bfactor" | "coulomb" | "rainbow";

/**
 * Compute 3Dmol.js `ROYGB` gradient hex color for normalized `t` in [0, 1].
 * Matches `Gradient.ROYGB.valueToHex` (sqrt-eased segments: red -> yellow -> green -> cyan -> blue).
 */
export function roygbHex(tRaw: number): string {
  const t = Math.min(1, Math.max(0, tRaw));
  let r = 0;
  let g = 0;
  let b = 0;
  if (t < 0.25) {
    r = 255;
    g = Math.floor(255 * Math.sqrt(t / 0.25));
  } else if (t < 0.5) {
    r = Math.floor(255 * Math.sqrt(1 - (t - 0.25) / 0.25));
    g = 255;
  } else if (t < 0.75) {
    g = 255;
    b = Math.floor(255 * Math.sqrt((t - 0.5) / 0.25));
  } else {
    g = Math.floor(255 * Math.sqrt(1 - (t - 0.75) / 0.25));
    b = 255;
  }
  const hex = (n: number) => n.toString(16).padStart(2, "0");
  return `#${hex(r)}${hex(g)}${hex(b)}`;
}

function sampleGradientCss(fn: (t: number) => string, steps = 16): string {
  const stops: string[] = [];
  for (let i = 0; i <= steps; i += 1) {
    const t = i / steps;
    stops.push(`${fn(t)} ${Math.round(t * 100)}%`);
  }
  return `linear-gradient(to right, ${stops.join(", ")})`;
}

/** Exact CSS gradient matching 3Dmol `ROYGB` (0 -> 100). */
export const BFACTOR_ROYGB_GRADIENT = sampleGradientCss(roygbHex, 20);

/** Exact CSS gradient matching `pymolColors.ts` `RAINBOW_STOPS` (N -> C). */
export const RAINBOW_SPECTRUM_GRADIENT =
  "linear-gradient(to right, #0044ff, #00e5ff, #26e626, #ffee00, #ff8000, #ff0000)";

export { COULOMB_GRADIENT_CSS };

const LEGEND_ORDER: readonly ActiveLegendKind[] = [
  "plddt",
  "bfactor_thermal",
  "bfactor",
  "coulomb",
  "rainbow",
];

/**
 * Return the deduplicated list of color legends to display for the active object's visible
 * layers in deterministic stack order. Preserves existing pLDDT and thermal gates and scopes
 * Coulomb strictly to visible surface representations.
 */
export function resolveActiveLegends(
  layers: ReadonlyArray<Pick<WorkbenchRepLayer, "visible" | "colorMethod"> & { method?: RepMethod }> | undefined,
  bfactor: BfactorInfo | undefined,
  hasPlddtSummary: boolean
): ActiveLegendKind[] {
  if (!layers || layers.length === 0) return [];
  const active = new Set<ColorMethod>();
  let hasCoulombSurface = false;
  for (const l of layers) {
    if (!l.visible) continue;
    active.add(l.colorMethod);
    if (l.colorMethod === "coulomb" && l.method === "surface") hasCoulombSurface = true;
  }
  const out: ActiveLegendKind[] = [];
  for (const kind of LEGEND_ORDER) {
    if (!active.has(kind)) continue;
    if (kind === "plddt" && !hasPlddtSummary) continue;
    if (kind === "bfactor_thermal" && (!bfactor || bfactor.min === null)) continue;
    if (kind === "coulomb" && !hasCoulombSurface) continue;
    out.push(kind);
  }
  return out;
}
