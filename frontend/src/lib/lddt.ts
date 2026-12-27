/** Text for C-alpha lDDT results. lDDT compares two structures; pLDDT is a predicted confidence and never shown here. */

import type { LddtDetail } from "../types/api";

export const LDDT_METHOD =
  "Cα-lDDT (Mariani 2013): share of the native's Cα distances below 15 Å that the model keeps within 0.5, 1, 2 and 4 Å. Distances missing in the model count as not kept.";

const STATUS: Record<Exclude<LddtDetail["status"], "ok">, string> = {
  no_protein: "no protein Cα atoms",
  no_reference_pairs: "no Cα pair closer than 15 Å in the native",
  no_matched_residues: "no residue of the model matches the native",
  failed: "calculation failed",
};

// Rounded down, so that 100% always means complete.
const percent = (v: number | null | undefined) => (typeof v === "number" ? `${(Math.floor(v * 1000 + 1e-9) / 10).toFixed(1)}%` : "—");
const n = (v: number | undefined) => (v ?? 0).toLocaleString("en-US");

/** Why there is no score, or null if there is one. */
export function lddtUnavailable(d: LddtDetail | null | undefined): string | null {
  if (!d || d.status === "ok") return null;
  return d.error || STATUS[d.status];
}

/** "residues 98.2% · pairs 95.0%" */
export function lddtCoverage(d: LddtDetail | null | undefined): string {
  if (!d || d.status === "failed" || d.status === "no_protein") return "—";
  return `residues ${percent(d.residue_coverage)} · pairs ${percent(d.pair_coverage)}`;
}

/** True when parts of the native have no counterpart in the model and therefore lower the score. */
export const lddtIncomplete = (d: LddtDetail | null | undefined) => Boolean(d && d.status === "ok" && d.missing_pairs);

/** Counts behind the score, one fact per line. */
export function lddtDetails(d: LddtDetail | null | undefined): string {
  if (!d || d.status === "failed") return "";
  const chains = d.unmapped_native_chains?.length ? ` (chains without a partner: ${d.unmapped_native_chains.join(", ")})` : "";
  const lines = [
    `Native residues: ${n(d.reference_residues)}, model residues: ${n(d.model_residues)}, matched: ${n(d.matched_residues)}`,
    `Missing in the model: ${n(d.missing_residues)}${chains}`,
    `Only in the model, not scored: ${n(d.unmapped_model_residues)}`,
    `Reference distances: ${n(d.reference_pairs)}, comparable: ${n(d.comparable_pairs)}, missing: ${n(d.missing_pairs)}`,
  ];
  if (d.conserved?.length) lines.push(`Kept within ${d.thresholds?.map((t) => `${t}`).join(" / ")} Å: ${d.conserved.map(n).join(" / ")}`);
  if (lddtIncomplete(d) && d.comparable_lddt != null) {
    lines.push(`Comparable distances only: ${d.comparable_lddt.toFixed(3)} (ignores the missing parts)`);
  }
  return lines.join("\n");
}

/** One console line. */
export function formatLddtLog(d: LddtDetail | null | undefined): string {
  const why = lddtUnavailable(d);
  if (!d || why) return `Cα-lDDT not available: ${why ?? "not calculated"}`;
  const missing = d.missing_residues ? ` · ${n(d.missing_residues)} native residues missing in the model` : "";
  return `Cα-lDDT ${d.complex_lddt!.toFixed(3)} · coverage: ${lddtCoverage(d)}${missing}`;
}
