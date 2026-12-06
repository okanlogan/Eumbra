import { useLayoutEffect, useRef, useState } from "react";
import { Box, Download } from "lucide-react";
import type { PairResult } from "../types/api";
import SubunitTopologyDiagram from "./SubunitTopologyDiagram";

const f3 = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(3) : "—");
const f2 = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(2) : "—");

function Chip({ label, value, cls, title }: { label: string; value: string; cls: string; title?: string }) {
  return (
    <span title={title} className="inline-flex items-baseline gap-1 rounded border border-[#362b24] bg-[#201a16] px-2 py-0.5 text-[11px]">
      <span className="text-[10px] uppercase tracking-wide text-[#7c6d62]">{label}</span>
      <strong className={`tabular-nums ${cls}`}>{value}</strong>
    </span>
  );
}

/**
 * Batch expanded row: one header (TM + RMSD chips, correction actions), one per-chain table
 * (TM and RMSD mappings side by side when they diverge), and the topology schematic.
 */
export default function ExpandedPairDetail({
  row,
  tmMap,
  rmsdMap,
  diverged,
  note,
  onSaveCorrected,
  onOpenCorrected,
}: {
  row: PairResult;
  tmMap: string;
  rmsdMap: string;
  diverged: boolean;
  note?: string;
  onSaveCorrected: () => void;
  onOpenCorrected: () => void;
}) {
  const rmsdByModel = new Map((row.rmsd_chains || []).map((rc) => [rc.model_chain, rc]));
  const rows = row.chains.map((ch) => {
    const rc = rmsdByModel.get(ch.model_chain);
    return {
      model: ch.model_chain,
      tmNative: ch.native_chain,
      tm: ch.tm_score,
      auto: ch.auto_paired,
      coreLen: ch.tm_aligned_len,
      coreRmsd: ch.tm_core_rmsd,
      rmsdNative: rc?.native_chain ?? ch.native_chain,
      rmsd: rc ? rc.rmsd : ch.rmsd,
      lddt: rc?.lddt ?? ch.lddt ?? null,
      pruned: rc ? rc.pruned_rmsd : ch.pruned_rmsd,
      prunedCa: rc ? rc.pruned_ca : ch.pruned_ca,
      alignedCa: rc ? rc.aligned_ca : ch.aligned_ca,
    };
  });
  // The results table can be wider than its horizontal scroll viewport; pin this panel to the
  // visible width (sticky left) so actions and the topology card are never clipped.
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [fitWidth, setFitWidth] = useState<number | undefined>(undefined);
  useLayoutEffect(() => {
    const el = rootRef.current;
    let sc: HTMLElement | null = el?.parentElement ?? null;
    while (sc && getComputedStyle(sc).overflowX !== "auto" && getComputedStyle(sc).overflowX !== "scroll") {
      sc = sc.parentElement;
    }
    if (!el || !sc) return;
    const scroller = sc;
    const cell = el.parentElement;
    const update = () => {
      const pad = cell ? parseFloat(getComputedStyle(cell).paddingLeft) + parseFloat(getComputedStyle(cell).paddingRight) : 0;
      setFitWidth(Math.max(320, scroller.clientWidth - pad));
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(scroller);
    return () => ro.disconnect();
  }, []);
  const th = "whitespace-nowrap px-2 py-1 text-left text-[10px] font-semibold uppercase tracking-wide";

  return (
    <div
      ref={rootRef}
      style={fitWidth ? { width: fitWidth } : undefined}
      className="sticky left-4 rounded-lg border border-[#362b24] bg-[#161210] p-3"
      data-testid={`pair-detail-${row.pair_id}`}
    >
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 font-mono text-[12px] font-bold text-[#e6b88a]">{row.pdb_id}</span>
          <Chip label="Complex TM" value={f3(row.complex_tm)} cls="text-emerald-400" title="USalign -mm 1 -ter 1, normalised by the native" />
          <Chip label="Complex lDDT" value={f3(row.complex_lddt)} cls="text-teal-300" title="Superposition-independent Cα-lDDT (thresholds 0.5/1/2/4 Å, 15 Å radius)" />
          <Chip
            label="Complex RMSD"
            value={`${f2(row.complex_rmsd)} Å`}
            cls="text-sky-300"
            title="Full-length: all sequence-matched Cα, one float64 Kabsch fit"
          />
          {row.complex_pruned_rmsd != null && (
            <Chip label="Pruned" value={`${f2(row.complex_pruned_rmsd)} Å`} cls="text-sky-200/80" title="PyMOL-style 5-cycle pruned RMSD" />
          )}
          <Chip label="Per-chain RMSD" value={`${f2(row.per_chain_rmsd_mean)} Å`} cls="text-amber-300" />
          <Chip
            label="ΔSASA (N/M)"
            value={
              row.native_interface_sasa != null
                ? `${Math.round(row.native_interface_sasa)} / ${Math.round(row.model_interface_sasa ?? 0)} Å²`
                : "—"
            }
            cls="text-violet-300"
            title="Interface buried surface area (half-BSA = (Σ SASA_chain − SASA_complex)/2) for Native vs Model"
          />
          {diverged ? (
            <span
              className="rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] font-medium text-amber-300"
              title="USalign's TM-maximising chain permutation differs from the RMSD-minimising one."
            >
              TM {tmMap} ≠ RMSD {rmsdMap}
            </span>
          ) : (
            <span className="font-mono text-[10px] text-[#7c6d62]" title="Chain mapping (TM and RMSD agree)">
              {tmMap}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <button
            type="button"
            data-testid={`save-corrected-${row.pair_id}`}
            onClick={onSaveCorrected}
            title={`Relabel the model's chains to the native IDs using the RMSD-optimal mapping (${rmsdMap || "—"}); swaps handled atomically, coordinates and HETATMs unchanged.`}
            className="inline-flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2 py-1 font-medium text-[#f2eae4] hover:border-[#c68b59]"
          >
            <Download className="h-3 w-3" />
            Save *_corrected.pdb…
          </button>
          <button
            type="button"
            data-testid={`open-corrected-${row.pair_id}`}
            onClick={onOpenCorrected}
            className="inline-flex items-center gap-1 rounded bg-[#8c5a32] px-2 py-1 font-semibold text-[#f2eae4] hover:bg-[#9e6639]"
          >
            <Box className="h-3 w-3" />
            Open Corrected in Fovea 3D
          </button>
        </div>
      </div>
      {note && <div className="mb-2 text-[10px] text-emerald-300">{note}</div>}

      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-[1_1_480px] overflow-x-auto rounded border border-[#362b24]">
          <table className="w-full text-xs tabular-nums" data-testid={`per-chain-table-${row.pair_id}`}>
            <thead className="bg-[#120e0c] text-[#b0a195]">
              <tr>
                <th className={th}>Model</th>
                <th className={`${th} text-emerald-400`}>{diverged ? "TM map" : "Native"}</th>
                <th className={`${th} text-emerald-400`}>TM</th>
                <th className={th} title="Residues USalign aligned structurally and their RMSD">USalign core</th>
                {diverged && <th className={`${th} text-sky-300`}>RMSD map</th>}
                <th className={`${th} text-teal-300`} title="Intra-chain Cα-lDDT">lDDT</th>
                <th className={`${th} text-sky-300`}>Full RMSD</th>
                <th className={th}>Pruned</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#29201b] whitespace-nowrap text-[#f2eae4]">
              {rows.map((r) => (
                <tr key={r.model} className="hover:bg-[#201a16]">
                  <td className="px-2 py-1 font-mono font-semibold">{r.model}</td>
                  <td className="px-2 py-1 font-mono">
                    → {r.tmNative}
                    {r.auto && <span className="ml-1 rounded bg-amber-500/20 px-1 text-[9px] text-amber-300">auto</span>}
                  </td>
                  <td className="px-2 py-1 font-semibold text-emerald-400">{f3(r.tm)}</td>
                  <td className="px-2 py-1 text-[#8a7b70]">{r.coreLen ? `${r.coreLen} res @ ${f2(r.coreRmsd)} Å` : "—"}</td>
                  {diverged && (
                    <td className={`px-2 py-1 font-mono ${r.rmsdNative !== r.tmNative ? "text-amber-300" : ""}`}>→ {r.rmsdNative}</td>
                  )}
                  <td className="px-2 py-1 font-semibold text-teal-300">{f3(r.lddt)}</td>
                  <td className="px-2 py-1 font-semibold text-sky-300">{f2(r.rmsd)} Å</td>
                  <td className="px-2 py-1 text-[#8a7b70]" title={`${r.prunedCa ?? "?"}/${r.alignedCa} Cα kept after 5-cycle pruning`}>
                    {r.pruned != null ? `${f2(r.pruned)} Å` : "—"}
                    {r.pruned != null && r.alignedCa ? (
                      <span className="ml-1 text-[9px]">({Math.round((100 * (r.prunedCa || 0)) / r.alignedCa)}%)</span>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {row.topology ? (
          <div className="flex-none">
            <SubunitTopologyDiagram topology={row.topology} pdbId={row.pdb_id} />
          </div>
        ) : (
          <div className="text-[11px] text-[#7c6d62]">Topology schematic unavailable for this pair.</div>
        )}
      </div>
    </div>
  );
}
