/**
 * Standard molecular color dictionary, chain palettes, and 3Dmol.js colorfunc helpers.
 */

export interface PymolNamedColor {
  name: string;
  hex: string;
}

export interface PymolColorGroup {
  label: string;
  swatch: string;
  colors: PymolNamedColor[];
}

/** Saturated per-object solid colors assigned by object index (0, 1, 2, ...). */
export const PYMOL_OBJECT_SOLID_PALETTE: string[] = [
  "#26e626", // 0: tv_green (Primary / Native)
  "#ff3333", // 1: tv_red (2nd / Model)
  "#ff8c1a", // 2: tv_orange
  "#3399ff", // 3: skyblue
  "#ff33cc", // 4: lightmagenta
  "#ffcc00", // 5: gold
  "#66ffe0", // 6: aquamarine
  "#b366ff", // 7: violet
];

/** Object 0 (Primary / Native) vibrant chain color palette. */
export const PYMOL_CHAIN_PALETTE_PRIMARY: string[] = [
  "#26e626", // A: PyMOL vibrant green
  "#00e5ff", // B: PyMOL vibrant cyan
  "#ff33cc", // C: PyMOL vibrant magenta
  "#ffee00", // D: PyMOL vibrant yellow
  "#ff8888", // E: PyMOL salmon
  "#6680ff", // F: PyMOL slate blue
  "#ff8c1a", // G: PyMOL bright orange
  "#b366ff", // H: PyMOL violet
];

/** Object 1+ (Secondary / Model) contrasting chain palette so aligned objects never collide. */
export const PYMOL_CHAIN_PALETTE_SECONDARY: string[] = [
  "#ff3333", // A: tv_red
  "#ff8c1a", // B: tv_orange
  "#ffcc00", // C: gold
  "#ff4da6", // D: hotpink
  "#3399ff", // E: skyblue
  "#4dffb8", // F: greencyan
  "#e63980", // G: warmpink
  "#a600cc", // H: purple
];

export const PYMOL_COLOR_GROUPS: PymolColorGroup[] = [
  {
    label: "reds",
    swatch: "#ff3333",
    colors: [
      { name: "red", hex: "#ff0000" },
      { name: "tv_red", hex: "#ff3333" },
      { name: "firebrick", hex: "#b22222" },
      { name: "ruby", hex: "#a61c50" },
      { name: "salmon", hex: "#ff8888" },
      { name: "deepsalmon", hex: "#ff6666" },
      { name: "warmpink", hex: "#e63980" },
    ],
  },
  {
    label: "greens",
    swatch: "#26e626",
    colors: [
      { name: "green", hex: "#00ff00" },
      { name: "tv_green", hex: "#26e626" },
      { name: "forest", hex: "#228b22" },
      { name: "lime", hex: "#80ff00" },
      { name: "chartreuse", hex: "#7fff00" },
      { name: "palegreen", hex: "#98fb98" },
      { name: "teal", hex: "#00bfa5" },
    ],
  },
  {
    label: "blues",
    swatch: "#3366ff",
    colors: [
      { name: "blue", hex: "#0044ff" },
      { name: "tv_blue", hex: "#3366ff" },
      { name: "marine", hex: "#0080cc" },
      { name: "slate", hex: "#6680ff" },
      { name: "skyblue", hex: "#3399ff" },
      { name: "deepblue", hex: "#2940b3" },
    ],
  },
  {
    label: "yellows",
    swatch: "#ffee00",
    colors: [
      { name: "yellow", hex: "#ffee00" },
      { name: "tv_yellow", hex: "#ffff33" },
      { name: "gold", hex: "#ffcc00" },
      { name: "wheat", hex: "#f5deb3" },
      { name: "paleyellow", hex: "#ffff80" },
    ],
  },
  {
    label: "magentas",
    swatch: "#ff33cc",
    colors: [
      { name: "magenta", hex: "#ff00ff" },
      { name: "lightmagenta", hex: "#ff33cc" },
      { name: "purple", hex: "#a600cc" },
      { name: "violet", hex: "#b366ff" },
      { name: "hotpink", hex: "#ff4da6" },
    ],
  },
  {
    label: "cyans",
    swatch: "#00e5ff",
    colors: [
      { name: "cyan", hex: "#00e5ff" },
      { name: "aquamarine", hex: "#66ffe0" },
      { name: "deepteal", hex: "#009999" },
      { name: "greencyan", hex: "#4dffb8" },
    ],
  },
  {
    label: "oranges",
    swatch: "#ff8c1a",
    colors: [
      { name: "orange", hex: "#ff8000" },
      { name: "tv_orange", hex: "#ff8c1a" },
      { name: "brightorange", hex: "#ffaa00" },
      { name: "sand", hex: "#d4a359" },
    ],
  },
  {
    label: "tints / grays",
    swatch: "#e5e5e5",
    colors: [
      { name: "white", hex: "#ffffff" },
      { name: "gray90", hex: "#e5e5e5" },
      { name: "gray70", hex: "#b3b3b3" },
      { name: "gray50", hex: "#808080" },
      { name: "gray30", hex: "#4d4d4d" },
      { name: "carbon", hex: "#333333" },
    ],
  },
];

