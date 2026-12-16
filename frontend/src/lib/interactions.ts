import type { InteractionAtom, InteractionKind, InteractionPair } from "../types/api";

export type InteractionLine = { kind: InteractionKind; pair: InteractionPair };
export const INTERACTION_LIMIT = 750;

/** Bound only the drawing work. Keep the full result set for inspection and export. */
export function selectInteractionLines(
  lines: InteractionLine[],
  focused?: InteractionLine | null
): InteractionLine[] {
  if (lines.length <= INTERACTION_LIMIT) return lines;
  const groups: Record<InteractionKind, InteractionLine[]> = { clashes: [], hbonds: [], saltbridges: [] };
  const selected: InteractionLine[] = [];
  for (const line of lines) {
    if (line.kind === focused?.kind && line.pair === focused.pair) {
      if (!selected.length) selected.push(line);
    } else {
      groups[line.kind].push(line);
    }
  }

  // Share slots across visible layers, prioritizing the worst clashes and nearest contacts.
  groups.clashes.sort((a, b) => (b.pair.overlap ?? 0) - (a.pair.overlap ?? 0));
  for (const group of [groups.hbonds, groups.saltbridges]) {
    group.sort((a, b) => a.pair.distance - b.pair.distance);
  }
  const layers = Object.values(groups);
  for (let i = 0; i < lines.length && selected.length < INTERACTION_LIMIT; i++) {
    for (const layer of layers) {
      if (layer[i] && selected.length < INTERACTION_LIMIT) selected.push(layer[i]);
    }
  }
  return selected;
}

export function atomLabel(atom: InteractionAtom): string {
  const alt = atom.altloc ? `@${atom.altloc}` : "";
  return `${atom.chain || "_"}:${atom.resname}${atom.seq}${atom.icode || ""}.${atom.name}${alt}`;
}

function csvField(value: string | number | null | undefined): string {
  if (value == null) return "";
  if (typeof value === "number") return String(value);
  // Atom labels may contain arbitrary structure-file text, including spreadsheet formulas.
  const text = /^\s*[=+@-]/.test(value) ? "'" + value : value;
  return /[,"\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function interactionCsv(kind: InteractionKind, pairs: InteractionPair[]): string {
  const header = {
    hbonds: "donor_session,donor,acceptor_session,acceptor,distance_A,angle_deg",
    clashes: "session_a,atom_a,session_b,atom_b,distance_A,overlap_A,severity",
    saltbridges: "acidic_session,acidic_atom,basic_session,basic_atom,distance_A",
  };
  const rows = [header[kind]];
  for (const { a, b, distance, angle, overlap, severity } of pairs) {
    const extra = kind === "hbonds" ? [angle] : kind === "clashes" ? [overlap, severity] : [];
    rows.push([a.sid, atomLabel(a), b.sid, atomLabel(b), distance, ...extra].map(csvField).join(","));
  }
  return rows.join("\r\n") + "\r\n";
}
