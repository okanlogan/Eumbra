/** Plain-language provenance of the two chain maps of a pair (backend core/chain_mapping.py, engines/usalign.py). */

import type { ChainMapDetail, PairMapDetail, SuperposeResponse } from "../types/api";

/** "proven optimum" / "best found, not proven" for the RMSD map. */
export function mapCertainty(d: ChainMapDetail | null | undefined): string {
  if (!d) return "";
  if (d.objective === "tm_like") return "TM-like score by Eumbra, not USalign; best found, not proven";
  if (d.method === "only_assignment") return "only possible map";
  return d.optimal ? "lowest RMSD, proven" : "best found, not proven (heuristic)";
}

/** True when the maps differ only by the symmetry of the complex, false when they do not, null when unknown. */
export const mapsEquivalent = (d: PairMapDetail | null | undefined): boolean | null => d?.tm?.equivalent_to_rmsd_map ?? null;

/** Method lines for tooltips. */
export function mapDetails(d: PairMapDetail | null | undefined): string {
  if (!d) return "";
  const lines: string[] = [];
  const r = d.rmsd;
  if (r) {
    lines.push(`RMSD map (Eumbra): ${mapCertainty(r)}. Residues: ${r.residue_correspondence}.`);
    if (r.equivalent_count) lines.push(`${r.equivalent_count} more map${r.equivalent_count > 1 ? "s" : ""} within ${r.equivalent_rmsd_limit ?? 0.1} Å (symmetry).`);
    if (r.unmapped_model_chains.length) lines.push(`Model chains without a partner: ${r.unmapped_model_chains.join(", ")}.`);
    if (r.unmapped_native_chains.length) lines.push(`Native chains without a partner: ${r.unmapped_native_chains.join(", ")}.`);
    if (r.renumbered_pairs) lines.push(`Residue numbers corrected the alignment: ${r.renumbered_pairs}.`);
    if (r.substituted_pairs) lines.push(`Pairs with substitutions: ${r.substituted_pairs}.`);
  }
  const t = d.tm;
  if (t) {
    lines.push(`TM map (${t.engine}): highest TM-score found by USalign. Residues: ${t.residue_correspondence}.`);
    if (t.completed_pairs) {
      const how = t.completed_by?.includes("position") ? "by position after USalign's superposition" : "by single-chain TM-score";
      lines.push(`${t.completed_pairs} added by Eumbra ${how}.`);
    }
    if (t.sequence_mismatch) lines.push(`Sequences do not match: ${t.sequence_mismatch}.`);
    if (t.rmsd_with_this_map != null) lines.push(`Complex RMSD with the TM map: ${t.rmsd_with_this_map.toFixed(2)} Å.`);
  }
  return lines.join("\n");
}

/** Model chain -> native chain of one of the two maps of a batch result. */
export function pairMap(sup: Pick<SuperposeResponse, "chains" | "rmsd_chains">, source: "rmsd" | "tm"): Record<string, string> {
  const rows = source === "rmsd" && sup.rmsd_chains?.length ? sup.rmsd_chains : sup.chains;
  return Object.fromEntries(rows.map((c) => [c.model_chain, c.native_chain]));
}