export const PYMOL_COLOR_MAP: Record<string, string> = (() => {
  const map: Record<string, string> = {
    black: "#000000",
    gray: "#808080",
    grey: "#808080",
    grey90: "#e5e5e5",
    grey70: "#b3b3b3",
    grey50: "#808080",
    grey30: "#4d4d4d",
    bronze: "#c68b59",
    umber: "#8c5a32",
    cherry: "#ff3333",
    rose: "#e63980",
  };
  for (const group of PYMOL_COLOR_GROUPS) {
    for (const c of group.colors) {
      map[c.name.toLowerCase()] = c.hex;
    }
  }
  return map;
})();

const _CUSTOM_COLORS: Record<string, string> = {};

function toHexByte(v: number): string {
  return Math.min(255, Math.max(0, Math.round(v)))
    .toString(16)
    .padStart(2, "0");
}

export function registerCustomColor(name: string, rgbOrHex: [number, number, number] | string): string {
  const key = name.trim().toLowerCase().replace(/-/g, "_");
  if (!key) throw new Error("Custom color name cannot be empty");
  let hex = "";
  if (typeof rgbOrHex === "string") {
    const resolved = resolvePymolColor(rgbOrHex);
    if (!resolved) throw new Error(`Invalid color value '${rgbOrHex}'`);
    hex = resolved;
  } else {
    const [r, g, b] = rgbOrHex;
    const isUnit = Math.max(r, g, b) <= 1.0 && Math.min(r, g, b) >= 0.0;
    const scale = isUnit ? 255.0 : 1.0;
    hex = `#${toHexByte(r * scale)}${toHexByte(g * scale)}${toHexByte(b * scale)}`;
  }
  _CUSTOM_COLORS[key] = hex;
  return hex;
}

export function getCustomColorNames(): string[] {
  return Object.keys(_CUSTOM_COLORS);
}

export function exportCustomColors(): Record<string, string> {
  return { ..._CUSTOM_COLORS };
}

export function replaceCustomColors(map: Record<string, string> | undefined | null): void {
  for (const k of Object.keys(_CUSTOM_COLORS)) {
    delete _CUSTOM_COLORS[k];
  }
  if (!map) return;
  for (const [k, v] of Object.entries(map)) {
    const cleanKey = k.trim().toLowerCase().replace(/-/g, "_");
    if (cleanKey && typeof v === "string" && v.trim()) {
      _CUSTOM_COLORS[cleanKey] = v.trim();
    }
  }
}

