import { useLayoutEffect, useReducer, useMemo, useRef, useState } from "react";
import { buildRamaUnionContour, canExportPlot, CONTACT_CUTOFF, contactScope, hasProfileRows, PlotRequests, plotCacheKeys, plotLifetime, plotSizeChanged, profileTrack, RSA_MAX, ramaSelection, ramaBinCenter, type RamaAllContourMode, type RamaClassFilter } from "../../lib/plotsStability";
import { isLightTheme, useTheme, type Theme } from "../../lib/theme";
import { RAMA_CLASSES } from "../../types/api";
import Plotly from "plotly.js-dist-min";
import {
  Box,
  Download,
  FileImage,
  FileSpreadsheet,
  Images,
  Maximize2,
  Minimize2,
  RefreshCw,
  X,
} from "lucide-react";
import {
  exportChartToPath,
  exportChartsBundleToDir,
  exportChartsBundleZipBlob,
  fetchContactMap,
  fetchRamachandran,
  fetchResidueProfiles,
} from "../../lib/api";
import {
  isNativeDesktop,
  nativeOpenFolder,
  nativeSaveFile,
  triggerBlobDownload,
  triggerDataUrlDownload,
} from "../../lib/native";
import { VMD_SS_COLORS } from "../../lib/pymolColors";
import {
  SECONDARY_STRUCTURE_LABELS, residueProfileCsv, secondaryStructureMethodLabel, secondaryStructureMethodNote,
  secondaryStructureNeedsAttention,
} from "../../lib/secondaryStructure";
import type {
  ContactMapResponse,
  EditorSessionBrief,
  PlotTabKind,
  RamachandranResponse,
  ResidueKey,
  ResidueProfilesResponse,
} from "../../types/api";

interface PlotsModalProps {
  open: boolean;
  standalone?: boolean;
  activeTab: PlotTabKind;
  cmCutoff: number;
  onCutoffChange: (value: number) => void;
  sessionId: string;
  sessionName: string;
  sessionVersion: number;
  pendingSync?: Promise<void>;
  restoreEpoch?: number;
  editable: boolean;
  availableSessions?: EditorSessionBrief[];
  onSelectSession?: (sid: string) => void;
  onChangeTab: (tab: PlotTabKind) => void;
  onClose: () => void;
  onFocusResidue: (res: ResidueKey, info?: string) => void;
  onShowContactPair: (
    resA: ResidueKey,
    resB: ResidueKey,
    atomPref: "CA" | "CB",
    dist?: number
  ) => void;
}

interface PlotlyFigure {
  traces: any[];
  layout: Record<string, any>;
}

// Keep the API's full precision through counting, plotting and CSV export.
// Only hover labels format distances to two decimal places.
function isContact(distance: number, cutoff: number): boolean {
  return distance <= cutoff;
}

function computeContactCount(cmData: ContactMapResponse | null, cmCutoff: number): number {
  if (!cmData) return 0;
  const nx = cmData.residues_x.length;
  const ny = cmData.residues_y.length;
  if (!cmData.sparse && cmData.matrix) {
    let cnt = 0;
    const mat = cmData.matrix;
    if (cmData.symmetric) {
      for (let r = 0; r < ny; r += 1) {
        for (let c = r + 1; c < nx; c += 1) {
          if (isContact(mat[r][c], cmCutoff)) cnt += 1;
        }
      }
    } else {
      for (let r = 0; r < ny; r += 1) {
        for (let c = 0; c < nx; c += 1) {
          if (isContact(mat[r][c], cmCutoff)) cnt += 1;
        }
      }
    }
    return cnt;
  }
  const pts = cmData.contacts || [];
  return pts.filter(([, , d]) => isContact(d, cmCutoff)).length;
}

const RAMA_ANGLE_TICKS = [-180, -120, -60, 0, 60, 120, 180];

function buildRamachandran2DFigure(
  ramaData: RamachandranResponse,
  ramaClass: RamaClassFilter,
  outliersOnly: boolean,
  allContourMode: RamaAllContourMode,
  unionContour: { z: number[][]; allowed: number; favored: number } | null,
  theme: Theme
): PlotlyFigure {
  const isLight = isLightTheme(theme);
  const selection = ramaSelection(ramaData.points, ramaClass);
  const filteredPts = outliersOnly ? selection.outliers : selection.rows;

  const fav = filteredPts.filter((p) => p.region === "Favored");
  const allow = filteredPts.filter((p) => p.region === "Allowed");
  const outl = filteredPts.filter((p) => p.region === "Outlier");

  let contourSpec: { z: number[][]; allowed: number; favored: number } | null = null;
  if (ramaClass === "All") {
    if (allContourMode === "union") {
      contourSpec = unionContour ?? buildRamaUnionContour(ramaData.contours, ramaData.contour_thresholds);
    } else if (ramaData.contours.General?.length && ramaData.contour_thresholds.General) {
      contourSpec = {
        z: ramaData.contours.General,
        allowed: ramaData.contour_thresholds.General.allowed,
        favored: ramaData.contour_thresholds.General.favored,
      };
    }
  } else if (ramaData.contours[ramaClass]?.length && ramaData.contour_thresholds[ramaClass]) {
    contourSpec = {
      z: ramaData.contours[ramaClass],
      allowed: ramaData.contour_thresholds[ramaClass].allowed,
      favored: ramaData.contour_thresholds[ramaClass].favored,
    };
  }

  const traces: any[] = [];
  if (contourSpec) {
    const { z, allowed, favored } = contourSpec;
    // Transparent outlier band lets each theme's plotArea chrome (#0c0908 / slate / sage / clay) show cleanly.
    const contourColorscale = isLight
      ? [
          [0, "rgba(0,0,0,0)"],
          [0.5, "rgba(2,132,199,0.16)"],
          [1.0, "rgba(5,150,105,0.25)"],
        ]
      : [
          [0, "rgba(0,0,0,0)"],
          [0.5, "rgba(56,189,248,0.16)"],
          [1.0, "rgba(52,211,153,0.28)"],
        ];
    traces.push({
      type: "contour",
      x: ramaData.grid_axes,
      y: ramaData.grid_axes,
      z,
      showscale: false,
      autocontour: false,
      contours: {
        coloring: "fill",
        showlines: true,
        start: allowed,
        end: favored,
        size: favored - allowed,
      },
      colorscale: contourColorscale,
      line: {
        width: 1.25,
        color: isLight ? "rgba(15,76,92,0.52)" : "rgba(186,230,253,0.55)",
        smoothing: 0,
      },
      hoverinfo: "skip",
    });
  }

  const palette = isLight
    ? {
        fav: "#047857",
        allow: "#0284c7",
        outl: "#dc2626",
        border: "#f8fafc",
        outlBorder: "#ffffff",
      }
    : {
        fav: "#34d399",
        allow: "#38bdf8",
        outl: "#ff453a",
        border: "#0c0908",
        outlBorder: "#f2eae4",
      };

  const mkScatter = (
    name: string,
    pts: typeof filteredPts,
    color: string,
    borderColor: string,
    symbol: string,
    size: number,
    borderWidth: number
  ) => ({
    type: "scatter",
    mode: "markers",
    name: `${name} (${pts.length})`,
    x: pts.map((p) => p.phi),
    y: pts.map((p) => p.psi),
    customdata: pts.map((p) => ({ chain: p.chain, seq: p.seq, icode: p.icode, resn: p.resn })),
    text: pts.map(
      (p) =>
        `${p.chain}:${p.resn}${p.seq}${p.icode} (${p.type})<br>φ=${p.phi.toFixed(1)}°, ψ=${p.psi.toFixed(
          1
        )}° [${p.region}]<br>ω=${p.omega == null ? "—" : p.omega.toFixed(1) + "°"} · Score ${p.score.toPrecision(4)}${p.altloc ? " · Alt " + p.altloc : ""}`
    ),
    hoverinfo: "text",
    marker: {
      color,
      symbol,
      size,
      line: { width: borderWidth, color: borderColor },
    },
  });

  if (!outliersOnly) {
    traces.push(mkScatter("Favored", fav, palette.fav, palette.border, "circle", 5.8, 0.7));
    traces.push(mkScatter("Allowed", allow, palette.allow, palette.border, "circle", 6.5, 0.8));
  }
  traces.push(mkScatter("Outlier", outl, palette.outl, palette.outlBorder, "diamond", 8.2, 0.85));

  const scopeTitle =
    ramaClass === "All"
      ? `All · ${allContourMode === "union" ? "Sampled union" : "General contours"}`
      : ramaClass;

  return {
    traces,
    layout: {
      title: {
        text: `${ramaData.name} Ramachandran 2D (${scopeTitle}) — ${outliersOnly ? "Outliers only" : "Favored " + selection.favoredPct} · ${outl.length} outliers / ${selection.rows.length}`,
        font: { color: "#f2eae4", size: 13 },
      },
      paper_bgcolor: "#120e0c",
      plot_bgcolor: "#0c0908",
      font: { color: "#ece3dc", size: 11 },
      xaxis: {
        title: { text: "φ (deg)" },
        range: [-180, 180],
        autorange: false,
        tickvals: RAMA_ANGLE_TICKS,
        dtick: 60,
        tick0: -180,
        constrain: "domain",
        gridcolor: "#29201b",
        zeroline: true,
        zerolinecolor: "#4a3b31",
        linecolor: "#362b24",
        mirror: true,
      },
      yaxis: {
        title: { text: "ψ (deg)" },
        range: [-180, 180],
        autorange: false,
        tickvals: RAMA_ANGLE_TICKS,
        dtick: 60,
        tick0: -180,
        scaleanchor: "x",
        scaleratio: 1,
        constrain: "domain",
        gridcolor: "#29201b",
        zeroline: true,
        zerolinecolor: "#4a3b31",
        linecolor: "#362b24",
        mirror: true,
      },
      legend: { orientation: "h", y: -0.14, font: { size: 11 } },
      margin: { t: 44, r: 20, b: 64, l: 58 },
    },
  };
}

