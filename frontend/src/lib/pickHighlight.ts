/**
 * Pure helpers for viewport UI: context-menu viewport clamping, (sele) dot highlight constants,
 * and Pick Atom selection bookkeeping.
 */

import type { NamedSelection, ResidueKey } from "../types/api";

/** `expr` marker of a (sele) built purely by Pick Atom clicks (drawn without a stick overlay). */
export const PICK_SELE_EXPR = "pick";
/** `expr` marker of a hand-edited residue list (SEQ strip, or a console (sele) edited by picks). */
export const MANUAL_SELE_EXPR = "seq";

/**
 * After a pick edits (sele), its `expr` must still describe the residue list: the pick / SEQ
 * markers stay, but a console expression (e.g. `chain A`) no longer matches, so it becomes `seq`.
 */
function exprAfterPickEdit(prevExpr: string): string {
  if (!prevExpr) return PICK_SELE_EXPR;
  return prevExpr === PICK_SELE_EXPR || prevExpr === MANUAL_SELE_EXPR ? prevExpr : MANUAL_SELE_EXPR;
}

function sameResidue(a: ResidueKey, b: ResidueKey): boolean {
  return a.chain === b.chain && a.seq === b.seq && (a.icode || "") === (b.icode || "");
}

function residueKeyStr(r: ResidueKey): string {
  return `${r.chain}:${r.seq}:${r.icode || ""}`;
}

/**
 * PyMOL-style Pick Atom toggle update of (sele) without needing Ctrl/Cmd.
 * - Clicking a residue on the same object toggles it in/out of the current (sele) while preserving
 *   other selected residues and `expr`.
 * - Clicking a residue on a different object (or when (sele) is empty) starts a fresh (sele).
 * `removed` is true when clicking an already-selected residue took it out of (sele).
 */
export function applyPickToSelection(
  prev: NamedSelection | undefined,
  residue: ResidueKey,
  sameObject = true
): { sele: NamedSelection; removed: boolean } {
  const res: ResidueKey = { chain: residue.chain, seq: residue.seq, icode: residue.icode || "" };
  if (!prev || !sameObject || prev.residues.length === 0) {
    return {
      sele: { name: "sele", expr: PICK_SELE_EXPR, residues: [res], visible: true },
      removed: false,
    };
  }
  const idx = prev.residues.findIndex((r) => sameResidue(r, res));
  if (idx >= 0) {
    const residues = prev.residues.filter((_, i) => i !== idx);
    return {
      sele: { name: "sele", expr: residues.length > 0 ? exprAfterPickEdit(prev.expr) : "", residues, visible: true },
      removed: true,
    };
  }
  return {
    sele: { name: "sele", expr: exprAfterPickEdit(prev.expr), residues: [...prev.residues, res], visible: true },
    removed: false,
  };
}

/**
 * PyMOL-style SEQ strip single-residue toggle (no Ctrl required):
 * removes `residue` if already selected, otherwise appends it without clearing existing residues.
 */
export function toggleResidueInSelection(
  current: ReadonlyArray<ResidueKey>,
  residue: ResidueKey
): { residues: ResidueKey[]; removed: boolean } {
  const res: ResidueKey = { chain: residue.chain, seq: residue.seq, icode: residue.icode || "" };
  const idx = current.findIndex((r) => sameResidue(r, res));
  if (idx >= 0) {
    return { residues: current.filter((_, i) => i !== idx), removed: true };
  }
  return { residues: [...current, res], removed: false };
}

/**
 * PyMOL-style SEQ strip drag/range update against `baseSelection` captured on mousedown:
 * - `mode === "add"`: union of `baseSelection` and `rangeItems` (preserves order, deduplicates).
 * - `mode === "remove"`: `baseSelection` minus `rangeItems`.
 */
export function applySeqDragRange(
  baseSelection: ReadonlyArray<ResidueKey>,
  rangeItems: ReadonlyArray<ResidueKey>,
  mode: "add" | "remove"
): ResidueKey[] {
  if (mode === "remove") {
    const drop = new Set(rangeItems.map(residueKeyStr));
    return baseSelection.filter((r) => !drop.has(residueKeyStr(r)));
  }
  const map = new Map<string, ResidueKey>();
  for (const r of baseSelection) {
    map.set(residueKeyStr(r), r);
  }
  for (const r of rangeItems) {
    const norm: ResidueKey = { chain: r.chain, seq: r.seq, icode: r.icode || "" };
    map.set(residueKeyStr(norm), norm);
  }
  return Array.from(map.values());
}

/**
 * True when the 3D scene draws nothing for (sele): only when it is empty. Any non-empty (sele),
 * including a single Pick Atom residue, gets amber dots.
 */
export function isRenderInertSele(sele: NamedSelection | undefined): boolean {
  return !sele || sele.residues.length === 0;
}

/** True when a representation selection expression names (sele), e.g. `sele and chain A`. */
export function selectionTextReferencesSele(text: string | undefined | null): boolean {
  return /(^|[^A-Za-z0-9_])sele([^A-Za-z0-9_]|$)/i.test(String(text ?? ""));
}

/**
 * True when switching from `prev` to `next` cannot change the rendered scene: only (sele)
 * differs, both versions are render-inert and no visible layer references (sele). Lets the
 * viewer skip a full restyle / surface rebuild on every Pick Atom click.
 */
export function selectionsRenderEquivalent(
  prev: Record<string, NamedSelection>,
  next: Record<string, NamedSelection>,
  seleReferenced: boolean
): boolean {
  if (prev === next) return true;
  if (seleReferenced) return false;
  if (!isRenderInertSele(prev["sele"]) || !isRenderInertSele(next["sele"])) return false;
  const keys = new Set([...Object.keys(prev), ...Object.keys(next)]);
  keys.delete("sele");
  for (const k of keys) {
    if (prev[k] !== next[k]) return false;
  }
  return true;
}

/** Keep a popup of size (w, h) opened at (x, y) fully inside a (vw, vh) viewport with a margin. */
export function clampMenuPosition(
  x: number,
  y: number,
  w: number,
  h: number,
  vw: number,
  vh: number,
  margin = 4
): { x: number; y: number } {
  const maxX = Math.max(margin, vw - w - margin);
  const maxY = Math.max(margin, vh - h - margin);
  return {
    x: Math.round(Math.max(margin, Math.min(x, maxX))),
    y: Math.round(Math.max(margin, Math.min(y, maxY))),
  };
}

/** Bright gold (sele) dots on dark backgrounds. */
export const SELE_DOT_COLOR = "#fbbf24";
/** Darker amber for (sele) dots on a light (white) background, where bright gold washes out. */
export const SELE_DOT_COLOR_LIGHT_BG = "#d97706";

export function seleDotColorFor(lightBackground: boolean): string {
  return lightBackground ? SELE_DOT_COLOR_LIGHT_BG : SELE_DOT_COLOR;
}
export const SELE_NAMED_DOT_COLOR = "#e879f9";
/** Heavy-atom (sele) dot radius (Å): large enough to stay visible on cartoon ribbons/helices. */
export const SELE_DOT_RADIUS = 0.25;
/** Cα (sele) dot radius (Å): clearly marks each selected residue on the backbone trace. */
export const SELE_CA_DOT_RADIUS = 0.44;