export function resolvePymolColor(token: string): string | null {
  const clean = token.trim().toLowerCase().replace(/-/g, "_");
  if (!clean) return null;
  if (_CUSTOM_COLORS[clean]) return _CUSTOM_COLORS[clean];
  if (PYMOL_COLOR_MAP[clean]) return PYMOL_COLOR_MAP[clean];
  if (/^#[0-9a-f]{3}$/i.test(clean)) {
    const [, r, g, b] = clean;
    return `#${r}${r}${g}${g}${b}${b}`.toLowerCase();
  }
  if (/^#[0-9a-f]{6}$/i.test(clean)) {
    return clean;
  }
  if (/^0x[0-9a-f]{6}$/i.test(clean)) {
    return `#${clean.slice(2)}`;
  }
  return null;
}

export function findPymolColorName(hex: string): string | null {
  const target = hex.trim().toLowerCase();
  for (const grp of PYMOL_COLOR_GROUPS) {
    for (const c of grp.colors) {
      if (c.hex.toLowerCase() === target) return c.name;
    }
  }
  return null;
}

export function getPymolChainColor(
  chainId: string,
  paletteIndex = 0,
  chainOrderMap?: Map<string, number>
): string {
  const pal = paletteIndex === 0 ? PYMOL_CHAIN_PALETTE_PRIMARY : PYMOL_CHAIN_PALETTE_SECONDARY;
  const shift = paletteIndex <= 0 ? 0 : ((paletteIndex - 1) * 2) % pal.length;
  const trimmed = (chainId || "A").trim();
  let baseIdx = 0;
  if (/^[A-Za-z]$/.test(trimmed)) {
    baseIdx = trimmed.toUpperCase().charCodeAt(0) - 65;
  } else if (chainOrderMap && chainOrderMap.has(trimmed)) {
    baseIdx = chainOrderMap.get(trimmed) || 0;
  } else {
    for (let i = 0; i < trimmed.length; i += 1) {
      baseIdx = (baseIdx * 31 + trimmed.charCodeAt(i)) >>> 0;
    }
  }
  return pal[(baseIdx + shift) % pal.length];
}

export function makePymolChainColorFunc(
  paletteIndex: number,
  chainNames: string[]
): (atom: any) => string {
  const orderMap = new Map<string, number>();
  chainNames.forEach((c, idx) => orderMap.set(c.trim(), idx));
  return (atom: any) =>
    getPymolChainColor(String(atom?.chain || "A"), paletteIndex, orderMap);
}

const ELEMENT_NON_CARBON: Record<string, string> = {
  N: "#3366ff",
  O: "#ff4d4d",
  S: "#e6c619",
  P: "#ff8000",
  H: "#e5e5e5",
  D: "#e5e5e5",
  F: "#90e050",
  CL: "#1ff01f",
  BR: "#a62929",
  I: "#940094",
  FE: "#e06633",
  ZN: "#7d80b0",
  MG: "#8aff00",
  CA: "#3dff00",
  NA: "#ab5cf2",
  K: "#8f40d4",
  MN: "#9c7ac7",
  CU: "#c88033",
  SE: "#ffa100",
};

export function makePymolElementColorFunc(carbonHex = "#26e626"): (atom: any) => string {
  return (atom: any) => {
    const elem = String(atom?.elem || "").trim().toUpperCase();
    if (!elem || elem === "C") return carbonHex;
    return ELEMENT_NON_CARBON[elem] || "#ff33cc";
  };
}

export function pymolSsColorFunc(atom: any): string {
  const ss = String(atom?.ss || "").trim().toLowerCase();
  if (ss.startsWith("h") || ss.startsWith("tube")) return "#ff0080";
  if (ss.startsWith("s") || ss.startsWith("arrow")) return "#ffee00";
  return "#26e626";
}

