import { useEffect, useMemo, useRef, useState } from "react";
import Plotly from "plotly.js-dist-min";
import { jsPDF } from "jspdf";
import { Download, FileImage } from "lucide-react";
import type { PairResult } from "../types/api";
import { exportChartToPath } from "../lib/api";
import { nativeSaveFile, triggerDataUrlDownload } from "../lib/native";

interface ChartsPanelProps {
  results: PairResult[];
}

export default function ChartsPanel({ results }: ChartsPanelProps) {
  // Memoised so the Plotly effects only re-run when the results change (not on every render).
  const okResults = useMemo(() => results.filter((r) => r.status === "ok"), [results]);
  const hasTm = useMemo(() => okResults.some((r) => r.complex_tm !== null), [okResults]);
  const [boxMetricChoice, setBoxMetric] = useState<"complex_tm" | "complex_rmsd">("complex_tm");
  // Without TM-scores (USalign missing / not selected) show the RMSD distribution instead of an empty plot.
  const boxMetric = hasTm ? boxMetricChoice : "complex_rmsd";
  const [exportMsg, setExportMsg] = useState("");
  const boxRef = useRef<HTMLDivElement | null>(null);
  const barRef = useRef<HTMLDivElement | null>(null);
  const scatterRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!boxRef.current || okResults.length === 0) return;
    const categories = Array.from(new Set(okResults.map((r) => r.category)));
    const traces = categories.map((cat) => {
      const items = okResults.filter((r) => r.category === cat);
      return {
        type: "box",
        name: cat,
        y: items.map((r) => (boxMetric === "complex_tm" ? r.complex_tm : r.complex_rmsd)),
        text: items.map((r) => r.pdb_id),
        boxpoints: "all",
        jitter: 0.35,
        pointpos: 0,
        marker: { size: 6, color: boxMetric === "complex_tm" ? "#d9a06c" : "#60a5fa" },
        line: { color: boxMetric === "complex_tm" ? "#c68b59" : "#3b82f6" },
      };
    });

    Plotly.react(
      boxRef.current,
      traces,
      {
        title: {
          text:
            boxMetric === "complex_tm"
              ? "Complex TM-Score Distribution by Category"
              : "Complex Cα RMSD Distribution by Category (Å)",
          font: { color: "#f2eae4", size: 14 },
        },
        paper_bgcolor: "#120e0c",
        plot_bgcolor: "#0c0908",
        font: { color: "#ece3dc", size: 11 },
        yaxis: {
          title: boxMetric === "complex_tm" ? "Complex TM-score" : "Complex RMSD (Å)",
          gridcolor: "#29201b",
          linecolor: "#362b24",
          range: boxMetric === "complex_tm" ? [0, 1.05] : undefined,
        },
        xaxis: { gridcolor: "#29201b", linecolor: "#362b24" },
        showlegend: false,
        margin: { t: 45, r: 20, b: 65, l: 55 },
      },
      { responsive: true, displaylogo: false }
    );
  }, [okResults, boxMetric]);

  useEffect(() => {
    if (!barRef.current || okResults.length === 0) return;
    const categories = Array.from(new Set(okResults.map((r) => r.category)));

    // null (no bar) instead of 0 when a category has no TM-scores, so missing data never reads as TM = 0.
    const mean = (arr: number[]) => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : null);

    const perChainMeans = categories.map((cat) =>
      mean(
        okResults
          .filter((r) => r.category === cat && r.per_chain_tm_mean !== null)
          .map((r) => r.per_chain_tm_mean as number)
      )
    );
    const complexMeans = categories.map((cat) =>
      mean(
        okResults
          .filter((r) => r.category === cat && r.complex_tm !== null)
          .map((r) => r.complex_tm as number)
      )
    );

    const traces = [
      {
        type: "bar",
        name: "Mean Per-Chain TM",
        x: categories,
        y: perChainMeans,
        marker: { color: "#60a5fa" },
      },
      {
        type: "bar",
        name: "Mean Complex TM",
        x: categories,
        y: complexMeans,
        marker: { color: "#c68b59" },
      },
    ];

    Plotly.react(
      barRef.current,
      traces,
      {
        barmode: "group",
        title: {
          text: "Monomer (Per-Chain) vs. Quaternary (Complex) TM-Score",
          font: { color: "#f2eae4", size: 14 },
        },
        paper_bgcolor: "#120e0c",
        plot_bgcolor: "#0c0908",
        font: { color: "#ece3dc", size: 11 },
        yaxis: { title: "Mean TM-score", range: [0, 1.08], gridcolor: "#29201b", linecolor: "#362b24" },
        xaxis: { gridcolor: "#29201b", linecolor: "#362b24" },
        legend: { orientation: "h", y: -0.22, font: { color: "#ece3dc" } },
        margin: { t: 45, r: 20, b: 85, l: 55 },
      },
      { responsive: true, displaylogo: false }
    );
  }, [okResults]);

  const handleSaveChart = async (
    el: HTMLDivElement | null,
    baseName: string,
    format: "png" | "svg" | "pdf"
  ) => {
    if (!el) return;
    setExportMsg("");
    try {
      let payloadUrl: string;
      if (format === "svg") {
        payloadUrl = await Plotly.toImage(el, {
          format: "svg",
          width: 1200,
          height: 620,
        });
      } else {
        const pngDataUrl: string = await Plotly.toImage(el, {
          format: "png",
          width: 1200,
          height: 620,
          scale: 3,
        });
        payloadUrl = pngDataUrl;
        if (format === "pdf") {
          const pdf = new jsPDF({ orientation: "landscape", unit: "pt", format: [900, 480] });
          pdf.setFillColor(18, 14, 12);
          pdf.rect(0, 0, 900, 480, "F");
          pdf.addImage(pngDataUrl, "PNG", 20, 15, 860, 445);
          payloadUrl = pdf.output("datauristring");
        }
      }

      const defaultFile = `${baseName}.${format}`;
      const filters =
        format === "png"
          ? ["PNG Image (*.png)"]
          : format === "svg"
            ? ["SVG Vector (*.svg)"]
            : ["PDF Document (*.pdf)"];
      const chosenPath = await nativeSaveFile(defaultFile, filters);

      if (chosenPath === undefined) {
        triggerDataUrlDownload(payloadUrl, defaultFile);
        setExportMsg(`Downloaded ${defaultFile}`);
      } else if (chosenPath) {
        await exportChartToPath(payloadUrl, chosenPath);
        setExportMsg(`Saved ${chosenPath}`);
      }
    } catch (err) {
      setExportMsg(err instanceof Error ? err.message : "Chart export failed");
    }
  };

  useEffect(() => {
    if (!scatterRef.current || okResults.length === 0) return;
    const categories = Array.from(new Set(okResults.map((r) => r.category)));
    const palette = ["#d9a06c", "#60a5fa", "#34d399", "#f472b6", "#a78bfa", "#fbbf24", "#fb7185"];
    const traces = categories.map((cat, idx) => {
      const items = okResults.filter(
        (r) => r.category === cat && r.complex_tm !== null && r.complex_rmsd !== null
      );
      return {
        type: "scatter",
        mode: "markers+text",
        name: cat,
        x: items.map((r) => r.complex_rmsd),
        y: items.map((r) => r.complex_tm),
        text: items.length <= 24 ? items.map((r) => r.pdb_id) : undefined,
        textposition: "top center",
        textfont: { size: 9, color: "#d6c8bd" },
        hovertext: items.map(
          (r) =>
            `${r.pdb_id} (${r.category})<br>Complex TM: ${r.complex_tm?.toFixed(3) ?? "—"}` +
            `<br>Complex lDDT: ${r.complex_lddt != null ? r.complex_lddt.toFixed(3) : "—"}` +
            `<br>Complex RMSD: ${r.complex_rmsd?.toFixed(2) ?? "—"} Å` +
            `<br>ΔSASA (N/M): ${
              r.native_interface_sasa != null
                ? `${Math.round(r.native_interface_sasa)} / ${Math.round(r.model_interface_sasa ?? 0)} Å²`
                : "—"
            }`
        ),
        hoverinfo: "text",
        marker: {
          size: 9,
          color: palette[idx % palette.length],
          line: { width: 1, color: "#0e0b0a" },
        },
      };
    });

    Plotly.react(
      scatterRef.current,
      traces,
      {
        title: {
          text: "TM-Score vs. Complex RMSD Overview",
          font: { color: "#f2eae4", size: 14 },
        },
        paper_bgcolor: "#120e0c",
        plot_bgcolor: "#0c0908",
        font: { color: "#ece3dc", size: 11 },
        xaxis: { title: "Complex Cα RMSD (Å)", gridcolor: "#29201b", linecolor: "#362b24" },
        yaxis: { title: "Complex TM-score", range: [0, 1.08], gridcolor: "#29201b", linecolor: "#362b24" },
        shapes: [
          {
            type: "line",
            xref: "paper",
            x0: 0,
            x1: 1,
            y0: 0.5,
            y1: 0.5,
            line: { color: "#34d399", width: 1, dash: "dot" },
          },
        ],
        legend: { orientation: "h", y: -0.22, font: { color: "#ece3dc" } },
        margin: { t: 45, r: 20, b: 85, l: 55 },
      },
      { responsive: true, displaylogo: false }
    );
  }, [okResults]);

  if (okResults.length === 0) return null;

  return (
    <section className="space-y-4 rounded-xl border border-[#362b24] bg-[#161210] p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-[#f2eae4]">Oligomeric Category Visualizations</h2>
          <p className="text-xs text-[#b0a195]">
            Compare quaternary assembly accuracy across oligomeric groups (high-res 3× export).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-lg bg-[#0e0b0a] p-1 text-xs">
            <button
              type="button"
              onClick={() => setBoxMetric("complex_tm")}
              disabled={!hasTm}
              title={hasTm ? undefined : "No TM-scores in this run (USalign unavailable or TM-score not selected)"}
              className={`rounded px-2.5 py-1 font-medium ${
                boxMetric === "complex_tm" ? "bg-[#8c5a32] text-[#f2eae4]" : "text-[#b0a195]"
              }`}
            >
              TM-Score Box
            </button>
            <button
              type="button"
              onClick={() => setBoxMetric("complex_rmsd")}
              className={`rounded px-2.5 py-1 font-medium ${
                boxMetric === "complex_rmsd" ? "bg-[#8c5a32] text-[#f2eae4]" : "text-[#b0a195]"
              }`}
            >
              RMSD Box
            </button>
          </div>
        </div>
      </div>

      {exportMsg && (
        <div className="rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-1.5 text-xs text-emerald-300">
          {exportMsg}
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        <div className="rounded-xl border border-[#362b24] bg-[#120e0c] p-3">
          <div ref={boxRef} className="h-[340px] w-full" />
          <div className="mt-2 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => handleSaveChart(boxRef.current, `eumbra_${boxMetric}_boxplot`, "png")}
              className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <FileImage className="h-3.5 w-3.5 text-[#c68b59]" /> PNG
            </button>
            <button
              type="button"
              onClick={() => handleSaveChart(boxRef.current, `eumbra_${boxMetric}_boxplot`, "svg")}
              className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <Download className="h-3.5 w-3.5 text-teal-400" /> SVG
            </button>
            <button
              type="button"
              onClick={() => handleSaveChart(boxRef.current, `eumbra_${boxMetric}_boxplot`, "pdf")}
              className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <Download className="h-3.5 w-3.5 text-[#d9a06c]" /> PDF
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-[#362b24] bg-[#120e0c] p-3">
          <div ref={barRef} className="h-[340px] w-full" />
          <div className="mt-2 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => handleSaveChart(barRef.current, "eumbra_tm_comparison_bar", "png")}
              className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <FileImage className="h-3.5 w-3.5 text-[#c68b59]" /> PNG
            </button>
            <button
              type="button"
              onClick={() => handleSaveChart(barRef.current, "eumbra_tm_comparison_bar", "svg")}
              className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <Download className="h-3.5 w-3.5 text-teal-400" /> SVG
            </button>
            <button
              type="button"
              onClick={() => handleSaveChart(barRef.current, "eumbra_tm_comparison_bar", "pdf")}
              className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <Download className="h-3.5 w-3.5 text-[#d9a06c]" /> PDF
            </button>
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-[#362b24] bg-[#120e0c] p-3">
        <div ref={scatterRef} className="h-[360px] w-full" />
        <div className="mt-2 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => handleSaveChart(scatterRef.current, "eumbra_tm_vs_rmsd_scatter", "png")}
            className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
          >
            <FileImage className="h-3.5 w-3.5 text-[#c68b59]" /> PNG
          </button>
          <button
            type="button"
            onClick={() => handleSaveChart(scatterRef.current, "eumbra_tm_vs_rmsd_scatter", "svg")}
            className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
          >
            <Download className="h-3.5 w-3.5 text-teal-400" /> SVG
          </button>
          <button
            type="button"
            onClick={() => handleSaveChart(scatterRef.current, "eumbra_tm_vs_rmsd_scatter", "pdf")}
            className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-xs text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
          >
            <Download className="h-3.5 w-3.5 text-[#d9a06c]" /> PDF
          </button>
        </div>
      </div>
    </section>
  );
}