function buildRamachandran3DFigure(
  ramaData: RamachandranResponse,
  ramaClass: RamaClassFilter,
  showBaseContours: boolean,
  theme: Theme
): PlotlyFigure {
  const isLight = isLightTheme(theme);
  const bins =
    ramaData.histogram_bins && ramaData.histogram_bins.length === 36
      ? ramaData.histogram_bins
      : Array.from({ length: 36 }, (_, i) => -175 + i * 10);
  const counts =
    ramaClass === "All"
      ? ramaData.histogram_counts || []
      : ramaData.histogram_by_type[ramaClass];

  // Smooth perceptually graded ramps: copper-ember on Dark Espresso, slate-teal-amber on daylight themes.
  const colorscale = isLight
    ? [
        [0.0, "#d8dde2"],
        [0.14, "#a8c7c8"],
        [0.32, "#5ca0ad"],
        [0.52, "#29738f"],
        [0.72, "#1c4b6e"],
        [0.88, "#6e3b5c"],
        [1.0, "#c86d1f"],
      ]
    : [
        [0.0, "#140e0c"],
        [0.12, "#2f1918"],
        [0.28, "#5e2524"],
        [0.46, "#963b22"],
        [0.64, "#c9661e"],
        [0.82, "#eba02f"],
        [1.0, "#fcf0b2"],
      ];

  const trace = {
    type: "surface",
    x: bins,
    y: bins,
    z: counts,
    colorscale,
    hidesurface: false,
    colorbar: {
      title: { text: "Count", font: { color: "#ece3dc", size: 10 } },
      thickness: 12,
      len: 0.72,
      outlinewidth: 0,
      tickfont: { color: "#b0a195", size: 10 },
    },
    contours: {
      z: {
        show: true,
        usecolormap: true,
        highlightcolor: "#f2eae4",
        project: { z: showBaseContours },
        width: 1.5,
      },
    },
    lighting: {
      ambient: 0.55,
      diffuse: 0.75,
      specular: 0.25,
      roughness: 0.5,
      fresnel: 0.15,
    },
    lightposition: { x: 120, y: -140, z: 260 },
    hovertemplate: "φ bin: %{x}°<br>ψ bin: %{y}°<br>Residues: %{z}<extra></extra>",
  };

  return {
    traces: [trace],
    layout: {
      title: {
        text: `${ramaData.name} Ramachandran 3D Histogram (${ramaClass}) — 10°×10° Density Surface`,
        font: { color: "#f2eae4", size: 13 },
      },
      paper_bgcolor: "#120e0c",
      font: { color: "#ece3dc", size: 11 },
      scene: {
        bgcolor: "#0c0908",
        xaxis: {
          title: { text: "φ (deg)" },
          range: [-180, 180],
          tickvals: RAMA_ANGLE_TICKS,
          dtick: 60,
          gridcolor: "#29201b",
          linecolor: "#362b24",
          zerolinecolor: "#4a3b31",
          backgroundcolor: "#120e0c",
          showbackground: true,
        },
        yaxis: {
          title: { text: "ψ (deg)" },
          range: [-180, 180],
          tickvals: RAMA_ANGLE_TICKS,
          dtick: 60,
          gridcolor: "#29201b",
          linecolor: "#362b24",
          zerolinecolor: "#4a3b31",
          backgroundcolor: "#120e0c",
          showbackground: true,
        },
        zaxis: {
          title: { text: "Residue Count" },
          rangemode: "tozero",
          gridcolor: "#29201b",
          linecolor: "#362b24",
          zerolinecolor: "#4a3b31",
          backgroundcolor: "#120e0c",
          showbackground: true,
        },
        aspectratio: { x: 1, y: 1, z: 0.62 },
        camera: {
          eye: { x: 1.75, y: -1.35, z: 0.98 },
          center: { x: 0, y: 0, z: -0.08 },
        },
      },
      margin: { t: 44, r: 18, b: 20, l: 18 },
    },
  };
}

