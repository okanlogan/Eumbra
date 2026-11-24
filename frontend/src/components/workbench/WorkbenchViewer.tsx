import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import * as $3Dmol from "3dmol";
import {
  makePymolChainColorFunc,
  makePymolElementColorFunc,
  makePymolRainbowColorFunc,
  makeVmdSsColorFunc,
  pymolSsColorFunc,
} from "../../lib/pymolColors";
import {
  extractResidueKeysFromAtoms,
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
  turn: (axis: "x" | "y" | "z", degrees: number) => void;
  move: (axis: "x" | "y" | "z", amount: number) => void;
  toggleRock: () => boolean;
  clip: (mode: "slab" | "near" | "far", value: number) => void;
  getView: () => number[];
  setView: (vals: number[]) => void;
  setBackground: (hex: string) => void;
  resize: () => void;
  resolveSelection: (expr: string, sessionId?: string) => ResidueKey[];
  countSelection: (expr: string, sessionId?: string) => { atoms: number; residues: number };
  firstAtomPoint: (
    expr: string,
    sessionId?: string,
    preferredAtom?: "CA" | "CB"
  ) => { x: number; y: number; z: number; label: string } | null;
  capturePngDataUrl: () => string | null;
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
    },
    ref
  ) {
    const containerRef = useRef<HTMLDivElement | null>(null);
    const axisSvgRef = useRef<SVGSVGElement | null>(null);
    const viewerRef = useRef<any>(null);
    const glModelsRef = useRef<Map<string, { glModel: any; version: number }>>(new Map());
    const renderGenRef = useRef(0);
    const rockRafRef = useRef<number | null>(null);
    const rockActiveRef = useRef(false);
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

      const ro = new ResizeObserver(() => {
        try {
          viewer.resize();
          viewer.render();
          updateGizmoFromView(viewer.getView?.());
        } catch {
          // ignore if unmounting
        }
      });
      ro.observe(containerRef.current);

      return () => {
        stopRock();
        ro.disconnect();
        glModelsRef.current.clear();
        viewerRef.current = null;
      };
    }, []);

    useEffect(() => {
      if (!viewerRef.current) return;
      viewerRef.current.setBackgroundColor(bgColor || "#000000");
      applyDepthFog(viewerRef.current, bgColor || "#000000");
      viewerRef.current.render();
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
        viewer.render();
      } catch {
        // ignore
      }
    }, [outlineMode]);

    useEffect(() => {
      const viewer = viewerRef.current;
      if (!viewer) return;

      const gen = ++renderGenRef.current;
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
          const glModel = viewer.addModel(obj.session.data, obj.session.format, {
            cartoonQuality: 16,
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

        // Clickable handler
        const clickable = mouseMode !== "rotate";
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

        if (!obj.visible) continue;

        const isSmallMol = SMALL_MOL_FORMATS.has(obj.session.format.toLowerCase());
        const seleObj = selections["sele"];
        const hasActiveSeleOnObj = Boolean(
          seleObj &&
            seleObj.visible &&
            seleObj.residues.length > 0 &&
            obj.session.session_id === activeSessionId
        );

        for (const layer of obj.layers) {
          if (!layer.visible) continue;
          let selSpec: Record<string, any> = {};
          try {
            selSpec = parseSelectionExpr(layer.selection, selCtx);
          } catch (err) {
            onWarning(err instanceof Error ? err.message : "Invalid selection");
            continue;
          }

          const colProps = buildLayerColorProps(layer, obj);

          if (layer.method === "surface") {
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
              { model: glModel, ...selSpec },
              undefined,
              undefined,
              () => {
                if (renderGenRef.current === gen && viewerRef.current) {
                  viewerRef.current.render();
                }
              }
            );
          } else if (isSmallMol || layer.method === "ball_stick") {
            glModel.setStyle(
              selSpec,
              {
                stick: { radius: 0.16, opacity: layer.opacity, ...colProps },
                sphere: { scale: 0.26, opacity: layer.opacity, ...colProps },
              },
              true
            );
          } else if (layer.method === "stick") {
            glModel.setStyle(
              selSpec,
              { stick: { radius: 0.18, opacity: layer.opacity, ...colProps } },
              true
            );
          } else if (layer.method === "cartoon") {
            const useVmdRibbon = activePreset === "vmd" || layer.colorMethod === "ss_vmd";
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
            glModel.setStyle(
              selSpec,
              { line: { linewidth: 1.5, opacity: layer.opacity, ...colProps } },
              true
            );
          } else if (layer.method === "sphere") {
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

      if (addedNewModel && objects.length > 0) {
        viewer.zoomTo();
      }
      viewer.render();
      updateGizmoFromView(viewer.getView?.());
    }, [objects, activeSessionId, selections, mouseMode, measurements, activePreset]);

    useImperativeHandle(ref, () => ({
      zoomTo(spec?: Record<string, any>, sessionId?: string) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        const entry = sessionId ? glModelsRef.current.get(sessionId) : undefined;
        if (entry) {
          viewer.zoomTo({ model: entry.glModel, ...(spec || {}) });
        } else {
          viewer.zoomTo(spec || {});
        }
        viewer.render();
      },
      center(spec?: Record<string, any>, sessionId?: string) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        const entry = sessionId ? glModelsRef.current.get(sessionId) : undefined;
        const target = entry ? { model: entry.glModel, ...(spec || {}) } : spec || {};
        if (typeof viewer.center === "function") {
          viewer.center(target);
        } else {
          viewer.zoomTo(target);
        }
        viewer.render();
      },
      orient(sessionId?: string, spec?: Record<string, any>) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        const entry = sessionId ? glModelsRef.current.get(sessionId) : undefined;
        if (entry) {
          viewer.zoomTo({ model: entry.glModel, ...(spec || {}) });
        } else {
          viewer.zoomTo(spec || {});
        }
        viewer.render();
        updateGizmoFromView(viewer.getView?.());
      },
      turn(axis: "x" | "y" | "z", degrees: number) {
        const viewer = viewerRef.current;
        if (!viewer) return;
        viewer.rotate(degrees, axis);
        viewer.render();
        updateGizmoFromView(viewer.getView?.());
      },
      move(axis: "x" | "y" | "z", amount: number) {
        const viewer = viewerRef.current;
        if (!viewer) return;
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
        viewer.setView(vals);
        viewer.render();
        updateGizmoFromView(viewer.getView?.());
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
      capturePngDataUrl(): string | null {
        const viewer = viewerRef.current;
        if (!viewer) return null;
        viewer.render();
        return typeof viewer.pngURI === "function" ? viewer.pngURI() : null;
      },
    }));

    return (
      <div
        data-testid="workbench-canvas"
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
                Drop a structure (.pdb, .cif, .gz, .sdf, .mol2, .gro), click{" "}
                <span className="text-[#d9a06c]">Open File</span>, or fetch by PDB / UniProt ID.
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }
);

export default WorkbenchViewer;
