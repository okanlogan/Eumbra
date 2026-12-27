import type { BridgeGeometry, ChargeState, HBondMethod, InteractionAtom, InteractionKind, InteractionPair, InteractionSummary, MassPropertiesResult } from "../types/api";

export type InteractionLine = { kind: InteractionKind; pair: InteractionPair };
export const INTERACTION_LIMIT = 750;

/** English digit grouping on every system. With Turkish or German settings 5028 would read "5.028" beside decimals such as 2.39. */
export const formatCount = (n: number) => n.toLocaleString("en-US");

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

export const CHARGE_STATES: Record<ChargeState, { label: string; detail: string }> = {
  explicit: { label: "explicit", detail: "Hydrogens, residue names, bonds or ligand formal charges in the file give both charges. Hydrogens may be modelled rather than experimentally observed" },
  standard: { label: "standard", detail: "Usual charges at pH 7. The file does not show the protonation" },
  ambiguous: { label: "ambiguous", detail: "Not a confirmed bridge: the protonation cannot be decided from the coordinates" },
  unverified: { label: "unverified", detail: "Not a confirmed bridge: the ligand group only looks ionisable" },
};

export const BRIDGE_GEOMETRIES: Record<BridgeGeometry, { label: string; detail: string }> = {
  salt_bridge: { label: "salt bridge", detail: "N···O and group centroids within 4 Å" },
  n_o_bridge: { label: "N–O bridge", detail: "N···O within 4 Å, group centroids farther apart" },
  ion_pair: { label: "ion pair", detail: "No N···O distance within 4 Å" },
};

const CHARGE_NOTES: Record<string, string> = {
  his_protonation: "histidine protonation",
  terminal_protonation: "N-terminal protonation",
  hydrogens_incomplete: "hydrogens incomplete",
  missing_atoms: "missing atoms, no centroid",
  short_contact: "overlapping atoms",
};

/** Charge state, geometry and assumptions of a salt-bridge row in plain words, for tooltips. */
export function bridgeBasis(pair: InteractionPair): string {
  if (!pair.state) return "";
  const parts = [CHARGE_STATES[pair.state].detail];
  if (pair.geometry) {
    const { label, detail } = BRIDGE_GEOMETRIES[pair.geometry];
    parts.push(`${label}: ${detail}`);
  }
  if (pair.atom_contacts) parts.push(`${pair.atom_contacts} atom contact${pair.atom_contacts === 1 ? "" : "s"}`);
  const notes = (pair.assumptions ?? []).map((a) => CHARGE_NOTES[a] ?? a);
  if (notes.length) parts.push(`Note: ${notes.join(", ")}`);
  return parts.join(". ");
}

const CLASH_NOTES: Record<string, string> = {
  bond_distance: "bonding distance, possibly an unrecorded bond",
  not_in_clashscore: "a clash by Probe, but lost in the reference evaluation (cctbx), so not part of the Clashscore",
  coincident_atoms: "both atoms at the same position",
  partial_occupancy: "partly occupied atoms, possibly alternatives to each other",
};

/** Overlap class and notes of a clash row in plain words, for tooltips. */
export function clashBasis(pair: InteractionPair): string {
  const notes = (pair.assumptions ?? []).map((a) => CLASH_NOTES[a] ?? a);
  if (pair.a.added || pair.b.added) notes.push("hydrogen placed by Reduce, not part of the structure");
  return [pair.severity || "Focus pair", ...(notes.length ? [`Note: ${notes.join(", ")}`] : [])].join(". ");
}

/** Method of a clash analysis, as shown in the panel, the console and the CSV. */
export function clashMethodLabel(summary?: InteractionSummary): string {
  if (!summary?.method) return "";
  if (summary.method === "heavy") return "heavy atoms";
  return summary.engine === "probe" ? "all atoms, Probe" : "all atoms, built-in approximation";
}

/** What the numbers of a clash analysis do and do not cover. */
export function clashCaveats(summary?: InteractionSummary): string[] {
  if (!summary?.method) return [];
  const out: string[] = [];
  const n = (count: number | undefined, noun: string) => `${formatCount(count ?? 0)} ${noun}${count === 1 ? "" : "s"}`;
  if (summary.fallback_code) out.push(`All-atom analysis was not possible: ${summary.fallback_message ?? summary.fallback_code} Showing ${clashMethodLabel(summary)} instead, without a Clashscore.`);
  if (summary.method === "heavy") {
    out.push("Hydrogens are not considered, so most clashes are missed. This is not a MolProbity Clashscore.");
    if (summary.hydrogens_ignored) out.push(`${n(summary.hydrogens_ignored, "hydrogen")} of the file not used.`);
  } else if (summary.engine !== "probe") {
    out.push("Approximation of Probe. Not a MolProbity Clashscore.");
  }
  const h = summary.hydrogens;
  if (h?.source === "reduce") {
    out.push(`Reduce placed ${n(h.added, "hydrogen")}${h.removed ? ` after removing the ${formatCount(h.removed)} of the file` : ""}. Calculated, not observed. ` +
      (h.flips_allowed ? `Side chains flipped for this calculation: ${h.flipped.length ? h.flipped.join(", ") : "none"}.` : "No side chain was flipped."));
  } else if (h) {
    out.push(`The ${n(h.existing, "hydrogen")} of the file were used.`);
  }
  if (summary.without_hydrogens?.length) out.push(`No hydrogens on ${summary.without_hydrogens.join(", ")}: contacts of these residues are incomplete.`);
  if (summary.clashscore_uncounted) out.push(`${n(summary.clashscore_uncounted, "listed clash").replace("clashs", "clashes")} not part of the Clashscore, because the reference evaluation (cctbx) loses ${summary.clashscore_uncounted === 1 ? "it" : "them"}.`);
  if (summary.treated_as_bonded) out.push(`${n(summary.treated_as_bonded, "heavy-atom pair")} at bonding distance or at the same position not counted by Probe. The heavy-atom method lists them.`);
  if (summary.unknown_radius) out.push(`${n(summary.unknown_radius, "atom")} without a known radius not checked (${summary.unknown_elements?.join(", ")}).`);
  if (summary.zero_occupancy) out.push(`${n(summary.zero_occupancy, "atom")} with zero occupancy not checked.`);
  if (summary.duplicate_atoms) out.push(`${n(summary.duplicate_atoms, "atom")} recorded twice in the file.`);
  return out;
}

