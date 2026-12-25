/**
 * Rigid-body conformational morph.
 *
 * Each chain is split into domains that move as units. The largest one is the root; every other
 * body moves relative to its parent: chains turn about their centre, domains of one chain about the
 * hinge they share. A frame is rotation SLERP + translation lerp per body, with the remaining
 * difference (loops) added linearly inside the moving body, so both ends are exact. Side chains
 * then swing about their own bonds on that backbone (see morphSideChains.ts) where possible.
 * Atoms without a usable body (too few points, collinear) move linearly within the parent, or in
 * space if there is none.
 */
import { conjugateQuat, multiplyQuat, rotatePointByQuat, slerpQuaternion, type Quat4 } from "./cameraMath";
import { isTrace, type MorphAtom } from "./movie";
import { buildSideChain, linkedResidues, pairSymmetricAtoms, placeSideChain, sideChainHolds, type SideChain } from "./morphSideChains";

type Vec3 = [number, number, number];
/** x -> rotate(x, q) + shift */
interface Rigid {
  q: Quat4;
  shift: Vec3;
}
interface Body {
  /** Index of an earlier body, or -1 for the root. */
  parent: number;
  /** Point the body turns about, in start coordinates, and its displacement in the parent frame. */
  pivot: Vec3;
  move: Vec3;
  q: Quat4;
}
export interface MorphPlan {
  from: Float64Array;
  /** End positions; equivalent atoms (e.g. PHE CD1/CD2) may have traded places. */
  to: Float64Array;
  /** End position minus start position, seen from inside the atom's body. */
  residual: Float64Array;
  /** Body of each atom, or -1 for plain linear motion. */
  bodyOf: Int32Array;
  bodies: Body[];
  /** Side chains rebuilt from bond lengths, angles and torsions; all others move linearly. */
  sideChains: SideChain[];
}

const IDENTITY: Quat4 = [0, 0, 0, 1];
const SEED = 20;
/** Residues within this distance (Å) of a body's motion belong to it. */
const DOMAIN_TOLERANCE = 2.5;
const MIN_DOMAIN = 20;
const MIN_RUN = 8;
const MAX_DOMAINS = 8;

const at = (a: Float64Array, i: number): Vec3 => [a[3 * i], a[3 * i + 1], a[3 * i + 2]];
const rotate = (p: Vec3, q: Quat4) => rotatePointByQuat({ x: p[0], y: p[1], z: p[2] }, q);
const add = (a: Vec3, b: Vec3): Vec3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const transform = (p: Vec3, r: Rigid): Vec3 => add(rotate(p, r.q), r.shift);
const inverse = (r: Rigid): Rigid => {
  const q = conjugateQuat(r.q);
  return { q, shift: rotate([-r.shift[0], -r.shift[1], -r.shift[2]], q) };
};

function mean(points: Float64Array, ids: ArrayLike<number>): Vec3 {
  const c: Vec3 = [0, 0, 0];
  for (let n = 0; n < ids.length; n += 1) {
    for (let k = 0; k < 3; k += 1) c[k] += points[3 * ids[n] + k] / ids.length;
  }
  return c;
}

/** Eigenvalues and eigenvectors (columns) of a symmetric 4x4 matrix by cyclic Jacobi rotations. */
function eigen4(m: number[][]): { values: number[]; vectors: number[][] } {
  const a = m.map((row) => [...row]);
  const v = [0, 1, 2, 3].map((i) => [0, 1, 2, 3].map((j): number => (i === j ? 1 : 0)));
  for (let sweep = 0; sweep < 30; sweep += 1) {
    let off = 0;
    let diag = 0;
    for (let i = 0; i < 4; i += 1) {
      diag += a[i][i] ** 2;
      for (let j = i + 1; j < 4; j += 1) off += a[i][j] ** 2;
    }
    if (off <= 1e-28 * (diag + off)) break;
    for (let p = 0; p < 3; p += 1) {
      for (let q = p + 1; q < 4; q += 1) {
        if (a[p][q] === 0) continue;
        const theta = (a[q][q] - a[p][p]) / (2 * a[p][q]);
        const t = (theta >= 0 ? 1 : -1) / (Math.abs(theta) + Math.hypot(theta, 1));
        const c = 1 / Math.hypot(t, 1);
        const s = t * c;
        for (let k = 0; k < 4; k += 1) [a[k][p], a[k][q]] = [c * a[k][p] - s * a[k][q], s * a[k][p] + c * a[k][q]];
        for (let k = 0; k < 4; k += 1) [a[p][k], a[q][k]] = [c * a[p][k] - s * a[q][k], s * a[p][k] + c * a[q][k]];
        for (let k = 0; k < 4; k += 1) [v[k][p], v[k][q]] = [c * v[k][p] - s * v[k][q], s * v[k][p] + c * v[k][q]];
      }
    }
  }
  return { values: [0, 1, 2, 3].map((i) => a[i][i]), vectors: v };
}

