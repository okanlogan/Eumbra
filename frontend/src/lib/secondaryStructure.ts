import type { EditorSessionSummary, ResidueProfilesResponse, SecondaryStructureMethod, SecondaryStructureResponse } from "../types/api";

export const SECONDARY_STRUCTURE_LABELS = [
  ["H", "α-Helix"], ["G", "3₁₀ helix"], ["I", "π-Helix"], ["E", "β-Strand"],
  ["B", "β-Bridge"], ["T", "Turn"], ["S", "Bend"], ["P", "PP II helix"],
  ["C", "Coil"], ["?", "Unassigned"],
] as const;

function residueKey(chain: string, seq: number, icode?: string): string {
  return JSON.stringify([chain.trim(), seq, (icode ?? "").trim()]);
}

export function secondaryStructureLookup(
  chains: ReadonlyArray<{ name: string; residues: ReadonlyArray<{ seq: number; icode?: string; ss?: string }> }>,
) {
  const assignments = new Map<string, string>();
  for (const chain of chains) {
    for (const residue of chain.residues) {
      if (residue.ss) assignments.set(residueKey(chain.name, residue.seq, residue.icode), residue.ss);
    }
  }
  return (chain: string, seq: number, icode?: string) => assignments.get(residueKey(chain, seq, icode));
}

export function mergeSecondaryStructure(
  session: EditorSessionSummary, result: SecondaryStructureResponse,
): EditorSessionSummary {
  const assignments = new Map(result.residues.map((r) => [residueKey(r.chain, r.seq, r.icode), r.ss]));
  return {
    ...session,
    ss_method: result.ss_method,
    chains: session.chains.map((chain) => ({
      ...chain,
      residues: chain.residues.map((residue) => ({
        ...residue,
        ss: assignments.get(residueKey(chain.name, residue.seq, residue.icode)) ?? "?",
      })),
    })),
  };
}

export function cartoonSecondaryStructure(code: string): "h" | "s" | "c" {
  if (code === "H" || code === "G" || code === "I") return "h";
  if (code === "E" || code === "B") return "s";
  return "c";
}

export function secondaryStructureMethodLabel(method?: SecondaryStructureMethod): string | undefined {
  switch (method?.status) {
    case "assigned": return `DSSP ${method.version ?? ""}`.trim();
    case "partial": return `DSSP ${method.version ?? ""} · partial, ${method.coverage?.missing ?? "some"} residues missing`;
    case "pending": return "DSSP calculating";
    case "fallback": return method.reason === "mkdssp_not_found"
      ? "Eumbra 5-state estimate · mkdssp unavailable"
      : "Eumbra 5-state estimate · mkdssp failed";
    case "failed": return "DSSP calculation failed";
    case "not_applicable": return "Secondary structure unavailable for this molecule";
    default: return undefined;
  }
}

/** Tooltip: why residues have no assignment. */
export function secondaryStructureMethodNote(method?: SecondaryStructureMethod): string | undefined {
  const skipped = method?.coverage?.incomplete_backbone ?? 0;
  const note = skipped > 0 ? `${skipped} residue(s) with an incomplete backbone cannot be assigned` : undefined;
  return [method?.reason, note].filter(Boolean).join(" · ") || undefined;
}

/** True if the shown secondary structure is not a complete DSSP result. */
export function secondaryStructureNeedsAttention(method?: SecondaryStructureMethod): boolean {
  return method?.status === "partial" || method?.status === "fallback" || method?.status === "failed";
}

function csvField(value: unknown): string {
  const text = String(value ?? "");
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function residueProfileCsv(
  profile: Pick<ResidueProfilesResponse, "residues" | "ss_method">, confidence: boolean,
): string[] {
  const method = profile.ss_method;
  const assigned = method?.name === "mkdssp" && (method.status === "assigned" || method.status === "partial");
  const metadata = [
    method?.name ?? "unknown", method?.status ?? "unknown", assigned ? method?.version : "",
    method?.model_id, method?.reason, method?.parameters && JSON.stringify(method.parameters),
    assigned ? "" : method?.version, secondaryStructureMethodLabel(method),
  ].map(csvField).join(",");
  const header = `chain,seq,icode,resn,ss,${confidence ? "plddt" : "bfactor"},sasa_A2,rsa`
    + ",ss_method,ss_status,dssp_version,ss_model_id,ss_reason,ss_parameters,attempted_dssp_version,ss_label";
  return [header, ...profile.residues.map((r) => {
    const value = confidence ? r.bfactor : r.raw_bfactor ?? r.bfactor;
    const fields = [r.chain, r.seq, r.icode, r.resn, r.ss, value, r.sasa, r.rsa];
    return fields.map(csvField).join(",") + "," + metadata;
  })];
}