function buildContactMapFigure(
  cmData: ContactMapResponse,
  cmMode: "binary" | "distance",
  cmCutoff: number,
  cmAtom: "CA" | "CB",
  contactCount: number
): PlotlyFigure {
  const xLabels = cmData.residues_x.map((r) => `${r.chain}:${r.resn}${r.seq}${r.icode}`);
  const yLabels = cmData.residues_y.map((r) => `${r.chain}:${r.resn}${r.seq}${r.icode}`);
  const nx = cmData.residues_x.length;
  const ny = cmData.residues_y.length;

  const shapes: any[] = [];
  for (const b of cmData.chain_boundaries) {
    shapes.push({
      type: "line",
      x0: b.index - 0.5,
      x1: b.index - 0.5,
      y0: -0.5,
      y1: ny - 0.5,
      line: { color: "#c68b59", width: 1.1, dash: "dot" },
    });
    if (cmData.symmetric) {
      shapes.push({
        type: "line",
        x0: -0.5,
        x1: nx - 0.5,
        y0: b.index - 0.5,
        y1: b.index - 0.5,
        line: { color: "#c68b59", width: 1.1, dash: "dot" },
      });
    }
  }

  let traces: any[] = [];
  if (!cmData.sparse && cmData.matrix) {
    const mat = cmData.matrix;
    if (cmMode === "binary") {
      const zBin = mat.map((row) => row.map((d) => (isContact(d, cmCutoff) ? 1 : 0)));
      const hover = mat.map((row, ri) =>
        row.map((d, ci) => `${yLabels[ri]} <-> ${xLabels[ci]}<br>${cmAtom} dist: ${d.toFixed(2)} Å`)
      );
      traces = [
        {
          type: "heatmap",
          z: zBin,
          text: hover,
          hoverinfo: "text",
          zmin: 0,
          zmax: 1,
          showscale: false,
          colorscale: [
            [0, "#0c0908"],
            [1, "#d9a06c"],
          ],
        },
      ];
    } else {
      const hover = mat.map((row, ri) =>
        row.map((d, ci) => `${yLabels[ri]} <-> ${xLabels[ci]}<br>${cmAtom} dist: ${d.toFixed(2)} Å`)
      );
      traces = [
        {
          type: "heatmap",
          z: mat,
          text: hover,
          hoverinfo: "text",
          colorscale: "Viridis",
          reversescale: true,
          zmin: 2,
          zmax: 35,
          colorbar: {
            title: { text: "Å", font: { color: "#ece3dc", size: 10 } },
            thickness: 14,
            tickfont: { color: "#ece3dc", size: 10 },
          },
        },
      ];
    }
  } else {
    const sparsePts = (cmData.contacts || []).filter(([, , d]) =>
      cmMode === "binary" ? isContact(d, cmCutoff) : d <= Math.max(cmCutoff, 12.0)
    );
    traces = [
      {
        type: "scattergl",
        mode: "markers",
        x: sparsePts.map(([xi]) => xi),
        y: sparsePts.map(([, yi]) => yi),
        customdata: sparsePts.map(([, , d]) => d),
        text: sparsePts.map(
          ([xi, yi, d]) => `${xLabels[xi]} <-> ${yLabels[yi]} (${d.toFixed(2)} Å)`
        ),
        hoverinfo: "text",
        marker: {
          size: 3.5,
          color: cmMode === "binary" ? "#d9a06c" : sparsePts.map(([, , d]) => d),
          colorscale: "Viridis",
          reversescale: true,
          showscale: cmMode === "distance",
        },
      },
    ];
  }

  const modeTitle = cmMode === "binary" ? `Contacts <= ${cmCutoff.toFixed(1)} Å` : "Distance (Å)";
  const scopeLabel = contactScope(cmData.chain_a, cmData.chain_b);

  return {
    traces,
    layout: {
      title: {
        text: `${cmData.name} ${cmAtom} ${modeTitle} (${scopeLabel}) — ${contactCount} contacts`,
        font: { color: "#f2eae4", size: 13 },
      },
      paper_bgcolor: "#120e0c",
      plot_bgcolor: "#0c0908",
      font: { color: "#ece3dc", size: 11 },
      xaxis: {
        title: { text: cmData.chain_a ? `Residues (Chain ${cmData.chain_a})` : "Residue Index" },
        gridcolor: "#29201b",
        linecolor: "#362b24",
        constrain: cmData.symmetric ? "domain" : undefined,
        tickvals: nx > 0 ? [0, Math.floor(nx / 2), Math.max(0, nx - 1)] : undefined,
        ticktext:
          nx > 0
            ? [xLabels[0], xLabels[Math.floor(nx / 2)], xLabels[Math.max(0, nx - 1)]]
            : undefined,
      },
      yaxis: {
        title: {
          text: cmData.chain_b
            ? `Residues (Chain ${cmData.chain_b})`
            : cmData.chain_a
              ? `Residues (Chain ${cmData.chain_a})`
              : "Residue Index",
        },
        gridcolor: "#29201b",
        linecolor: "#362b24",
        scaleanchor: cmData.symmetric ? "x" : undefined,
        scaleratio: cmData.symmetric ? 1 : undefined,
        constrain: cmData.symmetric ? "domain" : undefined,
        tickvals: ny > 0 ? [0, Math.floor(ny / 2), Math.max(0, ny - 1)] : undefined,
        ticktext:
          ny > 0
            ? [yLabels[0], yLabels[Math.floor(ny / 2)], yLabels[Math.max(0, ny - 1)]]
            : undefined,
      },
      shapes,
      margin: { t: 44, r: 24, b: 56, l: 74 },
    },
  };
}

function deriveChainSpans(profData: ResidueProfilesResponse) {
  if (profData.chain_boundaries && profData.chain_boundaries.length > 0) {
    return profData.chain_boundaries;
  }
  const spans: Array<{ chain: string; start_index: number; end_index: number }> = [];
  const rows = profData.residues;
  if (rows.length === 0) return spans;
  let curChain = rows[0].chain;
  let start = 1;
  for (let i = 1; i < rows.length; i += 1) {
    if (rows[i].chain !== curChain) {
      spans.push({ chain: curChain, start_index: start, end_index: i });
      curChain = rows[i].chain;
      start = i + 1;
    }
  }
  spans.push({ chain: curChain, start_index: start, end_index: rows.length });
  return spans;
}

function buildResidueProfilesFigure(
  profData: ResidueProfilesResponse,
  profMetricOverride: "auto" | "bfactor" | "plddt",
  profSurfaceMode: "rsa" | "sasa"
): PlotlyFigure {
  const effectiveMode =
    profMetricOverride === "auto" ? profData.bfactor_mode : profMetricOverride;
  const isPlddt = effectiveMode === "plddt" && profData.bfactor_mode === "plddt";
  const rows = isPlddt ? profData.residues : profData.residues.map(
    (r) => ({ ...r, bfactor: r.raw_bfactor ?? r.bfactor })
  );
  const xIdx = profileTrack(rows, rows.map((_, i) => i + 1));
  const custom = rows.map((r) => ({ chain: r.chain, seq: r.seq, icode: r.icode, resn: r.resn }));
  const labels = rows.map(
    (r) =>
      `${r.chain}:${r.resn}${r.seq}${r.icode} | SS=${r.ss}<br>${
        isPlddt ? "pLDDT" : "B-fac"
      }=${r.bfactor ?? "N/A"} | SASA=${r.sasa == null ? "N/A" : r.sasa + " Å²"} | RSA=${r.rsa?.toFixed(2) ?? "N/A"}`
  );

  const topTrace: any = {
    type: "scatter",
    mode: "lines+markers",
    name: isPlddt ? "pLDDT (0–100)" : "B-Factor (Å²)",
    x: xIdx,
    y: profileTrack(rows, rows.map((r) => r.bfactor)),
    customdata: profileTrack(rows, custom),
    text: profileTrack(rows, labels),
    connectgaps: false,
    hoverinfo: "text",
    xaxis: "x",
    yaxis: "y",
    line: { width: 1.5, color: isPlddt ? "#38bdf8" : "#c68b59" },
    marker: {
      size: 4,
      color: isPlddt
        ? profileTrack(rows, rows.map((r) =>
            r.bfactor == null ? "transparent" : r.bfactor >= 90
              ? "#0053D6"
              : r.bfactor >= 70
                ? "#65CBF3"
                : r.bfactor >= 50
                  ? "#FFDB13"
                  : "#FF7D45"
          ))
        : "#d9a06c",
    },
  };

  const botTrace: any = {
    type: "scatter",
    mode: "lines",
    fill: "tozeroy",
    fillcolor: "rgba(38, 230, 38, 0.14)",
    name: profSurfaceMode === "rsa" ? "RSA" : "SASA (Å²)",
    x: xIdx,
    y: profileTrack(rows, rows.map((r) => (profSurfaceMode === "rsa" ? r.rsa : r.sasa))),
    customdata: profileTrack(rows, custom),
    text: profileTrack(rows, labels),
    connectgaps: false,
    hoverinfo: "text",
    xaxis: "x2",
    yaxis: "y2",
    line: { width: 1.4, color: "#26e626" },
  };

  const shapes: any[] = [];
  const annotations: any[] = [];

  if (isPlddt) {
    shapes.push(
      { type: "rect", xref: "x", yref: "y", x0: 1, x1: rows.length, y0: 90, y1: 100, fillcolor: "rgba(0,83,214,0.12)", line: { width: 0 }, layer: "below" },
      { type: "rect", xref: "x", yref: "y", x0: 1, x1: rows.length, y0: 70, y1: 90, fillcolor: "rgba(101,203,243,0.09)", line: { width: 0 }, layer: "below" },
      { type: "rect", xref: "x", yref: "y", x0: 1, x1: rows.length, y0: 50, y1: 70, fillcolor: "rgba(255,219,19,0.08)", line: { width: 0 }, layer: "below" },
      { type: "rect", xref: "x", yref: "y", x0: 1, x1: rows.length, y0: 0, y1: 50, fillcolor: "rgba(255,125,69,0.09)", line: { width: 0 }, layer: "below" },
      { type: "line", xref: "x", yref: "y", x0: 1, x1: rows.length, y0: 90, y1: 90, line: { color: "rgba(96,165,250,0.45)", width: 1, dash: "dot" }, layer: "below" },
      { type: "line", xref: "x", yref: "y", x0: 1, x1: rows.length, y0: 70, y1: 70, line: { color: "rgba(101,203,243,0.45)", width: 1, dash: "dot" }, layer: "below" },
      { type: "line", xref: "x", yref: "y", x0: 1, x1: rows.length, y0: 50, y1: 50, line: { color: "rgba(250,204,21,0.45)", width: 1, dash: "dot" }, layer: "below" }
    );
  }
  if (profSurfaceMode === "rsa") {
    shapes.push({
      type: "line",
      xref: "x2",
      yref: "y2",
      x0: 1,
      x1: rows.length,
      y0: 0.2,
      y1: 0.2,
      line: { color: "#facc15", width: 1.2, dash: "dash" },
    });
  }

  // Multi-chain dashed boundary lines + chain header labels
  const chainSpans = deriveChainSpans(profData);
  if (chainSpans.length >= 2) {
    for (let i = 1; i < chainSpans.length; i += 1) {
      const bx = chainSpans[i].start_index - 0.5;
      shapes.push(
        {
          type: "line",
          xref: "x",
          yref: "y domain",
          x0: bx,
          x1: bx,
          y0: 0,
          y1: 1,
          line: { color: "rgba(198, 139, 89, 0.5)", width: 1.1, dash: "dash" },
        },
        {
          type: "line",
          xref: "x2",
          yref: "y2 domain",
          x0: bx,
          x1: bx,
          y0: 0,
          y1: 1,
          line: { color: "rgba(198, 139, 89, 0.5)", width: 1.1, dash: "dash" },
        }
      );
    }
    const compactLabel = chainSpans.length > 6;
    for (const sp of chainSpans) {
      annotations.push({
        x: (sp.start_index + sp.end_index) / 2,
        xref: "x",
        y: 1.0,
        yref: "paper",
        yanchor: "bottom",
        text: compactLabel ? sp.chain : `Chain ${sp.chain}`,
        showarrow: false,
        font: { size: 10, color: "#b0a195" },
      });
    }
  }

  const metricLabel = isPlddt ? "pLDDT (0–100)" : "B-Factor (Å²)";
  const surfLabel = profSurfaceMode === "rsa" ? `RSA (0–${RSA_MAX})` : "SASA (Å²)";

  return {
    traces: [topTrace, botTrace],
    layout: {
      title: {
        text: `${profData.name} Residue Profiles (${metricLabel} & ${profSurfaceMode === "rsa" ? "RSA" : "SASA"})`,
        font: { color: "#f2eae4", size: 13 },
      },
      grid: { rows: 2, columns: 1, pattern: "independent", roworder: "top to bottom" },
      paper_bgcolor: "#120e0c",
      plot_bgcolor: "#0c0908",
      font: { color: "#ece3dc", size: 11 },
      xaxis: {
        showticklabels: false,
        gridcolor: "#29201b",
        linecolor: "#362b24",
        matches: "x2",
        range: [0.5, Math.max(1.5, rows.length + 0.5)],
      },
      yaxis: {
        title: { text: metricLabel },
        domain: [0.56, 1.0],
        range: isPlddt ? [0, 104] : undefined,
        tickvals: isPlddt ? [0, 50, 70, 90, 100] : undefined,
        gridcolor: "#29201b",
        linecolor: "#362b24",
      },
      xaxis2: {
        title: { text: "Polymer Residue Index" },
        gridcolor: "#29201b",
        linecolor: "#362b24",
        range: [0.5, Math.max(1.5, rows.length + 0.5)],
      },
      yaxis2: {
        title: { text: surfLabel },
        range: profSurfaceMode === "rsa" ? [0, RSA_MAX] : undefined,
        domain: [0.0, 0.44],
        gridcolor: "#29201b",
        linecolor: "#362b24",
      },
      shapes,
      annotations,
      showlegend: false,
      margin: { t: chainSpans.length >= 2 ? 56 : 44, r: 18, b: 46, l: 64 },
    },
  };
}