/**
 * Least-squares superposition (Kabsch problem, solved with Horn's quaternion method, so the result
 * is always a proper rotation). Null when the rotation is not determined: fewer than three points,
 * or collinear/coincident ones.
 */
export function fitRigid(from: Float64Array, to: Float64Array, ids: ArrayLike<number>): Rigid | null {
  if (ids.length < 3) return null;
  const a = mean(from, ids);
  const b = mean(to, ids);
  const s = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  let scale = 0;
  for (let n = 0; n < ids.length; n += 1) {
    const p = sub(at(from, ids[n]), a);
    const q = sub(at(to, ids[n]), b);
    scale += Math.hypot(...p) * Math.hypot(...q);
    for (let i = 0; i < 3; i += 1) for (let j = 0; j < 3; j += 1) s[i][j] += p[i] * q[j];
  }
  const { values, vectors } = eigen4([
    [s[0][0] + s[1][1] + s[2][2], s[1][2] - s[2][1], s[2][0] - s[0][2], s[0][1] - s[1][0]],
    [s[1][2] - s[2][1], s[0][0] - s[1][1] - s[2][2], s[0][1] + s[1][0], s[2][0] + s[0][2]],
    [s[2][0] - s[0][2], s[0][1] + s[1][0], s[1][1] - s[0][0] - s[2][2], s[1][2] + s[2][1]],
    [s[0][1] - s[1][0], s[2][0] + s[0][2], s[1][2] + s[2][1], s[2][2] - s[0][0] - s[1][1]],
  ]);
  const order = [0, 1, 2, 3].sort((i, j) => values[j] - values[i]);
  // Two equally good rotations mean the points do not fix one.
  if (!(values[order[0]] - values[order[1]] > 1e-3 * scale)) return null;
  const [w, x, y, z] = vectors.map((row) => row[order[0]]);
  const q: Quat4 = [x, y, z, w];
  return { q, shift: sub(b, rotate(a, q)) };
}

const deviation = (from: Float64Array, to: Float64Array, i: number, fit: Rigid) =>
  Math.hypot(...sub(transform(at(from, i), fit), at(to, i)));

/** Split one chain's trace atoms (in sequence order) into rigid domains. Returns a label per atom. */
function splitDomains(from: Float64Array, to: Float64Array, trace: number[]): { labels: number[]; fits: Rigid[] } {
  const labels = trace.map(() => -1);
  const fits: Rigid[] = [];
  const whole = fitRigid(from, to, trace);
  if (!whole) return { labels, fits };
  if (trace.length < 2 * MIN_DOMAIN || trace.every((i) => deviation(from, to, i, whole) < DOMAIN_TOLERANCE)) {
    return { labels: trace.map(() => 0), fits: [whole] };
  }

  // Largest body first: grow every seed window to the residues that share its motion.
  let free = trace.map((_, n) => n);
  while (fits.length < MAX_DOMAINS && free.length >= MIN_DOMAIN) {
    let best: { members: number[]; fit: Rigid } | null = null;
    const stride = Math.max(SEED / 2, Math.floor(free.length / 100));
    for (let start = 0; start + SEED <= free.length; start += stride) {
      let members = free.slice(start, start + SEED);
      let fit = fitRigid(from, to, members.map((n) => trace[n]));
      for (let round = 0; fit && round < 8; round += 1) {
        const current: Rigid = fit;
        const next = free.filter((n) => deviation(from, to, trace[n], current) < DOMAIN_TOLERANCE);
        if (next.length < MIN_DOMAIN) break;
        const settled = next.length === members.length && next.every((n, k) => n === members[k]);
        members = next;
        if (settled) break;
        fit = fitRigid(from, to, members.map((n) => trace[n]));
      }
      if (fit && members.length >= MIN_DOMAIN && members.length > (best?.members.length ?? 0)) best = { members, fit };
    }
    if (!best) break;
    for (const n of best.members) labels[n] = fits.length;
    // Residues next to a hinge pull the fit towards the other domain, so refine on the core.
    let fit = best.fit;
    for (let round = 0; round < 5; round += 1) {
      const errors = best.members.map((n) => deviation(from, to, trace[n], fit));
      const limit = 2 * [...errors].sort((x, y) => x - y)[errors.length >> 1];
      const core = best.members.filter((_, k) => errors[k] <= limit).map((n) => trace[n]);
      fit = (core.length >= MIN_DOMAIN / 2 && fitRigid(from, to, core)) || fit;
    }
    fits.push(fit);
    free = free.filter((n) => labels[n] < 0);
  }
  if (fits.length === 0) return { labels: trace.map(() => 0), fits: [whole] };

  // Loops and stray short runs join whichever neighbour describes them better.
  for (;;) {
    const runs: Array<{ start: number; end: number; label: number }> = [];
    labels.forEach((label, n) => {
      const last = runs[runs.length - 1];
      if (last?.label === label) last.end = n + 1;
      else runs.push({ start: n, end: n + 1, label });
    });
    const weak = runs
      .map((run, r) => ({ ...run, r }))
      .filter((run) => run.label < 0 || run.end - run.start < MIN_RUN)
      .sort((x, y) => x.end - x.start - (y.end - y.start));
    const pick = weak.find(({ r }) => (runs[r - 1]?.label ?? -1) >= 0 || (runs[r + 1]?.label ?? -1) >= 0);
    if (!pick || runs.length === 1) break;
    const options = [runs[pick.r - 1], runs[pick.r + 1]].filter((run) => run && run.label >= 0);
    const cost = (label: number) => {
      let sum = 0;
      for (let n = pick.start; n < pick.end; n += 1) sum += deviation(from, to, trace[n], fits[label]);
      return sum;
    };
    const label = options.sort((x, y) => cost(x.label) - cost(y.label))[0].label;
    labels.fill(label, pick.start, pick.end);
  }
  return { labels, fits };
}

