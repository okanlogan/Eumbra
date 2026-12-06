/** Pure helpers for AlphaFold pLDDT legends, client-side PAE parsing/validation, and publication topology SVG export. */

import { getPymolChainColor } from "./pymolColors";
import type { PaeData, PlddtSummary, SubunitTopology } from "../types/api";

export const ALPHAFOLD_PLDDT_BINS = [
  { key: "very_high", label: "Very High (>90)", color: "#0053D6", min: 90 },
  { key: "confident", label: "Confident (70–90)", color: "#65CBF3", min: 70 },
  { key: "low", label: "Low (50–70)", color: "#FFDB13", min: 50 },
  { key: "very_low", label: "Very Low (<50)", color: "#FF7D45", min: 0 },
] as const;

export function emptyPlddtSummary(): PlddtSummary {
  return {
    residue_count: 0,
    mean_plddt: 0,
    scale: "0-100",
    bins: {
      very_high: { count: 0, pct: 0, label: "Very High (>90)", color: "#0053D6" },
      confident: { count: 0, pct: 0, label: "Confident (70–90)", color: "#65CBF3" },
      low: { count: 0, pct: 0, label: "Low (50–70)", color: "#FFDB13" },
      very_low: { count: 0, pct: 0, label: "Very Low (<50)", color: "#FF7D45" },
    },
  };
}

