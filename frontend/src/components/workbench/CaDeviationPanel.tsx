import { useEffect, useRef } from "react";
import Plotly from "plotly.js-dist-min";
import { Download, FileImage, RefreshCw, X } from "lucide-react";
import { exportChartToPath } from "../../lib/api";
import { nativeSaveFile, triggerDataUrlDownload } from "../../lib/native";
import { getPymolChainColor } from "../../lib/pymolColors";
import type { CaDeviationResponse, ResidueKey } from "../../types/api";

interface CaDeviationPanelProps {
  open: boolean;
  data: CaDeviationResponse | null;
  loading: boolean;
  errorMsg: string;
  onRefresh: () => void;
  onFocusResidue: (res: ResidueKey, info?: string) => void;
  onClose: () => void;
  onError: (msg: string) => void;
}

export default function CaDeviationPanel({
  open,
  data,
  loading,
  errorMsg,
  onRefresh,
  onFocusResidue,
  onClose,
  onError,
}: CaDeviationPanelProps) {
  const plotRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open || !data || !plotRef.current || data.chains.length === 0) return;
    const el = plotRef.current;

    const traces = data.chains.map((ch) => ({
      type: "scatter",
      mode: "lines+markers",
      name: `Chain ${ch.native_chain}${ch.model_chain !== ch.native_chain ? ` (${ch.model_chain})` : ""} (RMSD ${ch.rmsd.toFixed(2)} Å)`,
      x: ch.points.map((p) => p.index),
      y: ch.points.map((p) => p.distance),
      customdata: ch.points.map((p) => ({
        chain: ch.native_chain,
        seq: p.seq,
        icode: p.icode,
        resn: p.resn,
        distance: p.distance,
      })),
      text: ch.points.map(
        (p) =>
          `${ch.native_chain}:${p.resn}${p.seq}${p.icode} (model ${ch.model_chain}:${p.model_resn}${p.model_seq}${p.model_icode})<br>Cα deviation: ${p.distance.toFixed(3)} Å`
      ),
      hoverinfo: "text",
      line: { color: getPymolChainColor(ch.native_chain, 0), width: 1.7 },
      marker: { size: 4, color: getPymolChainColor(ch.native_chain, 0) },
    }));

    void Plotly.react(
      el,
      traces,
      {
        paper_bgcolor: "#120e0c",
        plot_bgcolor: "#0c0908",
        font: { color: "#ece3dc", size: 10 },
        xaxis: { title: "Matched Residue Index", gridcolor: "#29201b", linecolor: "#362b24" },
        yaxis: { title: "Cα Deviation (Å)", gridcolor: "#29201b", linecolor: "#362b24", rangemode: "tozero" },
        shapes: [
          {
            type: "line",
            xref: "paper",
            x0: 0,
            x1: 1,
            y0: data.mean_deviation,
            y1: data.mean_deviation,
            line: { color: "#d9a06c", width: 1, dash: "dot" },
          },
        ],
        legend: { orientation: "h", y: 1.18, font: { size: 9, color: "#ece3dc" } },
        margin: { t: 28, r: 16, b: 36, l: 48 },
      },
      { responsive: true, displaylogo: false }
    );

    const handleClick = (ev: any) => {
      const cd = ev?.points?.[0]?.customdata;
      if (!cd || !cd.chain) return;
      onFocusResidue(
        { chain: String(cd.chain), seq: Number(cd.seq), icode: String(cd.icode || "") },
        `${cd.chain}:${cd.resn}${cd.seq}${cd.icode} (${Number(cd.distance).toFixed(2)} Å)`
      );
    };
    (el as any).on?.("plotly_click", handleClick);
    return () => {
      (el as any).removeAllListeners?.("plotly_click");
    };
  }, [open, data, onFocusResidue]);

  const handleExport = async (fmt: "png" | "svg") => {
    if (!plotRef.current) return;
    try {
      const dataUrl = await Plotly.toImage(
        plotRef.current,
        fmt === "svg"
          ? { format: "svg", width: 1200, height: 420 }
          : { format: "png", width: 1200, height: 420, scale: 3 }
      );
      const fname = `ca_deviation.${fmt}`;
      const chosen = await nativeSaveFile(
        fname,
        fmt === "svg" ? ["SVG Vector (*.svg)"] : ["PNG Image (*.png)"]
      );
      if (chosen === undefined) triggerDataUrlDownload(dataUrl, fname);
      else if (chosen) await exportChartToPath(dataUrl, chosen);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Export failed");
    }
  };

  if (!open) return null;

  return (
    <div
      data-testid="ca-deviation-panel"
      className="mt-1.5 flex h-56 shrink-0 flex-col overflow-hidden rounded-[var(--radius-lg)] bg-panel ring-1 ring-inset ring-hairline"
    >
      <div className="flex h-7 shrink-0 items-center justify-between border-b border-hairline bg-panel px-2.5 text-[11px]">
        <div className="flex items-center gap-2 min-w-0 truncate">
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-2">
            Per-residue Cα deviation
          </span>
          {data && (
            <span className="text-[10px] text-ink-2">
              {data.native_name} vs {data.model_name} · Mean {data.mean_deviation.toFixed(2)} Å · Max{" "}
              {data.max_deviation.toFixed(2)} Å · Click any point to focus residue
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          {data && (
            <>
              <button
                type="button"
                onClick={() => void handleExport("png")}
                className="inline-flex items-center gap-0.5 rounded-[var(--radius-sm)] bg-raised px-1.5 py-0.5 text-[10px] text-ink ring-1 ring-inset ring-hairline hover:bg-lift"
              >
                <FileImage className="h-3 w-3" /> PNG
              </button>
              <button
                type="button"
                onClick={() => void handleExport("svg")}
                className="inline-flex items-center gap-0.5 rounded-[var(--radius-sm)] bg-raised px-1.5 py-0.5 text-[10px] text-ink ring-1 ring-inset ring-hairline hover:bg-lift"
              >
                <Download className="h-3 w-3" /> SVG
              </button>
            </>
          )}
          <button
            type="button"
            disabled={loading}
            onClick={onRefresh}
            className="inline-flex items-center gap-1 rounded border border-line bg-raised px-2 py-0.5 text-[10px] text-ink hover:border-copper disabled:opacity-40"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close C-alpha deviation plot"
            className="p-0.5 text-ink-2 hover:text-ink"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {errorMsg ? (
        <div className="p-3 text-xs text-danger">{errorMsg}</div>
      ) : loading && !data ? (
        <div className="p-4 text-xs text-ink-2">Computing per-residue Cα distances…</div>
      ) : data ? (
        <div ref={plotRef} className="w-full flex-1 min-h-0" />
      ) : (
        <div className="p-4 text-xs text-ink-3">Load or superpose 2 structures to plot Cα deviation.</div>
      )}
    </div>
  );
}
