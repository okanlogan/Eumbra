import { useEffect, useRef, useState } from "react";
import Plotly from "plotly.js-dist-min";
import { AlertTriangle, Download, FileImage, FolderOpen, X } from "lucide-react";
import { exportChartToPath, uploadPaeJson } from "../../lib/api";
import { nativeSaveFile, triggerDataUrlDownload } from "../../lib/native";
import type { PaeData } from "../../types/api";

interface PaeHeatmapPanelProps {
  open: boolean;
  paeData: PaeData | null;
  sourceLabel: string;
  activeSessionId?: string;
  activeResidueCount?: number;
  onLoaded: (data: PaeData, label: string) => void;
  onSelectResidueIndex?: (zeroBasedIndex: number) => void;
  onClose: () => void;
  onError: (msg: string) => void;
}

export default function PaeHeatmapPanel({
  open,
  paeData,
  sourceLabel,
  activeSessionId,
  activeResidueCount,
  onLoaded,
  onSelectResidueIndex,
  onClose,
  onError,
}: PaeHeatmapPanelProps) {
  const plotRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);

  const handleFileChange = async (file: File) => {
    setBusy(true);
    try {
      const parsed = await uploadPaeJson(file, activeSessionId);
      onLoaded(parsed, file.name);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to parse PAE JSON");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (!open || !paeData || !plotRef.current) return;
    const el = plotRef.current;
    const xVals = paeData.axis_indices;
    const yVals = paeData.axis_indices;
    const zMax = Math.max(30, paeData.reported_max_pae ?? paeData.max_pae ?? 31.75);

    const shapes = (paeData.chain_boundaries || []).slice(0, -1).flatMap((b) => [
      {
        type: "line",
        x0: b.end + 0.5,
        x1: b.end + 0.5,
        y0: xVals[0],
        y1: xVals[xVals.length - 1],
        line: { color: "rgba(255,255,255,0.45)", width: 1, dash: "dot" },
      },
      {
        type: "line",
        x0: xVals[0],
        x1: xVals[xVals.length - 1],
        y0: b.end + 0.5,
        y1: b.end + 0.5,
        line: { color: "rgba(255,255,255,0.45)", width: 1, dash: "dot" },
      },
    ]);

    void Plotly.react(
      el,
      [
        {
          type: "heatmap",
          x: xVals,
          y: yVals,
          z: paeData.matrix,
          zmin: 0,
          zmax: zMax,
          colorscale: [
            [0, "#004d26"],
            [0.2, "#10b981"],
            [0.5, "#a7f3d0"],
            [1.0, "#f8fafc"],
          ],
          colorbar: {
            title: { text: "Expected Error (Å)", font: { size: 10, color: "#d6c8bd" } },
            tickfont: { size: 9, color: "#b0a195" },
            thickness: 12,
          },
          hovertemplate: "Aligned res %{x}<br>Scored res %{y}<br>PAE: %{z:.2f} Å<extra></extra>",
        },
      ],
      {
        paper_bgcolor: "#120e0c",
        plot_bgcolor: "#0c0908",
        font: { color: "#ece3dc", size: 10 },
        xaxis: { title: "Aligned Residue (j)", gridcolor: "#29201b", constrain: "domain" },
        yaxis: {
          title: "Scored Residue (i)",
          autorange: "reversed",
          scaleanchor: "x",
          scaleratio: 1,
          gridcolor: "#29201b",
        },
        shapes,
        margin: { t: 18, r: 16, b: 44, l: 50 },
      },
      { responsive: true, displaylogo: false }
    );

    const handleClick = (ev: any) => {
      const pt = ev?.points?.[0];
      if (!pt || typeof pt.y !== "number") return;
      onSelectResidueIndex?.(Math.max(0, Math.round(pt.y) - 1));
    };
    (el as any).on?.("plotly_click", handleClick);
    return () => {
      (el as any).removeAllListeners?.("plotly_click");
    };
  }, [open, paeData, onSelectResidueIndex]);

  const handleExport = async (fmt: "png" | "svg") => {
    if (!plotRef.current) return;
    try {
      const dataUrl = await Plotly.toImage(
        plotRef.current,
        fmt === "svg"
          ? { format: "svg", width: 800, height: 740 }
          : { format: "png", width: 900, height: 820, scale: 3 }
      );
      const fname = `pae_heatmap.${fmt}`;
      const chosen = await nativeSaveFile(
        fname,
        fmt === "svg" ? ["SVG Vector (*.svg)"] : ["PNG Image (*.png)"]
      );
      if (chosen === undefined) triggerDataUrlDownload(dataUrl, fname);
      else if (chosen) await exportChartToPath(dataUrl, chosen);
    } catch (err) {
      onError(err instanceof Error ? err.message : "PAE export failed");
    }
  };

  if (!open) return null;

  const mismatchMsg =
    paeData?.length_mismatch_warning ||
    (paeData &&
    activeResidueCount &&
    activeResidueCount > 0 &&
    paeData.length !== activeResidueCount
      ? `PAE dimension (${paeData.length}×${paeData.length}) differs from active structure (${activeResidueCount} polymer residues).`
      : null);

  return (
    <div
      data-testid="pae-panel"
      className="flex w-[360px] shrink-0 flex-col border-l border-[#362b24] bg-[#161210]"
    >
      <div className="flex items-center justify-between border-b border-[#362b24] bg-[#120e0c] px-2.5 py-1.5">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#f2eae4]">
            <span>PAE Heatmap</span>
            {paeData && (
              <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 font-mono text-[9px] text-emerald-300">
                {paeData.schema.toUpperCase()} · {paeData.length}×{paeData.length}
              </span>
            )}
          </div>
          {sourceLabel && (
            <div className="truncate text-[10px] text-[#7c6d62]">{sourceLabel}</div>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={busy}
            onClick={() => fileRef.current?.click()}
            className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-2 py-0.5 text-[10px] font-medium text-[#f2eae4] hover:border-[#c68b59]"
          >
            <FolderOpen className="h-3 w-3 text-[#d9a06c]" />
            Load .json
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close PAE panel"
            className="p-0.5 text-[#b0a195] hover:text-[#f2eae4]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {mismatchMsg && (
        <div className="flex items-start gap-1.5 border-b border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[10px] text-amber-200">
          <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0 text-amber-400" />
          <span>{mismatchMsg}</span>
        </div>
      )}

      {!paeData ? (
        <div className="flex flex-1 flex-col items-center justify-center p-5 text-center text-xs text-[#b0a195] space-y-3">
          <p>
            Load an AlphaFold2, ColabFold, or AlphaFold3 <code className="text-[#d9a06c]">.json</code> PAE file,
            or fetch a UniProt ID from AlphaFold DB.
          </p>
          <button
            type="button"
            disabled={busy}
            onClick={() => fileRef.current?.click()}
            className="rounded border border-[#362b24] bg-[#201a16] px-3 py-1.5 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59]"
          >
            Select PAE .json File
          </button>
        </div>
      ) : (
        <div className="flex flex-1 flex-col min-h-0 p-2">
          <div className="mb-1.5 flex items-center justify-between text-[10px] text-[#b0a195]">
            <span>
              Mean PAE: <strong className="text-[#f2eae4]">{paeData.mean_pae.toFixed(2)} Å</strong> · Max:{" "}
              <strong className="text-[#f2eae4]">{paeData.max_pae.toFixed(1)} Å</strong>
            </span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => void handleExport("png")}
                className="inline-flex items-center gap-0.5 border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[9px] text-[#f2eae4] hover:border-[#c68b59]"
              >
                <FileImage className="h-2.5 w-2.5" /> PNG
              </button>
              <button
                type="button"
                onClick={() => void handleExport("svg")}
                className="inline-flex items-center gap-0.5 border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[9px] text-[#f2eae4] hover:border-[#c68b59]"
              >
                <Download className="h-2.5 w-2.5" /> SVG
              </button>
            </div>
          </div>
          <div ref={plotRef} className="w-full flex-1 min-h-[290px]" />
          <div className="mt-1 text-[10px] text-[#7c6d62]">
            Click a cell in the heatmap to focus the scored residue in 3D.
          </div>
        </div>
      )}

      <input
        ref={fileRef}
        type="file"
        accept=".json,application/json"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void handleFileChange(f);
          e.target.value = "";
        }}
      />
    </div>
  );
}
