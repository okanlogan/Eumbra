/**
 * Screened Coulombic electrostatic potential (ESP) from PQR / atom partial charges.
 *
 * Uses ChimeraX-style distance-dependent dielectric ε(r) = 4r, C = 332.0637 kcal·mol⁻¹·Å·e⁻²,
 * evaluated at the probe-shifted atomic surface distance (r_self = max(R_i, 1.0) + 1.4 Å) with
 * a 12 Å spatial-hash cutoff and symmetric [-10, +10] kcal/(mol·e) default color scale
 * (red = negative, white = neutral, blue = positive).
 */

export const COULOMB_CONST = 332.0637;
export const COULOMB_DIELECTRIC_SLOPE = 4.0;
export const COULOMB_PROBE_RADIUS = 1.4;
export const COULOMB_DEFAULT_CUTOFF = 12.0;
export const COULOMB_DEFAULT_MIN = -10.0;
export const COULOMB_DEFAULT_MAX = 10.0;
export const COULOMB_NEUTRAL_COLOR = "#d4d4d8";
export const COULOMB_GRADIENT_CSS =
  "linear-gradient(to right, #e02424 0%, #ffffff 50%, #1d4ed8 100%)";

export interface CoulombAtomInput {
  x: number;
  y: number;
  z: number;
  charge: number;
  radius?: number;
  serial?: number;
}

export interface CoulombResult {
  potentials: Float64Array;
  hasCharges: boolean;
  chargedCount: number;
  min: number;
  max: number;
  scaleMin: number;
  scaleMax: number;
}

const DEFAULT_RADIUS = 1.7;

/** Split a PQR ATOM/HETATM line into fields, handling glued 5/6-digit serials like `HETATM10000`. */
function parsePqrRecordLine(raw: string): CoulombAtomInput | null {
  const line = raw.trim();
  if (!line) return null;
  const normalized = line.replace(/^(ATOM|HETATM)(?=\d)/i, "$1 ");
  const parts = normalized.split(/\s+/);
  const rec = parts[0].toUpperCase();
  if (rec !== "ATOM" && rec !== "HETATM") return null;
  if (parts.length < 10) return null;
  const n = parts.length;
  const x = Number(parts[n - 5]);
  const y = Number(parts[n - 4]);
  const z = Number(parts[n - 3]);
  const charge = Number(parts[n - 2]);
  const radius = Number(parts[n - 1]);
  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z) || !Number.isFinite(charge)) {
    return null;
  }
  const serial = Number.parseInt(parts[1], 10);
  return {
    x,
    y,
    z,
    charge,
    radius: Number.isFinite(radius) && radius > 0 ? radius : DEFAULT_RADIUS,
    serial: Number.isFinite(serial) ? serial : undefined,
  };
}

/**
 * Parse first-model PQR ATOM/HETATM records (matches backend `read_pqr` and 3Dmol default
 * single-model loading). Stops at `ENDMDL`, `END`, or a second `MODEL` record, and supports
 * glued serial numbers such as `HETATM10000`.
 */
export function parsePqrAtoms(text: string): CoulombAtomInput[] {
  if (!text) return [];
  const out: CoulombAtomInput[] = [];
  let modelCount = 0;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    if (/^MODEL\b/i.test(line)) {
      modelCount += 1;
      if (modelCount > 1 || out.length > 0) break;
      continue;
    }
    if (/^(?:ENDMDL|END)\b/i.test(line)) {
      if (modelCount > 0 || out.length > 0) break;
      continue;
    }
    const atom = parsePqrRecordLine(line);
    if (atom) out.push(atom);
  }
  return out;
}

/** Fast check for whether the first model of a PQR text contains any non-zero partial charges. */
export function hasPqrChargesInText(data: string | undefined, format: string | undefined): boolean {
  if (!data || (format || "").toLowerCase() !== "pqr") return false;
  let modelCount = 0;
  let sawAtom = false;
  for (const raw of data.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    if (/^MODEL\b/i.test(line)) {
      modelCount += 1;
      if (modelCount > 1 || sawAtom) break;
      continue;
    }
    if (/^(?:ENDMDL|END)\b/i.test(line)) {
      if (modelCount > 0 || sawAtom) break;
      continue;
    }
    const atom = parsePqrRecordLine(line);
    if (!atom) continue;
    sawAtom = true;
    if (Math.abs(atom.charge) > 1e-6) return true;
  }
  return false;
}