/** Summarize pLDDT B-factor distribution directly from PDB or mmCIF text without a backend round-trip. */
export function parsePlddtFromStructureText(data: string, format: string): PlddtSummary {
  if (!data || !data.trim()) return emptyPlddtSummary();
  const fmt = (format || "").toLowerCase();
  const vals: number[] = [];

  if (fmt === "cif" || fmt === "mmcif" || data.trimStart().startsWith("data_")) {
    const lines = data.split(/\r?\n/);
    const cols: string[] = [];
    let inAtomSite = false;
    const seen = new Set<string>();
    const fallbackVals: number[] = [];
    for (const raw of lines) {
      const line = raw.trim();
      if (!line || line.startsWith("#")) continue;
      if (line === "loop_") {
        cols.length = 0;
        inAtomSite = false;
        continue;
      }
      if (line.startsWith("_atom_site.")) {
        inAtomSite = true;
        cols.push(line.slice("_atom_site.".length));
        continue;
      }
      if (inAtomSite && !line.startsWith("_") && (line.startsWith("ATOM") || line.startsWith("HETATM"))) {
        const parts = line.match(/'[^']*'|"[^"]*"|\S+/g);
        if (!parts || parts.length < cols.length) continue;
        const idxB = cols.indexOf("B_iso_or_equiv");
        const idxAtom = cols.indexOf("label_atom_id") >= 0 ? cols.indexOf("label_atom_id") : cols.indexOf("auth_atom_id");
        const idxChain = cols.indexOf("auth_asym_id") >= 0 ? cols.indexOf("auth_asym_id") : cols.indexOf("label_asym_id");
        const idxSeq = cols.indexOf("auth_seq_id") >= 0 ? cols.indexOf("auth_seq_id") : cols.indexOf("label_seq_id");
        const idxGroup = cols.indexOf("group_PDB");
        if (idxB < 0) continue;
        if (idxGroup >= 0 && parts[idxGroup] !== "ATOM") continue;
        const bNum = Number(parts[idxB]);
        if (!Number.isFinite(bNum)) continue;
        const atomName = idxAtom >= 0 ? parts[idxAtom].replace(/^['"]|['"]$/g, "") : "";
        if (atomName === "CA") {
          const rk = `${idxChain >= 0 ? parts[idxChain] : "?"}:${idxSeq >= 0 ? parts[idxSeq] : vals.length}`;
          if (!seen.has(rk)) {
            seen.add(rk);
            vals.push(bNum);
          }
        } else if (fallbackVals.length < 5000) {
          fallbackVals.push(bNum);
        }
      } else if (inAtomSite && (line.startsWith("data_") || line.startsWith("loop_") || line.startsWith("_"))) {
        inAtomSite = false;
      }
    }
    if (vals.length === 0 && fallbackVals.length > 0) {
      vals.push(...fallbackVals);
    }
  } else {
    const seen = new Set<string>();
    const fallbackVals: number[] = [];
    for (const line of data.split(/\r?\n/)) {
      if (line.startsWith("ENDMDL")) break;
      if (!line.startsWith("ATOM  ")) continue;
      const bStr = line.slice(60, 66).trim();
      const bNum = Number(bStr);
      if (!Number.isFinite(bNum)) continue;
      const atomName = line.slice(12, 16).trim();
      if (atomName === "CA") {
        const rk = `${line.slice(21, 22)}:${line.slice(22, 27).trim()}`;
        if (!seen.has(rk)) {
          seen.add(rk);
          vals.push(bNum);
        }
      } else if (fallbackVals.length < 5000) {
        fallbackVals.push(bNum);
      }
    }
    if (vals.length === 0 && fallbackVals.length > 0) {
      vals.push(...fallbackVals);
    }
  }

  if (vals.length === 0) return emptyPlddtSummary();
  let minV = Infinity;
  let maxV = -Infinity;
  for (const v of vals) {
    if (v < minV) minV = v;
    if (v > maxV) maxV = v;
  }
  const isUnit = minV >= 0 && maxV <= 1.05;
  let sum = 0;
  let cVh = 0;
  let cCf = 0;
  let cLw = 0;
  let cVl = 0;
  for (const raw of vals) {
    const v = Math.min(100, Math.max(0, isUnit ? raw * 100 : raw));
    sum += v;
    if (v >= 90) cVh += 1;
    else if (v >= 70) cCf += 1;
    else if (v >= 50) cLw += 1;
    else cVl += 1;
  }
  const n = vals.length;
  const pct = (c: number) => Math.round((1000 * c) / n) / 10;
  return {
    residue_count: n,
    mean_plddt: Math.round((100 * sum) / n) / 100,
    scale: isUnit ? "0-1" : "0-100",
    bins: {
      very_high: { count: cVh, pct: pct(cVh), label: "Very High (>90)", color: "#0053D6" },
      confident: { count: cCf, pct: pct(cCf), label: "Confident (70–90)", color: "#65CBF3" },
      low: { count: cLw, pct: pct(cLw), label: "Low (50–70)", color: "#FFDB13" },
      very_low: { count: cVl, pct: pct(cVl), label: "Very Low (<50)", color: "#FF7D45" },
    },
  };
}

/** Client-side validator/parser matching backend `parse_pae_json` schemas (AF2, AF2 sparse, AF3). */
export function parsePaeJson(rawText: string, expectedResidues?: number): PaeData {
  if (!rawText || !rawText.trim()) {
    throw new Error("PAE JSON file is empty.");
  }
  let parsed: any;
  try {
    parsed = JSON.parse(rawText);
  } catch (err) {
    throw new Error(`Invalid PAE JSON: ${(err as Error).message}`);
  }
  const obj = Array.isArray(parsed) ? parsed[0] : parsed;
  if (!obj || typeof obj !== "object") {
    throw new Error("PAE JSON must be an object or single-element list.");
  }

  let schema: PaeData["schema"] = "af2";
  let mat: number[][] | null = null;
  const chainBoundaries: NonNullable<PaeData["chain_boundaries"]> = [];

  if (Array.isArray(obj.predicted_aligned_error)) {
    schema = "af2";
    mat = obj.predicted_aligned_error;
  } else if (Array.isArray(obj.pae)) {
    schema = "af3";
    mat = obj.pae;
  } else if (Array.isArray(obj.residue1) && Array.isArray(obj.residue2) && Array.isArray(obj.distance)) {
    schema = "af2_sparse";
    const m = obj.distance.length;
    if (m === 0 || obj.residue1.length !== m || obj.residue2.length !== m) {
      throw new Error("Sparse PAE arrays residue1, residue2, distance must have equal non-zero lengths.");
    }
    let minIdx = Infinity;
    let maxIdx = -Infinity;
    for (let k = 0; k < m; k += 1) {
      const i = Number(obj.residue1[k]);
      const j = Number(obj.residue2[k]);
      if (!Number.isInteger(i) || !Number.isInteger(j) || i < 0 || j < 0) {
        throw new Error("Sparse PAE indices must be non-negative integers.");
      }
      if (i < minIdx) minIdx = i;
      if (j < minIdx) minIdx = j;
      if (i > maxIdx) maxIdx = i;
      if (j > maxIdx) maxIdx = j;
    }
    const offset = minIdx === 1 ? 1 : 0;
    const n = maxIdx - offset + 1;
    if (n <= 0 || m !== n * n || n > 6000) {
      throw new Error(`Invalid or incomplete sparse PAE matrix (entries=${m}, dim=${n}).`);
    }
    mat = Array.from({ length: n }, () => new Array<number>(n).fill(0));
    for (let k = 0; k < m; k += 1) {
      const v = Number(obj.distance[k]);
      if (!Number.isFinite(v)) throw new Error("Sparse PAE contains NaN or Infinity.");
      mat[obj.residue1[k] - offset][obj.residue2[k] - offset] = v;
    }
  } else {
    throw new Error(
      "Unrecognized PAE JSON schema: expected 'predicted_aligned_error' (AF2), 'pae' (AF3), or 'residue1'/'residue2'/'distance'."
    );
  }

  if (!mat || mat.length === 0) {
    throw new Error("PAE matrix must be non-empty.");
  }
  const n = mat.length;
  if (n > 6000) {
    throw new Error(`PAE matrix dimension (${n}×${n}) exceeds 6000 limit.`);
  }
  let sum = 0;
  let maxVal = 0;
  for (let i = 0; i < n; i += 1) {
    const row = mat[i];
    if (!Array.isArray(row) || row.length !== n) {
      throw new Error(`PAE matrix must be square (row ${i} length mismatch).`);
    }
    for (let j = 0; j < n; j += 1) {
      const v = Number(row[j]);
      if (!Number.isFinite(v)) throw new Error("PAE matrix contains non-numeric or infinite values.");
      sum += v;
      if (v > maxVal) maxVal = v;
    }
  }

  if (schema === "af3" && Array.isArray(obj.token_chain_ids) && obj.token_chain_ids.length === n) {
    let cur = String(obj.token_chain_ids[0]);
    let start = 1;
    for (let i = 1; i < n; i += 1) {
      const cid = String(obj.token_chain_ids[i]);
      if (cid !== cur) {
        chainBoundaries.push({ chain: cur, start, end: i });
        cur = cid;
        start = i + 1;
      }
    }
    chainBoundaries.push({ chain: cur, start, end: n });
  }

  const maxDisplay = 450;
  const step = n <= maxDisplay ? 1 : Math.max(2, Math.ceil(n / maxDisplay));
  const axisIndices: number[] = [];
  let dispMatrix: number[][] = [];
  if (step === 1) {
    dispMatrix = mat.map((row) => row.map((v) => Math.round(v * 100) / 100));
    for (let i = 1; i <= n; i += 1) axisIndices.push(i);
  } else {
    const idxList: number[] = [];
    for (let i = 0; i < maxDisplay; i += 1) {
      const idx = Math.min(n - 1, Math.round((i * (n - 1)) / (maxDisplay - 1)));
      idxList.push(idx);
      axisIndices.push(idx + 1);
    }
    dispMatrix = idxList.map((r) => idxList.map((c) => Math.round(mat![r][c] * 100) / 100));
  }

  const lengthMismatch =
    expectedResidues && expectedResidues > 0 && expectedResidues !== n
      ? `PAE dimension (${n}×${n}) differs from active structure polymer residue count (${expectedResidues}).`
      : null;

  return {
    schema,
    length: n,
    display_dim: dispMatrix.length,
    downsample_step: step,
    axis_indices: axisIndices,
    matrix: dispMatrix,
    mean_pae: Math.round((100 * sum) / (n * n)) / 100,
    max_pae: Math.round(100 * maxVal) / 100,
    reported_max_pae:
      typeof obj.max_predicted_aligned_error === "number" && Number.isFinite(obj.max_predicted_aligned_error)
        ? Math.round(100 * obj.max_predicted_aligned_error) / 100
        : null,
    chain_boundaries: chainBoundaries.length > 1 ? chainBoundaries : [],
    length_mismatch_warning: lengthMismatch,
  };
}

function escapeXml(text: string): string {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** Build a self-contained publication SVG for the Native vs. Model Spatial Chain Topology schematic. */
export function buildTopologyPublicationSvg(topology: SubunitTopology, pdbId = "Complex"): string {
  const panelSize = 220;
  const pad = 12;
  const gap = 28;
  const headerH = 54;
  const footerH = 34;
  const marginX = 24;
  const totalW = marginX * 2 + panelSize * 2 + gap;
  const totalH = headerH + 24 + panelSize + footerH;

  const minSep = Math.max(topology.min_separation || 0, 0.05);
  const radiusPx = (panelSize - 2 * pad) / 2;
  const diameter = Math.max(20, Math.min(50, minSep * (radiusPx - 25) * 0.9));
  const reach = radiusPx - diameter / 2;
  const toPx = (v: number) => panelSize / 2 + v * reach;

  const statusColor =
    topology.status === "topology_match"
      ? "#34d399"
      : topology.status === "chain_ids_swapped"
        ? "#fbbf24"
        : "#fb7185";

  const drawPanel = (
    offsetX: number,
    title: string,
    rows: Array<{ chain: string; x: number; y: number; mapped_to?: string | null; offset?: number | null }>,
    isModel: boolean
  ) => {
    const y0 = headerH + 20;
    const parts: string[] = [
      `<text x="${offsetX + panelSize / 2}" y="${headerH + 10}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="11" font-weight="700" fill="#b0a195">${escapeXml(title)}</text>`,
      `<rect x="${offsetX}" y="${y0}" width="${panelSize}" height="${panelSize}" rx="6" fill="#0e0b0a" stroke="#362b24" stroke-width="1.5"/>`,
    ];
    for (const r of rows) {
      const colorKey = isModel ? r.mapped_to || r.chain : r.chain;
      const swapped = Boolean(isModel && r.mapped_to && r.mapped_to !== r.chain);
      const cx = offsetX + toPx(r.x);
      const cy = y0 + toPx(-r.y);
      parts.push(
        `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${(diameter / 2).toFixed(1)}" fill="${escapeXml(
          getPymolChainColor(colorKey, 0)
        )}" fill-opacity="0.92" stroke="${swapped ? "#fbbf24" : "#0e0b0a"}" stroke-width="${swapped ? 3.5 : 1.5}"/>`
      );
      parts.push(
        `<text x="${cx.toFixed(1)}" y="${(cy + 4).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="${Math.max(
          10,
          Math.round(diameter * 0.36)
        )}" font-weight="700" fill="#0e0b0a">${escapeXml(r.chain)}</text>`
      );
    }
    return parts.join("");
  };

  const statusText =
    topology.swaps && topology.status !== "topology_match"
      ? `${topology.label} • ${topology.swaps}`
      : topology.label;

  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${totalW}" height="${totalH}" viewBox="0 0 ${totalW} ${totalH}">` +
    `<rect width="${totalW}" height="${totalH}" rx="10" fill="#120e0c" stroke="#362b24" stroke-width="1.5"/>` +
    `<text x="${marginX}" y="24" font-family="Inter, Arial, sans-serif" font-size="13" font-weight="700" fill="#f2eae4">${escapeXml(
      `${pdbId} — Spatial Chain Topology`
    )}</text>` +
    `<text x="${totalW - marginX}" y="24" text-anchor="end" font-family="Inter, Arial, sans-serif" font-size="11" font-weight="700" fill="${statusColor}">${escapeXml(
      statusText
    )}</text>` +
    drawPanel(marginX, "NATIVE", topology.native_topology, false) +
    drawPanel(marginX + panelSize + gap, "MODEL (SUPERPOSED)", topology.model_topology, true) +
    `<text x="${totalW / 2}" y="${totalH - 12}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="10" fill="#7c6d62">Chain centroids projected on native principal plane; amber border indicates swapped ID.</text>` +
    `</svg>`
  );
}
