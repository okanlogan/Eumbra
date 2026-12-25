import type { HBondMethod, InteractionAtom, InteractionKind, InteractionPair, InteractionSummary, MassPropertiesResult } from "../types/api";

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

export const HBOND_METHODS: Record<HBondMethod, { label: string; detail: string }> = {
  explicit: { label: "explicit H", detail: "Hydrogen present in the file. It may be modelled rather than experimentally observed" },
  calculated: { label: "calculated H", detail: "Hydrogen placed from the heavy-atom geometry, not present in the file" },
  candidate: { label: "candidate", detail: "Not a confirmed bond: the hydrogen position is unknown, so there is no angle. The heavy-atom geometry only allows a bond" },
  unverified: { label: "unverified", detail: "Not a confirmed bond: the residue chemistry is unknown, so donor and acceptor are not established" },
};

const HBOND_ASSUMPTIONS: Record<string, string> = {
  rotatable_hydrogen: "rotatable hydrogen",
  water_orientation: "water orientation",
  his_tautomer: "histidine protonation",
  terminal_amine: "N-terminal amine",
  hydrogens_incomplete: "hydrogens incomplete",
  missing_atoms: "missing atoms",
  ligand_chemistry: "unknown residue chemistry",
  sulfur: "weak sulfur bond",
  direction: "either atom may donate",
};

/** Candidate and unverified contacts are possible bonds only, and are drawn apart from the others. */
export function isTentativeHBond(pair: InteractionPair): boolean {
  return pair.method === "candidate" || pair.method === "unverified";
}

/** Method and assumptions of an H-bond row in plain words, for tooltips. */
export function hbondBasis(pair: InteractionPair): string {
  if (!pair.method) return "";
  const notes = (pair.assumptions ?? []).map((a) => HBOND_ASSUMPTIONS[a] ?? a);
  return HBOND_METHODS[pair.method].detail + (notes.length ? `. Depends on: ${notes.join(", ")}` : "");
}

export function interactionCsv(kind: InteractionKind, pairs: InteractionPair[]): string {
  const header = {
    hbonds: "donor_session,donor,acceptor_session,acceptor,distance_A,angle_deg,h_distance_A,method,assumptions,category",
    clashes: "session_a,atom_a,session_b,atom_b,distance_A,overlap_A,severity",
    saltbridges: "acidic_session,acidic_atom,basic_session,basic_atom,distance_A",
  };
  const rows = [header[kind]];
  for (const { a, b, distance, angle, overlap, severity, h_distance, method, assumptions, category } of pairs) {
    const extra = kind === "hbonds" ? [angle, h_distance, method, assumptions?.join(";"), category] : kind === "clashes" ? [overlap, severity] : [];
    rows.push([a.sid, atomLabel(a), b.sid, atomLabel(b), distance, ...extra].map(csvField).join(","));
  }
  return rows.join("\r\n") + "\r\n";
}

const INTERACTION_TITLES: Record<InteractionKind, string> = {
  hbonds: "H-bonds",
  clashes: "Clashes",
  saltbridges: "Salt bridges",
};

const HIS_NAMES = new Set(["HIS", "HIP", "HSP"]);

function countResiduePairs(pairs: InteractionPair[]): number {
  const key = (a: InteractionAtom) => [a.sid, a.chain, a.seq, a.icode ?? ""];
  return new Set(pairs.map((p) => JSON.stringify([key(p.a), key(p.b)]))).size;
}