/** Compute screened Coulombic potential at each atom's probe-shifted surface using a 3D cell grid. */
export function computeCoulombPotentials(
  atoms: ArrayLike<CoulombAtomInput>,
  opts?: { cutoff?: number; scaleMin?: number; scaleMax?: number }
): CoulombResult {
  const n = atoms.length;
  const cutoff = opts?.cutoff ?? COULOMB_DEFAULT_CUTOFF;
  const cutoff2 = cutoff * cutoff;
  const scaleMin = opts?.scaleMin ?? COULOMB_DEFAULT_MIN;
  const scaleMax = opts?.scaleMax ?? COULOMB_DEFAULT_MAX;
  const potentials = new Float64Array(n);

  const chargedIndices: number[] = [];
  const grid = new Map<string, number[]>();
  const invCell = 1 / Math.max(cutoff, 1.0);
  const cellKey = (cx: number, cy: number, cz: number) => `${cx},${cy},${cz}`;

  for (let i = 0; i < n; i += 1) {
    const a = atoms[i];
    if (!Number.isFinite(a.charge) || Math.abs(a.charge) <= 1e-6) continue;
    chargedIndices.push(i);
    const key = cellKey(Math.floor(a.x * invCell), Math.floor(a.y * invCell), Math.floor(a.z * invCell));
    let bucket = grid.get(key);
    if (!bucket) {
      bucket = [];
      grid.set(key, bucket);
    }
    bucket.push(i);
  }

  if (chargedIndices.length === 0) {
    return { potentials, hasCharges: false, chargedCount: 0, min: 0, max: 0, scaleMin, scaleMax };
  }

  const pref = COULOMB_CONST / COULOMB_DIELECTRIC_SLOPE;
  let minVal = Infinity;
  let maxVal = -Infinity;

  for (let i = 0; i < n; i += 1) {
    const ai = atoms[i];
    const rSelf = Math.max(ai.radius ?? DEFAULT_RADIUS, 1.0) + COULOMB_PROBE_RADIUS;
    const rSelf2 = rSelf * rSelf;
    const cx = Math.floor(ai.x * invCell);
    const cy = Math.floor(ai.y * invCell);
    const cz = Math.floor(ai.z * invCell);
    let phi = 0;

    for (let dx = -1; dx <= 1; dx += 1) {
      for (let dy = -1; dy <= 1; dy += 1) {
        for (let dz = -1; dz <= 1; dz += 1) {
          const bucket = grid.get(cellKey(cx + dx, cy + dy, cz + dz));
          if (!bucket) continue;
          for (let bi = 0; bi < bucket.length; bi += 1) {
            const j = bucket[bi];
            const aj = atoms[j];
            const rx = ai.x - aj.x;
            const ry = ai.y - aj.y;
            const rz = ai.z - aj.z;
            const d2 = rx * rx + ry * ry + rz * rz;
            if (d2 > cutoff2) continue;
            // Distance-dependent dielectric ε(r) = 4r => 1 / (4 * r_eff^2)
            phi += aj.charge / (d2 + rSelf2);
          }
        }
      }
    }

    const scaled = pref * phi;
    potentials[i] = scaled;
    if (scaled < minVal) minVal = scaled;
    if (scaled > maxVal) maxVal = scaled;
  }

  return {
    potentials,
    hasCharges: true,
    chargedCount: chargedIndices.length,
    min: Number.isFinite(minVal) ? minVal : 0,
    max: Number.isFinite(maxVal) ? maxVal : 0,
    scaleMin,
    scaleMax,
  };
}

function lerpHex(a: [number, number, number], b: [number, number, number], t: number): string {
  const c = Math.max(0, Math.min(1, t));
  const r = Math.round(a[0] + (b[0] - a[0]) * c);
  const g = Math.round(a[1] + (b[1] - a[1]) * c);
  const bl = Math.round(a[2] + (b[2] - a[2]) * c);
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${bl.toString(16).padStart(2, "0")}`;
}

const NEG_RGB: [number, number, number] = [0xe0, 0x24, 0x24];
const MID_RGB: [number, number, number] = [0xff, 0xff, 0xff];
const POS_RGB: [number, number, number] = [0x1d, 0x4e, 0xd8];

/** Map electrostatic potential (kcal/(mol·e)) to red (neg) -> white (0) -> blue (pos). */
export function coulombColor(
  phi: number,
  scaleMin = COULOMB_DEFAULT_MIN,
  scaleMax = COULOMB_DEFAULT_MAX
): string {
  if (!Number.isFinite(phi)) return COULOMB_NEUTRAL_COLOR;
  const span = scaleMax - scaleMin;
  if (span <= 0) return "#ffffff";
  const mid = (scaleMin + scaleMax) / 2;
  if (phi <= mid) {
    const denom = mid - scaleMin;
    return denom > 0 ? lerpHex(NEG_RGB, MID_RGB, (phi - scaleMin) / denom) : "#ffffff";
  }
  const denom = scaleMax - mid;
  return denom > 0 ? lerpHex(MID_RGB, POS_RGB, (phi - mid) / denom) : "#ffffff";
}

export interface CoulombLayerLike {
  id: string;
  selection: string;
  method: string;
  colorMethod: string;
  solidColor?: string;
  opacity: number;
  visible: boolean;
}

/**
 * Scope `color coulomb [, <expr>]` strictly to matching visible surface layers without
 * un-hiding unrelated hidden surfaces. If no matching visible surface exists, append a new
 * visible surface layer for `<expr>`.
 */
export function applyCoulombToLayers<T extends CoulombLayerLike>(
  layers: T[],
  expr: string | undefined,
  baseColor: string,
  idFactory: () => string
): T[] {
  const cleanExpr = (expr || "all").trim() || "all";
  const normExpr = cleanExpr.toLowerCase();
  const matchesTarget = (l: T) => {
    if (l.method !== "surface" || !l.visible) return false;
    return normExpr === "all" || l.selection.trim().toLowerCase() === normExpr;
  };
  if (layers.some(matchesTarget)) {
    return layers.map((l) => (matchesTarget(l) ? { ...l, colorMethod: "coulomb" } : l));
  }
  const created = {
    id: idFactory(),
    selection: cleanExpr,
    method: "surface",
    colorMethod: "coulomb",
    solidColor: baseColor,
    opacity: 1,
    visible: true,
  } as T;
  return [...layers, created];
}
