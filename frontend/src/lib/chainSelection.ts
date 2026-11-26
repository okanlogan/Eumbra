/**
 * Pure helpers for the SEQ strip's PyMOL-style "Chains" mode (chain identifier tokens).
 */
import type { EditorChain, ResidueKey, SequenceMode } from "../types/api";

export interface ChainClickMods {
  ctrl?: boolean; // Ctrl or Cmd: toggle one chain in/out of the selection
  shift?: boolean; // Shift: select the range from the anchor chain to the clicked chain
}

/**
 * Next chain-ID selection after clicking a chain token.
 * - plain click: just that chain
 * - Ctrl/Cmd+click: toggle that chain, keep the others
 * - Shift+click: every chain between the anchor and the clicked one (display order), added to the
 *   current selection when Ctrl/Cmd is also held
 */
export function nextChainSelection(
  current: string[],
  clicked: string,
  order: string[],
  mods: ChainClickMods,
  anchor: string | null
): { selection: string[]; anchor: string } {
  const sortByOrder = (ids: Iterable<string>) => {
    const set = new Set(ids);
    return order.filter((c) => set.has(c));
  };
  if (mods.shift && anchor && order.includes(anchor) && order.includes(clicked)) {
    const a = order.indexOf(anchor);
    const b = order.indexOf(clicked);
    const range = order.slice(Math.min(a, b), Math.max(a, b) + 1);
    return { selection: sortByOrder(mods.ctrl ? [...current, ...range] : range), anchor };
  }
  if (mods.ctrl) {
    const has = current.includes(clicked);
    return {
      selection: sortByOrder(has ? current.filter((c) => c !== clicked) : [...current, clicked]),
      anchor: clicked,
    };
  }
  return { selection: [clicked], anchor: clicked };
}

/** Every residue key of the given chains (what "select whole chain" puts into `sele`). */
export function chainResidueKeys(chains: EditorChain[], ids: string[]): ResidueKey[] {
  const want = new Set(ids);
  const out: ResidueKey[] = [];
  for (const ch of chains) {
    if (!want.has(ch.name)) continue;
    for (const r of ch.residues) out.push({ chain: ch.name, seq: r.seq, icode: r.icode });
  }
  return out;
}

/** Chains whose residues are ALL in the selection (highlighted tokens in Chains mode). */
export function fullySelectedChains(chains: EditorChain[], selected: ResidueKey[]): string[] {
  const keys = new Set(selected.map((r) => `${r.chain}:${r.seq}:${r.icode || ""}`));
  return chains
    .filter((ch) => ch.residues.length > 0 && ch.residues.every((r) => keys.has(`${ch.name}:${r.seq}:${r.icode || ""}`)))
    .map((ch) => ch.name);
}

/** Session field normaliser: anything but "chains" (including old sessions) means "residues". */
export function normalizeSequenceMode(raw: unknown): SequenceMode {
  return typeof raw === "string" && raw.toLowerCase() === "chains" ? "chains" : "residues";
}

/** First unused object name: base, base_2, base_3, ... (case-insensitive). */
export function freeObjectName(base: string, existing: string[]): string {
  const taken = new Set(existing.map((n) => n.toLowerCase()));
  if (!taken.has(base.toLowerCase())) return base;
  for (let i = 2; i < 1000; i += 1) {
    const cand = `${base}_${i}`;
    if (!taken.has(cand.toLowerCase())) return cand;
  }
  return `${base}_${Date.now()}`;
}
