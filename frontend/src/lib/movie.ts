/** Pure playback math for rock/roll, scene tours and conformational morphs. */

export const ROCK_AMPLITUDE_DEG = 12;
const ROCK_RAD_PER_SEC = 2.2;
export const DEFAULT_ROLL_DEG_PER_SEC = 30;
export const MIN_PLAYBACK_SECONDS = 0.2;
export const MAX_PLAYBACK_SECONDS = 600;

export type CameraMotion =
  | { kind: "rock"; axis: "x" | "y" | "z" }
  | { kind: "roll"; axis: "x" | "y" | "z"; degPerSec: number };

/** Accumulated angle after `seconds`. Viewers apply the difference between two frames, so zooming
 * or dragging during playback is kept and the speed does not depend on the frame rate. */
export function cameraMotionAngle(motion: CameraMotion, seconds: number): number {
  return motion.kind === "rock"
    ? ROCK_AMPLITUDE_DEG * Math.sin(seconds * ROCK_RAD_PER_SEC)
    : motion.degPerSec * seconds;
}

export function nextTourLeg(index: number, count: number, loop: boolean): number | null {
  if (index + 1 < count) return index + 1;
  return loop && count > 1 ? 0 : null;
}

export function smoothstep(t: number): number {
  const c = Math.max(0, Math.min(1, t));
  return c * c * (3 - 2 * c);
}

/** Morph position (0 = first object, 1 = second). Looping plays back and forth. */
export function morphFraction(elapsed: number, duration: number, loop: boolean): { t: number; done: boolean } {
  const phase = Math.max(0, elapsed) / duration;
  if (!loop) return { t: smoothstep(phase), done: phase >= 1 };
  const p = phase % 2;
  return { t: smoothstep(p <= 1 ? p : 2 - p), done: false };
}

/** Elapsed time at which `morphFraction` reaches `t`, so playback resumes from a scrubbed frame. */
export function morphElapsed(t: number, duration: number): number {
  const c = Math.max(0, Math.min(1, t));
  return duration * (0.5 - Math.sin(Math.asin(1 - 2 * c) / 3));
}

export interface MorphAtom {
  chain?: string;
  resi?: number;
  icode?: string;
  resn?: string;
  atom?: string;
  altLoc?: string;
  x: number;
  y: number;
  z: number;
}

const WATER = new Set(["HOH", "WAT", "DOD", "H2O", "SOL", "TIP", "TIP3"]);
const BACKBONE = new Set(["N", "CA", "C", "O", "CB", "P", "O5'", "C5'", "C4'", "C3'", "O3'"]);
const text = (v: unknown) => String(v ?? "").trim();
// Residue name CA is a calcium ion, not an alpha carbon.
export const isTrace = (a: MorphAtom) => ["CA", "P"].includes(text(a.atom)) && text(a.resn) !== "CA";

export interface MorphMatch {
  /** Index pairs [first, second]; each atom is used at most once. */
  pairs: Array<[number, number]>;
  tracePairs: number;
  /** CA/P RMSD of the structures as displayed, without any fit. */
  traceRmsd: number;
}

/**
 * Pair atoms by chain, residue number, insertion code and name. Mutated residues share only their
 * backbone. Waters and unmatched atoms are left out. If both objects have one polymer chain, those
 * chains are paired even when their names differ.
 */
export function matchMorphAtoms(first: MorphAtom[], second: MorphAtom[]): MorphMatch {
  const traceChains = (atoms: MorphAtom[]) => [...new Set(atoms.filter(isTrace).map((a) => text(a.chain)))];
  const chainsA = traceChains(first);
  const chainsB = traceChains(second);
  const single = chainsA.length === 1 && chainsB.length === 1;
  const key = (a: MorphAtom, chain: string) => JSON.stringify([chain, a.resi, text(a.icode), text(a.atom)]);

  const index = new Map<string, number>();
  second.forEach((b, j) => {
    if (WATER.has(text(b.resn).toUpperCase())) return;
    const k = key(b, single && text(b.chain) === chainsB[0] ? chainsA[0] : text(b.chain));
    if (!index.has(k)) index.set(k, j);
  });

  const pairs: Array<[number, number]> = [];
  let tracePairs = 0;
  let sum = 0;
  first.forEach((a, i) => {
    if (WATER.has(text(a.resn).toUpperCase())) return;
    const k = key(a, text(a.chain));
    const j = index.get(k);
    if (j === undefined) return;
    const b = second[j];
    if (text(a.resn) !== text(b.resn) && !BACKBONE.has(text(a.atom))) return;
    index.delete(k);
    pairs.push([i, j]);
    if (isTrace(a)) {
      tracePairs += 1;
      sum += (a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2;
    }
  });
  return { pairs, tracePairs, traceRmsd: tracePairs ? Math.sqrt(sum / tracePairs) : 0 };
}
