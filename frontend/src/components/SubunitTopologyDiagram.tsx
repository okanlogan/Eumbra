import { useState } from "react";
import { Download, FileImage } from "lucide-react";
import { exportChartToPath } from "../lib/api";
import { buildTopologyPublicationSvg } from "../lib/alphafoldMetrics";
import { nativeSaveFile, triggerDataUrlDownload } from "../lib/native";
import { getPymolChainColor } from "../lib/pymolColors";
import type { SubunitTopology } from "../types/api";

const PANEL = 190; // px, square panel
const PAD = 8;

const BADGE: Record<SubunitTopology["status"], string> = {
  topology_match: "border-emerald-500/50 bg-emerald-500/15 text-emerald-300",
  chain_ids_swapped: "border-amber-500/50 bg-amber-500/15 text-amber-300",
  quaternary_mismatch: "border-rose-500/50 bg-rose-500/15 text-rose-300",
};

/**
 * Side-by-side Native vs Model chain-centroid schematic (real projected geometry from the backend).
 * Model subunits are coloured by the native chain they map to, so a subunit in the right place with the
 * wrong ID shows the same colour in the same slot, with its own ID and an amber ring.
 */
export default function SubunitTopologyDiagram({
  topology,
  pdbId = "complex",
}: {
  topology: SubunitTopology;
  pdbId?: string;
}) {
  const [exportStatus, setExportStatus] = useState("");
  const minSep = Math.max(topology.min_separation || 0, 0.05);
  const radiusPx = (PANEL - 2 * PAD) / 2;
  // Circles of diameter <= closest centroid separation never overlap; clamp to a readable size.
  const diameter = Math.max(18, Math.min(46, minSep * (radiusPx - 23) * 0.9));
  const reach = radiusPx - diameter / 2;
  const toPx = (v: number) => PANEL / 2 + v * reach;

  const handleExportTopology = async (fmt: "svg" | "png") => {
    setExportStatus("");
    try {
      const svgText = buildTopologyPublicationSvg(topology, pdbId);
      const svgBase64 = btoa(unescape(encodeURIComponent(svgText)));
      const svgDataUrl = `data:image/svg+xml;base64,${svgBase64}`;
      let payloadUrl = svgDataUrl;

      if (fmt === "png") {
        payloadUrl = await new Promise<string>((resolve, reject) => {
          const img = new Image();
          img.onload = () => {
            const scale = 3;
            const canvas = document.createElement("canvas");
            canvas.width = img.width * scale;
            canvas.height = img.height * scale;
            const ctx = canvas.getContext("2d");
            if (!ctx) {
              reject(new Error("Canvas context unavailable"));
              return;
            }
            ctx.scale(scale, scale);
            ctx.drawImage(img, 0, 0);
            resolve(canvas.toDataURL("image/png"));
          };
          img.onerror = () => reject(new Error("Failed to rasterize SVG topology diagram"));
          img.src = svgDataUrl;
        });
      }

      const cleanId = (pdbId || "complex").replace(/[^A-Za-z0-9_-]/g, "_");
      const defaultFile = `${cleanId}_topology.${fmt}`;
      const filters = fmt === "svg" ? ["SVG Vector (*.svg)"] : ["PNG Image (*.png)"];
      const chosen = await nativeSaveFile(defaultFile, filters);
      if (chosen === undefined) {
        triggerDataUrlDownload(payloadUrl, defaultFile);
        setExportStatus(`Downloaded ${defaultFile}`);
      } else if (chosen) {
        await exportChartToPath(payloadUrl, chosen);
        setExportStatus(`Saved ${chosen}`);
      }
    } catch (err) {
      setExportStatus(err instanceof Error ? err.message : "Topology export failed");
    }
  };

  const panel = (title: string, rows: Array<{ chain: string; x: number; y: number; mapped_to?: string | null; offset?: number | null }>, isModel: boolean) => (
    <div className="flex flex-col items-center">
      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-[#b0a195]">{title}</div>
      <svg
        width={PANEL}
        height={PANEL}
        viewBox={`0 0 ${PANEL} ${PANEL}`}
        role="img"
        aria-label={`${title} chain topology`}
        data-testid={`topology-${isModel ? "model" : "native"}`}
        className="rounded border border-[#362b24] bg-[#0e0b0a]"
      >
        {rows.map((r) => {
          const colorKey = isModel ? r.mapped_to || r.chain : r.chain;
          const swapped = isModel && r.mapped_to && r.mapped_to !== r.chain;
          const cx = toPx(r.x);
          const cy = toPx(-r.y); // screen y grows downward
          return (
            <g key={r.chain} data-chain={r.chain}>
              <title>
                {isModel
                  ? `Model ${r.chain}${r.mapped_to ? ` -> Native ${r.mapped_to}` : " (unmapped)"}${
                      r.offset != null ? ` • centroid offset ${r.offset.toFixed(1)} Å` : ""
                    }`
                  : `Native ${r.chain}`}
              </title>
              <circle
                cx={cx}
                cy={cy}
                r={diameter / 2}
                fill={getPymolChainColor(colorKey, 0)}
                fillOpacity={0.9}
                stroke={swapped ? "#fbbf24" : "#0e0b0a"}
                strokeWidth={swapped ? 3 : 1.5}
              />
              <text x={cx} y={cy + 4} textAnchor="middle" fontSize={Math.max(10, diameter * 0.36)} fontWeight={700} fill="#0e0b0a">
                {r.chain}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );

  return (
    <div className="w-fit max-w-[440px] rounded border border-[#362b24] bg-[#120e0c] p-2.5" data-testid="subunit-topology">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-[#b0a195]">Spatial Chain Topology</span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            title="Export Spatial Chain Topology as publication SVG"
            onClick={() => void handleExportTopology("svg")}
            className="inline-flex items-center gap-0.5 rounded border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[9px] font-semibold text-[#b0a195] hover:border-[#c68b59] hover:text-[#f2eae4]"
          >
            <Download className="h-2.5 w-2.5" /> SVG
          </button>
          <button
            type="button"
            title="Export Spatial Chain Topology as high-res PNG (3×)"
            onClick={() => void handleExportTopology("png")}
            className="inline-flex items-center gap-0.5 rounded border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[9px] font-semibold text-[#b0a195] hover:border-[#c68b59] hover:text-[#f2eae4]"
          >
            <FileImage className="h-2.5 w-2.5" /> PNG
          </button>
        </div>
      </div>
      <div className="mb-2">
        <span
          data-testid="topology-badge"
          className={`inline-block rounded border px-2 py-0.5 text-[10px] font-semibold ${BADGE[topology.status]}`}
          title={`Chains count as the same slot when their centroids are within ${topology.threshold.toFixed(1)} Å after complex superposition${
            topology.max_offset != null ? ` (largest offset ${topology.max_offset.toFixed(1)} Å)` : ""
          }${
            topology.complex_rmsd != null
              ? `; complex Cα RMSD ${topology.complex_rmsd.toFixed(2)} Å (mismatch above ${(topology.rmsd_limit ?? 8).toFixed(0)} Å, even when centroids line up)`
              : ""
          }.`}
        >
          {topology.label}
          {topology.swaps && topology.status !== "topology_match" ? ` • ${topology.swaps}` : ""}
        </span>
      </div>
      {exportStatus && (
        <div className="mb-1.5 text-[10px] text-emerald-300">{exportStatus}</div>
      )}
      <div className="flex flex-wrap items-start justify-center gap-3">
        {panel("Native", topology.native_topology, false)}
        {panel("Model (superposed)", topology.model_topology, true)}
      </div>
      <div className="mt-1.5 text-center text-[10px] text-[#7c6d62]">
        Chain centroids projected on the native&apos;s principal plane. Model subunits take the colour of the native chain they map to; an amber ring marks a swapped ID.
      </div>
    </div>
  );
}
