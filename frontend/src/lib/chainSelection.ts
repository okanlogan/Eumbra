/**
 * Pure helpers for the SEQ strip's PyMOL-style "Chains" mode (chain identifier tokens)
 * and chain-ID deduplication.
 */
import type { EditorChain, ResidueKey, SequenceMode } from "../types/api";

export interface ChainClickMods {
  ctrl?: boolean; // Ctrl or Cmd: same toggle behavior as plain click (kept for Shift+Ctrl consistency)
  shift?: boolean; // Shift: select/add the range from the anchor chain to the clicked chain
}

/**
 * Deduplicate `EditorChain[]` by chain ID (`name`), preserving first-seen order and merging
 * residue lists from split blocks (e.g. polymer + HETATM/solvent blocks sharing `A, B, A, B`).
 */
export function deduplicateChains(chains: ReadonlyArray<EditorChain>): EditorChain[] {
  if (chains.length <= 1) return [...chains];
  const byName = new Map<string, EditorChain>();
  for (const ch of chains) {
    const existing = byName.get(ch.name);
    if (!existing) {
      byName.set(ch.name, { name: ch.name, residues: [...ch.residues] });
    } else if (ch.residues.length > 0) {
      existing.residues.push(...ch.residues);
    }
  }
  return Array.from(byName.values());
}

/**
 * Next chain-ID selection after clicking a chain token (Ctrl-free toggle by default, matching
 * `SEQ: Residues` and 3D `Pick Atom`):
 * - plain click (or Ctrl/Cmd+click): toggle `clicked` in/out of `current`, preserving other selected chains
 * - Shift+click: add every chain between `anchor` and `clicked` (display order) into the selection
 */
export function nextChainSelection(
  current: string[],
  clicked: string,
  order: string[],
  mods: ChainClickMods = {},
  anchor: string | null = null
): { selection: string[]; anchor: string } {
  const uniqueOrder = Array.from(new Set(order));
  const sortByOrder = (ids: Iterable<string>) => {
    const set = new Set(ids);
    return uniqueOrder.filter((c) => set.has(c));
  };
  if (mods.shift && anchor && uniqueOrder.includes(anchor) && uniqueOrder.includes(clicked)) {
    const a = uniqueOrder.indexOf(anchor);
    const b = uniqueOrder.indexOf(clicked);
    const range = uniqueOrder.slice(Math.min(a, b), Math.max(a, b) + 1);
    return { selection: sortByOrder([...current, ...range]), anchor };
  }
  const has = current.includes(clicked);
  return {
    selection: sortByOrder(has ? current.filter((c) => c !== clicked) : [...current, clicked]),
    anchor: clicked,
  };
}

/** Every residue key of the given chains (what "select whole chain" puts into `sele`). */
export function chainResidueKeys(chains: ReadonlyArray<EditorChain>, ids: string[]): ResidueKey[] {
  const deduped = deduplicateChains(chains);
  const want = new Set(ids);
  const out: ResidueKey[] = [];
  for (const ch of deduped) {
    if (!want.has(ch.name)) continue;
    for (const r of ch.residues) out.push({ chain: ch.name, seq: r.seq, icode: r.icode });
  }
  return out;
}

/** Chains whose residues are ALL in the selection (highlighted tokens in Chains mode). */
export function fullySelectedChains(
  chains: ReadonlyArray<EditorChain>,
  selected: ReadonlyArray<ResidueKey>
): string[] {
  const deduped = deduplicateChains(chains);
  const keys = new Set(selected.map((r) => `${r.chain}:${r.seq}:${r.icode || ""}`));
  return deduped
    .filter(
      (ch) =>
        ch.residues.length > 0 &&
        ch.residues.every((r) => keys.has(`${ch.name}:${r.seq}:${r.icode || ""}`))
    )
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