/** `atoms` are the matched atoms of the first structure, in file order, with their coordinates in `from`. */
export function buildMorphPlan(atoms: MorphAtom[], from: Float64Array, end: Float64Array): MorphPlan {
  const count = atoms.length;
  const bodyOf = new Int32Array(count).fill(-1);
  const residual = new Float64Array(3 * count);
  const bodies: Body[] = [];
  const world: Rigid[] = [];

  const chainOf = (i: number) => String(atoms[i].chain ?? "").trim();
  const residueOf = (i: number) =>
    JSON.stringify([chainOf(i), atoms[i].resi, String(atoms[i].icode ?? "").trim(), atoms[i].resn]);
  const residues = new Map<string, number[]>();
  const chains = new Map<string, number[]>();
  atoms.forEach((atom, i) => {
    const key = residueOf(i);
    const members = residues.get(key);
    if (members) members.push(i);
    else residues.set(key, [i]);
    if (!isTrace(atom)) return;
    const trace = chains.get(chainOf(i));
    if (trace) trace.push(i);
    else chains.set(chainOf(i), [i]);
  });

  const residueIds = new Int32Array(count);
  [...residues.values()].forEach((members, id) => members.forEach((i) => (residueIds[i] = id)));
  const linked = linkedResidues(atoms, from, end, residueIds);
  // A linked side chain (metal, crosslink) keeps its names: they say which atom holds the link.
  const to = pairSymmetricAtoms(atoms, from, end, [...residues.values()].filter((_, id) => !linked.has(id)));

  const addBody = (parent: number, pivot: Vec3, fit: Rigid): number => {
    // The motion as seen from the parent: undo the parent's move after applying this one.
    const back = parent < 0 ? null : inverse(world[parent]);
    const end = back ? transform(transform(pivot, fit), back) : transform(pivot, fit);
    bodies.push({ parent, pivot, move: sub(end, pivot), q: back ? multiplyQuat(back.q, fit.q) : fit.q });
    world.push(fit);
    return bodies.length - 1;
  };

  const parts = [...chains.values()].map((trace) => {
    const { labels, fits } = splitDomains(from, to, trace);
    const sizes = fits.map((_, d) => labels.filter((l) => l === d).length);
    return { trace, labels, fits, sizes, main: sizes.indexOf(Math.max(...sizes)) };
  }).filter((part) => part.fits.length > 0);
  parts.sort((a, b) => b.sizes[b.main] - a.sizes[a.main]);

  for (const { trace, labels, fits, main } of parts) {
    const membersOf = (d: number) => trace.filter((_, n) => labels[n] === d);
    const ids = new Map([[main, addBody(bodies.length ? 0 : -1, mean(from, membersOf(main)), fits[main])]]);
    // Attach the other domains outwards from the main one, each about the hinge(s) to its parent.
    for (let grown = true; grown; ) {
      grown = false;
      for (const parent of [...ids.keys()]) {
        for (let d = 0; d < fits.length; d += 1) {
          if (ids.has(d)) continue;
          const hinge: number[] = [];
          for (let n = 1; n < trace.length; n += 1) {
            const [x, y] = [labels[n - 1], labels[n]];
            if ((x === d && y === parent) || (x === parent && y === d)) hinge.push(trace[n - 1], trace[n]);
          }
          if (hinge.length === 0) continue;
          ids.set(d, addBody(ids.get(parent)!, mean(from, hinge), fits[d]));
          grown = true;
        }
      }
    }
    trace.forEach((i, n) => {
      const body = ids.get(labels[n]) ?? -1;
      for (const j of residues.get(residueOf(i))!) bodyOf[j] = body;
    });
  }

  // A chain too short or straight to orient still follows the root, moving linearly within it.
  if (bodies.length > 0) {
    for (const trace of chains.values()) {
      for (const i of trace) {
        if (bodyOf[i] < 0) for (const j of residues.get(residueOf(i))!) bodyOf[j] = 0;
      }
    }
  }

  // Ligands and ions ride on the body of the nearest trace atom and turn on their own if they can.
  const anchors = [...chains.values()].flat().filter((i) => bodyOf[i] >= 0);
  for (const members of residues.values()) {
    if (members.some((i) => isTrace(atoms[i])) || anchors.length === 0) continue;
    const centre = mean(from, members);
    let nearest = anchors[0];
    let best = Infinity;
    for (const i of anchors) {
      const d = Math.hypot(...sub(at(from, i), centre));
      if (d < best) [best, nearest] = [d, i];
    }
    const parent = bodyOf[nearest];
    const fit = fitRigid(from, to, members);
    const body = fit ? addBody(parent, centre, fit) : parent;
    for (const i of members) bodyOf[i] = body;
  }

  const back = world.map(inverse);
  for (let i = 0; i < count; i += 1) {
    const end = bodyOf[i] < 0 ? at(to, i) : transform(at(to, i), back[bodyOf[i]]);
    residual.set(sub(end, at(from, i)), 3 * i);
  }
  const plan: MorphPlan = { from, to, residual, bodyOf, bodies, sideChains: [] };

  let candidates = [...residues.values()].flatMap((members, id) => {
    const chain = linked.has(id) ? null : buildSideChain(atoms, from, to, members);
    return chain ? [chain] : [];
  });
  // Keep only the side chains whose rings stay closed along the way.
  const probe = atoms.map(() => ({ x: 0, y: 0, z: 0 }));
  for (const u of [0.1, 0.3, 0.5, 0.7, 0.9]) {
    applyMorphFrame(probe, plan, u);
    candidates = candidates.filter((chain) => {
      placeSideChain(probe, chain, u);
      return sideChainHolds(probe, chain, from, to, u);
    });
  }
  plan.sideChains = candidates;
  return plan;
}

