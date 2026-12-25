/**
 * Side chains in internal coordinates. Every atom is rebuilt from its three predecessors with an
 * interpolated bond length, bond angle and torsion, so a rotamer change swings around its bonds
 * instead of cutting straight through them. Branches and rings follow one leading torsion per
 * bond, which keeps them in shape.
 */
import type { MorphAtom } from "./movie";

type Vec3 = [number, number, number];
type Point = { x: number; y: number; z: number };

interface Joint {
  atom: number;
  /** Predecessors: bonded parent, then its parent, then the one before. */
  parent: number;
  second: number;
  third: number;
  length: [number, number];
  angle: [number, number];
  /** Start torsion and signed change; relative to `leader` (a joint index) when that is >= 0. */
  torsion: [number, number];
  leader: number;
}
export interface SideChain {
  joints: Joint[];
  /** Bonds not used to build the chain (ring closures), which must survive the motion. */
  closures: Array<[number, number]>;
}

const name = (a: MorphAtom) => String(a.atom ?? "").trim().toUpperCase();
const isHydrogen = (a: MorphAtom) => /^\d*[HD]/.test(name(a));
const hasAltLoc = (a: MorphAtom) => !["", ".", "?"].includes(String(a.altLoc ?? "").trim());
const at = (p: Float64Array, i: number): Vec3 => [p[3 * i], p[3 * i + 1], p[3 * i + 2]];
const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const distance = (p: Float64Array, i: number, j: number) => Math.hypot(...sub(at(p, i), at(p, j)));
const wrap = (a: number) => a - 2 * Math.PI * Math.round(a / (2 * Math.PI));

function angleAt(p: Float64Array, i: number, j: number, k: number): number {
  const u = sub(at(p, i), at(p, j));
  const v = sub(at(p, k), at(p, j));
  return Math.atan2(Math.hypot(...cross(u, v)), dot(u, v));
}

function torsionOf(p: Float64Array, i: number, j: number, k: number, l: number): number {
  const b1 = sub(at(p, j), at(p, i));
  const b2 = sub(at(p, k), at(p, j));
  const b3 = sub(at(p, l), at(p, k));
  const n2 = cross(b2, b3);
  return Math.atan2(Math.hypot(...b2) * dot(b1, n2), dot(cross(b1, b2), n2));
}

const MAX_BOND = 2.05;
const MAX_HYDROGEN_BOND = 1.3;
/** Covalent and metal links to another residue, including disulfides. */
const MAX_LINK = 2.4;

/**
 * Build the side chain of one residue, or null when it has to stay linear: missing backbone or
 * linking atoms, alternate locations, a ring through the backbone (proline), a bond that exists in
 * one structure only, or a straight angle that leaves a torsion undefined.
 */
