/**
 * Backbone continuity for 3Dmol cartoons.
 *
 * 3Dmol splits a ribbon by residue numbering, ATOM/HETATM records and a single alternate-location
 * label. Here, as in PyMOL, the peptide bond decides whether two residues belong to one segment.
 * Genuine chain breaks stay open: nothing is drawn across missing residues.
 */

/** Same C(i)-N(i+1) limit as the backend secondary-structure code. */
const PEPTIDE_BOND_MAX = 2.2;
/** Used only when C or N is not modelled (3Dmol's own CA-CA limit). */
const CA_CA_MAX = 4.0;

const text = (value: unknown) => String(value ?? "").trim();
const residueId = (a: any) => JSON.stringify([text(a.chain), a.resi, text(a.icode)]);

/**
 * Parser options for `viewer.addModel`. 3Dmol's PDB parser keeps only blank and "A" conformers, so
 * a residue modelled as B/C loses its backbone. Load all, then drop `redundantConformers`.
 */
export function modelParseOptions(format: string, cartoonQuality: number): Record<string, unknown> {
  return { cartoonQuality, ...(format.toLowerCase() === "pdb" && { altLoc: "*" }) };
}

/** Atoms to remove so each residue shows one conformer: "A" as before, else its first label. */
export function redundantConformers(atoms: any[]): any[] {
  const residues = new Map<string, any[]>();
  for (const atom of atoms) {
    if (!text(atom.altLoc)) continue;
    const key = residueId(atom);
    const group = residues.get(key);
    if (group) group.push(atom);
    else residues.set(key, [atom]);
  }
  const drop: any[] = [];
  for (const group of residues.values()) {
    const labels = [...new Set(group.map((a) => text(a.altLoc)))].sort();
    const label = labels.includes("A") ? "A" : labels[0];
    const chosen = group.filter((a) => text(a.altLoc) === label);
    // Different residue names at one position are alternatives as a whole (microheterogeneity).
    const resns = new Set(chosen.map((a) => a.resn));
    const names = new Set(chosen.map((a) => a.atom));
    for (const atom of group) {
      if (text(atom.altLoc) === label) continue;
      if (resns.has(atom.resn) && !names.has(atom.atom)) names.add(atom.atom);
      else drop.push(atom);
    }
  }
  return drop;
}

interface BackboneResidue {
  id: string;
  chain: string;
  atoms: any[];
  n: any[];
  ca: any[];
  c: any[];
}

const within = (a: any[], b: any[], limit: number) =>
  a.some((p) => b.some((q) => (p.x - q.x) ** 2 + (p.y - q.y) ** 2 + (p.z - q.z) ** 2 <= limit * limit));

function peptideLinked(a: BackboneResidue, b: BackboneResidue): boolean {
  if (a.chain !== b.chain) return false;
  if (a.c.length > 0 && b.n.length > 0) return within(a.c, b.n, PEPTIDE_BOND_MAX);
  return within(a.ca, b.ca, CA_CA_MAX);
}

/**
 * Set the fields 3Dmol's cartoon code reads, from the actual backbone. Call once per loaded model,
 * after insertion codes are restored:
 * - `rescode` separates 37, 37A, 37B (the CIF parser leaves it undefined, merging them);
 * - `reschain` is one id per peptide-bonded run;
 * - `modifiedPolymer` marks HETATM residues (MSE, SEP...) bonded into a run with standard residues;
 * - `alternateBackbone` marks repeated atoms of a residue (the CIF parser loads every conformer).
 */
export function prepareCartoonBackbone(atoms: any[]): void {
  const residues: BackboneResidue[] = [];
  let current: BackboneResidue | undefined;
  let nextRun = 0;
  for (const atom of atoms) {
    const icode = text(atom.icode);
    if (icode) atom.rescode = `${atom.resi}^${icode}`;
    if (atom.reschain >= nextRun) nextRun = atom.reschain + 1;
    const id = residueId(atom);
    if (current?.id !== id) {
      current = { id, chain: text(atom.chain), atoms: [], n: [], ca: [], c: [] };
      residues.push(current);
    }
    current.atoms.push(atom);
    if (atom.atom === "N") current.n.push(atom);
    else if (atom.atom === "C") current.c.push(atom);
    else if (atom.atom === "CA" && atom.elem === "C") current.ca.push(atom);
  }

  let run: BackboneResidue[] = [];
  const finishRun = () => {
    const inPolymer = run.some((r) => r.ca.some((a) => !a.hetflag));
    for (const residue of run) {
      const seen = new Set<string>();
      for (const atom of residue.atoms) {
        atom.reschain = nextRun;
        if (inPolymer && atom.hetflag) atom.modifiedPolymer = true;
        if (seen.has(atom.atom)) atom.alternateBackbone = true;
        seen.add(atom.atom);
      }
    }
    if (run.length > 0) nextRun += 1;
    run = [];
  };
  for (const residue of residues) {
    if (residue.ca.length === 0) continue;
    if (run.length > 0 && !peptideLinked(run[run.length - 1], residue)) finishRun();
    run.push(residue);
  }
  finishRun();
}

/**
 * Selection for a cartoon layer: "protein" (`hetflag: false`) also covers modified residues bonded
 * into the chain. Explicit exclusions such as `protein and not resn MSE` still apply.
 */
export function cartoonSelection(spec: Record<string, any>): Record<string, any> {
  const out: Record<string, any> = {};
  for (const [key, value] of Object.entries(spec)) {
    if (key === "and" || key === "or") out[key] = value.map(cartoonSelection);
    else if (key === "not") out[key] = cartoonSelection(value);
    else if (key === "hetflag" && value === false) {
      out.predicate = (atom: any) => atom.hetflag === false || atom.modifiedPolymer === true;
    } else out[key] = value;
  }
  return out;
}
