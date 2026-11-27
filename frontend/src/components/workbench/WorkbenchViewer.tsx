import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import * as $3Dmol from "3dmol";
import {
  computeCameraFitView,
  computeGeometricCenter,
  computeOrientQuaternion,
  easeOutCubic,
  interpolateView,
  type Quat4,
  type View8,
} from "../../lib/cameraMath";
import {
  makePymolChainColorFunc,
  makePymolElementColorFunc,
  makePymolRainbowColorFunc,
  makeVmdSsColorFunc,
  pymolSsColorFunc,
} from "../../lib/pymolColors";
import {
  extractResidueKeysFromAtoms,
  occludedChainsFor,
  parseSelectionExpr,
  residuesToSpec,
  type SelectionContext,
} from "../../lib/selection";
import type {
  EditorChain,
  MouseMode,
  NamedSelection,
  ResidueKey,
  VisualPreset,
  WorkbenchObject,
  WorkbenchRepLayer,
} from "../../types/api";

export interface DistanceMeasurement {
  name?: string;
  a: { x: number; y: number; z: number; label: string };
  b: { x: number; y: number; z: number; label: string };
  distance: number;
}

export interface WorkbenchViewerHandle {
  zoomTo: (spec?: Record<string, any>, sessionId?: string) => void;
  center: (spec?: Record<string, any>, sessionId?: string) => void;
  orient: (sessionId?: string, spec?: Record<string, any>) => void;
  resetView: () => void;
  turn: (axis: "x" | "y" | "z", degrees: number) => void;
  move: (axis: "x" | "y" | "z", amount: number) => void;
  toggleRock: () => boolean;
  clip: (mode: "slab" | "near" | "far", value: number) => void;
  getView: () => number[];
  setView: (vals: number[]) => void;
  animateView: (vals: number[], durationMs?: number) => void;
  setBackground: (hex: string) => void;
  resize: () => void;
  resolveSelection: (expr: string, sessionId?: string) => ResidueKey[];
  countSelection: (expr: string, sessionId?: string) => { atoms: number; residues: number };
  firstAtomPoint: (
    expr: string,
    sessionId?: string,
    preferredAtom?: "CA" | "CB"
  ) => { x: number; y: number; z: number; label: string } | null;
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
  onPickAtom: (info: {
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
  onMeasurePoint: (pt: { x: number; y: number; z: number; label: string }) => void;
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
}

function plddtColor(atom: any): string {
  const b = Number(atom?.b ?? 0);
  if (b >= 90) return "#0053D6";
  if (b >= 70) return "#65CBF3";
  if (b >= 50) return "#FFDB13";
  return "#FF7D45";
}

function isLightBg(hex: string): boolean {
  const clean = (hex || "").trim().toLowerCase();
  return clean === "#ffffff" || clean === "#f8fafc";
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
  obj: WorkbenchObject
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
          isHetLayer ? "#f5deb3" : layer.solidColor || obj.baseColor || "#26e626"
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
    case "rainbow":
      return { colorfunc: makePymolRainbowColorFunc(obj.session.chains) };
    case "solid":
      return { color: layer.solidColor || obj.baseColor || "#26e626" };
  }
}

function syncModelSecondaryStructure(glModel: any, chains: EditorChain[]): void {
  if (!chains || chains.length === 0) return;
  const ssLookup = new Map<string, string>();
  const seqLookup = new Map<string, string>();
  let anySs = false;
  for (const ch of chains) {
    const chKey = ch.name.trim();
    for (const r of ch.residues) {
      if (!r.ss) continue;
      anySs = true;
      const mapped = r.ss === "H" || r.ss === "G" ? "h" : r.ss === "E" ? "s" : "c";
      const ic = (r.icode || "").trim();
      ssLookup.set(`${chKey}:${r.seq}:${ic}`, mapped);
      seqLookup.set(`${chKey}:${r.seq}`, mapped);
    }
  }
  if (!anySs) return;
  try {
    const atoms = glModel.selectedAtoms({});
    for (const atom of atoms) {
      const ch = String(atom?.chain || "").trim();
      const resi = Number(atom?.resi);
      const ic = String(atom?.icode || "").trim();
      const mapped = ssLookup.get(`${ch}:${resi}:${ic}`) || seqLookup.get(`${ch}:${resi}`);
      if (mapped) atom.ss = mapped;
    }
  } catch {
    // ignore if selectedAtoms fails
  }
}

function rotateVecByQuat(
  vx: number,
  vy: number,
  vz: number,
  qx: number,
  qy: number,
  qz: number,
  qw: number
): [number, number, number] {
  const tx = 2 * (qy * vz - qz * vy);
  const ty = 2 * (qz * vx - qx * vz);
  const tz = 2 * (qx * vy - qy * vx);
  return [
    vx + qw * tx + (qy * tz - qz * ty),
    vy + qw * ty + (qz * tx - qx * tz),
    vz + qw * tz + (qx * ty - qy * tx),
  ];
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

const BG_MENU_CHOICES: Array<{ label: string; hex: string; swatchClass: string }> = [
  { label: "Black", hex: "#000000", swatchClass: "bg-black" },
  { label: "Espresso", hex: "#0e0b0a", swatchClass: "bg-[#0e0b0a]" },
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
    },
    ref
  ) {
    const containerRef = useRef<HTMLDivElement | null>(null);
    const axisSvgRef = useRef<SVGSVGElement | null>(null);
    const menuRef = useRef<HTMLDivElement | null>(null);
    const viewerRef = useRef<any>(null);
    const glModelsRef = useRef<Map<string, { glModel: any; version: number; clickable?: boolean }>>(new Map());
    const renderGenRef = useRef(0);
    const rockRafRef = useRef<number | null>(null);
    const rockActiveRef = useRef(false);
    const animRafRef = useRef<number | null>(null);
    const slabChangedRef = useRef(false);
    const rightDownPosRef = useRef<{ x: number; y: number } | null>(null);
    const [ctxMenu, setCtxMenu] = useState<{ x: number; y: number } | null>(null);
    const objectsRef = useRef<WorkbenchObject[]>(objects);
    objectsRef.current = objects;
    const showAxesRef = useRef(showAxes);
    showAxesRef.current = showAxes;
    const callbacksRef = useRef({ mouseMode, onPickAtom, onMeasurePoint });
    callbacksRef.current = { mouseMode, onPickAtom, onMeasurePoint };

    const updateGizmoFromView = (view?: number[]) => {
      const svg = axisSvgRef.current;
      if (!svg || !showAxesRef.current) return;
      const v = view && view.length >= 8 ? view : [0, 0, 0, 0, 0, 0, 0, 1];
      const qx = Number(v[4] ?? 0);
      const qy = Number(v[5] ?? 0);
      const qz = Number(v[6] ?? 0);
      const qw = Number(v[7] ?? 1);

      const cx = 36;
      const cy = 36;
      const len = 24;
      const axes: Array<{ id: string; vec: [number, number, number] }> = [
        { id: "X", vec: rotateVecByQuat(1, 0, 0, qx, qy, qz, qw) },
        { id: "Y", vec: rotateVecByQuat(0, 1, 0, qx, qy, qz, qw) },
        { id: "Z", vec: rotateVecByQuat(0, 0, 1, qx, qy, qz, qw) },
      ];
      axes.sort((a, b) => a.vec[2] - b.vec[2]);

      for (const ax of axes) {
        const line = svg.querySelector(`[data-axis-line="${ax.id}"]`) as SVGLineElement | null;
        const text = svg.querySelector(`[data-axis-label="${ax.id}"]`) as SVGTextElement | null;
        const [rx, ry] = ax.vec;
        const ex = cx + rx * len;
        const ey = cy - ry * len;
        const lx = cx + rx * (len + 8);
        const ly = cy - ry * (len + 8) + 3;
        if (line) {
          line.setAttribute("x2", ex.toFixed(1));
          line.setAttribute("y2", ey.toFixed(1));
          svg.appendChild(line);
        }
        if (text) {
          text.setAttribute("x", lx.toFixed(1));
          text.setAttribute("y", ly.toFixed(1));
          svg.appendChild(text);
        }
      }
      const originDot = svg.querySelector('[data-axis-origin="1"]');
      if (originDot) svg.appendChild(originDot);
    };

    const stopRock = () => {
      rockActiveRef.current = false;
      if (rockRafRef.current !== null) {
        cancelAnimationFrame(rockRafRef.current);
        rockRafRef.current = null;
      }
    };

    const cancelCameraAnim = () => {
      if (animRafRef.current !== null) {
        cancelAnimationFrame(animRafRef.current);
        animRafRef.current = null;
      }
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
      opts: { durationMs?: number; targetSlab?: [number, number] } = {}
    ) => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      stopRock();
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
        const eased = easeOutCubic(clampedT);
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
          return;
        }
        const rawT = (now - t0) / durationMs;
        if (rawT >= 1) {
          animRafRef.current = null;
          applyFrame(1);
          return;
        }
        applyFrame(rawT);
        animRafRef.current = requestAnimationFrame(step);
      };

      animRafRef.current = requestAnimationFrame(step);
    };

    const performZoom = (spec?: Record<string, any>, sessionId?: string) => {
      const viewer = viewerRef.current;
      if (!viewer) return;
      const { atoms, sceneSpan } = collectCameraAtoms(spec, sessionId);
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

    useEffect(() => {
      if (!ctxMenu) return;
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
      };
    }, [ctxMenu]);

    useEffect(() => {
      if (!containerRef.current) return;
      try {
        ($3Dmol as any).setSyncSurface?.(true);
      } catch {
        // ignore if unavailable
      }
      const viewer = $3Dmol.createViewer(containerRef.current, {
        backgroundColor: bgColor || "#000000",
        antialias: true,
      });
      applyDepthFog(viewer, bgColor || "#000000");
      try {
        viewer.setViewChangeCallback?.((view: number[]) => {
          updateGizmoFromView(view);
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

      let resizeRaf: number | null = null;
      const ro = new ResizeObserver(() => {
        if (resizeRaf !== null) return;
        resizeRaf = requestAnimationFrame(() => {
          resizeRaf = null;
          try {
            viewer.resize();
            viewer.render();
            updateGizmoFromView(viewer.getView?.());
          } catch {
            // ignore if unmounting
          }
        });
      });
      ro.observe(containerRef.current);

      return () => {
        stopRock();
        cancelCameraAnim();
        if (resizeRaf !== null) cancelAnimationFrame(resizeRaf);
        ro.disconnect();
        glModelsRef.current.clear();
        viewerRef.current = null;
      };
    }, []);

    useEffect(() => {
      if (!viewerRef.current) return;
      viewerRef.current.setBackgroundColor(bgColor || "#000000");
      applyDepthFog(viewerRef.current, bgColor || "#000000");
      if (glModelsRef.current.size > 0) {
        viewerRef.current.render();
      }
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

    useEffect(() => {
      const viewer = viewerRef.current;
      if (!viewer) return;

      const gen = ++renderGenRef.current;
      const wasEmptyScene = glModelsRef.current.size === 0;
      const currentIds = new Set(objects.map((o) => o.session.session_id));
      let addedNewModel = false;

      // Remove closed objects
      for (const [sid, entry] of Array.from(glModelsRef.current.entries())) {
        if (!currentIds.has(sid)) {
          viewer.removeModel(entry.glModel);
          glModelsRef.current.delete(sid);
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
          const cartoonQuality = atomCount > 10000 ? 6 : atomCount > 4000 ? 10 : 14;
          const glModel = viewer.addModel(obj.session.data, obj.session.format, {
            cartoonQuality,
          });
          syncModelSecondaryStructure(glModel, obj.session.chains);
          glModelsRef.current.set(sid, { glModel, version: obj.version });
        }
      }

      // Re-render all representations, surfaces, selections, labels, and measurements
      viewer.removeAllSurfaces();
      viewer.removeAllLabels();
      viewer.removeAllShapes();

      const selCtx: SelectionContext = { namedSelections: selections };

      for (const obj of objects) {
        const entry = glModelsRef.current.get(obj.session.session_id);
        if (!entry) continue;
        const { glModel } = entry;

        glModel.setStyle({}, {});

        // Clickable handler (skip 10k+ atom iteration when already in the desired state)
        const clickable = mouseMode !== "rotate";
        if (entry.clickable !== clickable && (entry.clickable !== undefined || clickable)) {
          glModel.setClickable({}, clickable, (atom: any) => {
            if (!atom) return;
            const modeNow = callbacksRef.current.mouseMode;
            if (modeNow === "pick") {
              callbacksRef.current.onPickAtom({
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
              callbacksRef.current.onMeasurePoint({
                x: Number(atom.x || 0),
                y: Number(atom.y || 0),
                z: Number(atom.z || 0),
                label: `${atom.chain || ""}:${atom.resn || ""}${atom.resi || ""}.${atom.atom || ""}`,
              });
            }
          });
        }
        entry.clickable = clickable;

        if (!obj.visible) continue;

        const isSmallMol = SMALL_MOL_FORMATS.has(obj.session.format.toLowerCase());
        const seleObj = selections["sele"];
        const hasActiveSeleOnObj = Boolean(
          seleObj &&
            seleObj.visible &&
            seleObj.residues.length > 0 &&
            obj.session.session_id === activeSessionId
        );

        const visibleSurfaceLayers = obj.layers.filter((l) => l.visible && l.method === "surface");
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

          const colProps = buildLayerColorProps(layer, obj);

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
            const effOpacity = hasActiveSeleOnObj
              ? Math.min(layer.opacity, 0.78)
              : layer.opacity;
            const surfStyle = { opacity: effOpacity, ...colProps };
            viewer.addSurface(
              surfType,
              surfStyle,
              { model: glModel, ...effectiveSurfSpec },
              { model: glModel },
              undefined,
              () => {
                if (renderGenRef.current === gen && viewerRef.current) {
                  viewerRef.current.render();
                }
              }
            );
          } else if (isSmallMol || layer.method === "ball_stick") {
            clearIfDrawn(["stick", "sphere"]);
            glModel.setStyle(
              selSpec,
              {
                stick: { radius: 0.16, opacity: layer.opacity, ...colProps },
                sphere: { scale: 0.26, opacity: layer.opacity, ...colProps },
              },
              true
            );
          } else if (layer.method === "stick") {
            clearIfDrawn(["stick"]);
            glModel.setStyle(
              selSpec,
              { stick: { radius: 0.18, opacity: layer.opacity, ...colProps } },
              true
            );
          } else if (layer.method === "cartoon") {
            const useVmdRibbon = activePreset === "vmd" || layer.colorMethod === "ss_vmd";
            clearIfDrawn(["cartoon"]);
            glModel.setStyle(
              selSpec,
              {
                cartoon: {
                  thickness: useVmdRibbon ? 0.50 : 0.45,
                  arrows: true,
                  tubes: false,
                  opacity: layer.opacity,
                  ...colProps,
                },
              },
              true
            );
          } else if (layer.method === "line") {
            clearIfDrawn(["line"]);
            glModel.setStyle(
              selSpec,
              { line: { linewidth: 1.5, opacity: layer.opacity, ...colProps } },
              true
            );
          } else if (layer.method === "sphere") {
            clearIfDrawn(["sphere"]);
            glModel.setStyle(
              selSpec,
              { sphere: { scale: 1.0, opacity: layer.opacity, ...colProps } },
              true
            );
          }
        }

        // Overlay active selection highlight on active object
        if (hasActiveSeleOnObj && seleObj) {
          const seleSpec = residuesToSpec(seleObj.residues);
          glModel.setStyle(
            seleSpec,
            {
              stick: { radius: 0.26, color: "#f472b6" },
              sphere: { scale: 0.42, color: "#f472b6" },
            },
            true
          );
        }

        // Other visible named selections
        for (const ns of Object.values(selections)) {
          if (ns.name === "sele" || !ns.visible || ns.residues.length === 0) continue;
          if (obj.session.session_id === activeSessionId) {
            glModel.setStyle(
              residuesToSpec(ns.residues),
              { stick: { radius: 0.22, color: "#e879f9" } },
              true
            );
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

      // Dashed distance measurements
      for (const m of measurements) {
        const segments = 9;
        for (let idx = 0; idx < segments; idx += 2) {
          const t0 = idx / segments;
          const t1 = Math.min(1, (idx + 1) / segments);
          viewer.addCylinder({
            start: {
              x: m.a.x + (m.b.x - m.a.x) * t0,
              y: m.a.y + (m.b.y - m.a.y) * t0,
              z: m.a.z + (m.b.z - m.a.z) * t0,
            },
            end: {
              x: m.a.x + (m.b.x - m.a.x) * t1,
              y: m.a.y + (m.b.y - m.a.y) * t1,
              z: m.a.z + (m.b.z - m.a.z) * t1,
            },
            radius: 0.06,
            color: "#facc15",
            fromCap: 1,
            toCap: 1,
          });
        }
        viewer.addLabel(`${m.name ? `${m.name}: ` : ""}${m.distance.toFixed(2)} Å`, {
          position: {
            x: (m.a.x + m.b.x) / 2,
            y: (m.a.y + m.b.y) / 2,
            z: (m.a.z + m.b.z) / 2,
          },
          font: "Consolas",
          fontSize: 12,
          fontColor: "#fef08a",
          backgroundColor: "#111215",
          backgroundOpacity: 0.85,
          borderColor: "#facc15",
          borderThickness: 1,
        });
      }

      if (wasEmptyScene && addedNewModel && objects.length > 0) {
        viewer.zoomTo();
      }
      viewer.render();
      updateGizmoFromView(viewer.getView?.());
    }, [objects, activeSessionId, selections, mouseMode, measurements, activePreset]);

    useImperativeHandle(ref, () => ({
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
      toggleRock(): boolean {
        if (rockActiveRef.current) {
          stopRock();
          return false;
        }
        const viewer = viewerRef.current;
        if (!viewer) return false;
        cancelCameraAnim();
        rockActiveRef.current = true;
        let lastTs = performance.now();
        let phase = 0;
        const step = (now: number) => {
          if (!rockActiveRef.current || !viewerRef.current) return;
          const dt = Math.min(0.08, (now - lastTs) / 1000);
          lastTs = now;
          phase += dt * 2.2;
          const dDeg = Math.cos(phase) * 0.45;
          try {
            viewerRef.current.rotate(dDeg, "y");
            viewerRef.current.render();
          } catch {
            stopRock();
            return;
          }
          rockRafRef.current = requestAnimationFrame(step);
        };
        rockRafRef.current = requestAnimationFrame(step);
        return true;
      },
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
        const viewer = viewerRef.current;
        if (!viewer) return;
        try {
          viewer.resize();
          viewer.render();
        } catch {
          // ignore
        }
      },
      resolveSelection(expr: string, sessionId?: string): ResidueKey[] {
        const targetId = sessionId || activeSessionId;
        const entry = glModelsRef.current.get(targetId);
        if (!entry) return [];
        const spec = parseSelectionExpr(expr, { namedSelections: selections });
        const atoms = entry.glModel.selectedAtoms(spec);
        return extractResidueKeysFromAtoms(atoms);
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
        return {
          x: Number(chosen.x || 0),
          y: Number(chosen.y || 0),
          z: Number(chosen.z || 0),
          label: `${chosen.chain || ""}:${chosen.resn || ""}${chosen.resi || ""}.${chosen.atom || ""}`,
        };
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
        onMouseDownCapture={(e) => {
          cancelCameraAnim();
          if (e.button === 2) {
            rightDownPosRef.current = { x: e.clientX, y: e.clientY };
          } else if (ctxMenu && menuRef.current && !menuRef.current.contains(e.target as Node)) {
            setCtxMenu(null);
          }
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
          const menuW = 212;
          const menuH = 296;
          const x = Math.max(8, Math.min(e.clientX, window.innerWidth - menuW - 8));
          const y = Math.max(8, Math.min(e.clientY, window.innerHeight - menuH - 8));
          setCtxMenu({ x, y });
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
        <div ref={containerRef} className="h-full w-full" />
        {loadingMessage && (
          <div
            data-testid="viewer-loading-indicator"
            className="pointer-events-none absolute top-3 left-1/2 z-20 flex -translate-x-1/2 items-center gap-2 rounded-full border border-[#c68b59]/60 bg-[#161210]/95 px-3.5 py-1.5 text-[11px] font-medium text-[#f2eae4] shadow-xl backdrop-blur-sm"
          >
            <span className="h-3 w-3 animate-spin rounded-full border-2 border-[#c68b59] border-t-transparent" />
            <span>{loadingMessage}</span>
          </div>
        )}
        {showAxes && (
          <div
            data-testid="axis-gizmo"
            title="World Orientation Triad (X=Red, Y=Green, Z=Blue)"
            className="pointer-events-none absolute bottom-2.5 left-2.5 z-10 select-none rounded border border-white/10 bg-black/45 p-0.5 backdrop-blur-[1px]"
          >
            <svg ref={axisSvgRef} width="72" height="72" viewBox="0 0 72 72">
              <line
                data-axis-line="X"
                x1="36"
                y1="36"
                x2="60"
                y2="36"
                stroke="#ff3b30"
                strokeWidth="2.2"
                strokeLinecap="round"
              />
              <text
                data-axis-label="X"
                x="68"
                y="39"
                textAnchor="middle"
                fill="#ff3b30"
                fontSize="10"
                fontFamily="Consolas, monospace"
                fontWeight="700"
              >
                X
              </text>
              <line
                data-axis-line="Y"
                x1="36"
                y1="36"
                x2="36"
                y2="12"
                stroke="#26e626"
                strokeWidth="2.2"
                strokeLinecap="round"
              />
              <text
                data-axis-label="Y"
                x="36"
                y="7"
                textAnchor="middle"
                fill="#26e626"
                fontSize="10"
                fontFamily="Consolas, monospace"
                fontWeight="700"
              >
                Y
              </text>
              <line
                data-axis-line="Z"
                x1="36"
                y1="36"
                x2="36"
                y2="36"
                stroke="#3b82f6"
                strokeWidth="2.2"
                strokeLinecap="round"
              />
              <text
                data-axis-label="Z"
                x="36"
                y="39"
                textAnchor="middle"
                fill="#3b82f6"
                fontSize="10"
                fontFamily="Consolas, monospace"
                fontWeight="700"
              >
                Z
              </text>
              <circle data-axis-origin="1" cx="36" cy="36" r="2.4" fill="#e2e8f0" />
            </svg>
          </div>
        )}
        {objects.length === 0 && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <div className="border border-[#362b24] bg-[#161210]/90 px-5 py-4 text-center text-xs text-[#b0a195]">
              <div className="font-semibold text-[#f2eae4]">Eumbra — Fovea 3D Workbench</div>
              <div className="mt-1 text-[#b0a195]">
                Drop a structure (.pdb, .cif, .gz, .sdf, .mol2, .gro) or `.eumbra` session, click{" "}
                <span className="text-[#d9a06c]">Open File</span>, or fetch by PDB / UniProt ID.
              </div>
              {lastRecentSession && onResumeLastSession && (
                <div className="pointer-events-auto mt-3 flex justify-center">
                  <button
                    type="button"
                    data-testid="resume-last-session-btn"
                    onClick={onResumeLastSession}
                    title={lastRecentSession.path}
                    className="border border-[#c68b59]/60 bg-[#2b231e] px-3 py-1.5 text-[11px] font-semibold text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#3a2e26]"
                  >
                    Resume Last Session ({lastRecentSession.name})
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
        {ctxMenu && (
          <div
            ref={menuRef}
            data-testid="viewport-context-menu"
            style={{ left: ctxMenu.x, top: ctxMenu.y }}
            onContextMenu={(e) => e.preventDefault()}
            className="fixed z-50 min-w-[208px] select-none border border-[#4a3b31] bg-[#201a16] py-1 text-[11px] text-[#f2eae4] shadow-2xl"
          >
            <button
              type="button"
              onClick={() => {
                performOrient();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-[#2b231e]"
            >
              <span>Orient (Visible)</span>
            </button>
            <button
              type="button"
              onClick={() => {
                performZoom();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-[#2b231e]"
            >
              <span>Zoom (Visible)</span>
            </button>
            <button
              type="button"
              onClick={() => {
                performResetView();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-[#2b231e]"
            >
              <span>Reset View</span>
            </button>

            <div className="my-1 border-t border-[#362b24]" />

            <button
              type="button"
              onClick={() => {
                onShowAllObjects?.();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-[#2b231e]"
            >
              <span>Show All</span>
            </button>
            <button
              type="button"
              onClick={() => {
                onHideAllObjects?.();
                setCtxMenu(null);
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-[#2b231e]"
            >
              <span>Hide All</span>
            </button>

            <div className="px-3 py-1.5">
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-[#7c6d62]">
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
                          ? "border-[#c68b59] bg-[#2b231e] text-[#f2eae4]"
                          : "border-[#362b24] bg-[#161210] text-[#b0a195] hover:border-[#4a3b31] hover:text-[#f2eae4]"
                      }`}
                    >
                      <span
                        className={`inline-block h-2 w-2 border border-[#4a3b31] ${bg.swatchClass}`}
                      />
                      <span>{bg.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="my-1 border-t border-[#362b24]" />

            <button
              type="button"
              onClick={() => {
                setCtxMenu(null);
                onSaveHighResPng?.();
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left hover:bg-[#2b231e]"
            >
              <span>Save PNG (High-Res)</span>
            </button>

            <div className="my-1 border-t border-[#362b24]" />

            <button
              type="button"
              onClick={() => {
                setCtxMenu(null);
                onDeleteAll?.();
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#e06c58] hover:bg-[#2f1814]"
            >
              <span>Delete All</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setCtxMenu(null);
                onReinitialize?.();
              }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#e06c58] hover:bg-[#2f1814]"
            >
              <span>Reinitialize</span>
            </button>
          </div>
        )}
      </div>
    );
  }
);

export default WorkbenchViewer;