// Keep only one result per tab. An old response is never visible during the
// commit that switches session, revision or contact parameters.
function usePlotResult<T>(key: string) {
  const [entry, setEntry] = useState<{ key: string; data: T } | null>(null);
  useLayoutEffect(() => {
    setEntry(old => old?.key === key ? old : null);
  }, [key]);
  return [entry?.key === key ? entry.data : null, (data: T) => setEntry({ key, data })] as const;
}

type RenderedPlot = { element: HTMLDivElement; figure: PlotlyFigure };
type PlotNode = { current: RenderedPlot | null };

function PlotHost({ figure, node, onClick, onError, onReady }: {
  figure: PlotlyFigure | null;
  node: PlotNode;
  onClick: (ev: any) => void;
  onError: (message: string) => void;
  onReady: () => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const click = useRef(onClick);
  click.current = onClick;
  useLayoutEffect(() => {
    const parent = host.current;
    if (!parent || !figure) return;
    const el = document.createElement("div");
    el.className = "h-full w-full";
    parent.appendChild(el);
    const lifetime = plotLifetime(() => Plotly.purge(el));
    let width = el.clientWidth, height = el.clientHeight;
    let observer: ResizeObserver | undefined;
    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      if (node.current?.element !== el || !plotSizeChanged(w, h, width, height)) return;
      width = w;
      height = h;
      void Plotly.Plots.resize(el).catch(() => {
        // A pending resize may race a tab being hidden. Retry on reveal.
        width = height = 0;
      });
    };
    const initialize = async () => {
      try {
        await Plotly.newPlot(el, figure.traces, figure.layout, { displaylogo: false });
        if (!lifetime.settled()) return;
        (el as any).on("plotly_click", (ev: any) => click.current(ev));
        node.current = { element: el, figure };
        observer = new ResizeObserver(resize);
        observer.observe(parent);
        resize();
        onReady();
      } catch (err) {
        if (lifetime.settled()) onError(err instanceof Error ? err.message : "Plot rendering failed");
      }
    };
    void initialize();
    return () => {
      observer?.disconnect();
      node.current = null;
      lifetime.dispose();
      el.remove();
    };
  }, [figure, node, onError, onReady]);
  return <div ref={host} className="h-full w-full" />;
}

