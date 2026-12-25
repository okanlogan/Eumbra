/**
 * Cartoon continuity self-test: builds real 3Dmol cartoon meshes in Node and checks which residues
 * the ribbon joins, so a 3Dmol upgrade that changes segment rules is caught as well.
 */
import "./threeDmolNodeStub";
import * as $3DmolNs from "3dmol";
import { cartoonSelection, modelParseOptions, prepareCartoonBackbone, redundantConformers } from "./cartoonContinuity";

const $3Dmol: any = ($3DmolNs as any).default ?? $3DmolNs;
const failures: string[] = [];
let checks = 0;
function check(ok: boolean, message: string) {
  checks += 1;
  if (!ok) failures.push(message);
}

type Vec = [number, number, number];
interface Res { chain: string; seq: number; icode?: string; resn?: string; het?: boolean; alts?: string[]; at: number; shift?: Vec }

/** Zigzag strand along x: CA-CA 3.76 A, C-N 1.25 A. `at` is the position along the chain. */
function backbone(r: Res): Array<[string, Vec]> {
  const [sx, sy, sz] = r.shift ?? [0, 0, 0];
  const x = r.at * 3.3 + sx;
  const up = r.at % 2 ? 1 : -1;
  return [
    ["N", [x - 1.1, sy + 0.3 * up, sz]],
    ["CA", [x, sy + 0.9 * up, sz]],
    ["C", [x + 1.1, sy + 0.3 * up, sz]],
    ["O", [x + 1.3, sy + 0.4 * up, sz + 1.2 * up]],
  ];
}

const pad = (v: unknown, n: number) => String(v).padStart(n);

function toPdb(residues: Res[]): string {
  let serial = 0;
  const lines: string[] = [];
  for (const r of residues) for (const [name, p] of backbone(r)) for (const alt of r.alts ?? [" "]) {
    const dz = alt === " " ? 0 : (alt.charCodeAt(0) % 8) * 0.05;
    lines.push(
      `${r.het ? "HETATM" : "ATOM  "}${pad(++serial, 5)} ${(" " + name).padEnd(4)}${alt}${r.resn ?? "ALA"} ${r.chain}${pad(r.seq, 4)}${r.icode ?? " "}   ` +
      `${pad(p[0].toFixed(3), 8)}${pad(p[1].toFixed(3), 8)}${pad((p[2] + dz).toFixed(3), 8)}  1.00 20.00          ${pad(name[0], 2)}`
    );
  }
  return lines.join("\n") + "\nEND\n";
}

/** mmCIF as the backend sends it; 3Dmol ignores the insertion code and alternate label columns. */
function toCif(residues: Res[]): { data: string; icodes: Record<number, string> } {
  const icodes: Record<number, string> = {};
  const rows: string[] = [];
  for (const r of residues) for (const [name, p] of backbone(r)) for (const alt of r.alts ?? ["."]) {
    if (r.icode) icodes[rows.length] = r.icode;
    rows.push([r.het ? "HETATM" : "ATOM", rows.length + 1, name[0], name, alt, r.resn ?? "ALA", r.chain,
      r.seq, r.icode ?? "?", ...p.map((v) => v.toFixed(3)), "20.0"].join(" "));
  }
  const cols = ["group_PDB", "id", "type_symbol", "label_atom_id", "label_alt_id", "label_comp_id", "auth_asym_id",
    "auth_seq_id", "pdbx_PDB_ins_code", "Cartn_x", "Cartn_y", "Cartn_z", "B_iso_or_equiv"];
  return { data: `data_t\nloop_\n${cols.map((c) => "_atom_site." + c).join("\n")}\n${rows.join("\n")}\n`, icodes };
}

const label = (a: any) => `${a.chain}${a.resi}${String(a.icode ?? "").trim()}`;

function load(data: string, format: "pdb" | "cif", icodes: Record<number, string> = {}, quality = 10): any {
  const model = new $3Dmol.GLModel(0, { cartoonQuality: quality });
  model.addMolData(data, format, modelParseOptions(format, quality));
  const drop = redundantConformers(model.selectedAtoms({}));
  if (drop.length > 0) model.removeAtoms(drop);
  const atoms = model.selectedAtoms({});
  for (const atom of atoms) if (atom.serial in icodes) atom.icode = icodes[atom.serial];
  prepareCartoonBackbone(atoms);
  return model;
}

