import { useLayoutEffect, useRef, useState } from "react";
import { Box, Download } from "lucide-react";
import type { PairResult } from "../types/api";
import SubunitTopologyDiagram from "./SubunitTopologyDiagram";
import { Readout } from "./Readout";
import { LDDT_METHOD, lddtCoverage, lddtDetails, lddtIncomplete, lddtUnavailable } from "../lib/lddt";
import { mapCertainty, mapDetails, mapsEquivalent } from "../lib/chainMap";
import { CORRECTION_SCOPE, correctionNotice } from "../lib/correctionNotice";

const f3 = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(3) : "—");
const f2 = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(2) : "—");

function Chip({ label, value, cls, title }: { label: string; value: string; cls: string; title?: string }) {
  return (
    <span title={title} className="inline-flex items-baseline gap-1 rounded-[var(--radius-sm)] bg-well px-2 py-0.5 text-[11px] ring-1 ring-inset ring-hairline">
      <span className="text-[10px] text-ink-3">{label}</span>
      <strong className={`font-medium ${cls}`}><Readout value={value} /></strong>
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
  onSaveLddt,
}: {
  row: PairResult;
  tmMap: string;
  rmsdMap: string;
  diverged: boolean;
  note?: string;
  onSaveCorrected: () => void;
  onOpenCorrected: () => void;
  onSaveLddt: () => void;
}) {
  const equivalent = mapsEquivalent(row.mapping_detail);
  const notice = correctionNotice(row.topology?.status, diverged, equivalent);
  const rmsdByModel = new Map((row.rmsd_chains || []).map((rc) => [rc.model_chain, rc]));
  const rows = row.chains.map((ch) => {
    const rc = rmsdByModel.get(ch.model_chain);
    return {
      model: ch.model_chain,
      tmNative: ch.native_chain,
      tm: ch.tm_score,
      auto: ch.auto_paired,
      by: ch.completed_by,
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
  const th = "whitespace-nowrap px-2 py-1 text-left text-[10px] font-medium";

  return (
    <div
      ref={rootRef}
      style={fitWidth ? { width: fitWidth } : undefined}
      className="sticky left-4 rounded-[var(--radius-lg)] bg-panel p-3 ring-1 ring-inset ring-hairline shadow-[var(--shadow-raised)]"
      data-testid={`pair-detail-${row.pair_id}`}
    >
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 font-mono text-[12px] font-medium text-copper-soft">{row.pdb_id}</span>
          <Chip label="Complex TM" value={f3(row.complex_tm)} cls="text-emerald-400" title="USalign -mm 1 -ter 1, normalised by the native" />
          <Chip label="Complex Cα-lDDT" value={f3(row.complex_lddt)} cls="text-teal-300" title={lddtUnavailable(row.lddt_detail) ? `Not available: ${lddtUnavailable(row.lddt_detail)}` : LDDT_METHOD} />
          {row.lddt_detail && (
            <Chip
              label="lDDT coverage"
              value={lddtCoverage(row.lddt_detail)}
              cls={lddtIncomplete(row.lddt_detail) ? "text-warn" : "text-ink-2"}
              title={lddtDetails(row.lddt_detail)}
            />
          )}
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
              className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-medium ring-1 ring-inset ${
                equivalent ? "bg-well text-ink-2 ring-hairline" : "bg-warn/10 text-warn ring-warn/30"
              }`}
              title={mapDetails(row.mapping_detail) || "USalign's chain map differs from the one with the lowest RMSD."}
            >
              TM {tmMap} {equivalent ? "≙" : "≠"} RMSD {rmsdMap}{equivalent ? " (symmetry)" : ""}
            </span>
          ) : (
            <span className="font-mono text-[10px] text-ink-3" title={[tmMap ? "TM and RMSD chain maps agree" : "RMSD map only", mapDetails(row.mapping_detail)].filter(Boolean).join("\n")}>
              {tmMap || (rmsdMap ? `RMSD: ${rmsdMap}` : "—")}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {row.lddt_detail?.status === "ok" && (
            <button
              type="button"
              data-testid={`save-lddt-${row.pair_id}`}
              onClick={onSaveLddt}
              title="Per-residue Cα-lDDT, coverage and conserved distances of every native residue"
              className="inline-flex h-7 items-center gap-1 rounded-[var(--radius-sm)] bg-raised px-2 font-medium text-ink-2 ring-1 ring-inset ring-hairline hover:bg-lift hover:text-ink"
            >
              <Download className="h-3 w-3" />
              Cα-lDDT CSV…
            </button>
          )}
          <button
            type="button"
            data-testid={`save-corrected-${row.pair_id}`}
            onClick={onSaveCorrected}
            title={`Relabel the model's chains to the native IDs using the RMSD map (${rmsdMap || "—"}; ${mapCertainty(row.mapping_detail?.rmsd) || "lowest RMSD"}); swaps handled atomically, coordinates and HETATMs unchanged (not superposed). ${CORRECTION_SCOPE}`}
            className="inline-flex h-7 items-center gap-1 rounded-[var(--radius-sm)] bg-raised px-2 font-medium text-ink-2 ring-1 ring-inset ring-hairline hover:bg-lift hover:text-ink"
          >
            <Download className="h-3 w-3" />
            Save *_corrected.pdb…
          </button>
          <button
            type="button"
            data-testid={`open-corrected-${row.pair_id}`}
            onClick={onOpenCorrected}
            title={`Superposes the whole model onto the native by the RMSD fit as one rigid body, then renames its chain IDs using the same RMSD map (${rmsdMap || "—"}). ${CORRECTION_SCOPE}`}
            className="inline-flex h-7 items-center gap-1 rounded-[var(--radius-sm)] bg-copper px-2 font-medium text-canvas hover:bg-copper-hi"
          >
            <Box className="h-3 w-3" />
            Open Corrected in Fovea 3D
          </button>
        </div>
      </div>
      <div
        data-testid={`correction-notice-${row.pair_id}`}
        className={`mb-2 text-[11px] ${
          notice
            ? `rounded-[var(--radius-sm)] border px-2 py-1 ${
                notice.level === "danger" ? "border-danger/30 bg-danger/10 text-danger" : "border-warn/30 bg-warn/10 text-warn"
              }`
            : "text-ink-3"
        }`}
      >
        {notice ? (
          <>
            <strong className="font-medium">{notice.title}.</strong> {notice.text}
          </>
        ) : (
          CORRECTION_SCOPE
        )}
      </div>
      {note && <div className="mb-2 text-[10px] text-ok">{note}</div>}

      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-[1_1_480px] overflow-x-auto rounded-[var(--radius-md)] bg-well ring-1 ring-inset ring-hairline">
          <table className="w-full text-xs tabular-nums" data-testid={`per-chain-table-${row.pair_id}`}>
            <thead className="bg-raised text-[11px] text-ink-2">
              <tr>
                <th className={th}>Model</th>
                <th className={`${th} text-emerald-400`}>{diverged ? "TM map" : "Native"}</th>
                <th className={`${th} text-emerald-400`}>TM</th>
                <th className={th} title="Residues USalign aligned structurally and their RMSD">USalign core</th>
                {diverged && <th className={`${th} text-sky-300`}>RMSD map</th>}
                <th className={`${th} text-teal-300`} title="Cα-lDDT within the chain. Residues missing in the model lower it.">Cα-lDDT</th>
                <th className={`${th} text-sky-300`}>Full RMSD</th>
                <th className={th}>Pruned</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline-soft whitespace-nowrap text-ink">
              {rows.map((r) => (
                <tr key={r.model} className="hover:bg-raised">
                  <td className="px-2 py-1 font-mono font-medium">{r.model}</td>
                  <td className="px-2 py-1 font-mono">
                    → {r.tmNative}
                    {r.auto && (
                      <span
                        className="ml-1 rounded bg-warn/10 px-1 text-[10px] text-warn"
                        title={`Not in USalign's complex alignment. Added by Eumbra ${r.by === "position" ? "by position after USalign's superposition" : "by single-chain TM-score"}.`}
                      >
                        added
                      </span>
                    )}
                  </td>
                  <td className="px-2 py-1 font-medium text-emerald-400">{f3(r.tm)}</td>
                  <td className="px-2 py-1 text-ink-3">{r.coreLen ? `${r.coreLen} res @ ${f2(r.coreRmsd)} Å` : "—"}</td>
                  {diverged && (
                    <td className={`px-2 py-1 font-mono ${r.rmsdNative !== r.tmNative ? "text-warn" : ""}`}>→ {r.rmsdNative}</td>
                  )}
                  <td className="px-2 py-1 font-medium text-teal-300">{f3(r.lddt)}</td>
                  <td className="px-2 py-1 font-medium text-sky-300">{f2(r.rmsd)} Å</td>
                  <td className="px-2 py-1 text-ink-3" title={`${r.prunedCa ?? "?"}/${r.alignedCa} Cα kept after 5-cycle pruning`}>
                    {r.pruned != null ? `${f2(r.pruned)} Å` : "—"}
                    {r.pruned != null && r.alignedCa ? (
                      <span className="ml-1 text-[10px]">({Math.round((100 * (r.prunedCa || 0)) / r.alignedCa)}%)</span>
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
          <div className="text-[11px] text-ink-3">Topology schematic unavailable for this pair.</div>
        )}
      </div>
    </div>
  );
}
