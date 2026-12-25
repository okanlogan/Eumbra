import { atomOpacityStyle, layerOwner, patchAtomStyle, styleChanges } from "../../lib/viewerStyle";
import { cartoonSelection, modelParseOptions, prepareCartoonBackbone, redundantConformers } from "../../lib/cartoonContinuity";
import { cartoonSecondaryStructure, secondaryStructureLookup } from "../../lib/secondaryStructure";
import {
  COULOMB_NEUTRAL_COLOR,
  computeCoulombPotentials,
  coulombColor,
  parsePqrAtoms,
  type CoulombResult,
} from "../../lib/coulomb";
import { isThemeBackdrop } from "../../lib/viewerBackground";
import { memo, forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as $3Dmol from "3dmol";
import {
  computeCameraFitView,
  computeFlickSpinVelocity,
  computeGeometricCenter,
  computeOrientQuaternion,
  computeWheelZoomFactor,
  easeOutCubic,
  interpolateView,
  projectOrientationAxes,
  stepDampedSpin,
  type Quat4,
  type QuatSample,
  type View8,
} from "../../lib/cameraMath";
import { findViewerGlContext, readGpuInfo, type GpuDiagnosticInfo } from "../../lib/gpuInfo";
import { atomLabel, isTentative, type InteractionLine } from "../../lib/interactions";
import {
  cameraMotionAngle,
  matchMorphAtoms,
  nextTourLeg,
  smoothstep,
  type CameraMotion,
} from "../../lib/movie";
import { applyMorphFrame, buildMorphPlan, type MorphPlan } from "../../lib/morph";
import {
  measurementLabel,
  measurementObjectIds,
  type DistanceMeasurement,
  type PickedMeasurePoint,
} from "../../lib/measurements";
import {
  clampMenuPosition,
  isRenderInertSele,
  SELE_CA_DOT_RADIUS,
  seleDotColorFor,
  SELE_DOT_RADIUS,
  SELE_NAMED_DOT_COLOR,
  selectionsRenderEquivalent,
  selectionTextReferencesSele,
} from "../../lib/pickHighlight";
import {
  makePymolChainColorFunc,
  makePymolElementColorFunc,
  makePymolRainbowColorFunc,
  makeVmdSsColorFunc,
  pymolSsColorFunc,
} from "../../lib/pymolColors";
import {
  extractResidueKeysFromAtoms,
  extractSaveResidueFiltersFromAtoms,
  occludedChainsFor,
  parseSelectionExpr,
  residuesToSpec,
  type SelectionContext,
} from "../../lib/selection";
import type {
  AtomRef,
  EditorChain,
  InteractionPair,
  MouseMode,
  NamedSelection,
  ResidueKey,
  VisualPreset,
  WorkbenchObject,
  WorkbenchRepLayer,
} from "../../types/api";

export type { DistanceMeasurement } from "../../lib/measurements";
export type { GpuDiagnosticInfo } from "../../lib/gpuInfo";
export { classifyGpuRenderer } from "../../lib/gpuInfo";

export interface MorphInfo {
  matched: number;
  firstTotal: number;
  secondTotal: number;
  traceRmsd: number;
  /** Domains and ligands that move as rigid units. */
  bodies: number;
}

export interface WorkbenchViewerHandle {
  previewLayer: (sid: string, layer: WorkbenchRepLayer) => void;
  zoomTo: (spec?: Record<string, any>, sessionId?: string) => void;
  center: (spec?: Record<string, any>, sessionId?: string) => void;
  orient: (sessionId?: string, spec?: Record<string, any>) => void;
  resetView: () => void;
  turn: (axis: "x" | "y" | "z", degrees: number) => void;
  move: (axis: "x" | "y" | "z", amount: number) => void;
  /** Start continuous rock/roll, or stop it when the same motion is running. Returns whether it runs. */
  toggleMotion: (motion: CameraMotion) => boolean;
  stopMotion: () => boolean;
  /** Fly through camera views with the standard camera animation until done or interrupted. */
  playCameraTour: (views: number[][], legMs: number, loop: boolean) => void;
  stopCameraTour: () => boolean;
  /** Draw a transient overlay model that morphs the first object into the second. */
  startMorph: (firstSid: string, secondSid: string) => MorphInfo;
  setMorphFraction: (t: number) => void;
  clearMorph: () => void;
  clip: (mode: "slab" | "near" | "far", value: number) => void;
  getView: () => number[];
  /** End point of the running camera animation, or null when the camera is at rest. */
  getAnimationTarget: () => number[] | null;
  setView: (vals: number[]) => void;
  animateView: (vals: number[], durationMs?: number) => void;
  setBackground: (hex: string) => void;
  resize: () => void;
  getGpuInfo: () => GpuDiagnosticInfo | null;
  resolveSelection: (expr: string, sessionId?: string) => ResidueKey[];
  resolveAtoms: (expr: string, sessionId: string) => AtomRef[];
  focusInteraction: (pair: InteractionPair) => void;
  resolveSelectionForSave: (expr: string, sessionId?: string) => ResidueKey[];
  countSelection: (expr: string, sessionId?: string) => { atoms: number; residues: number };
  firstAtomPoint: (
    expr: string,
    sessionId?: string,
    preferredAtom?: "CA" | "CB"
  ) => PickedMeasurePoint | null;
  capturePngDataUrl: (highRes?: boolean) => string | null;
}

interface WorkbenchViewerProps {
  objects: WorkbenchObject[];
  activeSessionId: string;
  selections: Record<string, NamedSelection>;
  mouseMode: MouseMode;
  bgColor: string;
  outlineMode?: boolean;
  showAxes?: boolean;
  activePreset?: VisualPreset;
  measurements: DistanceMeasurement[];
  interactionLines: InteractionLine[];
  focusedInteraction: InteractionLine | null;
  onPickAtom: (info: {
    sessionId: string;
    icode: string;
    atom: string;
    resn: string;
    resi: number;
    chain: string;
    x: number;
    y: number;
    z: number;
    b: number;
    elem: string;
  }) => void;
  onMeasurePoint: (pt: PickedMeasurePoint) => void;
  onDropFiles: (files: File[]) => void;
  onWarning: (msg: string) => void;
  onShowAllObjects?: () => void;
  onHideAllObjects?: () => void;
  onChangeBgColor?: (hex: string) => void;
  onSaveHighResPng?: () => void;
  onDeleteAll?: () => void;
  onReinitialize?: () => void;
  lastRecentSession?: { name: string; path: string } | null;
  onResumeLastSession?: () => void;
  loadingMessage?: string | null;
  suspendResize?: boolean;
  /** False while the Workbench page is hidden; stops any inertial spin. */
  isActive?: boolean;
  /** VMD-style flick-to-spin after a fast left-drag release. */
  spinInertia?: boolean;
  /** Pick mode click that hit no atom (empty space). */
  onPickEmpty?: () => void;
}

function plddtColor(atom: any): string {
  const b = Number(atom?.b ?? 0);
  if (b >= 90) return "#0053D6";
  if (b >= 70) return "#65CBF3";
  if (b >= 50) return "#FFDB13";
  return "#FF7D45";
}

/** Deep, high-contrast axis colours for the gizmo in daylight themes. */
const DAYLIGHT_AXIS_COLORS = { x: "#c42b26", y: "#1a7a36", z: "#1a5bb8" } as const;

function isLightBg(hex: string): boolean {
  const clean = (hex || "").trim().toLowerCase();
  return clean === "#ffffff" || clean === "#f8fafc" || isThemeBackdrop(clean);
}

function applyDepthFog(viewer: any, hexBg: string): void {
  try {
    if (isLightBg(hexBg)) {
      viewer.enableFog(false);
    } else {
      viewer.enableFog({ fogStart: 0.68, fogEnd: 1.15 });
    }
  } catch {
    // ignore if fog unsupported
  }
}

function buildLayerColorProps(
  layer: WorkbenchRepLayer,
  obj: WorkbenchObject,
  coulomb?: CoulombResult | null
): Record<string, any> {
  const selLow = layer.selection.trim().toLowerCase();
  const isHetLayer =
    selLow === "hetatm" || selLow === "ligand" || selLow === "ligands" || selLow === "organic";

  switch (layer.colorMethod) {
    case "chain":
      return {
        colorfunc: makePymolChainColorFunc(
          obj.paletteIndex,
          obj.session.chains.map((c) => c.name)
        ),
      };
    case "element":
      return {
        colorfunc: makePymolElementColorFunc(
          isHetLayer
            ? layer.solidColor || "#f5deb3"
            : layer.solidColor || obj.baseColor || "#26e626"
        ),
      };
    case "ss":
      return { colorfunc: pymolSsColorFunc };
    case "ss_vmd":
      return { colorfunc: makeVmdSsColorFunc(obj.session.chains) };
    case "bfactor":
      return { colorscheme: { prop: "b", gradient: "roygb", min: 0, max: 100 } };
    case "plddt":
      return { colorfunc: plddtColor };
    case "coulomb": {
      // Explicitly scope Coulombic ESP coloring to surface representations.
      if (layer.method !== "surface") {
        return obj.session.editable
          ? {
              colorfunc: makePymolChainColorFunc(
                obj.paletteIndex,
                obj.session.chains.map((c) => c.name)
              ),
            }
          : { colorscheme: "default" };
      }
      if (!coulomb || !coulomb.hasCharges) {
        return { color: COULOMB_NEUTRAL_COLOR };
      }
      const { scaleMin, scaleMax } = coulomb;
      return {
        colorfunc: (atom: any) => coulombColor(Number(atom?.properties?.coulomb ?? 0), scaleMin, scaleMax),
      };
    }
    case "bfactor_thermal": {
      // Data-driven range (experimental B-factors are not 0-100): blue = rigid, red = mobile.
      const bf = obj.session.bfactor;
      const lo = bf?.p05 ?? bf?.min ?? 0;
      const hi = bf?.p95 ?? bf?.max ?? 100;
      return { colorscheme: { prop: "b", gradient: "rwb", min: hi > lo ? hi : lo + 1, max: lo } };
    }
    case "rainbow":
      return { colorfunc: makePymolRainbowColorFunc(obj.session.chains) };
    case "solid":
      return { color: layer.solidColor || obj.baseColor || "#26e626" };
  }
}

function cartoonQualityFor(atomCount: number): number {
  return atomCount > 10000 ? 6 : atomCount > 4000 ? 10 : 14;
}

function syncModelSecondaryStructure(glModel: any, chains: EditorChain[], atomIcodes?: Record<string, string>): void {
  if (!chains || chains.length === 0) return;
  const lookup = secondaryStructureLookup(chains);
  try {
    const atoms = glModel.selectedAtoms({});
    for (const atom of atoms) {
      if (atomIcodes && atom.serial in atomIcodes) atom.icode = atomIcodes[atom.serial];
      const ch = String(atom?.chain || "").trim();
      const resi = Number(atom?.resi);
      const ic = String(atom?.icode || "").trim();
      const code = lookup(ch, resi, ic);
      if (code) atom.ss = cartoonSecondaryStructure(code);
    }
  } catch {
    // ignore if selectedAtoms fails
  }
}

const AXIS_PALETTE: Record<
  "x" | "y" | "z",
  { front: [number, number, number]; back: [number, number, number]; label: string }
> = {
  x: { front: [255, 69, 58], back: [148, 38, 34], label: "#ff554a" },
  y: { front: [48, 209, 88], back: [28, 118, 52], label: "#38df64" },
  z: { front: [64, 156, 255], back: [34, 86, 152], label: "#54a8ff" },
};

function lerpRgb(
  a: [number, number, number],
  b: [number, number, number],
  t: number
): string {
  const u = Math.max(0, Math.min(1, t));
  const r = Math.round(a[0] + (b[0] - a[0]) * u);
  const g = Math.round(a[1] + (b[1] - a[1]) * u);
  const bl = Math.round(a[2] + (b[2] - a[2]) * u);
  return `rgb(${r}, ${g}, ${bl})`;
}

const SMALL_MOL_FORMATS = new Set(["sdf", "mol2", "pdbqt", "gro", "xyz"]);

/**
 * True when `copyModel`'s chain `chain` occupies the same coordinates as the parent's chain (the copy
 * has not been moved relative to the parent). Compares atom counts plus a few sampled CA positions.
 */
function chainCoincides(parentModel: any, copyModel: any, chain: string): boolean {
  const pa = parentModel.selectedAtoms({ chain, atom: "CA" }) as any[];
  const ca = copyModel.selectedAtoms({ chain, atom: "CA" }) as any[];
  if (pa.length === 0 || pa.length !== ca.length) return false;
  const idx = [0, Math.floor(pa.length / 2), pa.length - 1];
  return idx.every((i) => {
    const a = pa[i];
    const b = ca[i];
    return Math.abs(a.x - b.x) + Math.abs(a.y - b.y) + Math.abs(a.z - b.z) < 0.01;
  });
}

function clearAtomStyleKeys(
  glModel: any,
  selSpec: Record<string, any>,
  repKeys: string[]
): void {
  try {
    const matched = glModel.selectedAtoms(selSpec);
    for (const atom of matched) {
      if (atom?.style) {
        for (const rk of repKeys) {
          delete atom.style[rk];
        }
      }
    }
  } catch {
    // ignore if selectedAtoms fails
  }
}

function atomReference(atom: any, sid: string, picked = false): AtomRef {
  // PDB retains explicit blank codes. 3Dmol's CIF parser drops these fields,
  // so supply XYZ to validate identity without assuming a blank conformer.
  const alt = atom.altLoc ?? atom.altloc;
  const checkPosition = picked || alt == null || atom.icode == null;
  const chain = String(atom.chain ?? "").trim();
  return {
    sid,
    chain: chain === "''" || chain === '""' ? "" : chain,
    seq: Number(atom.resi ?? 0),
    ...(atom.icode != null && { icode: String(atom.icode).trim() }),
    name: String(atom.atom ?? "").trim(),
    ...(alt != null && { altloc: String(alt).trim() }),
    ...(checkPosition && { xyz: [Number(atom.x), Number(atom.y), Number(atom.z)] }),
  };
}

function measurePoint(atom: any, sid: string): PickedMeasurePoint {
  const ref = atomReference(atom, sid, true);
  const xyz = { x: Number(atom.x), y: Number(atom.y), z: Number(atom.z) };
  const label = atomLabel({ ...ref, ...xyz, resname: String(atom.resn ?? "") });
  return { ...xyz, label, atom: ref };
}

type Position = { x: number; y: number; z: number };

function midpoint(a: Position, b: Position): Position {
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, z: (a.z + b.z) / 2 };
}