export default function PlotsModal({
  open,
  standalone = false,
  activeTab,
  cmCutoff,
  onCutoffChange,
  sessionId,
  sessionName,
  sessionVersion,
  pendingSync,
  restoreEpoch,
  editable,
  availableSessions,
  onSelectSession,
  onChangeTab,
  onClose,
  onFocusResidue,
  onShowContactPair,
}: PlotsModalProps) {
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const requests = useRef(new PlotRequests());
  const [chainOptions, setChainOptions] = useState<string[]>([]);
  const [exportingAll, setExportingAll] = useState(false);
  const [errMsg, setErrMsg] = useState("");
  const [exportMsg, setExportMsg] = useState("");

  const theme = useTheme();
  const [, onReady] = useReducer((v: number) => v + 1, 0);
  const [ramaClass, setRamaClass] = useState<RamaClassFilter>("All");
  const [ramaAllContour, setRamaAllContour] = useState<RamaAllContourMode>("union");
  const [ramaViewMode, setRamaViewMode] = useState<"2d" | "3d">("2d");
  const [outliersOnly, setOutliersOnly] = useState(false);
  const [show3dBaseContours, setShow3dBaseContours] = useState(true);


  const [cmMode, setCmMode] = useState<"binary" | "distance">("distance");
  const [cmAtom, setCmAtom] = useState<"CA" | "CB">("CA");
  const [cmChainA, setCmChainA] = useState<string>("");
  const [cmChainB, setCmChainB] = useState<string>("");

  const keys = plotCacheKeys(sessionId, sessionVersion, restoreEpoch ?? 0, refresh,
    cmAtom, cmChainA, cmChainB, cmCutoff);
  const enabled = open && editable && !!sessionId;
  const [ramaData, setRamaData] = usePlotResult<RamachandranResponse>(enabled ? keys.structure : "");
  const [cmData, setCmData] = usePlotResult<ContactMapResponse>(enabled ? keys.contacts : "");
  const [profData, setProfData] = usePlotResult<ResidueProfilesResponse>(enabled ? keys.structure : "");
  const cached = activeTab === "ramachandran" ? ramaData : activeTab === "contact_map" ? cmData : profData;
  const [profMetricOverride, setProfMetricOverride] = useState<"auto" | "bfactor" | "plddt">("auto");
  const [profSurfaceMode, setProfSurfaceMode] = useState<"rsa" | "sasa">("rsa");

  const ramaDivRef = useRef<RenderedPlot | null>(null);
  const cmDivRef = useRef<RenderedPlot | null>(null);
  const profDivRef = useRef<RenderedPlot | null>(null);

  const activeNode = activeTab === "ramachandran" ? ramaDivRef
    : activeTab === "contact_map" ? cmDivRef : profDivRef;

  // Reset per-structure filters & metric override when switching structures
  useLayoutEffect(() => {
    setCmChainA("");
    setCmChainB("");
    setChainOptions([]);
    setProfMetricOverride("auto");

    setErrMsg("");
    setExportMsg("");
  }, [sessionId]);

  // Recompute under one generation for this exact revision and parameter set.
  // A cleanup also invalidates any pending save dialog or offscreen bundle.
  useLayoutEffect(() => {
    if (!open || !sessionId || !editable) return;
    const gate = requests.current;
    const current = gate.begin(sessionId);
    setErrMsg("");
    setExportMsg("");
    if (cached) {
      setLoading(false);
      return () => gate.invalidate();
    }
    setLoading(true);
    const load = async () => {
      try {
        await pendingSync;
        if (!current()) return;
        if (activeTab === "ramachandran") {
          const res = await fetchRamachandran(sessionId);
          if (current(res)) setRamaData(res);
        } else if (activeTab === "contact_map") {
          const res = await fetchContactMap(sessionId, {
            cutoff: Math.max(cmCutoff, 15), atom: cmAtom, chainA: cmChainA, chainB: cmChainB,
          });
          if (current(res)) {
            setChainOptions(res.chains);
            setCmData(res);
          }
        } else {
          const res = await fetchResidueProfiles(sessionId);
          if (current(res)) setProfData(res);
        }
      } catch (err) {
        if (current()) setErrMsg(err instanceof Error ? err.message : "Failed to compute structural analysis");
      } finally {
        if (current()) setLoading(false);
      }
    };
    // Coalesce slider events instead of queueing a matrix calculation per tick.
    const timer = window.setTimeout(load, activeTab === "contact_map" ? 120 : 0);
    return () => {
      gate.invalidate();
      window.clearTimeout(timer);
    };
  }, [open, sessionId, editable, activeTab, cmAtom, cmChainA, cmChainB, cmCutoff,
      sessionVersion, pendingSync, restoreEpoch, refresh, cached]);

  // Keep mounted charts for the active revision. Changing tabs does not
  // rebuild traces, rebind listeners, reset the camera or force a relayout.
  const ramaStats = useMemo(() => ramaSelection(ramaData?.points ?? [], ramaClass), [ramaData, ramaClass]);
  const thresholds = ramaClass === "All" ? null : ramaData?.contour_thresholds[ramaClass];
  const ramaUnionContour = useMemo(
    () => (ramaData ? buildRamaUnionContour(ramaData.contours, ramaData.contour_thresholds) : null),
    [ramaData]
  );
  const ramaFigure = useMemo(
    () =>
      !ramaData
        ? null
        : ramaViewMode === "3d"
          ? buildRamachandran3DFigure(ramaData, ramaClass, show3dBaseContours, theme)
          : buildRamachandran2DFigure(ramaData, ramaClass, outliersOnly, ramaAllContour, ramaUnionContour, theme),
    [ramaData, ramaClass, ramaViewMode, outliersOnly, ramaAllContour, ramaUnionContour, show3dBaseContours, theme]
  );
  const handleRamaClick = (ev: any) => {
    const pt = ev?.points?.[0];
    if (!pt) return;
    const cd = pt.customdata;
    if (cd && cd.chain !== undefined && cd.seq !== undefined) {
      onFocusResidue(
        { chain: String(cd.chain), seq: Number(cd.seq), icode: String(cd.icode || "") },
        `Ramachandran: ${cd.chain}:${cd.resn}${cd.seq}${cd.icode || ""}`
      );
      return;
    }
    // Use the same bin edges as the backend histogram.
    if (ramaViewMode === "3d" && ramaData && typeof pt.x === "number" && typeof pt.y === "number") {
      const phiC = Number(pt.x);
      const psiC = Number(pt.y);
      const hit = ramaStats.rows.find(
        (p) => ramaBinCenter(p.phi) === phiC && ramaBinCenter(p.psi) === psiC
      );
      if (hit) {
        onFocusResidue(
          { chain: hit.chain, seq: hit.seq, icode: hit.icode },
          `Ramachandran 3D bin (${phiC}°, ${psiC}°): ${hit.chain}:${hit.resn}${hit.seq}${hit.icode}`
        );
      }
    }
  };

  const cmStats = useMemo(() => {
    if (!cmData) return { contactCount: 0, nx: 0, ny: 0 };
    return {
      contactCount: computeContactCount(cmData, cmCutoff),
      nx: cmData.residues_x.length,
      ny: cmData.residues_y.length,
    };
  }, [cmData, cmCutoff]);

  const cmFigure = useMemo(() => cmData &&
    buildContactMapFigure(cmData, cmMode, cmCutoff, cmAtom, cmStats.contactCount),
    [cmData, cmMode, cmCutoff, cmAtom, cmStats.contactCount]);
  const handleContactClick = (ev: any) => {
    const pt = ev?.points?.[0];
    const latest = cmData;
    if (!pt || !latest) return;
    const xi = Math.round(Number(pt.x));
    const yi = Math.round(Number(pt.y));
    const rx = latest.residues_x[xi];
    const ry = latest.residues_y[yi];
    if (!rx || !ry) return;
    const d =
      !latest.sparse && latest.matrix && latest.matrix[yi]
        ? latest.matrix[yi][xi]
        : typeof pt.customdata === "number"
          ? pt.customdata
          : undefined;
    onShowContactPair(
      { chain: rx.chain, seq: rx.seq, icode: rx.icode },
      { chain: ry.chain, seq: ry.seq, icode: ry.icode },
      cmAtom,
      d
    );
  };

  const profFigure = useMemo(() => profData && hasProfileRows(profData)
    ? buildResidueProfilesFigure(profData, profMetricOverride, profSurfaceMode) : null,
    [profData, profMetricOverride, profSurfaceMode]);
  const handleProfileClick = (ev: any) => {
    const pt = ev?.points?.[0];
    const cd = pt?.customdata;
    const latest = profData;
    if (cd && cd.chain !== undefined && cd.seq !== undefined && latest) {
      onFocusResidue(
        { chain: String(cd.chain), seq: Number(cd.seq), icode: String(cd.icode || "") },
        `Profile: ${cd.chain}:${cd.resn}${cd.seq}`
      );
    }
  };

  const activeFigure = activeTab === "profiles" ? profFigure : activeTab === "contact_map" ? cmFigure : ramaFigure;
  const exportEnabled = canExportPlot(loading, exportingAll, editable && activeNode.current?.figure === activeFigure);

  const handleExport = async (kind: "png" | "svg" | "csv") => {
    if (!exportEnabled) return;
    const current = requests.current.begin(sessionId);
    const activePlotEl = activeNode.current?.element;
    setExportMsg("");
    try {
      const suffix =
        activeTab === "ramachandran" ? `ramachandran_${ramaViewMode}` : activeTab;
      const base = `${sessionName || "structure"}_${suffix}`;
      if (kind === "csv") {
        let csvLines: string[] = [];
        if (activeTab === "ramachandran" && ramaData) {
          csvLines = ["chain,seq,icode,resn,phi,psi,type,region,omega,altloc,score"];
          for (const p of ramaViewMode === "2d" && outliersOnly ? ramaStats.outliers : ramaStats.rows) {
            csvLines.push(
              `${p.chain},${p.seq},${p.icode},${p.resn},${p.phi},${p.psi},${p.type},${p.region},${p.omega ?? ""},${p.altloc},${p.score}`
            );
          }
        } else if (activeTab === "contact_map" && cmData) {
          csvLines = ["chain_1,seq_1,resn_1,chain_2,seq_2,resn_2,atom,distance_A"];
          if (!cmData.sparse && cmData.matrix) {
            for (let yi = 0; yi < cmData.residues_y.length; yi += 1) {
              const startX = cmData.symmetric ? yi + 1 : 0;
              for (let xi = startX; xi < cmData.residues_x.length; xi += 1) {
                const d = cmData.matrix[yi][xi];
                if (isContact(d, cmCutoff)) {
                  const r1 = cmData.residues_x[xi];
                  const r2 = cmData.residues_y[yi];
                  csvLines.push(
                    `${r1.chain},${r1.seq},${r1.resn},${r2.chain},${r2.seq},${r2.resn},${cmAtom},${d}`
                  );
                }
              }
            }
          } else if (cmData.contacts) {
            for (const [xi, yi, d] of cmData.contacts) {
              if (isContact(d, cmCutoff)) {
                const r1 = cmData.residues_x[xi];
                const r2 = cmData.residues_y[yi];
                csvLines.push(
                  `${r1.chain},${r1.seq},${r1.resn},${r2.chain},${r2.seq},${r2.resn},${cmAtom},${d}`
                );
              }
            }
          }
        } else if (activeTab === "profiles" && profData) {
          const confidence = profData.bfactor_mode === "plddt" && profMetricOverride !== "bfactor";
          csvLines = residueProfileCsv(profData, confidence);
        } else {
          return;
        }
        const csvUrl = "data:text/csv;charset=utf-8," + encodeURIComponent(csvLines.join("\n") + "\n");
        const chosen = await nativeSaveFile(`${base}.csv`, ["CSV Table (*.csv)"]);
        if (!current()) return;
        if (chosen === undefined) {
          triggerDataUrlDownload(csvUrl, `${base}.csv`);
          setExportMsg(`Downloaded ${base}.csv`);
        } else if (chosen) {
          await exportChartToPath(csvUrl, chosen);
          if (current()) setExportMsg(`Saved ${chosen}`);
        }
        return;
      }

      if (!activePlotEl) return;
      const dataUrl: string = await Plotly.toImage(activePlotEl, {
        format: kind,
        width: 1200,
        height: 820,
        scale: kind === "png" ? 3 : 1,
      });
      if (!current()) return;
      const defaultFile = `${base}.${kind}`;
      const filters = kind === "png" ? ["PNG Image (*.png)"] : ["SVG Vector (*.svg)"];
      const chosen = await nativeSaveFile(defaultFile, filters);
      if (!current()) return;
      if (chosen === undefined) {
        triggerDataUrlDownload(dataUrl, defaultFile);
        setExportMsg(`Downloaded ${defaultFile}`);
      } else if (chosen) {
        await exportChartToPath(dataUrl, chosen);
        if (current()) setExportMsg(`Saved ${chosen}`);
      }
    } catch (err) {
      if (current()) setExportMsg(err instanceof Error ? err.message : "Export failed");
    }
  };

  const handleExportAllPngs = async () => {
    if (!exportEnabled) return;
    const current = requests.current.begin(sessionId);
    setExportMsg("");
    setErrMsg("");
    setExportingAll(true);
    let offDiv: HTMLDivElement | null = null;
    try {
      const chosenFolder = isNativeDesktop() ? await nativeOpenFolder() : undefined;
      if (!current() || (isNativeDesktop() && !chosenFolder)) return;
      // Never mix cached tabs across revisions.
      const [rama, cm, prof] = await Promise.all([
        fetchRamachandran(sessionId),
        fetchContactMap(sessionId, {
          cutoff: Math.max(cmCutoff, 15), atom: cmAtom, chainA: cmChainA, chainB: cmChainB,
        }),
        fetchResidueProfiles(sessionId),
      ]);
      if (!current(rama, cm, prof)) return;

      const safeBase = (sessionName || "structure").replace(/[^A-Za-z0-9_.-]+/g, "_") || "structure";
      const cmCount = computeContactCount(cm, cmCutoff);

      const exportUnion = buildRamaUnionContour(rama.contours, rama.contour_thresholds);
      const specs: Array<{ filename: string; figure: PlotlyFigure }> = [
        {
          filename: `${safeBase}_ramachandran_2d.png`,
          figure: buildRamachandran2DFigure(rama, ramaClass, outliersOnly, ramaAllContour, exportUnion, theme),
        },
        {
          filename: `${safeBase}_ramachandran_3d.png`,
          figure: buildRamachandran3DFigure(rama, ramaClass, show3dBaseContours, theme),
        },
        {
          filename: `${safeBase}_contact_map.png`,
          figure: buildContactMapFigure(cm, cmMode, cmCutoff, cmAtom, cmCount),
        },
        {
          filename: `${safeBase}_profiles.png`,
          figure: buildResidueProfilesFigure(prof, profMetricOverride, profSurfaceMode),
        },
      ];

      offDiv = document.createElement("div");
      offDiv.style.position = "fixed";
      offDiv.style.left = "0";
      offDiv.style.top = "0";
      offDiv.style.width = "1200px";
      offDiv.style.height = "820px";
      offDiv.style.opacity = "0";
      offDiv.style.pointerEvents = "none";
      offDiv.style.zIndex = "-9999";
      document.body.appendChild(offDiv);

      const items: Array<{ filename: string; data_url: string }> = [];
      for (const spec of specs) {
        await Plotly.newPlot(
          offDiv,
          spec.figure.traces,
          { ...spec.figure.layout, width: 1200, height: 820 },
          { displayModeBar: false }
        );
        const pngUrl: string = await Plotly.toImage(offDiv, {
          format: "png",
          width: 1200,
          height: 820,
          scale: 3,
        });
        Plotly.purge(offDiv);
        if (!current()) return;
        items.push({ filename: spec.filename, data_url: pngUrl });
      }

      if (chosenFolder) {
        const res = await exportChartsBundleToDir(items, chosenFolder);
        if (current()) setExportMsg(`Saved ${res.files.length} PNGs (3×) to ${res.output_dir}`);
      } else {
        const zipName = `${safeBase}_plots.zip`;
        const zipBlob = await exportChartsBundleZipBlob(items, zipName);
        if (!current()) return;
        triggerBlobDownload(zipBlob, zipName);
        setExportMsg(`Downloaded ${zipName} (4 high-res 3× PNGs)`);
      }
    } catch (err) {
      if (current()) setErrMsg(err instanceof Error ? err.message : "Batch PNG export failed");
    } finally {
      if (offDiv) {
        try {
          Plotly.purge(offDiv);
        } catch {
          // ignore
        }
        offDiv.remove();
      }
      setExportingAll(false);
    }
  };

  if (!open) return null;

  const panelBody = (
    <div
      data-testid="plots-modal"
      className={
        standalone
          ? "flex h-screen w-screen flex-col bg-panel text-ink"
          : `fixed z-50 flex flex-col rounded-lg border border-line bg-panel text-ink shadow-lg shadow-black/40 ${
              expanded ? "inset-0" : "inset-4"
            }`
      }
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-line bg-canvas px-4 py-2">
        <div className="flex items-center gap-3 min-w-0">
          <span className="text-xs font-medium text-copper">
            Fovea Plots
          </span>
          {availableSessions && availableSessions.length > 0 && onSelectSession ? (
            <select
              data-testid="plots-session-select"
              value={sessionId}
              onChange={(e) => onSelectSession(e.target.value)}
              className="rounded border border-line bg-raised px-2 py-0.5 font-mono text-xs text-ink focus:border-copper focus:outline-none"
            >
              {availableSessions.map((s) => (
                <option key={s.session_id} value={s.session_id}>
                  {s.name} ({s.chain_count} ch, {s.residue_count} res)
                </option>
              ))}
            </select>
          ) : (
            <span className="truncate font-mono text-xs text-ink">
              {sessionName || "No Object"}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setRefresh(v => v + 1)}
            title="Recompute plot"
            className="rounded border border-line bg-raised p-1.5 text-ink-2 hover:border-copper hover:text-ink"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
          {!standalone && (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              title={expanded ? "Restore modal size" : "Fill viewport"}
              className="rounded border border-line bg-raised p-1.5 text-ink-2 hover:border-copper hover:text-ink"
            >
              {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            title={standalone ? "Close Plots Window" : "Close Plots"}
            className="rounded border border-line bg-raised p-1.5 text-ink-2 hover:border-danger-line hover:bg-danger-wash hover:text-ink"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Tabs & Export Row */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-panel px-4 py-1.5 text-[11px]">
        <div className="flex items-center gap-1">
          {(
            [
              ["ramachandran", "Ramachandran"],
              ["contact_map", "Contact Map"],
              ["profiles", "Residue Profiles"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              data-testid={`plot-tab-${id}`}
              onClick={() => onChangeTab(id)}
              className={`border px-3 py-1 font-medium transition ${
                activeTab === id
                  ? "border-copper bg-copper-lo text-ink"
                  : "border-line bg-raised text-ink-2 hover:bg-lift hover:text-ink"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            data-testid="export-all-pngs-btn"
            disabled={!exportEnabled}
            onClick={() => void handleExportAllPngs()}
            title="Export Ramachandran 2D, Ramachandran 3D, Contact Map, and Residue Profiles (3× PNG)"
            className="flex items-center gap-1.5 border border-copper/60 bg-copper/[0.18] px-2.5 py-1 text-[10px] font-medium text-ink hover:bg-copper-lo disabled:opacity-40"
          >
            <Images className="h-3.5 w-3.5 text-copper-hi" />
            {exportingAll ? "Exporting 4 PNGs…" : "Export All PNGs"}
          </button>
          <button
            type="button"
            disabled={!exportEnabled}
            onClick={() => void handleExport("png")}
            className="flex items-center gap-1 rounded border border-line bg-raised px-2 py-1 text-[10px] text-ink hover:border-copper disabled:opacity-40"
          >
            <FileImage className="h-3 w-3 text-copper" /> PNG (3×)
          </button>
          <button
            type="button"
            disabled={!exportEnabled}
            onClick={() => void handleExport("svg")}
            className="flex items-center gap-1 rounded border border-line bg-raised px-2 py-1 text-[10px] text-ink hover:border-copper disabled:opacity-40"
          >
            <Download className="h-3 w-3 text-copper-hi" /> SVG
          </button>
          <button
            type="button"
            disabled={!exportEnabled}
            onClick={() => void handleExport("csv")}
            className="flex items-center gap-1 rounded border border-line bg-raised px-2 py-1 text-[10px] text-ink hover:border-copper disabled:opacity-40"
          >
            <FileSpreadsheet className="h-3 w-3 text-ink-3" /> CSV
          </button>
        </div>
      </div>

      {!editable ? (
        <div className="flex flex-1 items-center justify-center p-6 text-center text-xs text-ink-2">
          Load an editable PDB or mmCIF protein structure to compute Ramachandran, Contact Map, and Residue Profiles.
        </div>
      ) : (
        <div className="flex flex-1 min-h-0 flex-col p-3 gap-2.5 overflow-hidden">
          {errMsg && (
            <div className="shrink-0 border border-danger-line/60 bg-danger-wash px-3 py-1.5 text-xs text-ink">
              {errMsg}
            </div>
          )}
          {exportMsg && (
            <div className="shrink-0 border border-ok/30 bg-ok/10 px-3 py-1.5 text-xs text-ok">
              {exportMsg}
            </div>
          )}

          {/* RAMACHANDRAN */}
          <div className={activeTab === "ramachandran" ? "contents" : "hidden"}>
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 text-[11px]">
                <div className="flex flex-wrap items-center gap-1.5">
                  <div className="flex rounded border border-line bg-canvas">
                    <button
                      type="button"
                      data-testid="rama-view-2d"
                      onClick={() => setRamaViewMode("2d")}
                      className={`px-2.5 py-0.5 font-medium ${
                        ramaViewMode === "2d"
                          ? "bg-copper-lo text-ink"
                          : "bg-raised text-ink-2 hover:text-ink"
                      }`}
                    >
                      2D Scatter
                    </button>
                    <button
                      type="button"
                      data-testid="rama-view-3d"
                      onClick={() => setRamaViewMode("3d")}
                      className={`flex items-center gap-1 px-2.5 py-0.5 font-medium ${
                        ramaViewMode === "3d"
                          ? "bg-copper-lo text-ink"
                          : "bg-raised text-ink-2 hover:text-ink"
                      }`}
                    >
                      <Box className="h-3 w-3" /> 3D Histogram
                    </button>
                  </div>

                  <span className="mx-0.5 h-4 w-px bg-line" />

                  {(["All", ...RAMA_CLASSES] as const).map((cls) => (
                    <button
                      key={cls}
                      type="button"
                      onClick={() => setRamaClass(cls)}
                      className={`border px-2 py-0.5 ${
                        ramaClass === cls
                          ? "border-copper bg-copper/[0.18] text-ink"
                          : "border-line bg-raised text-ink-2 hover:text-ink"
                      }`}
                    >
                      {cls}
                    </button>
                  ))}

                  {ramaViewMode === "2d" && ramaClass === "All" && (
                    <div
                      className="ml-1 flex rounded border border-line bg-canvas text-[10px]"
                      title="Background contour for All view (each residue is still classified by its own class)"
                    >
                      {(
                        [
                          ["union", "Union"],
                          ["general", "General"],
                        ] as const
                      ).map(([mode, label]) => (
                        <button
                          key={mode}
                          type="button"
                          onClick={() => setRamaAllContour(mode)}
                          className={`px-1.5 py-0.5 font-medium ${
                            ramaAllContour === mode
                              ? "bg-copper-lo text-ink"
                              : "bg-raised text-ink-2 hover:text-ink"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  )}

                  {ramaViewMode === "2d" ? (
                    <label className="ml-2 flex items-center gap-1 text-ink-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={outliersOnly}
                        onChange={(e) => setOutliersOnly(e.target.checked)}
                        className="accent-copper"
                      />
                      Outliers only
                    </label>
                  ) : (
                    <label className="ml-2 flex items-center gap-1 text-ink-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={show3dBaseContours}
                        onChange={(e) => setShow3dBaseContours(e.target.checked)}
                        className="accent-copper"
                      />
                Project count contours
                    </label>
                  )}
                </div>

                {ramaData && (
                  <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                    <span>{ramaClass} · n={ramaStats.rows.length}</span>
                    <span className="text-emerald-400">Favored {ramaStats.favoredPct}</span>
                    <span className="text-copper-hi">Allowed {ramaStats.allowedPct}</span>
                    <span className="text-danger">
                      Outliers {ramaStats.outliers.length} ({ramaStats.outlierPct})
                    </span>
                  </div>
                )}
              </div>

              <p className="text-[10px] text-ink-2">
                Top8000 · {ramaViewMode === "3d"
                  ? "Observed counts in 10°×10° bins"
                  : thresholds
                    ? `Allowed ≥ ${thresholds.allowed} · Favored ≥ ${thresholds.favored}`
                    : ramaAllContour === "union"
                  ? "Sampled contour union of all 6 classes. Each residue is scored by its own class."
                      : "General baseline contour (Allowed ≥ 0.0005 · Favored ≥ 0.02; each residue is scored by its own class)"}
                {ramaData && ramaData.skipped_count > 0 && (
                  <span title={Object.entries(ramaData.skip_reasons).map(([k, n]) => `${k}: ${n}`).join("\n")}>
                    {" · Skipped across all classes: "}{ramaData.skipped_count}
                  </span>
                )}
              </p>
              <div className="relative flex-1 min-h-[380px] w-full rounded border border-line bg-well p-1">
                <PlotHost node={ramaDivRef} figure={ramaFigure} onClick={handleRamaClick}
                  onReady={onReady} onError={setErrMsg} />
              </div>

              {ramaStats.outliers.length > 0 && (
                <div className="shrink-0 rounded border border-line bg-well p-2 text-[11px]">
                  <div className="mb-1 text-[10px] font-medium text-copper-hi">
                    Outlier residues (click to highlight and zoom in 3D)
                  </div>
                  <div className="flex flex-wrap gap-1 max-h-20 overflow-y-auto">
                    {ramaStats.outliers.map((o, idx) => (
                      <button
                        key={`${o.chain}-${o.seq}-${o.icode}-${o.altloc}-${idx}`}
                        type="button"
                        onClick={() =>
                          onFocusResidue(
                            { chain: o.chain, seq: o.seq, icode: o.icode },
                            `Outlier: ${o.chain}:${o.resn}${o.seq}${o.icode}`
                          )
                        }
                        className="border border-danger-line/50 bg-danger-wash/70 px-1.5 py-0.5 font-mono text-[10px] text-ink hover:bg-danger-fill"
                      >
                        {o.chain}:{o.resn}
                        {o.seq}{o.icode}{o.altloc ? "@" + o.altloc : ""} ({o.phi.toFixed(0)}°, {o.psi.toFixed(0)}°)
                      </button>
                    ))}
                  </div>
                </div>
              )}
          </div>

          {/* CONTACT MAP */}
          <div className={activeTab === "contact_map" ? "contents" : "hidden"}>
              <div className="flex shrink-0 flex-wrap items-center gap-2.5 rounded border border-line bg-well px-2.5 py-2 text-[11px]">
                <div className="flex border border-line">
                  <button
                    type="button"
                    onClick={() => setCmMode("distance")}
                    className={`px-2 py-0.5 ${
                      cmMode === "distance" ? "bg-copper-lo text-ink" : "bg-raised text-ink-2"
                    }`}
                  >
                    Distance Matrix
                  </button>
                  <button
                    type="button"
                    onClick={() => setCmMode("binary")}
                    className={`px-2 py-0.5 ${
                      cmMode === "binary" ? "bg-copper-lo text-ink" : "bg-raised text-ink-2"
                    }`}
                  >
                    Binary Contacts
                  </button>
                </div>

                <label className="flex items-center gap-1.5 text-ink-2">
                  Cutoff:
                  <input
                    type="range"
                    min={CONTACT_CUTOFF.min}
                    max={CONTACT_CUTOFF.max}
                    step={0.5}
                    value={cmCutoff}
                    onChange={(e) => onCutoffChange(Number(e.target.value))}
                    className="w-24 accent-copper"
                  />
                  <span className="font-mono text-copper-hi">{cmCutoff.toFixed(1)} Å</span>
                </label>

                <div className="flex border border-line">
                  {(["CA", "CB"] as const).map((a) => (
                    <button
                      key={a}
                      type="button"
                      onClick={() => setCmAtom(a)}
                      className={`px-2 py-0.5 font-mono ${
                        cmAtom === a ? "bg-copper-lo text-ink" : "bg-raised text-ink-2"
                      }`}
                    >
                      {a === "CA" ? "Cα" : "Cβ"}
                    </button>
                  ))}
                </div>

                <div className="flex items-center gap-1">
                  <span className="text-ink-2">Chains:</span>
                  <select
                    value={cmChainA}
                    onChange={(e) => setCmChainA(e.target.value)}
                    className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink"
                  >
                    <option value="">All</option>
                    {chainOptions.map((c) => (
                      <option key={`a-${c}`} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                  <span className="text-ink-3">vs</span>
                  <select
                    value={cmChainB}
                    onChange={(e) => setCmChainB(e.target.value)}
                    className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink"
                  >
                    <option value="">Same/All</option>
                    {chainOptions.map((c) => (
                      <option key={`b-${c}`} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="relative flex-1 min-h-[420px] w-full rounded border border-line bg-well p-1">
                <PlotHost node={cmDivRef} figure={cmFigure} onClick={handleContactClick}
                  onReady={onReady} onError={setErrMsg} />
              </div>
              <div className="shrink-0 text-[10px] text-ink-2">
                Click any contact pixel (i, j) to highlight both residues and draw their Å distance line in 3D.
                {cmData?.sparse && " (Sparse mode active for >1,200 residues.)"}
              </div>
          </div>

          {/* RESIDUE PROFILES */}
          <div className={activeTab === "profiles" ? "contents" : "hidden"}>
              {profData && (
                <div className="shrink-0 space-y-2 rounded border border-line bg-well px-2.5 py-2 text-[11px]">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className="text-ink-2">Per-Residue:</span>
                      {(["auto", "bfactor", "plddt"] as const).map((m) => (
                        <button
                          key={m}
                          type="button"
                          disabled={m === "plddt" && profData.bfactor_mode !== "plddt"}
                          title={
                            m === "plddt" && profData.bfactor_mode !== "plddt"
                              ? "No verified pLDDT metadata in this structure; showing raw B-factor."
                              : undefined
                          }
                          onClick={() => setProfMetricOverride(m)}
                          className={`border px-2 py-0.5 text-[10px] ${
                            profMetricOverride === m
                              ? "border-copper bg-copper-lo text-ink"
                              : "border-line bg-raised text-ink-2"
                          }`}
                        >
                          {m === "auto"
                            ? `Auto (${profData.bfactor_mode === "plddt" ? "pLDDT" : "B-Factor"})`
                            : m === "plddt"
                              ? "pLDDT"
                              : "B-Factor"}
                        </button>
                      ))}
                    </div>

                    <div className="flex items-center gap-1.5">
                      <span className="text-ink-2">Solvent:</span>
                      {(["rsa", "sasa"] as const).map((s) => (
                        <button
                          key={s}
                          type="button"
                          onClick={() => setProfSurfaceMode(s)}
                          className={`border px-2 py-0.5 text-[10px] uppercase ${
                            profSurfaceMode === s
                              ? "border-copper bg-copper/[0.18] text-ink"
                              : "border-line bg-raised text-ink-2"
                          }`}
                        >
                          {s}
                        </button>
                      ))}
                      <span className="ml-1 font-mono text-[10px] text-ink-2">
                        Buried {profData.buried_count} / Exposed {profData.exposed_count}
                      </span>
                    </div>
                  </div>

                  {/* Secondary structure composition */}
                  <div className="space-y-1">
                    <div
                      className={`text-[10px] ${secondaryStructureNeedsAttention(profData.ss_method) ? "text-warn" : "text-ink-2"}`}
                      title={secondaryStructureMethodNote(profData.ss_method)}
                    >
                      {secondaryStructureMethodLabel(profData.ss_method)}
                      {profData.ss_method?.model_id && ` · Model ${profData.ss_method.model_id}`}
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-[10px]">
                      {SECONDARY_STRUCTURE_LABELS.map(([code, label]) => (
                        <span key={code} className="flex items-center gap-1 font-mono text-ink-2">
                          <span
                            className="inline-block h-2.5 w-2.5 border border-white/20"
                            style={{ backgroundColor: VMD_SS_COLORS[code] }}
                          />
                          {label} {profData.ss_summary.pct[code] ?? 0}%
                        </span>
                      ))}
                    </div>
                    <div className="flex h-2.5 w-full overflow-hidden border border-line">
                      {SECONDARY_STRUCTURE_LABELS.map(([code, label]) => {
                        const pct = profData.ss_summary.pct[code] ?? 0;
                        if (pct <= 0) return null;
                        return (
                          <div
                            key={code}
                            title={`${label} ${pct}%`}
                            style={{
                              width: `${pct}%`,
                              backgroundColor: VMD_SS_COLORS[code],
                            }}
                          />
                        );
                      })}
                    </div>
                  </div>
                </div>
              )}

              <div className="relative flex-1 min-h-[400px] w-full rounded border border-line bg-well p-1">
                <PlotHost node={profDivRef} figure={profFigure} onClick={handleProfileClick}
                  onReady={onReady} onError={setErrMsg} />
                {profData && !hasProfileRows(profData) && (
                  <div role="status" className="absolute inset-0 grid place-items-center text-xs text-ink-2">
                    No residue profile data for this structure.
                  </div>
                )}
              </div>
          </div>
        </div>
      )}
    </div>
  );

  if (standalone) {
    return panelBody;
  }

  return <div className="fixed inset-0 z-50 bg-black/75">{panelBody}</div>;
}