export function buildSideChain(
  atoms: MorphAtom[], from: Float64Array, to: Float64Array, members: number[]
): SideChain | null {
  if (members.some((i) => hasAltLoc(atoms[i]))) return null;
  const byName = (n: string) => members.find((i) => name(atoms[i]) === n) ?? -1;
  const [n, ca, c] = [byName("N"), byName("CA"), byName("C")];
  if (n < 0 || ca < 0 || c < 0) return null;

  const bonded = (i: number, j: number): boolean | null => {
    const [h, g] = [isHydrogen(atoms[i]), isHydrogen(atoms[j])];
    if (h && g) return false;
    const limit = h || g ? MAX_HYDROGEN_BOND : MAX_BOND;
    const [start, end] = [distance(from, i, j) < limit, distance(to, i, j) < limit];
    return start === end ? start : null;
  };

  // Atoms on the main chain keep the body's own motion.
  const main = new Set([n, ca, c]);
  for (const i of members) {
    if (i === ca) continue;
    if (["O", "OXT", "OT1", "OT2"].includes(name(atoms[i])) || (isHydrogen(atoms[i]) && bonded(i, n))) main.add(i);
  }
  const side = members.filter((i) => !main.has(i));
  if (side.length === 0) return null;
  const neighbours = new Map<number, number[]>([...side, ca].map((i) => [i, []]));
  for (let x = 0; x < side.length; x += 1) {
    for (const j of [...main, ...side.slice(0, x)]) {
      const bond = bonded(side[x], j);
      if (bond === null) return null;
      if (!bond) continue;
      if (main.has(j) && j !== ca) return null;
      neighbours.get(side[x])!.push(j);
      neighbours.get(j)!.push(side[x]);
    }
  }

  const before = new Map<number, number>([[ca, n], [n, c]]);
  const joints: Joint[] = [];
  const closures: Array<[number, number]> = [];
  const queue = [ca];
  for (let q = 0; q < queue.length; q += 1) {
    const parent = queue[q];
    const second = before.get(parent)!;
    const third = before.get(second)!;
    const children = neighbours.get(parent)!.filter((i) => i !== second);
    // Heavy atoms lead the torsion; hydrogens and other branches follow.
    children.sort((i, j) => Number(isHydrogen(atoms[i])) - Number(isHydrogen(atoms[j])));
    let leader = -1;
    for (const atom of children) {
      if (before.has(atom)) {
        if (!closures.some(([i, j]) => i === atom && j === parent)) closures.push([parent, atom]);
        continue;
      }
      before.set(atom, parent);
      queue.push(atom);
      const start = torsionOf(from, third, second, parent, atom);
      const end = torsionOf(to, third, second, parent, atom);
      const lead = joints[leader];
      const offset = lead ? start - torsionOf(from, third, second, parent, lead.atom) : start;
      const target = lead ? end - torsionOf(to, third, second, parent, lead.atom) : end;
      joints.push({
        atom, parent, second, third, leader,
        length: [distance(from, parent, atom), distance(to, parent, atom)],
        angle: [angleAt(from, second, parent, atom), angleAt(to, second, parent, atom)],
        torsion: [offset, wrap(target - offset)],
      });
      if (leader < 0) leader = joints.length - 1;
    }
    if (leader >= 0 && [from, to].some((p) => Math.sin(angleAt(p, third, second, parent)) < 0.1)) return null;
  }
  return queue.length === side.length + 1 ? { joints, closures } : null;
}

/** Groups that look the same after half a turn: the torsion that turns them and the names it swaps. */
const PHENYL = {
  axis: ["CA", "CB", "CG"],
  swaps: [["CD1", "CD2"], ["CE1", "CE2"], ["HD1", "HD2"], ["HE1", "HE2"]],
  protons: [] as string[],
};
const SYMMETRIC: Record<string, { axis: string[]; swaps: string[][]; protons: string[] }> = {
  PHE: PHENYL,
  TYR: PHENYL,
  // A proton on either oxygen makes the two different.
  ASP: { axis: ["CA", "CB", "CG"], swaps: [["OD1", "OD2"]], protons: ["HD1", "HD2"] },
  GLU: { axis: ["CB", "CG", "CD"], swaps: [["OE1", "OE2"]], protons: ["HE1", "HE2"] },
};

/**
 * Which of two equivalent atoms is called 1 or 2 is arbitrary, so the structures may name them the
 * other way round. Returns the end positions with such pairs exchanged wherever that makes the turn
 * shorter: the group never turns more than 90 degrees, and the end picture is unchanged because
 * only atoms of the same element trade places. Returns `to` itself when there is nothing to swap.
 */
export function pairSymmetricAtoms(
  atoms: MorphAtom[], from: Float64Array, to: Float64Array, residues: Iterable<number[]>
): Float64Array {
  let paired = to;
  for (const members of residues) {
    const group = SYMMETRIC[String(atoms[members[0]].resn ?? "").trim().toUpperCase()];
    if (!group) continue;
    const ids = new Map(members.map((i) => [name(atoms[i]), i]));
    const axis = group.axis.map((n) => ids.get(n) ?? -1);
    const swaps = group.swaps.map((pair) => pair.map((n) => ids.get(n) ?? -1));
    const [one, two] = swaps[0];
    if (axis.includes(-1) || one < 0 || two < 0 || group.protons.some((n) => ids.has(n))) continue;
    // Half a pair would tear the group apart.
    if (swaps.some(([i, j]) => i < 0 !== j < 0)) continue;
    const [a, b, c] = axis;
    const start = torsionOf(from, a, b, c, one);
    const named = Math.abs(wrap(torsionOf(to, a, b, c, one) - start));
    const swapped = Math.abs(wrap(torsionOf(to, a, b, c, two) - start));
    if (!(swapped < named - 1e-6)) continue;
    if (paired === to) paired = to.slice();
    for (const [i, j] of swaps) {
      if (i < 0) continue;
      paired.set(at(to, j), 3 * i);
      paired.set(at(to, i), 3 * j);
    }
  }
  return paired;
}