/** Rows that are only possible interactions. They are drawn grey. */
export function isTentative({ kind, pair }: InteractionLine): boolean {
  return kind === "hbonds" ? isTentativeHBond(pair)
    : kind === "saltbridges" && (pair.state === "ambiguous" || pair.state === "unverified");
}

export function interactionCsv(kind: InteractionKind, pairs: InteractionPair[], summary?: InteractionSummary): string {
  const header = {
    hbonds: "donor_session,donor,acceptor_session,acceptor,distance_A,angle_deg,h_distance_A,method,assumptions,category",
    clashes: "session_a,atom_a,session_b,atom_b,distance_A,overlap_A,severity,method,engine,clashscore,added_hydrogens,notes",
    saltbridges: "acidic_session,acidic_atom,basic_session,basic_atom,distance_A,centroid_distance_A,geometry,charge_state,atom_contacts,acidic_group,basic_group,assumptions",
  };
  const rows = [header[kind]];
  for (const p of pairs) {
    const notes = p.assumptions?.join(";");
    const extra = {
      hbonds: [p.angle, p.h_distance, p.method, notes, p.category],
      clashes: [p.overlap, p.severity, summary?.method, summary?.engine, summary?.clashscore,
        [p.a, p.b].filter((atom) => atom.added).map((atom) => atom.name).join(";"), notes],
      saltbridges: [p.centroid_distance, p.geometry, p.state, p.atom_contacts, p.a_group, p.b_group, notes],
    };
    rows.push([p.a.sid, atomLabel(p.a), p.b.sid, atomLabel(p.b), p.distance, ...extra[kind]].map(csvField).join(","));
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
  const quantity = (n: number, noun: string) => `${formatCount(n)} ${noun}${n === 1 ? "" : "s"}`;
  const reason = kind === "saltbridges" ? "uncertain terminal or ligand charge" : "unknown residue chemistry";
  const hidden = (summary?.his_hidden
    ? ` · ${quantity(summary.his_hidden, "contact")} with uncertain histidine charge not listed (include_his=on)`
    : "") + (summary?.unverified_hidden
    ? ` · ${quantity(summary.unverified_hidden, "contact")} with ${reason} not listed (include_unverified=on)`
    : "");
  const score = kind === "clashes" && summary?.clashscore != null
    ? ` · Clashscore ${summary.clashscore.toFixed(2)} (${formatCount(summary.clashscore_clashes ?? 0)} clashes / ${formatCount(summary.clashscore_atoms ?? 0)} atoms, whole structure)`
    : "";
  const method = kind === "clashes" && summary?.method ? ` [${clashMethodLabel(summary)}]` : "";
  if (!count) return `${title}${method} · 0 pairs${score}${hidden}`;
  const amount = kind === "saltbridges"
    ? `${quantity(count, "group pair")}, ${quantity(summary?.residue_pairs ?? countResiduePairs(pairs), "residue pair")}, ` +
      quantity(summary?.atom_contacts ?? pairs.reduce((n, p) => n + (p.atom_contacts ?? 1), 0), "atom contact")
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
      for (const shape of Object.keys(BRIDGE_GEOMETRIES) as BridgeGeometry[]) {
        const n = summary?.[shape] ?? pairs.filter((p) => p.geometry === shape).length;
        if (n > 0) details.push(quantity(n, BRIDGE_GEOMETRIES[shape].label));
      }
      const states = (Object.keys(CHARGE_STATES) as ChargeState[])
        .map((state) => [summary?.[state] ?? pairs.filter((p) => p.state === state).length, CHARGE_STATES[state].label] as const)
        .filter(([n]) => n > 0).map(([n, label]) => `${n} ${label}`);
      if (states.length) details.push(`charges: ${states.join(", ")}`);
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
  return `${title}${method} · ${amount} (${details.join("; ")})${score}${hidden}`;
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
  parts.push(`${formatCount(res.atom_count)} atoms`);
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