/** Write the morph at `t` (0..1) into `atoms`. Both ends (`plan.from`, `plan.to`) are reproduced exactly. */
export function applyMorphFrame(atoms: Array<{ x: number; y: number; z: number }>, plan: MorphPlan, t: number): void {
  const { from, to, residual, bodyOf, bodies } = plan;
  const u = Math.max(0, Math.min(1, t));
  if (u === 0 || u === 1) {
    const end = u === 0 ? from : to;
    for (let i = 0; i < atoms.length; i += 1) [atoms[i].x, atoms[i].y, atoms[i].z] = at(end, i);
    return;
  }
  // Row-major 3x4 matrices: composing once per body keeps the per-atom loop cheap.
  const frames: Rigid[] = [];
  const matrices = bodies.map((body) => {
    const q = slerpQuaternion(IDENTITY, body.q, u);
    const turned = rotate(body.pivot, q);
    const shift = body.pivot.map((v, k) => v + u * body.move[k] - turned[k]) as Vec3;
    const parent = frames[body.parent];
    const frame = parent ? { q: multiplyQuat(parent.q, q), shift: transform(shift, parent) } : { q, shift };
    frames.push(frame);
    const x = rotate([1, 0, 0], frame.q);
    const y = rotate([0, 1, 0], frame.q);
    const z = rotate([0, 0, 1], frame.q);
    return [x[0], y[0], z[0], frame.shift[0], x[1], y[1], z[1], frame.shift[1], x[2], y[2], z[2], frame.shift[2]];
  });
  for (let i = 0; i < atoms.length; i += 1) {
    const x = from[3 * i] + u * residual[3 * i];
    const y = from[3 * i + 1] + u * residual[3 * i + 1];
    const z = from[3 * i + 2] + u * residual[3 * i + 2];
    const m = matrices[bodyOf[i]];
    const atom = atoms[i];
    atom.x = m ? m[0] * x + m[1] * y + m[2] * z + m[3] : x;
    atom.y = m ? m[4] * x + m[5] * y + m[6] * z + m[7] : y;
    atom.z = m ? m[8] * x + m[9] * y + m[10] * z + m[11] : z;
  }
  for (const chain of plan.sideChains) placeSideChain(atoms, chain, u);
}