function addDashes(shape: any, start: Position, end: Position, color: string, radius: number) {
  const length = Math.hypot(end.x - start.x, end.y - start.y, end.z - start.z);
  if (length < 1e-6) {
    // Coincident atoms can be the most severe clashes.
    shape.addSphere({ center: start, color, radius: 0.3 });
    return;
  }
  // Five dashes with four gaps, as in the original distance tool.
  shape.addDashedCylinder({
    start, end, radius, color, fromCap: 1, toCap: 1,
    dashLength: length / 9, gapLength: length / 9,
  });
}

function contactColor(line: InteractionLine): string {
  const { kind, pair } = line;
  if (isTentative(line)) return "#94a3b8";
  if (kind === "hbonds") return "#22d3ee";
  if (kind === "saltbridges") return "#fb923c";
  return pair.severity === "severe" ? "#ff2294" : "#ff4343";
}

const BG_MENU_CHOICES: Array<{ label: string; hex: string; swatchClass: string }> = [
  { label: "Black", hex: "#000000", swatchClass: "bg-black" },
  { label: "Espresso", hex: "#0e0b0a", swatchClass: "bg-canvas" },
  { label: "White", hex: "#ffffff", swatchClass: "bg-white" },
];

const WorkbenchViewer = forwardRef<WorkbenchViewerHandle, WorkbenchViewerProps>(
  function WorkbenchViewer(
    {
      objects,
      activeSessionId,
      selections,
      mouseMode,
      bgColor,
      outlineMode = false,
      showAxes = true,
      activePreset = "pymol",
      measurements,
      interactionLines,
      focusedInteraction,
      onPickAtom,
      onMeasurePoint,
      onDropFiles,
      onWarning,
      onShowAllObjects,
      onHideAllObjects,
      onChangeBgColor,
      onSaveHighResPng,
      onDeleteAll,
      onReinitialize,
      lastRecentSession,
      onResumeLastSession,
      loadingMessage = null,
      suspendResize = false,
      isActive = true,
      spinInertia = false,
      onPickEmpty,
    },
    ref
  ) {
    const containerRef = useRef<HTMLDivElement | null>(null);
    const axisCanvasRef = useRef<HTMLCanvasElement | null>(null);
    const menuRef = useRef<HTMLDivElement | null>(null);
    const viewerRef = useRef<any>(null);
  const glModelsRef = useRef<Map<string, { glModel: any; version: number; ssChains?: EditorChain[]; clickable?: boolean }>>(new Map());
    const renderGenRef = useRef(0);
    const layerUpdates = useRef(new Map<string, Map<string, (layer: WorkbenchRepLayer) => boolean>>());
    const coulombCacheRef = useRef(
      new Map<string, { version: number; data: string; result: CoulombResult }>()
    );
    const motionRef = useRef<{ motion: CameraMotion; raf: number } | null>(null);
    const tourActiveRef = useRef(false);
    const isActiveRef = useRef(isActive);
    isActiveRef.current = isActive;
    const morphRef = useRef<{
      glModel: any;
      atoms: any[];
      plan: MorphPlan;
      /** Source styles at start; the sources themselves are hidden (unstyled) while morphing. */
      styles: Map<any, any[]>;
    } | null>(null);
    const spinRafRef = useRef<number | null>(null);
    const spinActiveRef = useRef(false);
    const flickTrackingRef = useRef(false);
    const flickSamplesRef = useRef<QuatSample[]>([]);
    const flickCleanupRef = useRef<(() => void) | null>(null);
    const animRafRef = useRef<number | null>(null);
    const animTargetRef = useRef<View8 | null>(null);
    const slabChangedRef = useRef(false);
    const rightDownPosRef = useRef<{ x: number; y: number } | null>(null);
    const [ctxMenu, setCtxMenu] = useState<{ x: number; y: number } | null>(null);
    const objectsRef = useRef<WorkbenchObject[]>(objects);
    objectsRef.current = objects;
    const showAxesRef = useRef(showAxes);
    showAxesRef.current = showAxes;
    const bgColorRef = useRef(bgColor);
    bgColorRef.current = bgColor;
    const suspendResizeRef = useRef(Boolean(suspendResize));
    suspendResizeRef.current = Boolean(suspendResize);
    const dragActiveRef = useRef(false);
    const scheduleResizeRef = useRef<(() => void) | null>(null);
    const spinInertiaRef = useRef(spinInertia);
    spinInertiaRef.current = spinInertia;
    const callbacksRef = useRef({ mouseMode, onPickAtom, onMeasurePoint, onPickEmpty });
    callbacksRef.current = { mouseMode, onPickAtom, onMeasurePoint, onPickEmpty };
    // Set by the 3Dmol atom click callback; consumed after mouseup to detect empty-space clicks.
    const atomHitRef = useRef(false);
    const leftDownPosRef = useRef<{ x: number; y: number } | null>(null);

    const updateGizmoFromView = (view?: number[]) => {
      const canvas = axisCanvasRef.current;
      if (!canvas || !showAxesRef.current) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const size = 92;
      const dpr = Math.min(2, typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1);
      const targetPx = Math.round(size * dpr);
      if (canvas.width !== targetPx || canvas.height !== targetPx) {
        canvas.width = targetPx;
        canvas.height = targetPx;
      }

      ctx.save();
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size, size);

      const v = view && view.length >= 8 ? view : [0, 0, 0, 0, 0, 0, 0, 1];
      const axes = projectOrientationAxes([
        Number(v[4] ?? 0),
        Number(v[5] ?? 0),
        Number(v[6] ?? 0),
        Number(v[7] ?? 1),
      ]);

      const cx = size * 0.5;
      const cy = size * 0.5;
      const len = 30;
      const lightBg = isLightBg(bgColorRef.current);
      // Daylight themes over a light backdrop: deep solid axis colours, bold labels, no halo.
      // Dark Espresso (and any dark backdrop) keeps the original rendering below untouched.
      const daylight =
        lightBg && typeof document !== "undefined" && document.documentElement.dataset.themeTone === "light";
      const labelHalo = lightBg ? "rgba(255, 255, 255, 0.9)" : "rgba(8, 6, 5, 0.88)";

      const drawOriginSphere = () => {
        const grad = ctx.createRadialGradient(cx - 1.2, cy - 1.2, 0.5, cx, cy, 4.2);
        if (lightBg) {
          grad.addColorStop(0, "#ffffff");
          grad.addColorStop(0.55, "#94a3b8");
          grad.addColorStop(1, "#334155");
        } else {
          grad.addColorStop(0, "#f8fafc");
          grad.addColorStop(0.55, "#94a3b8");
          grad.addColorStop(1, "#1e293b");
        }
        ctx.beginPath();
        ctx.arc(cx, cy, 3.8, 0, Math.PI * 2);
        ctx.fillStyle = grad;
        ctx.fill();
      };

      const drawAxis = (ax: { id: "x" | "y" | "z"; vec: [number, number, number] }) => {
        const [rx, ry, rz] = ax.vec;
        const pal = AXIS_PALETTE[ax.id];
        const depth = (rz + 1) * 0.5; // 0 = away, 1 = toward camera
        const proj2d = Math.hypot(rx, ry);
        const color = daylight ? DAYLIGHT_AXIS_COLORS[ax.id] : lerpRgb(pal.back, pal.front, depth);
        const alpha = daylight ? 0.72 + depth * 0.28 : 0.58 + depth * 0.42;

        const tipX = cx + rx * len;
        const tipY = cy - ry * len;
        const headLen = 8.8 * Math.min(1, proj2d + 0.22);
        const headHalfW = 3.5;

        ctx.save();
        ctx.globalAlpha = alpha;

        if (proj2d > 0.14) {
          const ux = rx / proj2d;
          const uy = -ry / proj2d; // canvas +Y is down
          const shaftEndLen = Math.max(0, proj2d * len - headLen * 0.72);
          const baseX = cx + ux * shaftEndLen;
          const baseY = cy + uy * shaftEndLen;

          // Tapered shaft
          ctx.beginPath();
          ctx.moveTo(cx, cy);
          ctx.lineTo(baseX, baseY);
          ctx.strokeStyle = color;
          ctx.lineWidth = daylight ? 2.4 + depth * 0.9 : 2.1 + depth * 1.05;
          ctx.lineCap = "round";
          ctx.stroke();

          // 3D-projected conical arrowhead
          const px = -uy;
          const py = ux;
          ctx.beginPath();
          ctx.moveTo(tipX, tipY);
          ctx.lineTo(baseX + px * headHalfW, baseY + py * headHalfW);
          ctx.lineTo(baseX - px * headHalfW, baseY - py * headHalfW);
          ctx.closePath();
          ctx.fillStyle = color;
          ctx.fill();
        } else {
          // Axis aligned nearly along camera Z: draw foreshortened circular tip
          const rDot = rz >= 0 ? 3.4 : 2.3;
          ctx.beginPath();
          ctx.arc(tipX, tipY, rDot, 0, Math.PI * 2);
          ctx.fillStyle = color;
          ctx.fill();
        }

        // Clean VMD-style lowercase label just past the tip
        let lx = cx + rx * (len + 10.5);
        let ly = cy - ry * (len + 10.5);
        if (proj2d < 0.2) {
          lx = cx + (rz >= 0 ? 8.5 : -8.5);
          ly = cy + 9.5;
        }
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        if (daylight) {
          ctx.globalAlpha = 1;
          ctx.font = "700 12px Consolas, ui-monospace, monospace";
          ctx.fillStyle = DAYLIGHT_AXIS_COLORS[ax.id];
          ctx.fillText(ax.id, lx, ly);
        } else {
          ctx.font = "700 11px Consolas, ui-monospace, monospace";
          ctx.lineWidth = 2.6;
          ctx.lineJoin = "round";
          ctx.strokeStyle = labelHalo;
          ctx.strokeText(ax.id, lx, ly);
          ctx.fillStyle = lightBg ? color : pal.label;
          ctx.fillText(ax.id, lx, ly);
        }
        ctx.restore();
      };

      // Painter's algorithm: back axes -> center sphere -> front axes
      let drewOrigin = false;
      for (const ax of axes) {
        if (!drewOrigin && ax.vec[2] >= 0) {
          drawOriginSphere();
          drewOrigin = true;
        }
        drawAxis(ax);
      }
      if (!drewOrigin) {
        drawOriginSphere();
      }
      ctx.restore();
    };

    const stopSpin = () => {
      spinActiveRef.current = false;
      if (spinRafRef.current !== null) {
        cancelAnimationFrame(spinRafRef.current);
        spinRafRef.current = null;
      }
    };

    const clearFlickTracking = () => {
      flickTrackingRef.current = false;
      flickSamplesRef.current = [];
      flickCleanupRef.current?.();
      flickCleanupRef.current = null;
    };

    const stopMotion = (): boolean => {
      if (!motionRef.current) return false;
      cancelAnimationFrame(motionRef.current.raf);
      motionRef.current = null;
      return true;
    };

    // 3Dmol drops replaced meshes without freeing their GPU buffers, which adds up at one per frame.
    const freeMorphGeometry = () => {
      const free = (node: any) => {
        node?.geometry?.dispose?.();
        node?.children?.forEach(free);
      };
      free(morphRef.current?.glModel.renderedMolObj);
    };

    const clearMorph = () => {
      freeMorphGeometry();
      const morph = morphRef.current;
      morphRef.current = null;
      if (!morph || !viewerRef.current) return;
      viewerRef.current.removeModel(morph.glModel);
      viewerRef.current.render();
    };

    const cancelCameraAnim = () => {
      stopSpin();
      tourActiveRef.current = false;
      animTargetRef.current = null;
      if (animRafRef.current !== null) {
        cancelAnimationFrame(animRafRef.current);
        animRafRef.current = null;
      }
    };

    const startSpin = (axis: [number, number, number], initialSpeedRadPerSec: number) => {
      stopSpin();
      stopMotion();
      cancelCameraAnim();
      if (!viewerRef.current || initialSpeedRadPerSec <= 0) return;
      spinActiveRef.current = true;
      let currentSpeed = initialSpeedRadPerSec;
      let lastTs = performance.now();
      const tick = (now: number) => {
        if (!spinActiveRef.current || !viewerRef.current) {
          spinRafRef.current = null;
          return;
        }
        const dt = Math.min(0.05, Math.max(0, (now - lastTs) / 1000));
        lastTs = now;
        if (dt > 0) {
          try {
            const cur = readNormalizedView(viewerRef.current);
            const step = stepDampedSpin(cur, axis, currentSpeed, dt);
            currentSpeed = step.nextSpeedRadPerSec;
            viewerRef.current.setView(step.view);
            if (step.stopped) {
              stopSpin();
              return;
            }
          } catch {
            stopSpin();
            return;
          }
        }
        spinRafRef.current = requestAnimationFrame(tick);
      };
      spinRafRef.current = requestAnimationFrame(tick);
    };

    const readNormalizedView = (viewer: any): View8 => {
      const raw = viewer?.getView?.();
      if (!Array.isArray(raw) || raw.length < 8) return [0, 0, 0, 0, 0, 0, 0, 1];
      return [
        Number(raw[0] || 0),
        Number(raw[1] || 0),
        Number(raw[2] || 0),
        Number(raw[3] || 0),
        Number(raw[4] ?? 0),
        Number(raw[5] ?? 0),
        Number(raw[6] ?? 0),
        Number(raw[7] ?? 1),
      ];
    };

    const getViewportAspect = (): number => {
      const el = containerRef.current;
      if (!el || el.clientHeight <= 0) return 1.35;
      return Math.max(0.35, el.clientWidth / el.clientHeight);
    };

    const collectCameraAtoms = (
      spec?: Record<string, any>,
      sessionId?: string
    ): { atoms: Array<{ x: number; y: number; z: number }>; sceneSpan: number } => {
      const visibleObjs = objectsRef.current.filter((o) => o.visible);
      const sourceObjs = visibleObjs.length > 0 ? visibleObjs : objectsRef.current;

      let atoms: Array<{ x: number; y: number; z: number }> = [];
      if (sessionId) {
        const entry = glModelsRef.current.get(sessionId);
        if (entry) {
          atoms = entry.glModel.selectedAtoms(spec || {}) || [];
        }
      } else {
        for (const obj of sourceObjs) {
          const entry = glModelsRef.current.get(obj.session.session_id);
          if (!entry) continue;
          const part = entry.glModel.selectedAtoms(spec || {}) || [];
          for (let i = 0; i < part.length; i += 1) {
            atoms.push(part[i]);
          }
        }
      }

      let xmin = Infinity;
      let xmax = -Infinity;
      let ymin = Infinity;
      let ymax = -Infinity;
      let zmin = Infinity;
      let zmax = -Infinity;
      let countAll = 0;
      for (const obj of sourceObjs) {
        const entry = glModelsRef.current.get(obj.session.session_id);
        if (!entry) continue;
        const allPart = entry.glModel.selectedAtoms({}) || [];
        for (let i = 0; i < allPart.length; i += 1) {
          const a = allPart[i];
          countAll += 1;
          if (a.x < xmin) xmin = a.x;
          if (a.x > xmax) xmax = a.x;
          if (a.y < ymin) ymin = a.y;
          if (a.y > ymax) ymax = a.y;
          if (a.z < zmin) zmin = a.z;
          if (a.z > zmax) zmax = a.z;
        }
      }
      const sceneSpan =
        countAll > 0 ? Math.max(5, Math.hypot(xmax - xmin, ymax - ymin, zmax - zmin)) : 50;
      return { atoms, sceneSpan };
    };

    const animateToView = (
      targetView: View8,
      opts: {
        durationMs?: number;
        targetSlab?: [number, number];
        easing?: (t: number) => number;
        onDone?: () => void;
      } = {}
    ) => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      stopMotion();
      cancelCameraAnim();

      const startView = readNormalizedView(viewer);
      const startSlabObj = viewer.getSlab?.() || { near: -50, far: 50 };
      const startNear = Number(startSlabObj.near ?? -50);
      const startFar = Number(startSlabObj.far ?? 50);
      const look = (viewer as any).lookingAt;
      const startLook = look
        ? { x: Number(look.x || 0), y: Number(look.y || 0), z: Number(look.z || 0) }
        : { x: 0, y: 0, z: 0 };
      const hasLookOffset =
        Math.abs(startLook.x) > 1e-4 ||
        Math.abs(startLook.y) > 1e-4 ||
        Math.abs(startLook.z) > 1e-4;

      const durationMs = Math.max(1, opts.durationMs ?? 450);
      const t0 = performance.now();

      const applyFrame = (rawT: number) => {
        const v = viewerRef.current;
        if (!v) return;
        const clampedT = Math.min(1, Math.max(0, rawT));
        const eased = (opts.easing ?? easeOutCubic)(clampedT);
        const frameView = interpolateView(startView, targetView, eased);

        if (hasLookOffset && (v as any).lookingAt && (v as any).camera?.lookAt) {
          const curLook = (v as any).lookingAt;
          curLook.x = startLook.x * (1 - eased);
          curLook.y = startLook.y * (1 - eased);
          curLook.z = startLook.z * (1 - eased);
          (v as any).camera.lookAt(curLook);
        }

        if (opts.targetSlab && typeof v.setSlab === "function") {
          const [tNear, tFar] = opts.targetSlab;
          v.setSlab(
            startNear + (tNear - startNear) * eased,
            startFar + (tFar - startFar) * eased
          );
        }

        v.setView(frameView);
      };

      const step = (now: number) => {
        if (!viewerRef.current) {
          animRafRef.current = null;
          animTargetRef.current = null;
          return;
        }
        const rawT = (now - t0) / durationMs;
        if (rawT >= 1) {
          animRafRef.current = null;
          animTargetRef.current = null;
          applyFrame(1);
          opts.onDone?.();
          return;
        }
        applyFrame(rawT);
        animRafRef.current = requestAnimationFrame(step);
      };

      animTargetRef.current = targetView;
      animRafRef.current = requestAnimationFrame(step);
    };

    const zoomToPoints = (atoms: Position[], sceneSpan: number) => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      if (atoms.length === 0) return;
      const curView = readNormalizedView(viewer);
      const curQ: Quat4 = [curView[4], curView[5], curView[6], curView[7]];
      const { view, maxSpan } = computeCameraFitView(atoms, curQ, {
        fovDeg: Number((viewer as any).fov || 20),
        cameraZ: Number((viewer as any).CAMERA_Z || 150),
        aspect: getViewportAspect(),
      });
      const span = Math.max(maxSpan, sceneSpan);
      animateToView(view, {
        durationMs: 450,
        targetSlab: slabChangedRef.current ? undefined : [Math.min(-span * 2, -60), Math.max(span * 2, 60)],
      });
    };

    const performZoom = (spec?: Record<string, any>, sessionId?: string) => {
      const { atoms, sceneSpan } = collectCameraAtoms(spec, sessionId);
      zoomToPoints(atoms, sceneSpan);
    };

    const performOrient = (spec?: Record<string, any>, sessionId?: string) => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      const { atoms, sceneSpan } = collectCameraAtoms(spec, sessionId);
      if (atoms.length === 0) return;
      const orientQ = computeOrientQuaternion(atoms);
      const { view, maxSpan } = computeCameraFitView(atoms, orientQ, {
        fovDeg: Number((viewer as any).fov || 20),
        cameraZ: Number((viewer as any).CAMERA_Z || 150),
        aspect: getViewportAspect(),
      });
      const span = Math.max(maxSpan, sceneSpan);
      animateToView(view, {
        durationMs: 450,
        targetSlab: [Math.min(-span * 2, -60), Math.max(span * 2, 60)],
      });
    };

    const performCenter = (spec?: Record<string, any>, sessionId?: string) => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      const { atoms } = collectCameraAtoms(spec, sessionId);
      if (atoms.length === 0) return;
      const [cx, cy, cz] = computeGeometricCenter(atoms);
      const cur = readNormalizedView(viewer);
      const targetView: View8 = [-cx, -cy, -cz, cur[3], cur[4], cur[5], cur[6], cur[7]];
      animateToView(targetView, { durationMs: 450 });
    };

    const performResetView = () => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      slabChangedRef.current = false;
      const { atoms, sceneSpan } = collectCameraAtoms();
      const canonQ: Quat4 = [0, 0, 0, 1];
      if (atoms.length === 0) {
        animateToView([0, 0, 0, 0, ...canonQ], {
          durationMs: 450,
          targetSlab: [-50, 50],
        });
        return;
      }
      const { view, maxSpan } = computeCameraFitView(atoms, canonQ, {
        fovDeg: Number((viewer as any).fov || 20),
        cameraZ: Number((viewer as any).CAMERA_Z || 150),
        aspect: getViewportAspect(),
      });
      const span = Math.max(maxSpan, sceneSpan);
      animateToView(view, {
        durationMs: 450,
        targetSlab: [Math.min(-span * 2, -60), Math.max(span * 2, 60)],
      });
    };

    // Re-clamp with the menu's real rendered size so it never spills past the window edges.
    useLayoutEffect(() => {
      const el = menuRef.current;
      if (!ctxMenu || !el) return;
      const rect = el.getBoundingClientRect();
      const next = clampMenuPosition(
        ctxMenu.x,
        ctxMenu.y,
        rect.width,
        rect.height,
        window.innerWidth,
        window.innerHeight
      );
      if (next.x !== ctxMenu.x || next.y !== ctxMenu.y) setCtxMenu(next);
    }, [ctxMenu]);

    // The menu is portaled to <body>, so hiding the Workbench page no longer hides it: close it.
    useEffect(() => {
      if (!isActive) setCtxMenu(null);
    }, [isActive]);

    useEffect(() => {
      if (!ctxMenu) return;
      const onBlur = () => setCtxMenu(null);
      window.addEventListener("blur", onBlur);
      const offBlur = () => window.removeEventListener("blur", onBlur);
      const onDown = (ev: MouseEvent) => {
        if (menuRef.current && menuRef.current.contains(ev.target as Node)) return;
        setCtxMenu(null);
      };
      const onKey = (ev: KeyboardEvent) => {
        if (ev.key === "Escape") setCtxMenu(null);
      };
      const onResize = () => setCtxMenu(null);
      window.addEventListener("mousedown", onDown, true);
      window.addEventListener("keydown", onKey);
      window.addEventListener("resize", onResize);
      return () => {
        window.removeEventListener("mousedown", onDown, true);
        window.removeEventListener("keydown", onKey);
        window.removeEventListener("resize", onResize);
        offBlur();
      };
    }, [ctxMenu]);

    useEffect(() => {
      const containerEl = containerRef.current;
      if (!containerEl) return;
      try {
        ($3Dmol as any).setSyncSurface?.(true);
      } catch {
        // ignore if unavailable
      }
      const viewer = $3Dmol.createViewer(containerEl, {
        backgroundColor: bgColor || "#000000",
        antialias: true,
      });
      // Standard wheel zoom: scroll up/forward (deltaY < 0) zooms IN, scroll down/back (deltaY > 0)
      // zooms OUT. Capture before 3Dmol's legacy wheelDelta handler (which is inverted and has a
      // division singularity at wheelDelta = -600).
      const handleWheel = (ev: WheelEvent) => {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        cancelCameraAnim();
        const v = viewerRef.current;
        if (!v || ev.deltaY === 0) return;
        const factor = computeWheelZoomFactor(ev.deltaY, ev.deltaMode);
        if (factor !== 1 && typeof v.zoom === "function") {
          v.zoom(factor);
          updateGizmoFromView(v.getView?.());
        }
      };
      containerEl.addEventListener("wheel", handleWheel, { passive: false, capture: true });
      applyDepthFog(viewer, bgColor || "#000000");
      try {
        viewer.setViewChangeCallback?.((view: number[]) => {
          updateGizmoFromView(view);
          if (flickTrackingRef.current && Array.isArray(view) && view.length >= 8) {
            const now = performance.now();
            const samples = flickSamplesRef.current;
            samples.push({
              t: now,
              q: [
                Number(view[4] ?? 0),
                Number(view[5] ?? 0),
                Number(view[6] ?? 0),
                Number(view[7] ?? 1),
              ],
            });
            const cutoff = now - 220;
            while (samples.length > 2 && samples[0].t < cutoff) {
              samples.shift();
            }
            if (samples.length > 24) {
              samples.splice(0, samples.length - 24);
            }
          }
        });
      } catch {
        // ignore if unsupported
      }
      try {
        const lights = (viewer as any)?.scene?.__lights || (viewer as any)?.scene?.children || [];
        for (const lt of lights) {
          if (lt && typeof lt.intensity === "number") {
            lt.intensity = 1.12;
          }
        }
      } catch {
        // ignore if internal light array differs
      }
      viewerRef.current = viewer;
      updateGizmoFromView(viewer.getView?.());

      // GLViewer installs a second, unthrottled observer on this same element.
      // Its per-instance handle is optional across 3Dmol versions.
      (viewer as any).divwatcher?.disconnect?.();
      let resizeRaf: number | null = null;
      let lastWidth = -1, lastHeight = -1;
      const triggerViewerResize = () => {
        try {
          viewer.resize();
          viewer.render();
          updateGizmoFromView(viewer.getView?.());
        } catch {
          // ignore if unmounting
        }
      };
      // Single coalescing scheduler shared by the ResizeObserver and the post-drag flush, so a
      // drag end that also fires the observer still resizes the WebGL framebuffer only once.
      const scheduleResize = () => {
        if (suspendResizeRef.current || resizeRaf !== null) return;
        resizeRaf = requestAnimationFrame(() => {
          resizeRaf = null;
          if (suspendResizeRef.current) return;
          lastWidth = containerEl.clientWidth;
          lastHeight = containerEl.clientHeight;
          triggerViewerResize();
        });
      };
      scheduleResizeRef.current = scheduleResize;
      const ro = new ResizeObserver(() => {
        if (lastWidth !== containerEl.clientWidth || lastHeight !== containerEl.clientHeight) scheduleResize();
      });
      ro.observe(containerEl);

      return () => {
        containerEl.removeEventListener("wheel", handleWheel, { capture: true });
        stopSpin();
        clearFlickTracking();
        stopMotion();
        morphRef.current = null;
        cancelCameraAnim();
        if (resizeRaf !== null) cancelAnimationFrame(resizeRaf);
        resizeRaf = null;
        scheduleResizeRef.current = null;
        layerUpdates.current.clear();
        coulombCacheRef.current.clear();
        previousScene.current = null;
        ro.disconnect();
        glModelsRef.current.clear();
        viewerRef.current = null;
      };
    }, []);

    // Flush even when pointerup beats the first ResizeObserver notification.
    useLayoutEffect(() => {
      if (dragActiveRef.current && !suspendResize) scheduleResizeRef.current?.();
      dragActiveRef.current = suspendResize;
    }, [suspendResize]);

    // Inertial spin must never keep the GPU busy in the background: stop it when the Workbench
    // page is deactivated, the scene becomes empty, the window is hidden, or inertia is disabled.
    useEffect(() => {
      if (!isActive || objects.length === 0 || !spinInertia) {
        stopSpin();
        clearFlickTracking();
      }
    }, [isActive, objects.length, spinInertia]);

    useEffect(() => {
      if (objects.length === 0) stopMotion();
    }, [objects.length]);

    useEffect(() => {
      const onVisibility = () => {
        if (document.hidden) {
          stopSpin();
          clearFlickTracking();
        }
      };
      document.addEventListener("visibilitychange", onVisibility);
      return () => document.removeEventListener("visibilitychange", onVisibility);
    }, []);

    useEffect(() => {
      if (!viewerRef.current) return;
      viewerRef.current.setBackgroundColor(bgColor || "#000000");
      applyDepthFog(viewerRef.current, bgColor || "#000000");
      if (glModelsRef.current.size > 0) {
        viewerRef.current.render();
      }
      updateGizmoFromView(viewerRef.current.getView?.());
    }, [bgColor]);

    useEffect(() => {
      if (showAxes && viewerRef.current) {
        updateGizmoFromView(viewerRef.current.getView?.());
      }
    }, [showAxes]);

    useEffect(() => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      try {
        viewer.setViewStyle(
          outlineMode ? { style: "outline", color: "#111111", width: 0.04 } : {}
        );
        if (glModelsRef.current.size > 0) {
          viewer.render();
        }
      } catch {
        // ignore
      }
    }, [outlineMode]);

    // Keep the previous selections object while (sele) stays empty (render-inert) so the full
    // restyle / surface rebuild below does not re-run for changes that draw nothing.
    const seleReferencedByLayers = objects.some((o) =>
      o.layers.some((l) => l.visible && selectionTextReferencesSele(l.selection))
    );
    const renderSelectionsRef = useRef(selections);
    if (!selectionsRenderEquivalent(renderSelectionsRef.current, selections, seleReferencedByLayers)) {
      renderSelectionsRef.current = selections;
    }
    const renderSelections = renderSelectionsRef.current;

    // (sele) dot tone depends only on light vs. dark background, so the full restyle re-runs on a
    // light/dark flip, not on every background color change.
    const seleOnLightBg = isLightBg(bgColor);
    const scene = { objects, activeSessionId, renderSelections, activePreset, seleOnLightBg };
    const previousScene = useRef<typeof scene | null>(null);

    useEffect(() => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      const last = previousScene.current;
      previousScene.current = scene;
      if (last && last.activeSessionId === activeSessionId && last.renderSelections === renderSelections &&
          last.activePreset === activePreset && last.seleOnLightBg === seleOnLightBg) {
        const changes = styleChanges(last.objects, objects);
        if (changes) {
          let dirty = false;
          for (const { obj, layer } of changes) {
            const apply = layerUpdates.current.get(obj.session.session_id)?.get(layer.id);
            if (apply?.(layer)) dirty = true;
          }
          if (dirty) viewer.render();
          return;
        }
      }
      layerUpdates.current.clear();
      const selections = renderSelections;
      const seleDotColor = seleDotColorFor(seleOnLightBg);

      const gen = ++renderGenRef.current;
      const wasEmptyScene = glModelsRef.current.size === 0;
      const currentIds = new Set(objects.map((o) => o.session.session_id));
      let addedNewModel = false;

      // Remove closed objects
      for (const [sid, entry] of Array.from(glModelsRef.current.entries())) {
        if (!currentIds.has(sid)) {
          viewer.removeModel(entry.glModel);
          glModelsRef.current.delete(sid);
          coulombCacheRef.current.delete(sid);
        }
      }

      // Add or replace changed objects
      for (const obj of objects) {
        const sid = obj.session.session_id;
        const existing = glModelsRef.current.get(sid);
        if (!existing || existing.version !== obj.version) {
          if (existing) {
            viewer.removeModel(existing.glModel);
          } else {
            addedNewModel = true;
          }
          const atomCount = obj.session.counts?.atoms ?? 0;
          const glModel = viewer.addModel(
            obj.session.data, obj.session.format, modelParseOptions(obj.session.format, cartoonQualityFor(atomCount))
          );
          const hiddenConformers = redundantConformers(glModel.selectedAtoms({}));
          if (hiddenConformers.length > 0) glModel.removeAtoms(hiddenConformers);
          syncModelSecondaryStructure(glModel, obj.session.chains, obj.session.atom_icodes);
          prepareCartoonBackbone(glModel.selectedAtoms({}));
          coulombCacheRef.current.delete(sid);
          glModelsRef.current.set(sid, { glModel, version: obj.version, ssChains: obj.session.chains });
        } else if (existing.ssChains !== obj.session.chains) {
          syncModelSecondaryStructure(existing.glModel, obj.session.chains);
          existing.ssChains = obj.session.chains;
        }
      }

      // Overlay geometry has its own effect so row focus never restyles the models.
      viewer.removeAllSurfaces();
      viewer.removeAllLabels();

      const selCtx: SelectionContext = { namedSelections: selections };

      for (const obj of objects) {
        const entry = glModelsRef.current.get(obj.session.session_id);
        if (!entry) continue;
        const { glModel } = entry;

        glModel.setStyle({}, {});

        const updates = new Map<string, (layer: WorkbenchRepLayer) => boolean>();
        layerUpdates.current.set(obj.session.session_id, updates);
        if (!obj.visible) continue;

        const isSmallMol = SMALL_MOL_FORMATS.has(obj.session.format.toLowerCase());
        const seleObj = selections["sele"];
        const hasActiveSeleOnObj = Boolean(
          seleObj &&
            seleObj.visible &&
            seleObj.residues.length > 0 &&
            obj.session.session_id === activeSessionId
        );
        const showSeleDotsOnObj = Boolean(hasActiveSeleOnObj && !isRenderInertSele(seleObj));

        const visibleSurfaceLayers = obj.layers.filter((l) => l.visible && l.method === "surface");
        let coulombRes: CoulombResult | null = null;
        if (visibleSurfaceLayers.some((l) => l.colorMethod === "coulomb")) {
          const sid = obj.session.session_id;
          const cached = coulombCacheRef.current.get(sid);
          if (cached && cached.version === obj.version && cached.data === obj.session.data) {
            coulombRes = cached.result;
          } else {
            const glAtoms = (glModel.selectedAtoms({}) || []) as any[];
            const isPqr = obj.session.format.toLowerCase() === "pqr";
            const pqrAtoms = isPqr ? parsePqrAtoms(obj.session.data) : [];
            const inputs =
              isPqr && pqrAtoms.length > 0
                ? pqrAtoms
                : glAtoms.map((a) => ({
                    x: Number(a?.x ?? 0),
                    y: Number(a?.y ?? 0),
                    z: Number(a?.z ?? 0),
                    charge: Number(a?.properties?.partialCharge ?? a?.properties?.charge ?? a?.partialCharge ?? 0),
                    radius: Number(a?.properties?.radius ?? a?.vdw ?? 1.7),
                  }));
            coulombRes = computeCoulombPotentials(inputs);
            if (coulombRes.hasCharges) {
              for (let ai = 0; ai < glAtoms.length && ai < coulombRes.potentials.length; ai += 1) {
                const atom = glAtoms[ai];
                if (!atom.properties) atom.properties = {};
                atom.properties.coulomb = coulombRes.potentials[ai];
              }
            }
            coulombCacheRef.current.set(sid, {
              version: obj.version,
              data: obj.session.data,
              result: coulombRes,
            });
          }
        }
        // Render-time only: chains drawn by a visible chain copy (e.g. `5FJV_chain_A`) are skipped
        // on the parent to avoid Z-fighting. The parent's atoms/data are never modified. A chain is
        // skipped only while the copy still sits exactly on it (after `align` moves either object,
        // both are drawn so nothing ever disappears from where it really is).
        const occluded = occludedChainsFor(obj.session.session_id, objects).filter((ch) => {
          const copy = objects.find(
            (o) =>
              o.visible &&
              o.derivedFrom?.parentSid === obj.session.session_id &&
              o.derivedFrom.chain === ch
          );
          const copyModel = copy ? glModelsRef.current.get(copy.session.session_id)?.glModel : null;
          return copyModel ? chainCoincides(glModel, copyModel, ch) : false;
        });
        const occludedSpec = occluded.length > 0 ? { chain: occluded } : null;
        const drawnReps = new Set<string>();
        const clearIfDrawn = (keys: string[]) => {
          const toClear = keys.filter((k) => drawnReps.has(k));
          if (toClear.length > 0) {
            clearAtomStyleKeys(glModel, selSpecRef, toClear);
          }
          for (const k of keys) drawnReps.add(k);
        };
        let selSpecRef: Record<string, any> = {};

        for (const layer of obj.layers) {
          if (!layer.visible) continue;
          let selSpec: Record<string, any> = {};
          try {
            selSpec = parseSelectionExpr(layer.selection, selCtx);
          } catch (err) {
            onWarning(err instanceof Error ? err.message : "Invalid selection");
            continue;
          }
          selSpecRef = selSpec;

          const color = buildLayerColorProps(layer, obj, coulombRes);
          const colProps = { ...color, [layerOwner]: layer.id };
          let current = layer;
          let surfaceId: number | undefined;
          const applySurface = () => viewer.setSurfaceMaterialStyle(surfaceId, {
            opacity: current.opacity, ...buildLayerColorProps(current, obj, coulombRes),
          });
          const keys = isSmallMol || layer.method === "ball_stick" ? ["stick", "sphere"] : [layer.method];
          updates.set(layer.id, next => {
            if (next.opacity === current.opacity && next.solidColor === current.solidColor) return false;
            current = next;
            if (surfaceId !== undefined) applySurface();
            else patchAtomStyle(glModel, layer.id, keys, {
              ...atomOpacityStyle(next.opacity), ...buildLayerColorProps(next, obj, coulombRes),
            });
            return true;
          });

          if (layer.method === "surface") {
            const surfIdx = visibleSurfaceLayers.findIndex((sl) => sl.id === layer.id);
            const laterSurfSpecs: Record<string, any>[] = [];
            if (surfIdx >= 0) {
              for (const later of visibleSurfaceLayers.slice(surfIdx + 1)) {
                try {
                  laterSurfSpecs.push(parseSelectionExpr(later.selection, selCtx));
                } catch {
                  // ignore malformed later layer
                }
              }
            }
            const surfExclusions = [
              ...laterSurfSpecs.map((ls) => ({ not: ls })),
              ...(occludedSpec ? [{ not: occludedSpec }] : []),
            ];
            const effectiveSurfSpec =
              surfExclusions.length > 0 ? { and: [selSpec, ...surfExclusions] } : selSpec;

            const surfType =
              obj.session.counts.atoms > 25000
                ? $3Dmol.SurfaceType.VDW
                : $3Dmol.SurfaceType.SES;
            const surfStyle = { opacity: layer.opacity, ...color };
            surfaceId = viewer.addSurface(
              surfType,
              surfStyle,
              { model: glModel, ...effectiveSurfSpec },
              { model: glModel },
              undefined,
              () => {
                if (renderGenRef.current === gen && viewerRef.current) {
                  // A material edit may have landed while workers were still meshing.
                  if (current !== layer) applySurface();
                  viewerRef.current.render();
                }
              }
            );
          } else if (isSmallMol || layer.method === "ball_stick") {
            clearIfDrawn(["stick", "sphere"]);
            const opProps = atomOpacityStyle(layer.opacity);
            glModel.setStyle(
              selSpec,
              {
                stick: { radius: 0.16, ...opProps, ...colProps },
                sphere: { scale: 0.26, ...opProps, ...colProps },
              },
              true
            );
          } else if (layer.method === "stick") {
            clearIfDrawn(["stick"]);
            glModel.setStyle(
              selSpec,
              { stick: { radius: 0.18, ...atomOpacityStyle(layer.opacity), ...colProps } },
              true
            );
          } else if (layer.method === "cartoon") {
            const useVmdRibbon = activePreset === "vmd" || layer.colorMethod === "ss_vmd";
            const cartoonSpec = cartoonSelection(selSpec);
            selSpecRef = cartoonSpec;
            clearIfDrawn(["cartoon"]);
            glModel.setStyle(
              cartoonSpec,
              {
                cartoon: {
                  thickness: useVmdRibbon ? 0.50 : 0.45,
                  arrows: true,
                  tubes: false,
                  ...atomOpacityStyle(layer.opacity),
                  ...colProps,
                },
              },
              true
            );
            clearAtomStyleKeys(glModel, { alternateBackbone: true }, ["cartoon"]);
          } else if (layer.method === "line") {
            clearIfDrawn(["line"]);
            glModel.setStyle(
              selSpec,
              { line: { linewidth: 1.5, ...atomOpacityStyle(layer.opacity), ...colProps } },
              true
            );
          } else if (layer.method === "sphere") {
            clearIfDrawn(["sphere"]);
            glModel.setStyle(
              selSpec,
              { sphere: { scale: 1.0, ...atomOpacityStyle(layer.opacity), ...colProps } },
              true
            );
          }
        }

        // PyMOL-style subtle magenta pinpoint dots on selected heavy atoms so cartoon/ribbon
        // representations remain unobstructed (never draw thick pink sticks or big spheres).
        const applySelectionDots = (spec: Record<string, any>, color: string) => {
          if (drawnReps.has("sphere")) {
            glModel.setStyle(
              { and: [spec, { not: { elem: "H" } }] },
              { cross: { radius: 0.34, color, linewidth: 1.5 } },
              true
            );
            return;
          }
          glModel.setStyle(
            { and: [spec, { not: { elem: "H" } }, { not: { atom: "CA" } }] },
            { sphere: { radius: SELE_DOT_RADIUS, color } },
            true
          );
          glModel.setStyle(
            { and: [spec, { atom: "CA" }] },
            { sphere: { radius: SELE_CA_DOT_RADIUS, color } },
            true
          );
        };

        if (showSeleDotsOnObj && seleObj) {
          applySelectionDots(residuesToSpec(seleObj.residues), seleDotColor);
        }

        // Other visible named selections
        for (const ns of Object.values(selections)) {
          if (ns.name === "sele" || !ns.visible || ns.residues.length === 0) continue;
          if (obj.session.session_id === activeSessionId) {
            applySelectionDots(residuesToSpec(ns.residues), SELE_NAMED_DOT_COLOR);
          }
        }

        if (occludedSpec) {
          glModel.setStyle(occludedSpec, {});
        }

        // Labels
        if (obj.labelMode === "residue") {
          viewer.addResLabels(
            { model: glModel, atom: "CA" },
            {
              font: "Consolas",
              fontSize: 11,
              fontColor: "#f8fafc",
              backgroundColor: "#1b1c1f",
              backgroundOpacity: 0.75,
              showBackground: true,
            }
          );
        } else if (obj.labelMode === "atom") {
          const atoms = glModel.selectedAtoms({});
          for (const atom of atoms.slice(0, 120)) {
            viewer.addLabel(
              `${atom.resn}${atom.resi}.${atom.atom}`,
              {
                position: { x: atom.x, y: atom.y, z: atom.z },
                font: "Consolas",
                fontSize: 10,
                fontColor: "#fef08a",
                backgroundColor: "#000000",
                backgroundOpacity: 0.7,
              }
            );
          }
        }

        // Custom rule-based labels from 'label <sel>[, <prop>]'
        if (obj.customLabels && obj.customLabels.length > 0) {
          for (const rule of obj.customLabels) {
            let ruleSpec: Record<string, any> = {};
            try {
              ruleSpec = parseSelectionExpr(rule.selection, selCtx);
            } catch {
              continue;
            }
            const matched = glModel.selectedAtoms(ruleSpec);
            if (rule.prop === "name") {
              for (const atom of matched.slice(0, 150)) {
                viewer.addLabel(String(atom.atom || ""), {
                  position: { x: atom.x, y: atom.y, z: atom.z },
                  font: "Consolas",
                  fontSize: 10,
                  fontColor: "#fef08a",
                  backgroundColor: "#111215",
                  backgroundOpacity: 0.75,
                });
              }
            } else {
              const repMap = new Map<string, any>();
              for (const atom of matched) {
                const rKey = `${atom.chain}:${atom.resi}:${atom.resn}`;
                const existing = repMap.get(rKey);
                if (!existing || (existing.atom !== "CA" && atom.atom === "CA")) {
                  repMap.set(rKey, atom);
                }
              }
              let count = 0;
              for (const atom of repMap.values()) {
                if (count >= 200) break;
                count += 1;
                const txt =
                  rule.prop === "resn"
                    ? String(atom.resn || "")
                    : rule.prop === "resi"
                      ? String(atom.resi ?? "")
                      : rule.prop === "chain"
                        ? String(atom.chain || "")
                        : `${atom.resn || ""}${atom.resi ?? ""}`;
                viewer.addLabel(txt, {
                  position: { x: atom.x, y: atom.y, z: atom.z },
                  font: "Consolas",
                  fontSize: 11,
                  fontColor: "#f8fafc",
                  backgroundColor: "#1b1c1f",
                  backgroundOpacity: 0.78,
                  showBackground: true,
                });
              }
            }
          }
        }
      }

      if (wasEmptyScene && addedNewModel && objects.length > 0) {
        viewer.zoomTo();
      }
      viewer.render();
      updateGizmoFromView(viewer.getView?.());
    }, [objects, activeSessionId, renderSelections, activePreset, seleOnLightBg]);

    // The callback reads current mode and handlers through refs. Switching
    // between pick and measure therefore does not rebind any atoms.
    useEffect(() => {
      let changed = false;
      for (const obj of objects) {
        const entry = glModelsRef.current.get(obj.session.session_id);
        if (!entry) continue;
        const clickable = mouseMode !== "rotate";
        if (entry.clickable !== clickable && (entry.clickable !== undefined || clickable)) {
          changed = true;
          entry.glModel.setClickable({}, clickable, (atom: any) => {
            if (!atom) return;
            const modeNow = callbacksRef.current.mouseMode;
            atomHitRef.current = true;
            if (modeNow === "pick") {
              callbacksRef.current.onPickAtom({
                sessionId: obj.session.session_id,
                icode: String(atom.icode ?? "").trim(),
                atom: String(atom.atom || ""),
                resn: String(atom.resn || ""),
                resi: Number(atom.resi || 0),
                chain: String(atom.chain || ""),
                x: Number(atom.x || 0),
                y: Number(atom.y || 0),
                z: Number(atom.z || 0),
                b: Number(atom.b || 0),
                elem: String(atom.elem || ""),
              });
            } else if (modeNow === "measure") {
              callbacksRef.current.onMeasurePoint(measurePoint(atom, obj.session.session_id));
            }
          });
        }
        entry.clickable = clickable;

      }
      if (changed) viewerRef.current?.render();
    }, [objects, mouseMode]);

    // Keep the labels in sync with removeAllLabels above, including on a restyle.
    const measuredShapes = useRef<Array<{ shape: any; label: any }>>([]);
    const lastMeasurements = useRef<{ generation: number; values: DistanceMeasurement[] } | null>(null);
    useEffect(() => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      const last = lastMeasurements.current;
      if (last && last.generation === renderGenRef.current &&
          last.values.length === measurements.length && last.values.every((m, i) => m === measurements[i])) return;
      lastMeasurements.current = { generation: renderGenRef.current, values: measurements };
      const previous = measuredShapes.current;
      for (const { shape, label } of previous) {
        viewer.removeShape(shape);
        viewer.removeLabel(label);
      }
      measuredShapes.current = [];
      const visibleIds = new Set(objects.filter((o) => o.visible).map((o) => o.session.session_id));
      for (const m of measurements) {
        if (m.visible === false || !measurementObjectIds(m).every((sid) => visibleIds.has(sid))) continue;
        const shape = viewer.addShape({ color: "#facc15" });
        addDashes(shape, m.a, m.b, "#facc15", 0.06);
        if (m.c) addDashes(shape, m.b, m.c, "#facc15", 0.06);
        if (m.c && m.d) addDashes(shape, m.c, m.d, "#facc15", 0.06);
        const position = m.kind === "angle" ? m.b : m.c ? midpoint(m.b, m.c) : midpoint(m.a, m.b);
        const label = viewer.addLabel(measurementLabel(m), {
          position: { x: position.x, y: position.y, z: position.z },
          font: "Consolas",
          fontSize: 12,
          fontColor: "#fef08a",
          backgroundColor: "#111215",
          backgroundOpacity: 0.85,
          borderColor: "#facc15",
          borderThickness: 1,
        }, undefined, true);
        measuredShapes.current.push({ shape, label });
      }
      if (previous.length || measuredShapes.current.length) viewer.render();
    }, [objects, activeSessionId, renderSelections, measurements, activePreset, seleOnLightBg]);

    const contactShapes = useRef<any[]>([]);
    useEffect(() => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      const previous = contactShapes.current;
      for (const shape of previous) viewer.removeShape(shape);
      contactShapes.current = [];
      // GLShape scans its growing vertex buffer after every append. Small batches
      // bound this cost without allocating a separate WebGL mesh for each dash.
      const batches = new Map<string, { shape: any; size: number }>();
      for (const line of interactionLines) {
        const color = contactColor(line);
        let batch = batches.get(color);
        if (!batch || batch.size >= 16) {
          batch = { shape: viewer.addShape({ color }), size: 0 };
          contactShapes.current.push(batch.shape);
          batches.set(color, batch);
        }
        addDashes(batch.shape, line.pair.a, line.pair.b, color, 0.065);
        batch.size++;
      }
      if (previous.length || contactShapes.current.length) viewer.render();
    }, [interactionLines]);

    const focusedShape = useRef<any>(null);
    useEffect(() => {
      const viewer = viewerRef.current;
      if (!viewer || (!focusedInteraction && !focusedShape.current)) return;
      viewer.removeShape(focusedShape.current);
      focusedShape.current = null;
      if (focusedInteraction) {
        const { a, b } = focusedInteraction.pair;
        const color = contactColor(focusedInteraction);
        const shape = viewer.addShape({ color });
        addDashes(shape, a, b, color, 0.125);
        for (const center of [a, b]) shape.addSphere({ center, color, radius: 0.42 });
        focusedShape.current = shape;
      }
      viewer.render();
    }, [focusedInteraction]);

    useImperativeHandle(ref, () => ({
      previewLayer(sid, layer) {
        if (layerUpdates.current.get(sid)?.get(layer.id)?.(layer)) viewerRef.current?.render();
      },
      zoomTo(spec?: Record<string, any>, sessionId?: string) {
        performZoom(spec, sessionId);
      },
      center(spec?: Record<string, any>, sessionId?: string) {
        performCenter(spec, sessionId);
      },
      orient(sessionId?: string, spec?: Record<string, any>) {
        performOrient(spec, sessionId);
      },
      resetView() {
        performResetView();
      },
      turn(axis: "x" | "y" | "z", degrees: number) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        cancelCameraAnim();
        viewer.rotate(degrees, axis);
        viewer.render();
        updateGizmoFromView(viewer.getView?.());
      },
      move(axis: "x" | "y" | "z", amount: number) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        cancelCameraAnim();
        if (axis === "z") {
          const v = viewer.getView?.();
          if (Array.isArray(v) && v.length >= 8) {
            const next = [...v];
            next[3] = Number(next[3] || 0) + amount;
            viewer.setView(next);
          }
        } else {
          viewer.translate(axis === "x" ? amount * 8 : 0, axis === "y" ? amount * 8 : 0);
        }
        viewer.render();
        updateGizmoFromView(viewer.getView?.());
      },
      toggleMotion(motion: CameraMotion): boolean {
        const running = motionRef.current?.motion;
        stopMotion();
        if (running && JSON.stringify(running) === JSON.stringify(motion)) return false;
        if (!viewerRef.current || objectsRef.current.length === 0) return false;
        cancelCameraAnim();
        let last = performance.now();
        let seconds = 0;
        const step = (now: number) => {
          const viewer = viewerRef.current;
          if (!viewer || !motionRef.current) return;
          const dt = Math.min(0.25, Math.max(0, (now - last) / 1000));
          last = now;
          if (isActiveRef.current && dt > 0) {
            const before = cameraMotionAngle(motion, seconds);
            seconds += dt;
            viewer.rotate(cameraMotionAngle(motion, seconds) - before, motion.axis);
            updateGizmoFromView(viewer.getView?.());
          }
          motionRef.current.raf = requestAnimationFrame(step);
        };
        motionRef.current = { motion, raf: requestAnimationFrame(step) };
        return true;
      },
      stopMotion,
      playCameraTour(views: number[][], legMs: number, loop: boolean) {
        const fly = (index: number) => {
          animateToView(views[index].slice(0, 8) as View8, {
            durationMs: legMs,
            easing: smoothstep,
            onDone: () => {
              tourActiveRef.current = false;
              const next = nextTourLeg(index, views.length, loop);
              if (next !== null) fly(next);
            },
          });
          // After animateToView, which cancels whatever was running. Any later cancel ends the tour.
          tourActiveRef.current = true;
        };
        if (views.length > 0) fly(0);
      },
      stopCameraTour(): boolean {
        if (!tourActiveRef.current) return false;
        cancelCameraAnim();
        return true;
      },
      startMorph(firstSid: string, secondSid: string): MorphInfo {
        const viewer = viewerRef.current;
        const first = glModelsRef.current.get(firstSid)?.glModel;
        const second = glModelsRef.current.get(secondSid)?.glModel;
        if (!viewer || !first || !second) throw new Error("Both objects must be loaded in the viewer.");
        const a = first.selectedAtoms({}) as any[];
        const b = second.selectedAtoms({}) as any[];
        const { pairs, tracePairs, traceRmsd } = matchMorphAtoms(a, b);
        if (tracePairs < 3) {
          throw new Error(
            "Too few matching residues to morph. Both objects need the same chain IDs and residue numbering."
          );
        }
        const previous = morphRef.current?.styles;
        const styles = new Map<any, any[]>();
        for (const [model, atoms] of [[first, a], [second, b]] as const) {
          styles.set(model, previous?.get(model) ?? atoms.map((atom) => ({ ...atom.style })));
        }
        const look = styles.get(first)!;
        const styled = pairs.some(([i]) => Object.keys(look[i]).length > 0);
        const from = new Float64Array(pairs.length * 3);
        const to = new Float64Array(pairs.length * 3);
        const clones = pairs.map(([i, j], k) => {
          from.set([a[i].x, a[i].y, a[i].z], 3 * k);
          to.set([b[j].x, b[j].y, b[j].z], 3 * k);
          const style = styled
            ? look[i]
            : a[i].hetflag
              ? { stick: {} }
              : { cartoon: { colorscheme: "chain" } };
          // Not clickable: overlay atoms belong to no object, so they cannot be picked or edited.
          return {
            ...a[i],
            style,
            clickable: false,
            hoverable: false,
            callback: undefined,
            intersectionShape: undefined,
          };
        });
        const plan = buildMorphPlan(
          // An alternate location in either structure counts.
          pairs.map(([i, j]) => (String(b[j].altLoc ?? "").trim() ? { ...a[i], altLoc: b[j].altLoc } : a[i])),
          from,
          to
        );
        clearMorph();
        const glModel = viewer.addModel("", "", { cartoonQuality: cartoonQualityFor(a.length) });
        glModel.addAtoms(clones);
        morphRef.current = { glModel, atoms: glModel.selectedAtoms({}), plan, styles };
        viewer.render();
        return {
          matched: pairs.length,
          firstTotal: a.length,
          secondTotal: b.length,
          traceRmsd,
          bodies: plan.bodies.length,
        };
      },
      setMorphFraction(t: number) {
        const morph = morphRef.current;
        const viewer = viewerRef.current;
        if (!morph || !viewer) return;
        applyMorphFrame(morph.atoms, morph.plan, t);
        freeMorphGeometry();
        // What GLModel.setFrame does after swapping coordinates: rebuild geometry on next render.
        morph.glModel.molObj = null;
        viewer.render();
      },
      clearMorph,
      clip(mode: "slab" | "near" | "far", value: number) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        slabChangedRef.current = true;
        const cur = viewer.getSlab?.() || { near: -100, far: 100 };
        if (mode === "slab") {
          const half = Math.max(2, Math.abs(value) / 2);
          viewer.setSlab?.(-half, half);
        } else if (mode === "near") {
          viewer.setSlab?.(value, cur.far);
        } else {
          viewer.setSlab?.(cur.near, value);
        }
        viewer.render();
      },
      getView(): number[] {
        const viewer = viewerRef.current;
        if (!viewer || typeof viewer.getView !== "function") return [];
        const raw = viewer.getView();
        return Array.isArray(raw) ? raw.map((x: any) => Number(Number(x).toFixed(4))) : [];
      },
      getAnimationTarget(): number[] | null {
        return animTargetRef.current?.map((x) => Number(x.toFixed(4))) ?? null;
      },
      setView(vals: number[]) {
        const viewer = viewerRef.current;
        if (!viewer || typeof viewer.setView !== "function") return;
        cancelCameraAnim();
        viewer.setView(vals);
        viewer.render();
        updateGizmoFromView(viewer.getView?.());
      },
      animateView(vals: number[], durationMs = 450) {
        if (!Array.isArray(vals) || vals.length < 8) return;
        const target: View8 = [
          Number(vals[0] || 0),
          Number(vals[1] || 0),
          Number(vals[2] || 0),
          Number(vals[3] || 0),
          Number(vals[4] ?? 0),
          Number(vals[5] ?? 0),
          Number(vals[6] ?? 0),
          Number(vals[7] ?? 1),
        ];
        animateToView(target, { durationMs });
      },
      setBackground(hex: string) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        viewer.setBackgroundColor(hex);
        viewer.render();
      },
      resize() {
        scheduleResizeRef.current?.();
      },
      getGpuInfo(): GpuDiagnosticInfo | null {
        const viewer = viewerRef.current as any;
        if (!viewer) return null;
        let gl = findViewerGlContext(viewer);
        if (!gl && containerRef.current) {
          // Last resort: the canvas 3Dmol mounted inside our container.
          gl = findViewerGlContext({ getCanvas: () => containerRef.current?.querySelector("canvas") });
        }
        return readGpuInfo(gl);
      },
      resolveSelection(expr: string, sessionId?: string): ResidueKey[] {
        const targetId = sessionId || activeSessionId;
        const entry = glModelsRef.current.get(targetId);
        if (!entry) return [];
        const spec = parseSelectionExpr(expr, { namedSelections: selections });
        const atoms = entry.glModel.selectedAtoms(spec);
        return extractResidueKeysFromAtoms(atoms);
      },
      resolveAtoms(expr: string, sessionId: string): AtomRef[] {
        const entry = glModelsRef.current.get(sessionId);
        if (!entry) throw new Error("Object is no longer available in the viewer.");
        const spec = parseSelectionExpr(expr, { namedSelections: selections });
        return entry.glModel.selectedAtoms(spec).map((atom: any) => atomReference(atom, sessionId));
      },
      focusInteraction(pair: InteractionPair) {
        stopSpin();
        zoomToPoints([pair.a, pair.b], pair.distance);
      },
      resolveSelectionForSave(expr: string, sessionId?: string): ResidueKey[] {
        const targetId = sessionId || activeSessionId;
        const entry = glModelsRef.current.get(targetId);
        if (!entry) return [];
        const spec = parseSelectionExpr(expr, { namedSelections: selections });
        const matched = entry.glModel.selectedAtoms(spec) || [];
        const allAtoms = entry.glModel.selectedAtoms({}) || [];
        return extractSaveResidueFiltersFromAtoms(matched, allAtoms);
      },
      countSelection(expr: string, sessionId?: string): { atoms: number; residues: number } {
        const spec = parseSelectionExpr(expr || "all", { namedSelections: selections });
        const targets = sessionId
          ? [glModelsRef.current.get(sessionId)].filter((e): e is { glModel: any; version: number } => Boolean(e))
          : objects
              .filter((o) => o.visible)
              .map((o) => glModelsRef.current.get(o.session.session_id))
              .filter((e): e is { glModel: any; version: number } => Boolean(e));

        let atomCount = 0;
        const resSet = new Set<string>();
        targets.forEach((entry, idx) => {
          const atoms = entry.glModel.selectedAtoms(spec);
          atomCount += atoms.length;
          for (const a of atoms) {
            resSet.add(`${idx}:${a.chain ?? ""}:${a.resi ?? ""}:${a.resn ?? ""}`);
          }
        });
        return { atoms: atomCount, residues: resSet.size };
      },
      firstAtomPoint(expr: string, sessionId?: string, preferredAtom: "CA" | "CB" = "CA") {
        const targetId = sessionId || activeSessionId;
        const entry = glModelsRef.current.get(targetId);
        if (!entry) return null;
        const spec = parseSelectionExpr(expr, { namedSelections: selections });
        const atoms = entry.glModel.selectedAtoms(spec);
        if (!atoms || atoms.length === 0) return null;
        const chosen =
          atoms.find((a: any) => String(a?.atom || "") === preferredAtom) ||
          atoms.find((a: any) => String(a?.atom || "") === "CA") ||
          atoms[0];
        return measurePoint(chosen, targetId);
      },
      capturePngDataUrl(highRes = false): string | null {
        const viewer = viewerRef.current;
        if (!viewer) return null;
        if (highRes && containerRef.current) {
          const cw = containerRef.current.clientWidth;
          const ch = containerRef.current.clientHeight;
          const renderer = (viewer as any)?.renderer || (viewer as any)?.glrenderer;
          if (cw > 0 && ch > 0 && renderer && typeof renderer.setSize === "function") {
            try {
              renderer.setSize(cw * 2, ch * 2, false);
              viewer.render();
              const uri = typeof viewer.pngURI === "function" ? viewer.pngURI() : null;
              return uri;
            } catch {
              // fallback below
            } finally {
              try {
                viewer.resize();
                viewer.render();
              } catch {
                // ignore restore error
              }
            }
          }
        }
        viewer.render();
        return typeof viewer.pngURI === "function" ? viewer.pngURI() : null;
      },
    }));

    return (
      <div
        data-testid="workbench-canvas"
        onPointerDownCapture={(e) => {
          // Portaled context-menu events also arrive here (React tree); ignore them.
          if (menuRef.current?.contains(e.target as Node)) return;
          stopSpin();
          cancelCameraAnim();
          clearFlickTracking();
          if (
            e.button === 0 &&
            spinInertiaRef.current &&
            !e.ctrlKey &&
            !e.shiftKey &&
            !e.altKey &&
            !e.metaKey &&
            containerRef.current?.contains(e.target as Node) &&
            viewerRef.current
          ) {
            const cur = readNormalizedView(viewerRef.current);
            flickTrackingRef.current = true;
            flickSamplesRef.current = [
              { t: performance.now(), q: [cur[4], cur[5], cur[6], cur[7]] },
            ];
            const finishFlick = (allowSpin: boolean) => {
              const trackedSamples = flickSamplesRef.current.slice();
              window.removeEventListener("pointerup", onUp, true);
              window.removeEventListener("pointercancel", onCancel, true);
              flickCleanupRef.current = null;
              flickTrackingRef.current = false;
              flickSamplesRef.current = [];
              if (
                !allowSpin ||
                !spinInertiaRef.current ||
                objectsRef.current.length === 0 ||
                (typeof document !== "undefined" && document.hidden)
              ) {
                return;
              }
              const spin = computeFlickSpinVelocity(trackedSamples, performance.now());
              if (spin) {
                startSpin(spin.axis, spin.speedRadPerSec);
              }
            };
            const onUp = () => finishFlick(true);
            const onCancel = () => finishFlick(false);
            flickCleanupRef.current = () => {
              window.removeEventListener("pointerup", onUp, true);
              window.removeEventListener("pointercancel", onCancel, true);
            };
            window.addEventListener("pointerup", onUp, true);
            window.addEventListener("pointercancel", onCancel, true);
          }
        }}
        onMouseDownCapture={(e) => {
          if (menuRef.current?.contains(e.target as Node)) return;
          cancelCameraAnim();
          if (e.button === 0) {
            leftDownPosRef.current = { x: e.clientX, y: e.clientY };
            atomHitRef.current = false;
          }
          if (e.button === 2) {
            rightDownPosRef.current = { x: e.clientX, y: e.clientY };
          } else if (ctxMenu && menuRef.current && !menuRef.current.contains(e.target as Node)) {
            setCtxMenu(null);
          }
        }}
        onMouseUp={(e) => {
          if (e.button !== 0) return;
          const down = leftDownPosRef.current;
          leftDownPosRef.current = null;
          if (!down || callbacksRef.current.mouseMode !== "pick") return;
          if (!containerRef.current?.contains(e.target as Node)) return;
          if (Math.hypot(e.clientX - down.x, e.clientY - down.y) >= 4) return; // drag, not a click
          // A Ctrl/Cmd click that misses keeps the (sele) being built (guard against slips).
          const keepSele = e.ctrlKey || e.metaKey;
          // 3Dmol resolves the atom hit in its own mouseup handler; check after it has run.
          window.setTimeout(() => {
            if (!atomHitRef.current && !keepSele) callbacksRef.current.onPickEmpty?.();
            atomHitRef.current = false;
          }, 0);
        }}
        onWheelCapture={() => cancelCameraAnim()}
        onTouchStartCapture={() => cancelCameraAnim()}
        onContextMenu={(e) => {
          e.preventDefault();
          e.stopPropagation();
          const down = rightDownPosRef.current;
          rightDownPosRef.current = null;
          const dist = down ? Math.hypot(e.clientX - down.x, e.clientY - down.y) : 0;
          if (dist >= 5) return;
          // Menu is portaled to <body> (an ancestor uses CSS `contain`, which would turn
          // position:fixed into container-relative), so raw clientX/Y land exactly at the cursor.
          setCtxMenu(clampMenuPosition(e.clientX, e.clientY, 212, 296, window.innerWidth, window.innerHeight));
        }}
        onDragOver={(e) => {
          e.preventDefault();
          e.stopPropagation();
        }}
        onDrop={(e) => {
          e.preventDefault();
          e.stopPropagation();
          const files = Array.from(e.dataTransfer.files || []);
          if (files.length > 0) onDropFiles(files);
        }}
        className="relative flex-1 min-h-[280px] bg-black"
      >
        <div ref={containerRef} className="h-full w-full"
          style={suspendResize ? { userSelect: "none", pointerEvents: "none" } : undefined} />
        {loadingMessage && (
          <div
            data-testid="viewer-loading-indicator"
            className="pointer-events-none absolute top-3 left-1/2 z-20 flex -translate-x-1/2 items-center gap-2 rounded-md border border-line bg-panel/95 px-3.5 py-1.5 text-[11px] font-medium text-ink shadow-lg shadow-black/40"
          >
            <span className="h-3 w-3 animate-spin rounded-full border-2 border-copper border-t-transparent" />
            <span>{loadingMessage}</span>
          </div>
        )}
        {showAxes && (
          <div
            data-testid="axis-gizmo"
            title="3D Orientation Axes (x=Red, y=Green, z=Blue)"
            className="pointer-events-none absolute bottom-2.5 left-2.5 z-10 select-none rounded-md border border-line-strong/70 bg-well/55 p-0.5"
          >
            <canvas
              ref={axisCanvasRef}
              width={92}
              height={92}
              style={{ width: 92, height: 92, display: "block" }}
            />
          </div>
        )}
        {objects.length === 0 && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <div className="rounded border border-line bg-panel/90 px-5 py-4 text-center text-xs text-ink-2">
              <div className="font-medium text-ink">Eumbra — Fovea 3D Workbench</div>
              <div className="mt-1 text-ink-2">
                Drop a structure (.pdb, .cif, .gz, .sdf, .mol2, .gro) or `.eumbra` session, click{" "}
                <span className="text-copper-hi">Open File</span>, or fetch by PDB / UniProt ID.
              </div>
              {lastRecentSession && onResumeLastSession && (
                <div className="pointer-events-auto mt-3 flex justify-center">
                  <button
                    type="button"
                    data-testid="resume-last-session-btn"
                    onClick={onResumeLastSession}
                    title={lastRecentSession.path}
                    className="border border-copper/60 bg-lift px-3 py-1.5 text-[11px] font-medium text-ink hover:border-copper hover:bg-line"
                  >
                    Resume Last Session ({lastRecentSession.name})
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
        {ctxMenu &&
          typeof document !== "undefined" &&
          createPortal(
          <div
            ref={menuRef}
            data-testid="viewport-context-menu"
            style={{ left: ctxMenu.x, top: ctxMenu.y }}
            // React bubbles portal events to the canvas wrapper; keep them inside the menu so a
            // right-click on the menu does not reopen it and clicks never reach viewport handlers.
            onContextMenu={(e) => {
              e.preventDefault();
              e.stopPropagation();
            }}
            onMouseUp={(e) => e.stopPropagation()}
            onDragOver={(e) => e.stopPropagation()}
            onDrop={(e) => e.stopPropagation()}
            className="fixed z-50 min-w-[208px] select-none border border-line-strong bg-raised py-1 text-[11px] text-ink rounded-lg shadow-lg shadow-black/40"
          >
            <button
              type="button"
              onClick={() => {
                performOrient();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-lift"
            >
              <span>Orient (Visible)</span>
            </button>
            <button
              type="button"
              onClick={() => {
                performZoom();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-lift"
            >
              <span>Zoom (Visible)</span>
            </button>
            <button
              type="button"
              onClick={() => {
                performResetView();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-lift"
            >
              <span>Reset View</span>
            </button>

            <div className="my-1 border-t border-line" />

            <button
              type="button"
              onClick={() => {
                onShowAllObjects?.();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-lift"
            >
              <span>Show All</span>
            </button>
            <button
              type="button"
              onClick={() => {
                onHideAllObjects?.();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-lift"
            >
              <span>Hide All</span>
            </button>

            <div className="px-3 py-1.5">
              <div className="mb-1 text-[10px] font-medium text-ink-3">
                Background
              </div>
              <div className="flex items-center gap-1">
                {BG_MENU_CHOICES.map((bg) => {
                  const active = bgColor.trim().toLowerCase() === bg.hex;
                  return (
                    <button
                      key={bg.hex}
                      type="button"
                      onClick={() => {
                        onChangeBgColor?.(bg.hex);
                        setCtxMenu(null);
                      }}
                      className={`flex flex-1 items-center justify-center gap-1 border px-1.5 py-0.5 text-[10px] transition ${
                        active
                          ? "border-copper bg-lift text-ink"
                          : "border-line bg-panel text-ink-2 hover:border-line-strong hover:text-ink"
                      }`}
                    >
                      <span
                        className={`inline-block h-2 w-2 border border-line-strong ${bg.swatchClass}`}
                      />
                      <span>{bg.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="my-1 border-t border-line" />

            <button
              type="button"
              onClick={() => {
                setCtxMenu(null);
                onSaveHighResPng?.();
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-lift"
            >
              <span>Save PNG (High-Res)</span>
            </button>

            <div className="my-1 border-t border-line" />

            <button
              type="button"
              onClick={() => {
                setCtxMenu(null);
                onDeleteAll?.();
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left text-danger hover:bg-danger-wash"
            >
              <span>Delete All</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setCtxMenu(null);
                onReinitialize?.();
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left text-danger hover:bg-danger-wash"
            >
              <span>Reinitialize</span>
            </button>
          </div>,
          document.body
        )}
      </div>
    );
  }
);

export default memo(WorkbenchViewer);