/** Residues (by id) whose side chain is bonded to another residue in both structures. */
export function linkedResidues(
  atoms: MorphAtom[], from: Float64Array, to: Float64Array, residueIds: Int32Array
): Set<number> {
  const linked = new Set<number>();
  const peptide = new Set(["N", "C", "O", "CA"]);
  const cells = new Map<string, number[]>();
  const cell = (v: number) => Math.floor(v / MAX_LINK);
  for (let i = 0; i < atoms.length; i += 1) {
    if (isHydrogen(atoms[i])) continue;
    const [x, y, z] = at(from, i).map(cell);
    for (let dx = -1; dx <= 1; dx += 1) for (let dy = -1; dy <= 1; dy += 1) for (let dz = -1; dz <= 1; dz += 1) {
      for (const j of cells.get(`${x + dx},${y + dy},${z + dz}`) ?? []) {
        if (residueIds[i] === residueIds[j]) continue;
        if (distance(from, i, j) >= MAX_LINK || distance(to, i, j) >= MAX_LINK) continue;
        if (!peptide.has(name(atoms[i]))) linked.add(residueIds[i]);
        if (!peptide.has(name(atoms[j]))) linked.add(residueIds[j]);
      }
    }
    const key = `${x},${y},${z}`;
    const bucket = cells.get(key);
    if (bucket) bucket.push(i);
    else cells.set(key, [i]);
  }
  return linked;
}

/** Rebuild one side chain at `u` (0..1) on the backbone already written to `out`. */
export function placeSideChain(out: Point[], { joints }: SideChain, u: number): void {
  const torsions: number[] = [];
  for (const joint of joints) {
    const mix = ([a, b]: [number, number]) => a + u * (b - a);
    const torsion = joint.torsion[0] + u * joint.torsion[1] + (joint.leader < 0 ? 0 : torsions[joint.leader]);
    torsions.push(torsion);
    const [a, b, c] = [out[joint.third], out[joint.second], out[joint.parent]];
    const bcLength = Math.hypot(c.x - b.x, c.y - b.y, c.z - b.z);
    const bc: Vec3 = [(c.x - b.x) / bcLength, (c.y - b.y) / bcLength, (c.z - b.z) / bcLength];
    const normal = cross([b.x - a.x, b.y - a.y, b.z - a.z], bc);
    const normalLength = Math.hypot(...normal);
    const n: Vec3 = [normal[0] / normalLength, normal[1] / normalLength, normal[2] / normalLength];
    const m = cross(n, bc);
    const length = mix(joint.length);
    const angle = mix(joint.angle);
    const along = -length * Math.cos(angle);
    const inPlane = length * Math.sin(angle) * Math.cos(torsion);
    const outOfPlane = length * Math.sin(angle) * Math.sin(torsion);
    const p = out[joint.atom];
    p.x = c.x + along * bc[0] + inPlane * m[0] + outOfPlane * n[0];
    p.y = c.y + along * bc[1] + inPlane * m[1] + outOfPlane * n[1];
    p.z = c.z + along * bc[2] + inPlane * m[2] + outOfPlane * n[2];
  }
}

/** Ring closures keep their length (within `tolerance` Å) and nothing degenerates at `u`. */
export function sideChainHolds(
  out: Point[], chain: SideChain, from: Float64Array, to: Float64Array, u: number, tolerance = 0.15
): boolean {
  return chain.joints.every(({ atom }) => Number.isFinite(out[atom].x + out[atom].y + out[atom].z)) &&
    chain.closures.every(([i, j]) => {
      const now = Math.hypot(out[i].x - out[j].x, out[i].y - out[j].y, out[i].z - out[j].z);
      const start = distance(from, i, j);
      return Math.abs(now - (start + u * (distance(to, i, j) - start))) <= tolerance;
    });
}