export function formatInteractionSummary(
  kind: InteractionKind,
  pairs: InteractionPair[],
  summary?: InteractionSummary
): string {
  const title = INTERACTION_TITLES[kind];
  const count = summary?.count ?? pairs.length;
  const quantity = (n: number, noun: string) => `${n.toLocaleString()} ${noun}${n === 1 ? "" : "s"}`;
  const hidden = summary?.unverified_hidden
    ? ` · ${quantity(summary.unverified_hidden, "contact")} with unknown residue chemistry not listed (include_unverified=on)`
    : "";
  if (!count) return `${title} · 0 pairs${hidden}`;
  const amount = kind === "saltbridges"
    ? `${quantity(summary?.residue_pairs ?? countResiduePairs(pairs), "residue pair")}, ${quantity(count, "atom pair")}`
    : quantity(count, "pair");

  const inter =
    summary?.inter_chain ?? pairs.filter((p) => p.a.sid !== p.b.sid || p.a.chain !== p.b.chain).length;
  const intra = summary?.intra_chain ?? count - inter;
  const details: string[] = [];

  if (kind === "clashes") {
    const severe = summary?.severe ?? pairs.filter((p) => p.severity === "severe").length;
    const moderate = summary?.moderate ?? count - severe;
    const maxOv =
      summary?.max_overlap ??
      pairs.reduce((m, p) => Math.max(m, p.overlap ?? 0), 0);
    details.push(`${severe} severe, ${moderate} moderate`);
    if (maxOv != null) details.push(`max overlap ${maxOv.toFixed(2)} Å`);
    details.push(`${inter} inter-chain`);
  } else {
    details.push(`${inter} inter-chain, ${intra} intra-chain`);
    if (kind === "saltbridges") {
      const his = summary?.his_pairs ?? pairs.filter((p) => HIS_NAMES.has(p.b.resname)).length;
      if (his > 0) details.push(`${his} HIS`);
    } else if (kind === "hbonds") {
      for (const method of Object.keys(HBOND_METHODS) as HBondMethod[]) {
        const n = summary?.[method] ?? pairs.filter((p) => p.method === method).length;
        if (n > 0) details.push(`${n} ${HBOND_METHODS[method].label}`);
      }
    }
    const minD =
      summary?.min_distance ?? pairs.reduce((m, p) => Math.min(m, p.distance), Infinity);
    const meanD =
      summary?.mean_distance ?? pairs.reduce((s, p) => s + p.distance, 0) / count;
    if (Number.isFinite(minD) && minD != null) {
      details.push(`min ${minD.toFixed(2)} Å, mean ${meanD.toFixed(2)} Å`);
    }
  }
  return `${title} · ${amount} (${details.join("; ")})${hidden}`;
}

export function formatMassPropertiesSummary(res: MassPropertiesResult, label?: string): string {
  const [cx, cy, cz] = res.center_of_mass;
  const [i1, i2, i3] = res.principal_moments;
  const parts = [
    `${res.mass_weighted ? "CoM" : "Centroid"} (${cx.toFixed(2)}, ${cy.toFixed(2)}, ${cz.toFixed(2)}) Å`,
    `Rg ${res.rg.toFixed(2)} Å`,
  ];
  if (res.mass_weighted && res.total_mass != null) {
    parts.push(`Mass ${res.total_mass.toFixed(1)} ${res.mass_unit}`);
  } else {
    parts.push(`geometric fallback (${res.unknown_mass_count} unknown mass)`);
  }
  parts.push(`I = [${i1.toFixed(1)}, ${i2.toFixed(1)}, ${i3.toFixed(1)}] ${res.inertia_unit}`);
  parts.push(`${res.atom_count.toLocaleString()} atoms`);
  const excl: string[] = [];
  if (res.excluded_solvent > 0) excl.push(`${res.excluded_solvent} solvent`);
  if (res.excluded_hetero > 0) excl.push(`${res.excluded_hetero} hetero`);
  const prefix = label ? `${label}: ` : "";
  return `${prefix}${parts.join(" · ")}${excl.length ? ` (excluded ${excl.join(", ")})` : ""}`;
}

export interface MassRequestTracker {
  start: (owner: string) => number;
  isCurrent: (id: number) => boolean;
  finish: (id: number) => boolean;
  cancelIfInvalid: (isInvalid: (owner: string) => boolean) => boolean;
  cancelAll: () => boolean;
  readonly isBusy: boolean;
}

/**
 * Isolated request counter for mass/Rg/inertia calls so measurement-pick cancellations
 * (`geometryEpoch`) never strand `massPropsBusy` on "Computing…" and stale responses never
 * overwrite newer results.
 */
export function createMassRequestTracker(): MassRequestTracker {
  let seq = 0;
  let activeId = 0;
  let owner: string | null = null;
  let busy = false;
  return {
    start(nextOwner: string): number {
      seq += 1;
      activeId = seq;
      owner = nextOwner;
      busy = true;
      return activeId;
    },
    isCurrent(id: number): boolean {
      return busy && activeId === id;
    },
    finish(id: number): boolean {
      if (!busy || activeId !== id) return false;
      owner = null;
      busy = false;
      return true;
    },
    cancelIfInvalid(isInvalid: (currentOwner: string) => boolean): boolean {
      if (!busy || owner === null || !isInvalid(owner)) return false;
      seq += 1;
      activeId = seq;
      owner = null;
      busy = false;
      return true;
    },
    cancelAll(): boolean {
      const wasBusy = busy;
      seq += 1;
      activeId = seq;
      owner = null;
      busy = false;
      return wasBusy;
    },
    get isBusy(): boolean {
      return busy;
    },
  };
}