/** Residue pairs joined by ribbon triangles. Vertex colours carry the residue identity. */
function ribbonLinks(model: any, spec: Record<string, any> = { hetflag: false }): Set<string> {
  const ids: string[] = [];
  const colorfunc = (a: any) => {
    const key = label(a);
    if (!ids.includes(key)) ids.push(key);
    return ids.indexOf(key) + 1;
  };
  model.setStyle({}, {});
  model.setStyle(cartoonSelection(spec), { cartoon: { thickness: 0.45, arrows: true, tubes: false, colorfunc } }, true);
  for (const a of model.selectedAtoms({ alternateBackbone: true })) delete a.style.cartoon;
  const links = new Set<string>();
  const visit = (node: any) => {
    for (const g of node.geometry?.geometryGroups ?? []) {
      const residue = (v: number) => ids[
        [0, 1, 2].reduce((sum, k) => sum * 256 + Math.round(g.colorArray[3 * v + k] * 255), 0) - 1];
      for (let f = 0; f < g.faceidx; f += 3) {
        const [a, b, c] = [0, 1, 2].map((k) => residue(g.faceArray[f + k]));
        for (const [p, q] of [[a, b], [b, c], [a, c]]) if (p !== q) links.add(`${p}-${q}`).add(`${q}-${p}`);
      }
    }
    for (const child of node.children ?? []) visit(child);
  };
  visit(model.createMolObj(model.atoms, {}));
  return links;
}

const chain = (id: string, count: number, edit: (r: Res, i: number) => Partial<Res> = () => ({}), shift?: Vec): Res[] =>
  Array.from({ length: count }, (_, i) => {
    const r: Res = { chain: id, seq: i + 1, at: i, shift };
    return { ...r, ...edit(r, i) };
  });

const idOf = (r: Res) => `${r.chain}${r.seq}${r.icode ?? ""}`;
function missing(links: Set<string>, residues: Res[]): string[] {
  return residues.slice(1)
    .map((r, i) => [residues[i], r])
    .filter(([a, b]) => a.chain === b.chain && b.at === a.at + 1 && !links.has(`${idOf(a)}-${idOf(b)}`))
    .map(([a, b]) => `${idOf(a)}-${idOf(b)}`);
}

function expectContinuous(name: string, residues: Res[]) {
  const cif = toCif(residues);
  for (const quality of [6, 10, 14]) {
    for (const [format, model] of [
      ["pdb", load(toPdb(residues), "pdb", {}, quality)],
      ["cif", load(cif.data, "cif", cif.icodes, quality)],
    ] as const) {
      const gaps = missing(ribbonLinks(model), residues);
      check(gaps.length === 0, `${name} (${format}, quality ${quality}) has ribbon gaps: ${gaps.join(" ")}`);
    }
  }
}

function testSixChainModifiedResidues() {
  const residues = [..."ABCDEF"].flatMap((id, k) =>
    chain(id, 9, (_, i) => (i === 0 || i === 4 || i === 5 ? { resn: "MSE", het: true } : {}), [0, 12 * k, 0]));
  expectContinuous("6-chain MSE oligomer", residues);
  const model = load(toPdb(residues), "pdb");
  const excluded = ribbonLinks(model, { and: [{ hetflag: false }, { not: { resn: "MSE" } }] });
  check(!excluded.has("A4-A5") && excluded.has("A2-A3"), "'protein and not resn MSE' still hides MSE");
  check(model.selectedAtoms({ hetflag: false, resn: "MSE" }).length === 0, "records keep their HETATM flag");
}

function testInsertionCodes() {
  const names: Array<[number, string?]> = [[35], [36], [37], [37, "A"], [37, "B"], [37, "C"], [38], [39]];
  expectContinuous("insertion codes", chain("H", names.length, (_, i) => ({ seq: names[i][0], icode: names[i][1] })));
}

