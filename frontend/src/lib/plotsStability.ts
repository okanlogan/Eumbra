import type { EditorSessionBrief } from "../types/api";

export const CONTACT_CUTOFF = { min: 2, max: 30 };
// A window owns one cutoff shared by the slider, commands and both export paths.
export function nextContactCutoff(current: number, requested: number | undefined) {
  return requested !== undefined && requested >= CONTACT_CUTOFF.min && requested <= CONTACT_CUTOFF.max
    ? requested : current;
}
export const RSA_MAX = 1.5;
export const CONTOUR_NOTE = "Contour model: Eumbra approximate";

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
