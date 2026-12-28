/**
 * Pair metrics for the Fovea 3D Pair Summary card and console load log.
 * TM-score (USalign) and RMSD (float64 Kabsch, full-length) are always reported together.
 */

import type { PairMapDetail, SubunitTopology } from "../types/api";

export interface PairChainMetric {
  model_chain: string;
  native_chain: string;
  tm_score: number | null;
  rmsd?: number | null;
}

export interface PairRmsdChainMetric {
  model_chain: string;
  native_chain: string;
  rmsd: number | null;
  pruned_rmsd?: number | null;
}

export interface PairMetrics {
  pdbId: string;
  category: string;
  complexTm: number | null;
  complexRmsd: number | null;
  complexPrunedRmsd: number | null;
  perChainTmMean: number | null;
  perChainRmsdMean: number | null;
  perChainPrunedMean: number | null;
}

export interface SuperposeViewState {
  active: boolean;
  mode: "complex" | "chain";
  frame: "tm" | "rmsd";
  tmFrameAvailable?: boolean;
  mappingsDiverge: boolean;
  mapDetail?: PairMapDetail | null;
  topologyStatus?: SubunitTopology["status"] | null;
  tmMapping: string;
  rmsdMapping: string;
  chains: PairChainMetric[];
  chainIdx: number;
  info: string;
  pairSids: string[];
  metrics: PairMetrics | null;
}

export const EMPTY_SUPERPOSE_STATE: SuperposeViewState = {
  active: false,
  mode: "complex",
  frame: "tm",
  mappingsDiverge: false,
  tmMapping: "",
  rmsdMapping: "",
  chains: [],
  chainIdx: 0,
  info: "",
  pairSids: [],
  metrics: null,
};

const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

function mean(values: Array<number | null | undefined>): number | null {
  const ok = values.filter(finite);
  return ok.length ? ok.reduce((a, b) => a + b, 0) / ok.length : null;
}

export function summarizePairMetrics(sup: {
  pdb_id?: string;
  category?: string;
  complex_tm?: number | null;
  complex_rmsd?: number | null;
  complex_pruned_rmsd?: number | null;
  chains?: PairChainMetric[];
  rmsd_chains?: PairRmsdChainMetric[];
}): PairMetrics {
  const rmsdChains = sup.rmsd_chains && sup.rmsd_chains.length ? sup.rmsd_chains : null;
  return {
    pdbId: sup.pdb_id || "",
    category: sup.category || "",
    complexTm: finite(sup.complex_tm) ? sup.complex_tm : null,
    complexRmsd: finite(sup.complex_rmsd) ? sup.complex_rmsd : null,
    complexPrunedRmsd: finite(sup.complex_pruned_rmsd) ? sup.complex_pruned_rmsd : null,
    perChainTmMean: mean((sup.chains || []).map((c) => c.tm_score)),
    perChainRmsdMean: rmsdChains
      ? mean(rmsdChains.map((c) => c.rmsd))
      : mean((sup.chains || []).map((c) => c.rmsd)),
    perChainPrunedMean: rmsdChains ? mean(rmsdChains.map((c) => c.pruned_rmsd)) : null,
  };
}

export const fmtTm = (v: number | null | undefined) => (finite(v) ? v.toFixed(3) : "—");
export const fmtRmsd = (v: number | null | undefined) => (finite(v) ? `${v.toFixed(2)} Å` : "—");

/** One console line: never TM without RMSD. */
export function formatPairLoadLog(m: PairMetrics, frame: "tm" | "rmsd", mode: "complex" | "chain", diverge: boolean, equivalent: boolean | null = null): string {
  const parts = [
    `Superposed ${m.pdbId || "pair"}`,
    `TM ${fmtTm(m.complexTm)}`,
    `RMSD ${fmtRmsd(m.complexRmsd)}${finite(m.complexPrunedRmsd) ? ` (pruned ${fmtRmsd(m.complexPrunedRmsd)})` : ""}`,
    `per-chain RMSD ${fmtRmsd(m.perChainRmsdMean)}`,
    mode === "chain" ? "frame: single chain" : `frame: ${frame === "rmsd" ? "RMSD (Kabsch)" : "TM (USalign)"}`,
  ];
  if (diverge) parts.push(equivalent ? "TM/RMSD chain maps are symmetry-equivalent" : "TM/RMSD chain maps differ");
  return parts.join(" • ");
}