/** 5-state Kabsch-Sander Secondary Structure palette. */
export const VMD_SS_COLORS: Record<string, string> = {
  H: "#a01496", // Alpha helix: glossy purple
  G: "#2b44e0", // 3_10 helix: blue
  E: "#f5e614", // Beta sheet: vivid yellow
  T: "#3cd2d2", // Turn: cyan
  C: "#e8e8e8", // Coil: white/light gray
};

export function makeVmdSsColorFunc(
  chains: Array<{ name: string; residues: Array<{ seq: number; icode?: string; ss?: string }> }>
): (atom: any) => string {
  const ssLookup = new Map<string, string>();
  const seqLookup = new Map<string, string>();
  for (const ch of chains) {
    const chKey = ch.name.trim();
    for (const r of ch.residues) {
      if (!r.ss) continue;
      const ic = (r.icode || "").trim();
      ssLookup.set(`${chKey}:${r.seq}:${ic}`, r.ss);
      seqLookup.set(`${chKey}:${r.seq}`, r.ss);
    }
  }
  return (atom: any) => {
    const ch = String(atom?.chain || "").trim();
    const resi = Number(atom?.resi);
    const ic = String(atom?.icode || "").trim();
    const st =
      ssLookup.get(`${ch}:${resi}:${ic}`) ||
      seqLookup.get(`${ch}:${resi}`);
    if (st && VMD_SS_COLORS[st]) {
      return VMD_SS_COLORS[st];
    }
    const raw = String(atom?.ss || "").trim().toUpperCase();
    if (raw.startsWith("H")) return VMD_SS_COLORS.H;
    if (raw.startsWith("S")) return VMD_SS_COLORS.E;
    return VMD_SS_COLORS.C;
  };
}

const RAINBOW_STOPS: Array<[number, number, number]> = [
  [0x00, 0x44, 0xff], // N-term blue
  [0x00, 0xe5, 0xff], // cyan
  [0x26, 0xe6, 0x26], // green
  [0xff, 0xee, 0x00], // yellow
  [0xff, 0x80, 0x00], // orange
  [0xff, 0x00, 0x00], // C-term red
];

function lerpRainbow(tRaw: number): string {
  const t = Math.min(1, Math.max(0, tRaw));
  const scaled = t * (RAINBOW_STOPS.length - 1);
  const idx = Math.min(RAINBOW_STOPS.length - 2, Math.floor(scaled));
  const frac = scaled - idx;
  const a = RAINBOW_STOPS[idx];
  const b = RAINBOW_STOPS[idx + 1];
  const r = Math.round(a[0] + (b[0] - a[0]) * frac);
  const g = Math.round(a[1] + (b[1] - a[1]) * frac);
  const bl = Math.round(a[2] + (b[2] - a[2]) * frac);
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${bl
    .toString(16)
    .padStart(2, "0")}`;
}

export function makePymolRainbowColorFunc(
  chains: Array<{ name: string; residues: Array<{ seq: number; water?: boolean; het?: boolean }> }>
): (atom: any) => string {
  const bounds = new Map<string, [number, number]>();
  for (const ch of chains) {
    const polyRes = ch.residues.filter((r) => !r.water && !r.het);
    const list = polyRes.length > 0 ? polyRes : ch.residues;
    if (list.length === 0) continue;
    let lo = Infinity;
    let hi = -Infinity;
    for (const r of list) {
      if (r.seq < lo) lo = r.seq;
      if (r.seq > hi) hi = r.seq;
    }
    if (Number.isFinite(lo) && Number.isFinite(hi)) {
      bounds.set(ch.name.trim(), [lo, hi]);
    }
  }
  return (atom: any) => {
    const ch = String(atom?.chain || "").trim();
    const pair = bounds.get(ch);
    const resi = Number(atom?.resi);
    if (!pair || !Number.isFinite(resi)) return "#00e5ff";
    const [lo, hi] = pair;
    const span = Math.max(1, hi - lo);
    return lerpRainbow((resi - lo) / span);
  };
}
