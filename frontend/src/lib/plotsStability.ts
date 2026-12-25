import { RAMA_CLASSES, type EditorSessionBrief, type RamachandranPoint, type RamaClass } from "../types/api";

export const CONTACT_CUTOFF = { min: 2, max: 30 };
// A window owns one cutoff shared by the slider, commands and both export paths.
export function nextContactCutoff(current: number, requested: number | undefined) {
  return requested !== undefined && requested >= CONTACT_CUTOFF.min && requested <= CONTACT_CUTOFF.max
    ? requested : current;
}
export const RSA_MAX = 1.5;
export type RamaClassFilter = "All" | RamaClass;
export type RamaAllContourMode = "union" | "general";

/**
 * Piecewise-linear monotonic normalization of a single Top8000 probability `score` onto a shared
 * threshold scale so `allowed -> 1.0` and `favored -> 2.0` for every residue class:
 *   - `[0, allowed)`     -> `[0, 1)` (Outlier)
 *   - `[allowed, favored)` -> `[1, 2)` (Allowed)
 *   - `[favored, 1]`     -> `[2, 3]` (Favored)
 * The pointwise maximum gives union membership at each sampled node. Plotly interpolates
 * the displayed Allowed (`>= 1`) and Favored (`>= 2`) isolines between those nodes.
 */
function normalizeRamaScore(score: number, allowed: number, favored: number): number {
  if (score <= 0) return 0;
  if (score < allowed) return allowed > 0 ? score / allowed : 1;
  if (score < favored) return favored > allowed ? 1 + (score - allowed) / (favored - allowed) : 2;
  const top = 1 - favored;
  return top > 0 ? 2 + Math.min(1, (score - favored) / top) : 3;
}

export function buildRamaUnionContour(
  contours: Partial<Record<RamaClass, number[][]>>,
  thresholds: Partial<Record<RamaClass, { favored: number; allowed: number }>>,
): { z: number[][]; allowed: number; favored: number } | null {
  const entries: Array<{ grid: number[][]; allowed: number; favored: number }> = [];
  for (const cls of RAMA_CLASSES) {
    const grid = contours[cls];
    const thr = thresholds[cls];
    if (grid?.length && grid[0]?.length && thr) {
      entries.push({ grid, allowed: thr.allowed, favored: thr.favored });
    }
  }
  if (!entries.length) return null;
  const rows = entries[0].grid.length;
  const cols = entries[0].grid[0].length;
  const z: number[][] = Array.from({ length: rows }, () => new Array<number>(cols).fill(0));
  for (const { grid, allowed, favored } of entries) {
    if (grid.length !== rows) continue;
    for (let y = 0; y < rows; y += 1) {
      const src = grid[y];
      const dst = z[y];
      for (let x = 0; x < cols; x += 1) {
        const v = normalizeRamaScore(src[x], allowed, favored);
        if (v > dst[x]) dst[x] = v;
      }
    }
  }
  return { z, allowed: 1, favored: 2 };
}

export function ramaSelection(points: RamachandranPoint[], filter: RamaClassFilter) {
  const rows = filter === "All" ? points : points.filter(p => p.type === filter);
  const outliers = rows.filter(p => p.region === "Outlier");
  const favored = rows.filter(p => p.region === "Favored").length;
  const percent = (count: number) => rows.length ? (100 * count / rows.length).toFixed(2) + "%" : "—";
  return {
    rows, outliers,
    favoredPct: percent(favored),
    allowedPct: percent(rows.length - favored - outliers.length),
    outlierPct: percent(outliers.length),
  };
}

// Histogram bins are left-inclusive, with +180 included in the last bin.
export function ramaBinCenter(angle: number) {
  return Math.min(175, -175 + 10 * Math.floor((angle + 180) / 10));
}

export function choosePlotSession(
  list: Pick<EditorSessionBrief, "session_id" | "editable">[],
  preferred: string,
) {
  return list.find(s => s.session_id === preferred)?.session_id ??
    list.find(s => s.editable)?.session_id ?? list[0]?.session_id ?? "";
}

export function contactScope(a: string, b: string) {
  if (b && a !== b) return (a || "All") + " vs " + b;
  return a ? "Chain " + a : "All Chains";
}

// Invalidate even if a user switches A → B → A before the first response.
export class PlotRequests {
  private generation = 0;

  begin(sessionId: string) {
    const token = ++this.generation;
    return (...responses: { session_id: string }[]) =>
      token === this.generation && responses.every(r => r.session_id === sessionId);
  }

  invalidate() {
    this.generation++;
  }
}

export function profileTrack<T>(rows: readonly {chain: string}[], values: readonly T[]) {
  const result: (T | null)[] = [];
  rows.forEach((row, i) => {
    if (i && row.chain !== rows[i - 1].chain) result.push(null);
    result.push(values[i]);
  });
  return result;
}

export function canExportPlot(loading: boolean, exporting: boolean, ready: boolean) {
  return ready && !loading && !exporting;
}

export function hasProfileRows(profile: { residues: readonly unknown[] } | null) {
  return Boolean(profile?.residues.length);
}

export function plotCacheKeys(sid: string, version: number, restore: number, refresh: number,
  atom: string, chainA: string, chainB: string, cutoff: number) {
  const structure = JSON.stringify([sid, version, restore, refresh]);
  return { structure, contacts: JSON.stringify([structure, atom, chainA, chainB, cutoff]) };
}

// Each render owns a distinct node. Purge immediately on removal and again
// if Plotly finishes initializing resources after that node was detached.
export function plotLifetime(purge: () => void) {
  let live = true;
  return {
    dispose() {
      if (live) {
        live = false;
        purge();
      }
    },
    settled() {
      if (!live) purge();
      return live;
    },
  };
}

export function plotSizeChanged(width: number, height: number, oldWidth: number, oldHeight: number) {
  return width > 0 && height > 0 && (width !== oldWidth || height !== oldHeight);
}