function testAlternateLocations() {
  expectContinuous("altLoc-heavy", chain("A", 10, (_, i) =>
    i === 2 ? { alts: ["B"] } : i === 4 ? { alts: ["B", "C"] } : i === 6 ? { alts: ["1", "2"] } : i > 7 ? { alts: ["A", "B"] } : {}));

  const model = load(toPdb(chain("A", 5, (_, i) => (i === 2 ? { alts: ["A", "B"] } : {}))), "pdb");
  const shown = model.selectedAtoms({ resi: 3 });
  check(shown.length === 4 && shown.every((a: any) => a.altLoc === "A"), "conformer A stays the only one shown");

  const atom = (altLoc: string, resn: string, name: string) => ({ chain: "A", resi: 1, icode: "", altLoc, resn, atom: name });
  const micro = [atom("A", "SER", "CA"), atom("A", "SER", "OG"), atom("B", "THR", "CA"), atom("B", "THR", "CG2")];
  check(redundantConformers(micro).every((a) => a.resn === "THR") && redundantConformers(micro).length === 2,
    "microheterogeneity keeps one residue type");
}

function testArrowsWithAlternates() {
  // The last strand residue has two conformers: the arrow must span the last two residues, not both conformers.
  const residues = chain("A", 9, (_, i) => (i === 5 ? { alts: ["A", "B"] } : {}));
  const cif = toCif(residues);
  const model = load(cif.data, "cif");
  const first = model.selectedAtoms({ atom: "CA" });
  const strand = (a: any) => a.resi >= 2 && a.resi <= 6;
  for (const a of model.selectedAtoms({})) a.ss = strand(a) ? "s" : "c";
  for (let redraw = 0; redraw < 3; redraw += 1) {
    check(missing(ribbonLinks(model), residues).length === 0, `strand stays continuous on redraw ${redraw}`);
    check(first.every((a: any) => a.ss === (strand(a) ? "s" : "c")), `arrow markers are restored on redraw ${redraw}`);
  }
}

function testBreaks() {
  // C-N 1.80 A with CA-CA 4.3 A: bonded for PyMOL, split by 3Dmol's stricter limits.
  expectContinuous("stretched peptide bond", chain("A", 8, (_, i) => (i > 3 ? { shift: [0.6, 0, 0] } : {})));

  // Missing residues: 4 and 5 absent. Also an unresolved insertion (3A) between bonded-looking numbers.
  const gapped = chain("A", 9).filter((r) => r.seq !== 4 && r.seq !== 5);
  const links = ribbonLinks(load(toPdb(gapped), "pdb"));
  check(missing(links, gapped).length === 0 && !links.has("A3-A6"), "a real gap stays open");
  const insertionGap = chain("A", 8, (_, i) => (i > 3 ? { seq: i === 4 ? 4 : i, icode: i === 4 ? "C" : undefined, at: i + 2 } : {}));
  const insLinks = ribbonLinks(load(toPdb(insertionGap), "pdb"));
  check(!insLinks.has("A4-A4C") && missing(insLinks, insertionGap).length === 0, "a gap inside an insertion stays open");

  const two = [...chain("A", 5), ...chain("B", 5, (r) => ({ seq: r.seq + 5, at: r.at + 5 }))];
  const twoLinks = ribbonLinks(load(toPdb(two), "pdb"));
  check(!twoLinks.has("A5-B6"), "separate chains are never joined");

  const ligand: Res[] = [...chain("A", 5), { chain: "A", seq: 201, resn: "MSE", het: true, at: 20 }];
  check(load(toPdb(ligand), "pdb").selectedAtoms({ modifiedPolymer: true }).length === 0, "a free amino acid is not polymer");
}

export function runCartoonContinuitySelfTest(): string {
  failures.length = 0;
  checks = 0;
  testSixChainModifiedResidues();
  testInsertionCodes();
  testAlternateLocations();
  testArrowsWithAlternates();
  testBreaks();
  if (failures.length > 0) {
    throw new Error(`cartoonContinuitySelfTest: ${failures.length}/${checks} checks failed:\n - ${failures.join("\n - ")}`);
  }
  return `cartoonContinuitySelfTest: all ${checks} checks passed`;
}
