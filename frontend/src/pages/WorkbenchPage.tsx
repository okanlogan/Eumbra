import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { BarChart3, FolderOpen, Redo2, Save, Undo2 } from "lucide-react";
import FetchBox from "../components/viewer/FetchBox";
import CommandConsole, { type ConsoleEntry } from "../components/workbench/CommandConsole";
import MenuBar from "../components/workbench/MenuBar";
import ObjectsPanel from "../components/workbench/ObjectsPanel";
import PlotsModal from "../components/workbench/PlotsModal";
import RepresentationsPanel from "../components/workbench/RepresentationsPanel";
import SequenceStrip from "../components/workbench/SequenceStrip";
import StatusBar from "../components/workbench/StatusBar";
import WorkbenchViewer, {
  type DistanceMeasurement,
  type WorkbenchViewerHandle,
} from "../components/workbench/WorkbenchViewer";
import {
  downloadCommandPdfBlob,
  editorAlign,
  editorApplyOp,
  editorClearAllSessions,
  editorCrop,
  editorDeleteSession,
  editorDownloadBlob,
  editorFromText,
  editorInterface,
  editorOpenPath,
  editorRmsCur,
  editorRmsd,
  editorSasa,
  editorSave,
  editorSplitChains,
  editorSyncSessions,
  editorUploadFile,
  exportChartToPath,
  fetchRemoteStructure,
  readPmlScript,
  runPymolScript,
  runPythonScript,
  runVmdScript,
  saveCommandPdfToPath,
  superposePair,
} from "../lib/api";
import {
  COMMAND_HELP_LINES,
  COMMAND_TOPIC_HELP,
  parseCommand,
  splitCommandStatements,
} from "../lib/commands";
import {
  PYMOL_OBJECT_SOLID_PALETTE,
  getPymolChainColor,
  registerCustomColor,
} from "../lib/pymolColors";
import {
  nativeOpenFiles,
  nativeOpenPlotsWindow,
  nativeSaveFile,
  triggerBlobDownload,
  triggerDataUrlDownload,
} from "../lib/native";
import {
  extractSingleChainTarget,
  parseSelectionExpr,
  residuesToSpec,
  resolveObjectPrefixExpr,
} from "../lib/selection";
import { postWorkbenchSync, subscribeWorkbenchSync } from "../lib/workbenchSync";
import {
  createEmptyHistory,
  diffSessionsForBackendSync,
  popRedo,
  popUndo,
  pushHistory,
  resolveUndoRedoShortcut,
  type WorkbenchHistoryStacks,
  type WorkbenchSnapshot,
} from "../lib/workbenchHistory";
import type {
  ColorMethod,
  EditorSessionSummary,
  LabelMode,
  MouseMode,
  NamedSelection,
  PlotTabKind,
  RepMethod,
  ResidueKey,
  VisualPreset,
  WorkbenchObject,
  WorkbenchRepLayer,
} from "../types/api";

declare global {
  interface Window {
    __eumbra?: {
      openPath: (path: string) => Promise<void>;
      execCommand: (cmd: string) => Promise<void>;
    };
    __cherry?: {
      openPath: (path: string) => Promise<void>;
      execCommand: (cmd: string) => Promise<void>;
    };
  }
}

let layerCounter = 1;
function newLayerId(): string {
  layerCounter += 1;
  return `rep_${Date.now()}_${layerCounter}`;
}

function clamp(val: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, val));
}

function readStoredInt(key: string, fallback: number, lo: number, hi: number): number {
  try {
    const raw = localStorage.getItem(key);
    if (raw !== null) {
      const n = Number(raw);
      if (Number.isFinite(n)) return clamp(Math.round(n), lo, hi);
    }
  } catch {
    // ignore storage access issues
  }
  return fallback;
}

function buildPresetLayers(
  sess: EditorSessionSummary,
  preset: VisualPreset,
  baseColor: string,
  paletteIndex: number
): WorkbenchRepLayer[] {
  if (!sess.editable) {
    return [
      {
        id: newLayerId(),
        selection: "all",
        method: "ball_stick",
        colorMethod: "element",
        solidColor: baseColor,
        opacity: 1,
        visible: true,
      },
    ];
  }

  switch (preset) {
    case "surface":
      return [
        {
          id: newLayerId(),
          selection: "protein",
          method: "surface",
          colorMethod: "solid",
          solidColor: baseColor,
          opacity: 1,
          visible: true,
        },
        {
          id: newLayerId(),
          selection: "hetatm",
          method: "ball_stick",
          colorMethod: "element",
          solidColor: "#f5deb3",
          opacity: 1,
          visible: true,
        },
      ];
    case "atoms_vdw":
      return [
        {
          id: newLayerId(),
          selection: "protein",
          method: "sphere",
          colorMethod: "element",
          solidColor: baseColor,
          opacity: 1,
          visible: true,
        },
        {
          id: newLayerId(),
          selection: "hetatm",
          method: "sphere",
          colorMethod: "element",
          solidColor: "#f5deb3",
          opacity: 1,
          visible: true,
        },
      ];
    case "licorice":
      return [
        {
          id: newLayerId(),
          selection: "protein",
          method: "stick",
          colorMethod: "element",
          solidColor: baseColor,
          opacity: 1,
          visible: true,
        },
        {
          id: newLayerId(),
          selection: "hetatm",
          method: "ball_stick",
          colorMethod: "element",
          solidColor: "#f5deb3",
          opacity: 1,
          visible: true,
        },
      ];
    case "vmd":
      return [
        {
          id: newLayerId(),
          selection: "protein",
          method: "cartoon",
          colorMethod: "ss_vmd",
          solidColor: baseColor,
          opacity: 1,
          visible: true,
        },
        {
          id: newLayerId(),
          selection: "hetatm",
          method: "ball_stick",
          colorMethod: "element",
          solidColor: "#f5deb3",
          opacity: 1,
          visible: true,
        },
      ];
    case "publication":
    case "pymol":
    default:
      return [
        {
          id: newLayerId(),
          selection: "protein",
          method: "cartoon",
          colorMethod: paletteIndex === 0 ? "chain" : "solid",
          solidColor: baseColor,
          opacity: 1,
          visible: true,
        },
        {
          id: newLayerId(),
          selection: "hetatm",
          method: "ball_stick",
          colorMethod: "element",
          solidColor: "#f5deb3",
          opacity: 1,
          visible: true,
        },
      ];
  }
}

function ensureNonEmptyLayers(
  sess: EditorSessionSummary,
  layers: WorkbenchRepLayer[],
  preset: VisualPreset,
  baseColor: string,
  paletteIndex: number
): WorkbenchRepLayer[] {
  if (layers.length > 0) return layers;
  return buildPresetLayers(sess, preset, baseColor, paletteIndex);
}

const PRESET_OPTIONS: Array<{ id: VisualPreset; label: string }> = [
  { id: "pymol", label: "Cartoon" },
  { id: "vmd", label: "SecStruct" },
  { id: "surface", label: "Surface (SES)" },
  { id: "atoms_vdw", label: "Atoms (VDW)" },
  { id: "licorice", label: "Sticks" },
  { id: "publication", label: "Publication" },
];

type ModalState =
  | { kind: "none" }
  | { kind: "delete_chain"; sid: string; chosen: string }
  | { kind: "rename_chain"; sid: string; oldChain: string; newChain: string };

interface WorkbenchPageProps {
  isActive?: boolean;
}

export default function WorkbenchPage({ isActive = true }: WorkbenchPageProps) {
  const [searchParams] = useSearchParams();
  const jobId = searchParams.get("job_id");
  const pairId = searchParams.get("pair_id");

  const viewerRef = useRef<WorkbenchViewerHandle | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const logSeqRef = useRef(1);
  const colorCounterRef = useRef(0);

  const nextObjectStyle = useCallback((explicitColor?: string) => {
    const paletteIndex = colorCounterRef.current;
    colorCounterRef.current += 1;
    const baseColor =
      explicitColor ||
      PYMOL_OBJECT_SOLID_PALETTE[paletteIndex % PYMOL_OBJECT_SOLID_PALETTE.length];
    return { paletteIndex, baseColor };
  }, []);

  const [objects, setObjects] = useState<WorkbenchObject[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string>("");
  const [selections, setSelections] = useState<Record<string, NamedSelection>>({});
  const [mouseMode, setMouseMode] = useState<MouseMode>("rotate");
  const [showSeq, setShowSeq] = useState(true);
  const [showConsole, setShowConsole] = useState(true);
  const [showAxes, setShowAxes] = useState(true);
  const [plotsOpen, setPlotsOpen] = useState(false);
  const [plotsTab, setPlotsTab] = useState<PlotTabKind>("ramachandran");
  const [plotsCutoff, setPlotsCutoff] = useState<number | undefined>(undefined);
  const [aliases, setAliases] = useState<Record<string, string>>({});
  const aliasesRef = useRef<Record<string, string>>(aliases);
  aliasesRef.current = aliases;
  const execSingleRef = useRef<(line: string, depth?: number) => Promise<void>>(async () => {});
  const [activePreset, setActivePreset] = useState<VisualPreset>("pymol");
  const activePresetRef = useRef<VisualPreset>(activePreset);
  activePresetRef.current = activePreset;
  const [bgColor, setBgColor] = useState("#000000");
  const [outlineMode, setOutlineMode] = useState(false);

  const [rightWidth, setRightWidth] = useState<number>(() =>
    readStoredInt("eumbra_wb_right_width", 320, 240, 600)
  );
  const [objectsHeight, setObjectsHeight] = useState<number>(() =>
    readStoredInt("eumbra_wb_objects_height", 220, 120, 500)
  );
  const [consoleHeight, setConsoleHeight] = useState<number>(() =>
    readStoredInt("eumbra_wb_console_height", 150, 90, 420)
  );

  const [measurements, setMeasurements] = useState<DistanceMeasurement[]>([]);
  const [pendingMeasurePt, setPendingMeasurePt] = useState<{
    x: number;
    y: number;
    z: number;
    label: string;
  } | null>(null);
  const [modal, setModal] = useState<ModalState>({ kind: "none" });
  const [logs, setLogs] = useState<ConsoleEntry[]>([
    {
      id: 0,
      kind: "info",
      text: "Eumbra — Fovea 3D Workbench ready. Type 'help' for console commands.",
    },
  ]);

  const [superposeState, setSuperposeState] = useState<{
    active: boolean;
    mode: "complex" | "chain";
    chains: Array<{ model_chain: string; native_chain: string; tm_score: number | null }>;
    chainIdx: number;
    info: string;
    pairSids: string[];
  }>({
    active: false,
    mode: "complex",
    chains: [],
    chainIdx: 0,
    info: "",
    pairSids: [],
  });

  // Resize WebGL viewport cleanly when returning from other sidebar tabs
  useEffect(() => {
    if (!isActive) return;
    const raf = requestAnimationFrame(() => viewerRef.current?.resize());
    const t = window.setTimeout(() => viewerRef.current?.resize(), 60);
    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(t);
    };
  }, [isActive]);

  const appendLog = useCallback((kind: ConsoleEntry["kind"], text: string) => {
    const id = logSeqRef.current++;
    setLogs((prev) => [...prev.slice(-199), { id, kind, text }]);
  }, []);

  const activeObject = useMemo(
    () => objects.find((o) => o.session.session_id === activeSessionId) || objects[0] || null,
    [objects, activeSessionId]
  );

  const objectsRef = useRef<WorkbenchObject[]>(objects);
  objectsRef.current = objects;
  const activeObjectRef = useRef<WorkbenchObject | null>(activeObject);
  activeObjectRef.current = activeObject;
  const selectionsRef = useRef<Record<string, NamedSelection>>(selections);
  selectionsRef.current = selections;
  const bgColorRef = useRef(bgColor);
  bgColorRef.current = bgColor;
  const outlineModeRef = useRef(outlineMode);
  outlineModeRef.current = outlineMode;
  const measurementsRef = useRef<DistanceMeasurement[]>(measurements);
  measurementsRef.current = measurements;

  const historyRef = useRef<WorkbenchHistoryStacks>(createEmptyHistory());
  const syncQueueRef = useRef<Promise<void>>(Promise.resolve());
  const undoFnRef = useRef<() => Promise<void>>(async () => {});
  const redoFnRef = useRef<() => Promise<void>>(async () => {});
  const lastLayerEditRef = useRef<{ layerId: string; ts: number }>({ layerId: "", ts: 0 });
  const [historyMeta, setHistoryMeta] = useState<{
    canUndo: boolean;
    canRedo: boolean;
    undoLabel?: string;
    redoLabel?: string;
  }>({ canUndo: false, canRedo: false });

  const syncHistoryMeta = useCallback(() => {
    const { undoStack, redoStack } = historyRef.current;
    setHistoryMeta({
      canUndo: undoStack.length > 0,
      canRedo: redoStack.length > 0,
      undoLabel: undoStack[undoStack.length - 1]?.label,
      redoLabel: redoStack[redoStack.length - 1]?.label,
    });
  }, []);

  const captureCurrentSnapshot = useCallback((): WorkbenchSnapshot => {
    const cam = viewerRef.current?.getView();
    return {
      objects: objectsRef.current,
      activeSessionId: activeObjectRef.current?.session.session_id || "",
      selections: selectionsRef.current,
      measurements: measurementsRef.current,
      bgColor: bgColorRef.current,
      outlineMode: outlineModeRef.current,
      activePreset: activePresetRef.current,
      colorCounter: colorCounterRef.current,
      cameraView: cam && cam.length >= 8 ? cam : undefined,
    };
  }, []);

  const recordUndoCheckpoint = useCallback(
    (label: string, beforeSnap?: WorkbenchSnapshot) => {
      historyRef.current = pushHistory(
        historyRef.current,
        label,
        beforeSnap || captureCurrentSnapshot()
      );
      syncHistoryMeta();
    },
    [captureCurrentSnapshot, syncHistoryMeta]
  );

  const applySnapshotTransition = useCallback(
    (
      restored: WorkbenchSnapshot,
      prevObjs: WorkbenchObject[],
      verb: "Undo" | "Redo",
      label: string
    ): Promise<void> => {
      const prevDataById = new Map(prevObjs.map((o) => [o.session.session_id, o.session.data]));
      const syncedObjects = restored.objects.map((o) => {
        const prevData = prevDataById.get(o.session.session_id);
        const dataChanged = prevData === undefined || prevData !== o.session.data;
        return dataChanged ? { ...o, version: o.version + 1 } : o;
      });
      objectsRef.current = syncedObjects;
      selectionsRef.current = restored.selections;
      measurementsRef.current = restored.measurements;
      bgColorRef.current = restored.bgColor;
      outlineModeRef.current = restored.outlineMode;
      activePresetRef.current = restored.activePreset;
      colorCounterRef.current = restored.colorCounter;

      const nextActive =
        syncedObjects.find((o) => o.session.session_id === restored.activeSessionId) ||
        syncedObjects[0] ||
        null;
      activeObjectRef.current = nextActive;

      setObjects(syncedObjects);
      setActiveSessionId(nextActive?.session.session_id || "");
      setSelections(restored.selections);
      setMeasurements(restored.measurements);
      setPendingMeasurePt(null);
      setBgColor(restored.bgColor);
      setOutlineMode(restored.outlineMode);
      setActivePreset(restored.activePreset);

      if (
        (prevObjs.length === 0 || label === "Reinitialize" || label.startsWith("Align ")) &&
        restored.cameraView &&
        restored.cameraView.length >= 8
      ) {
        const camToRestore = [...restored.cameraView];
        requestAnimationFrame(() => viewerRef.current?.setView(camToRestore));
      }

      if (nextActive) {
        postWorkbenchSync({
          type: "active-session",
          sid: nextActive.session.session_id,
          name: nextActive.session.name,
          editable: nextActive.session.editable,
          version: nextActive.version,
        });
      } else {
        postWorkbenchSync({ type: "clear-all" });
      }
      appendLog("ok", `${verb === "Undo" ? "Undid" : "Redid"}: ${label}`);

      const syncPayload = diffSessionsForBackendSync(prevObjs, restored.objects);
      if (syncPayload !== null) {
        syncQueueRef.current = syncQueueRef.current
          .then(() => editorSyncSessions(syncPayload).then(() => undefined))
          .catch((err) => {
            appendLog(
              "warn",
              err instanceof Error
                ? `Backend session sync warning: ${err.message}`
                : "Backend session sync warning"
            );
          });
      }
      return syncQueueRef.current;
    },
    [appendLog]
  );

  const focusResidueIn3D = useCallback(
    (targetSid: string | undefined, res: ResidueKey, info?: string) => {
      const sid = targetSid || activeObjectRef.current?.session.session_id;
      if (!sid) return;
      const obj = objectsRef.current.find((o) => o.session.session_id === sid);
      if (obj && activeObjectRef.current?.session.session_id !== sid) {
        setActiveSessionId(sid);
      }
      setSelections((prev) => ({
        ...prev,
        sele: { name: "sele", expr: "plot_focus", residues: [res], visible: true },
      }));
      viewerRef.current?.zoomTo(residuesToSpec([res]), sid);
      if (info) appendLog("info", `Synced 3D view -> ${info}`);
    },
    [appendLog]
  );

  const showContactPairIn3D = useCallback(
    (
      targetSid: string | undefined,
      resA: ResidueKey,
      resB: ResidueKey,
      atomPref: "CA" | "CB",
      distFromMap?: number
    ) => {
      const sid = targetSid || activeObjectRef.current?.session.session_id;
      if (!sid || !viewerRef.current) return;
      if (activeObjectRef.current?.session.session_id !== sid) {
        setActiveSessionId(sid);
      }
      setSelections((prev) => ({
        ...prev,
        sele: { name: "sele", expr: "contact_pair", residues: [resA, resB], visible: true },
      }));
      const exprA = `chain ${resA.chain} and resi ${resA.seq}`;
      const exprB = `chain ${resB.chain} and resi ${resB.seq}`;
      const ptA = viewerRef.current.firstAtomPoint(exprA, sid, atomPref);
      const ptB = viewerRef.current.firstAtomPoint(exprB, sid, atomPref);
      if (ptA && ptB) {
        const dx = ptA.x - ptB.x;
        const dy = ptA.y - ptB.y;
        const dz = ptA.z - ptB.z;
        const d = Math.sqrt(dx * dx + dy * dy + dz * dz);
        recordUndoCheckpoint("Contact distance");
        const nextMeas = [
          ...measurementsRef.current,
          { name: "Contact", a: ptA, b: ptB, distance: distFromMap ?? d },
        ];
        measurementsRef.current = nextMeas;
        setMeasurements(nextMeas);
        appendLog(
          "ok",
          `Contact(${ptA.label}, ${ptB.label}) = ${(distFromMap ?? d).toFixed(2)} Å`
        );
      }
      viewerRef.current.zoomTo(residuesToSpec([resA, resB]), sid);
    },
    [appendLog, recordUndoCheckpoint]
  );

  useEffect(() => {
    return subscribeWorkbenchSync((msg) => {
      if (msg.type === "focus-residue") {
        focusResidueIn3D(msg.sid, msg.residue, msg.info);
      } else if (msg.type === "show-contact-pair") {
        showContactPairIn3D(msg.sid, msg.resA, msg.resB, msg.atomPref, msg.distance);
      }
    });
  }, [focusResidueIn3D, showContactPairIn3D]);

  useEffect(() => {
    if (!activeObject) return;
    postWorkbenchSync({
      type: "active-session",
      sid: activeObject.session.session_id,
      name: activeObject.session.name,
      editable: activeObject.session.editable,
      version: activeObject.version,
    });
  }, [
    activeObject?.session.session_id,
    activeObject?.session.name,
    activeObject?.session.editable,
    activeObject?.version,
  ]);

  const openPlotDrawer = useCallback(async (tab: PlotTabKind, cutoff?: number) => {
    setPlotsTab(tab);
    if (cutoff !== undefined) setPlotsCutoff(cutoff);
    const sid = activeObjectRef.current?.session.session_id || "";
    postWorkbenchSync({ type: "open-plot", sid, tab, cutoff });
    const openedNative = await nativeOpenPlotsWindow(sid, tab, cutoff);
    if (openedNative) {
      setPlotsOpen(false);
    } else {
      setPlotsOpen(true);
    }
  }, []);

  const upsertLoadedSession = useCallback(
    (
      sess: EditorSessionSummary,
      opts?: {
        explicitColor?: string;
        colorMethod?: ColorMethod;
        solidColor?: string;
        silent?: boolean;
        skipHistory?: boolean;
      }
    ) => {
      const beforeSnap = opts?.skipHistory ? undefined : captureCurrentSnapshot();
      const existing = objectsRef.current.find(
        (o) =>
          o.session.session_id === sess.session_id ||
          o.session.name.toLowerCase() === sess.name.toLowerCase()
      );
      if (existing) {
        const nextBase =
          opts?.colorMethod === "solid" && opts?.solidColor
            ? opts.solidColor
            : opts?.explicitColor || existing.baseColor;
        const nextLayers = opts?.colorMethod
          ? buildPresetLayers(sess, activePresetRef.current, nextBase, existing.paletteIndex).map(
              (l) => {
                const s = l.selection.trim().toLowerCase();
                if (s === "hetatm" || s === "water") return l;
                return {
                  ...l,
                  colorMethod: opts.colorMethod!,
                  solidColor: opts.solidColor || nextBase,
                  visible: true,
                };
              }
            )
          : ensureNonEmptyLayers(
              sess,
              existing.layers,
              activePresetRef.current,
              nextBase,
              existing.paletteIndex
            );
        const updatedObj: WorkbenchObject = {
          ...existing,
          session: sess,
          baseColor: nextBase,
          visible: true,
          layers: nextLayers,
          version: existing.version + 1,
        };
        objectsRef.current = objectsRef.current.map((o) =>
          o.session.session_id === existing.session.session_id ? updatedObj : o
        );
        setObjects(objectsRef.current);
        setActiveSessionId(sess.session_id);
        activeObjectRef.current = updatedObj;
        if (!opts?.skipHistory) {
          recordUndoCheckpoint(`Replace '${sess.name}'`, beforeSnap);
        }
        return;
      }

      const { paletteIndex, baseColor } = nextObjectStyle(opts?.explicitColor || opts?.solidColor);
      let layers = buildPresetLayers(sess, activePresetRef.current, baseColor, paletteIndex);
      if (opts?.colorMethod) {
        const chosenColorMethod = opts.colorMethod;
        layers = layers.map((l) => {
          const s = l.selection.trim().toLowerCase();
          if (s === "hetatm" || s === "water") return l;
          return {
            ...l,
            colorMethod: chosenColorMethod,
            solidColor: opts.solidColor || baseColor,
          };
        });
      }
      const wbObj: WorkbenchObject = {
        session: sess,
        baseColor:
          opts?.colorMethod === "solid" && opts?.solidColor ? opts.solidColor : baseColor,
        paletteIndex,
        visible: true,
        labelMode: "none",
        layers,
        version: 1,
      };
      objectsRef.current = [...objectsRef.current, wbObj];
      setObjects(objectsRef.current);
      setActiveSessionId(sess.session_id);
      activeObjectRef.current = wbObj;
      if (!opts?.skipHistory) {
        recordUndoCheckpoint(`Load '${sess.name}'`, beforeSnap);
      }
      if (!opts?.silent && !opts?.skipHistory && objectsRef.current.length > 1) {
        requestAnimationFrame(() => viewerRef.current?.zoomTo());
      }
      if (sess.warnings.length > 0) {
        appendLog("warn", `${sess.name}: ${sess.warnings.join(" | ")}`);
      }
      if (!opts?.silent) {
        appendLog(
          "ok",
          `Loaded '${sess.name}' (${sess.chains.length} ch, ${sess.counts.residues} res, ${sess.counts.atoms} atoms${
            sess.editable ? "" : ", view-only"
          })`
        );
      }
    },
    [appendLog, captureCurrentSnapshot, nextObjectStyle, recordUndoCheckpoint]
  );

  const addLoadedSession = useCallback(
    (sess: EditorSessionSummary, explicitColor?: string) => {
      upsertLoadedSession(sess, { explicitColor });
    },
    [upsertLoadedSession]
  );

  const maskSelectionOnObject = useCallback((sid: string, maskExpr: string) => {
    const cleanMask = maskExpr.trim();
    if (!cleanMask || cleanMask.toLowerCase() === "all") return;
    const guardToken = `not (${cleanMask})`.toLowerCase();
    const nextList = objectsRef.current.map((obj) => {
      if (obj.session.session_id !== sid) return obj;
      const nextLayers = obj.layers.map((l) => {
        const s = l.selection.trim().toLowerCase();
        if (!l.visible || s === "hetatm" || s === "water") return l;
        if (s.includes(guardToken)) return l;
        return {
          ...l,
          selection: `(${l.selection}) and not (${cleanMask})`,
        };
      });
      return { ...obj, layers: nextLayers };
    });
    objectsRef.current = nextList;
    setObjects(nextList);
  }, []);

  const replaceSessionSummary = useCallback((updated: EditorSessionSummary) => {
    const next = objectsRef.current.map((obj) =>
      obj.session.session_id === updated.session_id
        ? {
            ...obj,
            session: updated,
            layers: ensureNonEmptyLayers(
              updated,
              obj.layers,
              activePresetRef.current,
              obj.baseColor,
              obj.paletteIndex
            ),
            version: obj.version + 1,
          }
        : obj
    );
    objectsRef.current = next;
    setObjects(next);
  }, []);

  // Load Batch superposition when navigated from Batch Analysis with ?job_id=...&pair_id=...
  useEffect(() => {
    if (!jobId || !pairId) return;
    let cancelled = false;

    const loadPair = async () => {
      try {
        const selectedPair = superposeState.chains[superposeState.chainIdx];
        const sup = await superposePair({
          job_id: jobId,
          pair_id: pairId,
          mode: superposeState.mode,
          model_chain: superposeState.mode === "chain" ? selectedPair?.model_chain : undefined,
          native_chain: superposeState.mode === "chain" ? selectedPair?.native_chain : undefined,
        });
        if (cancelled) return;

        const natSess = await editorFromText(
          `${sup.pdb_id}_native`,
          sup.native_data,
          sup.native_format
        );
        const modSess = await editorFromText(
          `${sup.pdb_id}_model`,
          sup.model_data,
          sup.model_format
        );
        if (cancelled) return;

        if (colorCounterRef.current < 2) {
          colorCounterRef.current = 2;
        }
        const oldIds = new Set(superposeState.pairSids);
        const filtered = objectsRef.current.filter((o) => !oldIds.has(o.session.session_id));
        const curPreset = activePresetRef.current;
        const modObj: WorkbenchObject = {
          session: modSess,
          baseColor: "#ff3333",
          paletteIndex: 1,
          visible: true,
          labelMode: "none",
          layers: buildPresetLayers(modSess, curPreset, "#ff3333", 1),
          version: 1,
        };
        const nextPairObjects: WorkbenchObject[] = [
          ...filtered,
          {
            session: natSess,
            baseColor: "#26e626",
            paletteIndex: 0,
            visible: true,
            labelMode: "none",
            layers: buildPresetLayers(natSess, curPreset, "#26e626", 0),
            version: 1,
          },
          modObj,
        ];
        objectsRef.current = nextPairObjects;
        activeObjectRef.current = modObj;
        setObjects(nextPairObjects);
        setActiveSessionId(modSess.session_id);
        setSuperposeState((prev) => ({
          ...prev,
          active: true,
          chains: sup.chains,
          info: `${sup.category} • ${sup.alignment_info} • RMSD=${sup.complex_rmsd?.toFixed(2) ?? "—"} Å`,
          pairSids: [natSess.session_id, modSess.session_id],
        }));
        appendLog("ok", `Superposed ${sup.pdb_id} (${sup.alignment_info})`);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Superposition load failed");
      }
    };

    loadPair();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, pairId, superposeState.mode, superposeState.chainIdx]);

  const handleOpenPath = useCallback(
    async (path: string) => {
      try {
        const sess = await editorOpenPath(path);
        addLoadedSession(sess);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Failed to open structure");
      }
    },
    [addLoadedSession, appendLog]
  );

  const handleOpenPicker = useCallback(async () => {
    const picked = await nativeOpenFiles([
      "Structures (*.pdb;*.ent;*.cif;*.mmcif;*.pdb.gz;*.cif.gz;*.ent.gz;*.sdf;*.mol2;*.gro;*.pdbqt;*.pqr;*.xyz)",
    ]);
    if (picked !== null) {
      for (const p of picked) {
        await handleOpenPath(p);
      }
      return;
    }
    fileInputRef.current?.click();
  }, [handleOpenPath]);

  const handleUploadFile = useCallback(
    async (file: File) => {
      try {
        const sess = await editorUploadFile(file);
        addLoadedSession(sess);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Failed to upload structure");
      }
    },
    [addLoadedSession, appendLog]
  );

  const handleUploadFiles = useCallback(
    async (files: File[]) => {
      for (const f of files) {
        await handleUploadFile(f);
      }
    },
    [handleUploadFile]
  );

  const handleSaveAs = useCallback(
    async (fmt?: "pdb" | "cif", explicitPath?: string) => {
      if (!activeObject) return;
      const s = activeObject.session;
      const defaultFmt = fmt || (s.editable ? "cif" : s.format);
      const defaultName = `${s.name}.${defaultFmt}`;

      if (explicitPath) {
        try {
          const res = await editorSave(s.session_id, explicitPath, fmt);
          appendLog("ok", `Saved ${s.name} to ${res.path} (${res.format.toUpperCase()})`);
          if (res.warnings?.length) appendLog("warn", res.warnings.join(" | "));
        } catch (err) {
          appendLog("err", err instanceof Error ? err.message : "Save failed");
        }
        return;
      }

      const filters = !s.editable
        ? [`${s.format.toUpperCase()} File (*.${s.format})`]
        : fmt === "pdb"
          ? ["PDB Structure (*.pdb;*.ent)"]
          : fmt === "cif"
            ? ["mmCIF Structure (*.cif;*.mmcif)"]
            : ["mmCIF Structure (*.cif)", "PDB Structure (*.pdb)"];

      const chosen = await nativeSaveFile(defaultName, filters);
      if (chosen === undefined) {
        try {
          const blob = await editorDownloadBlob(s.session_id, fmt);
          triggerBlobDownload(blob, defaultName);
          appendLog("ok", `Downloaded ${defaultName}`);
        } catch (err) {
          appendLog("err", err instanceof Error ? err.message : "Download failed");
        }
      } else if (chosen) {
        try {
          const res = await editorSave(s.session_id, chosen, fmt);
          appendLog("ok", `Saved ${s.name} to ${res.path} (${res.format.toUpperCase()})`);
          if (res.warnings?.length) appendLog("warn", res.warnings.join(" | "));
        } catch (err) {
          appendLog("err", err instanceof Error ? err.message : "Save failed");
        }
      }
    },
    [activeObject, appendLog]
  );

  const handleCommandReferencePdf = useCallback(async () => {
    try {
      const chosen = await nativeSaveFile("Eumbra_Command_Reference.pdf", ["PDF Document (*.pdf)"]);
      if (chosen === undefined) {
        const blob = await downloadCommandPdfBlob();
        triggerBlobDownload(blob, "Eumbra_Command_Reference.pdf");
        appendLog("ok", "Downloaded Eumbra_Command_Reference.pdf");
      } else if (chosen) {
        const res = await saveCommandPdfToPath(chosen);
        appendLog("ok", `Saved Command Reference PDF to ${res.path}`);
      }
    } catch (err) {
      appendLog("err", err instanceof Error ? err.message : "Failed to save Command Reference PDF");
    }
  }, [appendLog]);

  const runEditOp = useCallback(
    async (
      sid: string,
      payload: Parameters<typeof editorApplyOp>[1],
      desc: string
    ) => {
      try {
        const beforeSnap = captureCurrentSnapshot();
        const updated = await editorApplyOp(sid, payload);
        recordUndoCheckpoint(desc, beforeSnap);
        replaceSessionSummary(updated);
        appendLog("ok", `${updated.name}: ${desc}`);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : `Edit failed: ${desc}`);
      }
    },
    [appendLog, captureCurrentSnapshot, recordUndoCheckpoint, replaceSessionSummary]
  );

  const handleUndo = useCallback(async () => {
    const currentSnap = captureCurrentSnapshot();
    const res = popUndo(historyRef.current, currentSnap);
    if (!res) {
      appendLog("info", "Nothing to undo.");
      return;
    }
    historyRef.current = res.stacks;
    syncHistoryMeta();
    await applySnapshotTransition(res.restored, currentSnap.objects, "Undo", res.label);
  }, [appendLog, applySnapshotTransition, captureCurrentSnapshot, syncHistoryMeta]);

  const handleRedo = useCallback(async () => {
    const currentSnap = captureCurrentSnapshot();
    const res = popRedo(historyRef.current, currentSnap);
    if (!res) {
      appendLog("info", "Nothing to redo.");
      return;
    }
    historyRef.current = res.stacks;
    syncHistoryMeta();
    await applySnapshotTransition(res.restored, currentSnap.objects, "Redo", res.label);
  }, [appendLog, applySnapshotTransition, captureCurrentSnapshot, syncHistoryMeta]);

  undoFnRef.current = handleUndo;
  redoFnRef.current = handleRedo;

  const handleSelectExpr = useCallback(
    (name: string, expr: string, sid?: string) => {
      const targetSid = sid || activeObject?.session.session_id;
      if (!targetSid || !viewerRef.current) return;
      try {
        const beforeSnap = captureCurrentSnapshot();
        const residues = viewerRef.current.resolveSelection(expr, targetSid);
        recordUndoCheckpoint(`Select (${name})`, beforeSnap);
        const next = {
          ...selectionsRef.current,
          [name]: { name, expr, residues, visible: true },
        };
        selectionsRef.current = next;
        setSelections(next);
        appendLog("info", `(${name}) = '${expr}' matched ${residues.length} residue(s)`);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Selection failed");
      }
    },
    [activeObject, appendLog, captureCurrentSnapshot, recordUndoCheckpoint]
  );

  const handleSelectInterface = useCallback(
    async (sid?: string) => {
      const targetSid = sid || activeObject?.session.session_id;
      if (!targetSid) return;
      try {
        const beforeSnap = captureCurrentSnapshot();
        const res = await editorInterface(targetSid, 4.5);
        const keys: ResidueKey[] = res.residues.map((r) => ({
          chain: r.chain,
          seq: r.seq,
          icode: r.icode,
        }));
        recordUndoCheckpoint("Select interface", beforeSnap);
        const next = {
          ...selectionsRef.current,
          sele: { name: "sele", expr: "interface < 4.5 Å", residues: keys, visible: true },
        };
        selectionsRef.current = next;
        setSelections(next);
        appendLog("ok", `Interface (< 4.5 Å): selected ${keys.length} residue(s) into (sele)`);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Interface query failed");
      }
    },
    [activeObject, appendLog, captureCurrentSnapshot, recordUndoCheckpoint]
  );

  const handleComputeSasa = useCallback(
    async (sid: string, residues?: ResidueKey[]) => {
      try {
        const res = await editorSasa(sid, residues);
        const chainsTxt = Object.entries(res.per_chain)
          .map(([c, v]) => `${c}=${v.toFixed(1)}`)
          .join(", ");
        appendLog(
          "ok",
          `SASA: Complex=${res.complex.toFixed(2)} Å², Interface(half-BSA)=${res.interface.toFixed(
            2
          )} Å² [${chainsTxt}]`
        );
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "SASA failed");
      }
    },
    [appendLog]
  );

  const handleCropSelected = useCallback(
    async (sid?: string) => {
      const targetSid = sid || activeObject?.session.session_id;
      const sel = selections["sele"];
      if (!targetSid || !sel || sel.residues.length === 0) {
        appendLog("warn", "Select residues in SEQ or via 'select ...' before cropping.");
        return;
      }
      try {
        const newSess = await editorCrop(targetSid, sel.residues);
        addLoadedSession(newSess);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Crop failed");
      }
    },
    [activeObject, addLoadedSession, appendLog, selections]
  );

  const activeSele = selections["sele"]?.residues || [];

  const handleDeleteSelected = useCallback(async () => {
    if (!activeObject || !activeObject.session.editable || activeSele.length === 0) return;
    await runEditOp(
      activeObject.session.session_id,
      { op: "delete_residues", residues: activeSele },
      `Deleted ${activeSele.length} selected residue(s)`
    );
    const next = {
      ...selectionsRef.current,
      sele: { name: "sele", expr: "", residues: [], visible: true },
    };
    selectionsRef.current = next;
    setSelections(next);
  }, [activeObject, activeSele, runEditOp]);

  const handleAlignObjects = useCallback(
    async (mobileSid: string, targetSid: string) => {
      const mobObj = objects.find((o) => o.session.session_id === mobileSid);
      const tgtObj = objects.find((o) => o.session.session_id === targetSid);
      if (!mobObj || !tgtObj) {
        appendLog("err", "Target or mobile structure not found for alignment.");
        return;
      }
      try {
        const beforeSnap = captureCurrentSnapshot();
        const res = await editorAlign(mobileSid, targetSid);
        recordUndoCheckpoint(`Align '${mobObj.session.name}'`, beforeSnap);
        replaceSessionSummary(res.mobile);
        appendLog(
          "ok",
          `Aligned '${mobObj.session.name}' onto '${tgtObj.session.name}': Cα RMSD = ${res.rmsd.toFixed(
            3
          )} Å (${res.aligned_ca_count} Cα, pairs: ${res.chain_pairs.join("; ")})`
        );
        requestAnimationFrame(() => viewerRef.current?.zoomTo());
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Alignment failed");
      }
    },
    [appendLog, captureCurrentSnapshot, objects, recordUndoCheckpoint, replaceSessionSummary]
  );

  const applyVisualPreset = useCallback(
    (preset: VisualPreset, targetSid?: string) => {
      recordUndoCheckpoint(`Preset: ${preset}`);
      activePresetRef.current = preset;
      setActivePreset(preset);
      const nextOutline = preset === "publication";
      const nextBg =
        preset === "publication"
          ? "#ffffff"
          : preset === "vmd"
            ? "#000000"
            : bgColorRef.current === "#ffffff"
              ? "#000000"
              : bgColorRef.current;
      outlineModeRef.current = nextOutline;
      bgColorRef.current = nextBg;
      setOutlineMode(nextOutline);
      setBgColor(nextBg);
      const nextObjects = objectsRef.current.map((obj) =>
        !targetSid || obj.session.session_id === targetSid
          ? {
              ...obj,
              layers: buildPresetLayers(
                obj.session,
                preset,
                obj.baseColor,
                obj.paletteIndex
              ),
            }
          : obj
      );
      objectsRef.current = nextObjects;
      setObjects(nextObjects);
    },
    [recordUndoCheckpoint]
  );

  const handleShowRep = useCallback(
    (sid: string, rep: RepMethod | "waters" | "ligands", expr = "all") => {
      recordUndoCheckpoint(`Show ${rep}`);
      const nextObjects = objectsRef.current.map((obj) => {
          if (obj.session.session_id !== sid) return obj;
          if (rep === "waters") {
            const has = obj.layers.some((l) => l.selection.toLowerCase() === "water");
            const nextLayers = has
              ? obj.layers.map((l) =>
                  l.selection.toLowerCase() === "water" ? { ...l, visible: true } : l
                )
              : [
                  ...obj.layers,
                  {
                    id: newLayerId(),
                    selection: "water",
                    method: "sphere" as RepMethod,
                    colorMethod: "element" as ColorMethod,
                    solidColor: "#38bdf8",
                    opacity: 0.75,
                    visible: true,
                  },
                ];
            return { ...obj, layers: nextLayers };
          }
          if (rep === "ligands") {
            const has = obj.layers.some((l) => l.selection.toLowerCase() === "hetatm");
            const nextLayers = has
              ? obj.layers.map((l) =>
                  l.selection.toLowerCase() === "hetatm" ? { ...l, visible: true } : l
                )
              : [
                  ...obj.layers,
                  {
                    id: newLayerId(),
                    selection: "hetatm",
                    method: "ball_stick" as RepMethod,
                    colorMethod: "element" as ColorMethod,
                    solidColor: "#fb7185",
                    opacity: 1,
                    visible: true,
                  },
                ];
            return { ...obj, layers: nextLayers };
          }

          const normExpr = expr.trim() || "all";
          const targetExpr = normExpr === "all" && rep === "cartoon" ? "protein" : normExpr;
          const idx = obj.layers.findIndex(
            (l) => l.method === rep && l.selection.trim().toLowerCase() === targetExpr.toLowerCase()
          );
          if (idx >= 0) {
            const next = obj.layers.map((l, i) => (i === idx ? { ...l, visible: true } : l));
            return { ...obj, layers: next };
          }
          return {
            ...obj,
            layers: [
              ...obj.layers,
              {
                id: newLayerId(),
                selection: targetExpr,
                method: rep,
                colorMethod: "solid" as ColorMethod,
                solidColor: obj.baseColor,
                opacity: rep === "surface" ? 1 : 1,
                visible: true,
              },
            ],
          };
        });
      objectsRef.current = nextObjects;
      setObjects(nextObjects);
    },
    [recordUndoCheckpoint]
  );

  const handleAsRep = useCallback(
    (sid: string, rep: RepMethod | "waters" | "ligands", expr = "all") => {
      recordUndoCheckpoint(`As ${rep}`);
      const repMethod: RepMethod =
        rep === "waters" ? "sphere" : rep === "ligands" ? "ball_stick" : rep;
      const normExpr = expr.trim().toLowerCase();
      const nextObjects = objectsRef.current.map((obj) => {
          if (obj.session.session_id !== sid) return obj;
          if (!normExpr || normExpr === "all") {
            const poly = obj.layers.find((l) => {
              const s = l.selection.trim().toLowerCase();
              return s !== "hetatm" && s !== "water";
            });
            const defaultMethodColor: ColorMethod =
              poly?.colorMethod ||
              (obj.paletteIndex === 0 && repMethod === "cartoon" ? "chain" : "solid");
            const nextLayers: WorkbenchRepLayer[] = [
              {
                id: newLayerId(),
                selection: repMethod === "cartoon" && obj.session.editable ? "protein" : "all",
                method: repMethod,
                colorMethod: obj.session.editable ? defaultMethodColor : "element",
                solidColor: poly?.solidColor || obj.baseColor,
                opacity: 1,
                visible: true,
              },
            ];
            if (
              (repMethod === "cartoon" || repMethod === "surface") &&
              obj.session.counts.ligands > 0
            ) {
              nextLayers.push({
                id: newLayerId(),
                selection: "hetatm",
                method: "ball_stick",
                colorMethod: "element",
                solidColor: "#f5deb3",
                opacity: 1,
                visible: true,
              });
            }
            return { ...obj, layers: nextLayers };
          }

          const filtered: WorkbenchRepLayer[] = [];
          for (const l of obj.layers) {
            const lSel = l.selection.trim().toLowerCase();
            if (lSel === normExpr) continue;
            if (lSel === "all" || lSel === "protein") {
              filtered.push({
                ...l,
                selection: `(${l.selection}) and not (${expr})`,
              });
            } else {
              filtered.push(l);
            }
          }
          const next = [
            ...filtered,
            {
              id: newLayerId(),
              selection: expr,
              method: repMethod,
              colorMethod: (normExpr === "hetatm" ? "element" : "solid") as ColorMethod,
              solidColor: normExpr === "hetatm" ? "#f5deb3" : obj.baseColor,
              opacity: 1,
              visible: true,
            },
          ];
          return {
            ...obj,
            layers: ensureNonEmptyLayers(
              obj.session,
              next,
              activePresetRef.current,
              obj.baseColor,
              obj.paletteIndex
            ),
          };
        });
      objectsRef.current = nextObjects;
      setObjects(nextObjects);
    },
    [recordUndoCheckpoint]
  );

  const handleHideRep = useCallback(
    (sid: string, rep: RepMethod | "waters" | "ligands", expr = "all") => {
      recordUndoCheckpoint(`Hide ${rep}`);
      const nextObjects = objectsRef.current.map((obj) => {
          if (obj.session.session_id !== sid) return obj;
          if (rep === "waters") {
            const next = obj.layers.map((l) =>
              l.selection.toLowerCase() === "water" ? { ...l, visible: false } : l
            );
            return {
              ...obj,
              layers: ensureNonEmptyLayers(
                obj.session,
                next,
                activePresetRef.current,
                obj.baseColor,
                obj.paletteIndex
              ),
            };
          }
          if (rep === "ligands") {
            const next = obj.layers.map((l) =>
              l.selection.toLowerCase() === "hetatm" ? { ...l, visible: false } : l
            );
            return {
              ...obj,
              layers: ensureNonEmptyLayers(
                obj.session,
                next,
                activePresetRef.current,
                obj.baseColor,
                obj.paletteIndex
              ),
            };
          }

          const normExpr = expr.trim().toLowerCase();
          const nextLayers: WorkbenchRepLayer[] = [];
          for (const l of obj.layers) {
            if (l.method !== rep) {
              nextLayers.push(l);
              continue;
            }
            if (!normExpr || normExpr === "all" || l.selection.trim().toLowerCase() === normExpr) {
              continue;
            }
            nextLayers.push({
              ...l,
              selection: `(${l.selection}) and not (${expr})`,
            });
          }
          return {
            ...obj,
            layers: ensureNonEmptyLayers(
              obj.session,
              nextLayers,
              activePresetRef.current,
              obj.baseColor,
              obj.paletteIndex
            ),
          };
        });
      objectsRef.current = nextObjects;
      setObjects(nextObjects);
    },
    [recordUndoCheckpoint]
  );

  const handleColorLayers = useCallback(
    (
      sid: string,
      colorMethod: ColorMethod,
      solidColor?: string,
      expr = "all",
      opts?: { skipHistory?: boolean }
    ) => {
      if (!opts?.skipHistory) {
        recordUndoCheckpoint(`Color ${solidColor || colorMethod}`);
      }
      const normExpr = expr.trim().toLowerCase();
      const applyToList = (prev: WorkbenchObject[]) =>
        prev.map((obj) => {
          if (obj.session.session_id !== sid) return obj;
          const nextSolid = solidColor || obj.baseColor;
          if (!normExpr || normExpr === "all") {
            const polyLayers = obj.layers.filter((l) => {
              const s = l.selection.trim().toLowerCase();
              return s !== "hetatm" && s !== "water";
            });
            const updateAll = polyLayers.length === 0;
            const nextBase = colorMethod === "solid" && solidColor ? solidColor : obj.baseColor;
            return {
              ...obj,
              baseColor: nextBase,
              layers: obj.layers.map((l) => {
                const s = l.selection.trim().toLowerCase();
                if (!updateAll && (s === "hetatm" || s === "water")) return l;
                return { ...l, colorMethod, solidColor: nextSolid };
              }),
            };
          }

          const polyLayer = obj.layers.find((l) => {
            const s = l.selection.trim().toLowerCase();
            return s !== "hetatm" && s !== "water";
          });
          const targetMethod: RepMethod = polyLayer?.method || obj.layers[0]?.method || "cartoon";
          const existingIdx = obj.layers.findIndex(
            (l) => l.selection.trim().toLowerCase() === normExpr && l.method === targetMethod
          );
          if (existingIdx >= 0) {
            return {
              ...obj,
              layers: obj.layers.map((l, idx) =>
                idx === existingIdx
                  ? { ...l, colorMethod, solidColor: nextSolid, visible: true }
                  : l
              ),
            };
          }

          const baseLayers =
            targetMethod === "surface"
              ? obj.layers.map((l) => {
                  const lSel = l.selection.trim().toLowerCase();
                  if (l.method === "surface" && (lSel === "all" || lSel === "protein")) {
                    return { ...l, selection: `(${l.selection}) and not (${expr})` };
                  }
                  return l;
                })
              : obj.layers;

          return {
            ...obj,
            layers: [
              ...baseLayers,
              {
                id: newLayerId(),
                selection: expr,
                method: targetMethod,
                colorMethod,
                solidColor: nextSolid,
                opacity: 1,
                visible: true,
              },
            ],
          };
        });
      const updated = applyToList(objectsRef.current);
      objectsRef.current = updated;
      setObjects(updated);
    },
    [recordUndoCheckpoint]
  );

  const handleCloseObject = useCallback(
    async (sid: string) => {
      const closing = objectsRef.current.find((o) => o.session.session_id === sid);
      const beforeSnap = captureCurrentSnapshot();
      try {
        await editorDeleteSession(sid);
      } catch {
        // ignore if already gone
      }
      if (closing) {
        recordUndoCheckpoint(`Delete '${closing.session.name}'`, beforeSnap);
      }
      const next = objectsRef.current.filter((o) => o.session.session_id !== sid);
      objectsRef.current = next;
      setObjects(next);
      setActiveSessionId((curr) => (curr === sid ? next[0]?.session.session_id || "" : curr));
    },
    [captureCurrentSnapshot, recordUndoCheckpoint]
  );

  const handleDeleteAll = useCallback(
    async (opts?: { silent?: boolean; skipHistory?: boolean }) => {
      if (
        !opts?.skipHistory &&
        (objectsRef.current.length > 0 ||
          measurementsRef.current.length > 0 ||
          Object.keys(selectionsRef.current).length > 0)
      ) {
        recordUndoCheckpoint("Delete all");
      }
      try {
        await editorClearAllSessions();
      } catch {
        // ignore network/session cleanup issues
      }
      objectsRef.current = [];
      activeObjectRef.current = null;
      selectionsRef.current = {};
      measurementsRef.current = [];
      colorCounterRef.current = 0;
      setObjects([]);
      setActiveSessionId("");
      setSelections({});
      setMeasurements([]);
      setPendingMeasurePt(null);
      setSuperposeState({
        active: false,
        mode: "complex",
        chains: [],
        chainIdx: 0,
        info: "",
        pairSids: [],
      });
      postWorkbenchSync({ type: "clear-all" });
      if (!opts?.silent) {
        appendLog("ok", "Deleted all objects, selections, and measurements");
      }
    },
    [appendLog, recordUndoCheckpoint]
  );

  const handleReinitialize = useCallback(async () => {
    const beforeSnap = captureCurrentSnapshot();
    const hadChanges =
      beforeSnap.objects.length > 0 ||
      beforeSnap.measurements.length > 0 ||
      Object.keys(beforeSnap.selections).length > 0 ||
      beforeSnap.bgColor !== "#000000" ||
      beforeSnap.outlineMode ||
      beforeSnap.activePreset !== "pymol";
    await handleDeleteAll({ silent: true, skipHistory: true });
    bgColorRef.current = "#000000";
    outlineModeRef.current = false;
    activePresetRef.current = "pymol";
    setBgColor("#000000");
    setOutlineMode(false);
    setActivePreset("pymol");
    setMouseMode("rotate");
    aliasesRef.current = {};
    setAliases({});
    viewerRef.current?.resetView();
    setLogs([]);
    if (hadChanges) {
      recordUndoCheckpoint("Reinitialize", beforeSnap);
    }
  }, [captureCurrentSnapshot, handleDeleteAll, recordUndoCheckpoint]);

  const handleSavePng = useCallback(
    async (explicitFilename?: string, highRes = false) => {
      if (!viewerRef.current) throw new Error("3D viewer not ready");
      const dataUrl = viewerRef.current.capturePngDataUrl(highRes);
      if (!dataUrl) throw new Error("Failed to capture PNG snapshot");
      const baseName = activeObjectRef.current?.session.name || "fovea_view";
      const rawName = explicitFilename?.trim();
      const defaultName = rawName
        ? rawName.toLowerCase().endsWith(".png")
          ? rawName
          : `${rawName}.png`
        : `${baseName}${highRes ? "_highres" : ""}.png`;

      if (rawName && (rawName.includes("/") || rawName.includes("\\"))) {
        await exportChartToPath(dataUrl, defaultName);
        appendLog("ok", `Saved PNG snapshot to ${defaultName}`);
        return;
      }
      const chosen = await nativeSaveFile(defaultName, ["PNG Image (*.png)"]);
      if (chosen === undefined) {
        triggerDataUrlDownload(dataUrl, defaultName);
        appendLog("ok", `Downloaded ${defaultName}`);
      } else if (chosen) {
        await exportChartToPath(dataUrl, chosen);
        appendLog("ok", `Saved PNG snapshot to ${chosen}`);
      }
    },
    [appendLog]
  );

  const runScriptByPath = useCallback(
    async (scriptPath: string) => {
      const lower = scriptPath.trim().toLowerCase();
      if (lower.endsWith(".py")) {
        appendLog("info", `Running Python script: ${scriptPath}`);
        const res = await runPythonScript(scriptPath, activeObjectRef.current?.session.session_id);
        if (res.stdout.trim()) {
          res.stdout
            .trimEnd()
            .split(/\r?\n/)
            .forEach((ln) => appendLog("info", ln));
        }
        if (res.stderr.trim()) {
          res.stderr
            .trimEnd()
            .split(/\r?\n/)
            .forEach((ln) => appendLog(res.returncode === 0 ? "warn" : "err", ln));
        }
        appendLog(
          res.returncode === 0 ? "ok" : "err",
          `Python script exited with code ${res.returncode} (${res.elapsed_sec.toFixed(2)}s)`
        );
        return;
      }

      if (lower.endsWith(".tcl")) {
        appendLog("info", `Running VMD TCL script: ${scriptPath}`);
        const res = await runVmdScript(scriptPath);
        if (res.stdout.trim()) {
          res.stdout
            .trimEnd()
            .split(/\r?\n/)
            .forEach((ln) => appendLog("info", ln));
        }
        if (res.stderr.trim()) {
          res.stderr
            .trimEnd()
            .split(/\r?\n/)
            .forEach((ln) => appendLog(res.found ? "warn" : "warn", ln));
        }
        if (res.found) {
          appendLog(
            res.returncode === 0 ? "ok" : "err",
            `VMD script exited with code ${res.returncode} (${res.elapsed_sec.toFixed(2)}s)`
          );
        }
        return;
      }

      // Default: treat as PyMOL .pml macro
      const pml = await readPmlScript(scriptPath);
      appendLog("ok", `Executing ${pml.name} (${pml.commands.length} command(s))...`);
      for (const cmdLine of pml.commands) {
        await execSingleRef.current(cmdLine, 0);
        await new Promise((r) => window.setTimeout(r, 30));
      }
    },
    [appendLog]
  );

  const handleRunScriptPicker = useCallback(async () => {
    const picked = await nativeOpenFiles([
      "Scripts (*.pml;*.py;*.tcl)",
      "PyMOL Macro (*.pml)",
      "Python Script (*.py)",
      "VMD TCL Script (*.tcl)",
    ]);
    if (picked === null) {
      appendLog(
        "warn",
        "Native script picker requires desktop mode; run scripts via 'run <path>', '@<script.pml>', or 'source <script.tcl>' in Console."
      );
      return;
    }
    for (const p of picked) {
      try {
        await runScriptByPath(p);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : `Failed to run ${p}`);
      }
    }
  }, [appendLog, runScriptByPath]);

  const executeSingleCommand = useCallback(
    async (rawLine: string, depth = 0) => {
      const trimmedLine = rawLine.trim();
      if (!trimmedLine) return;

      // Expand user-defined aliases on first token
      const firstSpace = trimmedLine.search(/\s|,/);
      const firstTok = (firstSpace === -1 ? trimmedLine : trimmedLine.slice(0, firstSpace)).toLowerCase();
      const aliasTarget = aliasesRef.current[firstTok];
      if (aliasTarget && depth < 4) {
        const tail = firstSpace === -1 ? "" : trimmedLine.slice(firstSpace);
        const expanded = `${aliasTarget}${tail}`;
        for (const sub of splitCommandStatements(expanded)) {
          await execSingleRef.current(sub, depth + 1);
        }
        return;
      }

      let parsed: ReturnType<typeof parseCommand>;
      try {
        parsed = parseCommand(trimmedLine);
      } catch (err) {
        appendLog("cmd", `Eumbra > ${trimmedLine}`);
        appendLog("err", err instanceof Error ? err.message : "Command failed");
        return;
      }

      if (parsed.type === "clear") {
        setLogs([]);
        return;
      }

      appendLog("cmd", `Eumbra > ${trimmedLine}`);
      try {
        const liveObjects = objectsRef.current;
        const liveActive = activeObjectRef.current;
        const liveSelections = selectionsRef.current;

        const resolveTargetAndExpr = (
          rawExpr: string
        ): { targetSid: string | undefined; innerExpr: string; objName?: string } =>
          resolveObjectPrefixExpr(
            rawExpr,
            liveObjects.map((o) => ({ sessionId: o.session.session_id, name: o.session.name })),
            liveActive?.session.session_id
          );

        const assertValidSelection = (exprToCheck: string) => {
          parseSelectionExpr(exprToCheck, { namedSelections: liveSelections });
        };

        const resolvePairObjects = (aTok?: string, bTok?: string) => {
          const findObj = (tok: string) =>
            liveObjects.find((o) => o.session.name.toLowerCase() === tok.toLowerCase());
          if (aTok && bTok) {
            const o1 = findObj(aTok);
            const o2 = findObj(bTok);
            if (!o1 || !o2) {
              throw new Error(`Could not find both objects '${aTok}' and '${bTok}'`);
            }
            return [o1, o2] as const;
          }
          if (liveObjects.length === 2) {
            return [liveObjects[1], liveObjects[0]] as const;
          }
          throw new Error("Specify <obj1>, <obj2> (or load exactly 2 objects).");
        };

        switch (parsed.type) {
          case "help":
            if (parsed.topic && COMMAND_TOPIC_HELP[parsed.topic]) {
              COMMAND_TOPIC_HELP[parsed.topic].forEach((ln) => appendLog("info", ln));
            } else if (parsed.topic) {
              appendLog("warn", `No detailed topic for '${parsed.topic}'. Showing summary:`);
              COMMAND_HELP_LINES.forEach((ln) => appendLog("info", ln));
            } else {
              COMMAND_HELP_LINES.forEach((ln) => appendLog("info", ln));
            }
            return;

          case "docs":
            await handleCommandReferencePdf();
            return;

          case "ls":
            if (liveObjects.length === 0) {
              appendLog("info", "No structures loaded.");
            } else {
              liveObjects.forEach((o, idx) => {
                const star = o.session.session_id === liveActive?.session.session_id ? "*" : " ";
                const visTxt = o.visible ? "visible" : "hidden";
                appendLog(
                  "info",
                  `[${idx + 1}]${star} ${o.session.name} (${visTxt}) — ${o.session.chains.length} ch, ${o.session.counts.residues} res, ${o.session.counts.atoms} atoms`
                );
              });
            }
            return;

          case "load":
            await handleOpenPath(parsed.path);
            return;

          case "fetch": {
            const res = await fetchRemoteStructure(parsed.query);
            const sess = await editorFromText(res.id, res.data, res.format);
            addLoadedSession(sess);
            return;
          }

          case "align": {
            const [mob, tgt] = resolvePairObjects(parsed.mobile, parsed.target);
            await handleAlignObjects(mob.session.session_id, tgt.session.session_id);
            return;
          }

          case "rms": {
            const [o1, o2] = resolvePairObjects(parsed.objA, parsed.objB);
            const res = await editorRmsd(o1.session.session_id, o2.session.session_id);
            appendLog(
              "ok",
              `RMS(${o1.session.name}, ${o2.session.name}) = ${res.rmsd.toFixed(
                3
              )} Å (${res.aligned_ca} Cα, pairs: ${res.chain_pairs.join("; ")})`
            );
            return;
          }

          case "rms_cur": {
            const [o1, o2] = resolvePairObjects(parsed.objA, parsed.objB);
            const res = await editorRmsCur(o1.session.session_id, o2.session.session_id);
            appendLog(
              "ok",
              `RMS_cur(${o1.session.name}, ${o2.session.name}) = ${res.rmsd.toFixed(
                3
              )} Å (${res.aligned_ca} Cα, current coordinates)`
            );
            return;
          }

          case "remove_op": {
            if (!liveActive) throw new Error("No active structure loaded");
            await runEditOp(liveActive.session.session_id, { op: parsed.op }, parsed.op);
            return;
          }

          case "remove_sel": {
            if (!liveActive || !viewerRef.current) throw new Error("No active structure loaded");
            assertValidSelection(parsed.expr);
            const keys = viewerRef.current.resolveSelection(
              parsed.expr,
              liveActive.session.session_id
            );
            await runEditOp(
              liveActive.session.session_id,
              { op: "delete_residues", residues: keys },
              `Removed ${keys.length} residue(s) (${parsed.expr})`
            );
            return;
          }

          case "select":
            assertValidSelection(parsed.expr);
            handleSelectExpr(parsed.name, parsed.expr);
            return;

          case "create":
          case "extract": {
            if (!viewerRef.current) throw new Error("3D viewer not ready");
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            assertValidSelection(innerExpr);
            const namedExact = Object.values(liveSelections).find(
              (s) => s.name.toLowerCase() === innerExpr.toLowerCase()
            );
            const keys = namedExact
              ? namedExact.residues
              : viewerRef.current.resolveSelection(innerExpr, targetSid);
            if (keys.length === 0) {
              throw new Error(`Selection '${parsed.expr}' matched 0 residues`);
            }
            const beforeSnap = captureCurrentSnapshot();
            const newSess = await editorCrop(targetSid, keys, parsed.name);
            upsertLoadedSession(newSess, { skipHistory: true });
            if (parsed.type === "extract" && innerExpr.trim().toLowerCase() !== "all") {
              maskSelectionOnObject(targetSid, innerExpr);
            }
            recordUndoCheckpoint(
              `${parsed.type === "extract" ? "Extract" : "Create"} '${parsed.name}'`,
              beforeSnap
            );
            return;
          }

          case "split_chains": {
            const targetObj = parsed.target
              ? liveObjects.find(
                  (o) => o.session.name.toLowerCase() === parsed.target!.toLowerCase()
                )
              : liveActive;
            if (!targetObj) {
              throw new Error(
                parsed.target ? `Object '${parsed.target}' not found` : "No active structure loaded"
              );
            }
            if (!targetObj.session.editable) {
              throw new Error(`'${targetObj.session.name}' is view-only and cannot split chains`);
            }
            const beforeSnap = captureCurrentSnapshot();
            const res = await editorSplitChains(targetObj.session.session_id);
            for (const childSess of res.objects) {
              const chId = childSess.chains[0]?.name || "A";
              const chColor = getPymolChainColor(chId, targetObj.paletteIndex);
              upsertLoadedSession(childSess, {
                explicitColor: chColor,
                colorMethod: "solid",
                solidColor: chColor,
                silent: true,
                skipHistory: true,
              });
            }
            const afterSplit = objectsRef.current.map((o) =>
              o.session.session_id === targetObj.session.session_id
                ? { ...o, visible: false }
                : o
            );
            objectsRef.current = afterSplit;
            setObjects(afterSplit);
            recordUndoCheckpoint(`Split chains '${targetObj.session.name}'`, beforeSnap);
            appendLog(
              "ok",
              `Split '${targetObj.session.name}' into ${res.objects.length} chain object(s): ${res.objects
                .map((s) => s.name)
                .join(", ")}`
            );
            return;
          }

          case "show": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            assertValidSelection(innerExpr);
            handleShowRep(targetSid, parsed.rep, innerExpr);
            appendLog("ok", `Showing ${parsed.rep} for '${parsed.expr}'`);
            return;
          }

          case "hide": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            assertValidSelection(innerExpr);
            handleHideRep(targetSid, parsed.rep, innerExpr);
            appendLog("ok", `Hid ${parsed.rep} for '${parsed.expr}'`);
            return;
          }

          case "as": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            assertValidSelection(innerExpr);
            handleAsRep(targetSid, parsed.rep, innerExpr);
            appendLog("ok", `Set representation as ${parsed.rep} for '${parsed.expr}'`);
            return;
          }

          case "color": {
            const { targetSid, innerExpr, objName } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            assertValidSelection(innerExpr);

            const targetObj = objectsRef.current.find((o) => o.session.session_id === targetSid);
            const singleChain = extractSingleChainTarget(innerExpr);
            if (singleChain && targetObj && targetObj.session.editable) {
              const matchedChain =
                targetObj.session.chains.find((c) => c.name === singleChain) ||
                targetObj.session.chains.find(
                  (c) => c.name.toLowerCase() === singleChain.toLowerCase()
                );
              if (!matchedChain) {
                throw new Error(
                  `Chain '${singleChain}' not found in '${targetObj.session.name}' (available: ${
                    targetObj.session.chains.map((c) => c.name).join(", ") || "none"
                  })`
                );
              }
              const actualChain = matchedChain.name;
              const effMethod: ColorMethod = parsed.autoChainHighlight
                ? "solid"
                : parsed.colorMethod;
              const effSolid: string | undefined = parsed.autoChainHighlight
                ? getPymolChainColor(actualChain, targetObj.paletteIndex + 1)
                : parsed.solidColor;

              if (
                targetObj.session.name
                  .toLowerCase()
                  .endsWith(`_chain_${actualChain.toLowerCase()}`)
              ) {
                handleColorLayers(targetObj.session.session_id, effMethod, effSolid, "all");
                appendLog("ok", `Colored '${targetObj.session.name}' by ${effSolid || effMethod}`);
                return;
              }

              const childName = `${targetObj.session.name}_chain_${actualChain}`;
              const existingChild = objectsRef.current.find(
                (o) => o.session.name.toLowerCase() === childName.toLowerCase()
              );
              if (existingChild) {
                const beforeSnap = captureCurrentSnapshot();
                const visUpdated = objectsRef.current.map((o) =>
                  o.session.session_id === existingChild.session.session_id
                    ? { ...o, visible: true }
                    : o
                );
                objectsRef.current = visUpdated;
                setObjects(visUpdated);
                handleColorLayers(
                  existingChild.session.session_id,
                  effMethod,
                  effSolid,
                  "all",
                  { skipHistory: true }
                );
                maskSelectionOnObject(targetObj.session.session_id, `chain ${actualChain}`);
                setActiveSessionId(existingChild.session.session_id);
                recordUndoCheckpoint(
                  `Color ${childName} (${effSolid || effMethod})`,
                  beforeSnap
                );
                appendLog(
                  "ok",
                  `Colored '${existingChild.session.name}' by ${effSolid || effMethod}`
                );
                return;
              }

              const chainResidues: ResidueKey[] = matchedChain.residues.map((r) => ({
                chain: actualChain,
                seq: r.seq,
                icode: r.icode,
              }));
              if (chainResidues.length === 0) {
                throw new Error(`Chain '${actualChain}' has 0 residues`);
              }
              const beforeSnap = captureCurrentSnapshot();
              const fallbackColor = effSolid || getPymolChainColor(actualChain, targetObj.paletteIndex);
              const childSess = await editorCrop(
                targetObj.session.session_id,
                chainResidues,
                childName
              );
              upsertLoadedSession(childSess, {
                explicitColor: fallbackColor,
                colorMethod: effMethod,
                solidColor: effSolid,
                silent: true,
                skipHistory: true,
              });
              maskSelectionOnObject(targetObj.session.session_id, `chain ${actualChain}`);
              recordUndoCheckpoint(
                `Color ${childSess.name} (${effSolid || effMethod})`,
                beforeSnap
              );
              appendLog(
                "ok",
                `Created '${childSess.name}' and colored by ${effSolid || effMethod}`
              );
              return;
            }

            handleColorLayers(targetSid, parsed.colorMethod, parsed.solidColor, innerExpr);
            appendLog(
              "ok",
              `Colored '${
                objName ? objName + (innerExpr === "all" ? "" : ` and ${innerExpr}`) : parsed.expr
              }' by ${parsed.solidColor || parsed.colorMethod}`
            );
            return;
          }

          case "set_color": {
            const hex = registerCustomColor(parsed.name, parsed.rgb);
            appendLog("ok", `Registered color '${parsed.name}' = ${hex}`);
            return;
          }

          case "enable":
          case "disable": {
            const vis = parsed.type === "enable";
            const tok = parsed.target.trim().toLowerCase();
            if (tok === "all") {
              recordUndoCheckpoint(`${vis ? "Enable" : "Disable"} all`);
              const next = objectsRef.current.map((o) => ({ ...o, visible: vis }));
              objectsRef.current = next;
              setObjects(next);
              appendLog("ok", `${vis ? "Enabled" : "Disabled"} all objects`);
              return;
            }
            const targetObj = liveObjects.find((o) => o.session.name.toLowerCase() === tok);
            if (targetObj) {
              recordUndoCheckpoint(`${vis ? "Enable" : "Disable"} '${targetObj.session.name}'`);
              const next = objectsRef.current.map((o) =>
                o.session.session_id === targetObj.session.session_id ? { ...o, visible: vis } : o
              );
              objectsRef.current = next;
              setObjects(next);
              appendLog("ok", `${vis ? "Enabled" : "Disabled"} '${targetObj.session.name}'`);
              return;
            }
            const selKey = Object.keys(liveSelections).find((k) => k.toLowerCase() === tok);
            if (selKey) {
              recordUndoCheckpoint(`${vis ? "Enable" : "Disable"} (${selKey})`);
              const nextSel = {
                ...selectionsRef.current,
                [selKey]: { ...selectionsRef.current[selKey], visible: vis },
              };
              selectionsRef.current = nextSel;
              setSelections(nextSel);
              appendLog("ok", `${vis ? "Enabled" : "Disabled"} selection (${selKey})`);
              return;
            }
            throw new Error(`Object or selection '${parsed.target}' not found`);
          }

          case "label": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            assertValidSelection(innerExpr);
            recordUndoCheckpoint(`Label '${parsed.expr}'`);
            const next = objectsRef.current.map((o) =>
              o.session.session_id === targetSid
                ? {
                    ...o,
                    customLabels: [
                      ...(o.customLabels || []),
                      { id: newLayerId(), selection: innerExpr, prop: parsed.prop },
                    ],
                  }
                : o
            );
            objectsRef.current = next;
            setObjects(next);
            appendLog("ok", `Labeled '${parsed.expr}' (${parsed.prop})`);
            return;
          }

          case "unlabel": {
            if (!parsed.expr || parsed.expr.trim().toLowerCase() === "all") {
              recordUndoCheckpoint("Unlabel all");
              const next = objectsRef.current.map((o) => ({
                ...o,
                labelMode: "none" as LabelMode,
                customLabels: [],
              }));
              objectsRef.current = next;
              setObjects(next);
              appendLog("ok", "Cleared labels on all objects");
              return;
            }
            const { targetSid } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            recordUndoCheckpoint(`Unlabel '${parsed.expr}'`);
            const next = objectsRef.current.map((o) =>
              o.session.session_id === targetSid
                ? { ...o, labelMode: "none" as LabelMode, customLabels: [] }
                : o
            );
            objectsRef.current = next;
            setObjects(next);
            appendLog("ok", `Cleared labels on '${parsed.expr}'`);
            return;
          }

          case "count_atoms":
          case "count_residues": {
            if (!viewerRef.current) throw new Error("3D viewer not ready");
            if (liveObjects.length === 0) throw new Error("No structure loaded");
            let targetSid: string | undefined;
            let innerExpr = "all";
            if (parsed.expr && parsed.expr.trim().toLowerCase() !== "all") {
              const resolved = resolveTargetAndExpr(parsed.expr);
              targetSid = resolved.targetSid;
              innerExpr = resolved.innerExpr;
            }
            const counts = viewerRef.current.countSelection(innerExpr, targetSid);
            if (parsed.type === "count_atoms") {
              appendLog("ok", `count_atoms: ${counts.atoms} atoms`);
            } else {
              appendLog("ok", `count_residues: ${counts.residues} residues`);
            }
            return;
          }

          case "preset":
            applyVisualPreset(parsed.preset);
            appendLog("ok", `Applied visual preset: ${parsed.preset}`);
            return;

          case "png":
            await handleSavePng(parsed.filename, false);
            return;

          case "delete": {
            const normTarget = parsed.target.trim().toLowerCase();
            if (normTarget === "all" || normTarget === "*") {
              await handleDeleteAll();
              return;
            }
            const targetObj = liveObjects.find(
              (o) => o.session.name.toLowerCase() === normTarget
            );
            if (targetObj) {
              await handleCloseObject(targetObj.session.session_id);
              appendLog("ok", `Deleted object '${targetObj.session.name}'`);
              return;
            }
            const selKey = Object.keys(liveSelections).find(
              (k) => k.toLowerCase() === normTarget
            );
            if (selKey) {
              recordUndoCheckpoint(`Delete (${selKey})`);
              const nextSel = { ...selectionsRef.current };
              delete nextSel[selKey];
              selectionsRef.current = nextSel;
              setSelections(nextSel);
              appendLog("ok", `Deleted selection (${selKey})`);
              return;
            }
            throw new Error(`Object or selection '${parsed.target}' not found`);
          }

          case "reinitialize":
            await handleReinitialize();
            return;

          case "save":
            await handleSaveAs(undefined, parsed.path);
            return;

          case "bg_color":
            recordUndoCheckpoint(`Background ${parsed.color}`);
            bgColorRef.current = parsed.color;
            setBgColor(parsed.color);
            appendLog("ok", `Background set to ${parsed.color}`);
            return;

          case "measure_sasa": {
            if (!liveActive) throw new Error("No active structure loaded");
            let keys: ResidueKey[] | undefined;
            let sasaSid = liveActive.session.session_id;
            if (parsed.expr && viewerRef.current) {
              const resolved = resolveTargetAndExpr(parsed.expr);
              sasaSid = resolved.targetSid || sasaSid;
              assertValidSelection(resolved.innerExpr);
              keys = viewerRef.current.resolveSelection(resolved.innerExpr, sasaSid);
            }
            await handleComputeSasa(sasaSid, keys);
            return;
          }

          case "measure_rmsd": {
            const [o1, o2] = resolvePairObjects(parsed.objA, parsed.objB);
            const res = await editorRmsd(o1.session.session_id, o2.session.session_id);
            appendLog(
              "ok",
              `RMSD(${o1.session.name}, ${o2.session.name}) = ${res.rmsd.toFixed(
                3
              )} Å (${res.aligned_ca} Cα, pairs: ${res.chain_pairs.join("; ")})`
            );
            return;
          }

          case "measure_dist": {
            if (!parsed.exprA || !parsed.exprB) {
              setMouseMode("measure");
              setPendingMeasurePt(null);
              appendLog("info", "Measure Distance tool active — click two atoms in the 3D canvas.");
              return;
            }
            if (!viewerRef.current) throw new Error("3D viewer not ready");
            const rA = resolveTargetAndExpr(parsed.exprA);
            const rB = resolveTargetAndExpr(parsed.exprB);
            const ptA = viewerRef.current.firstAtomPoint(rA.innerExpr, rA.targetSid);
            const ptB = viewerRef.current.firstAtomPoint(rB.innerExpr, rB.targetSid);
            if (!ptA || !ptB) {
              throw new Error(`Could not resolve atoms for '${parsed.exprA}' and '${parsed.exprB}'`);
            }
            const dx = ptA.x - ptB.x;
            const dy = ptA.y - ptB.y;
            const dz = ptA.z - ptB.z;
            const dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
            recordUndoCheckpoint("Distance measurement");
            const nextMeas = [
              ...measurementsRef.current,
              { name: parsed.name, a: ptA, b: ptB, distance: dist },
            ];
            measurementsRef.current = nextMeas;
            setMeasurements(nextMeas);
            appendLog(
              "ok",
              `${parsed.name ? `${parsed.name}: ` : ""}Distance(${ptA.label}, ${ptB.label}) = ${dist.toFixed(2)} Å`
            );
            return;
          }

          case "turn":
            viewerRef.current?.turn(parsed.axis, parsed.degrees);
            appendLog("ok", `Rotated view ${parsed.degrees}° around ${parsed.axis.toUpperCase()}`);
            return;

          case "move":
            viewerRef.current?.move(parsed.axis, parsed.amount);
            appendLog("ok", `Moved view ${parsed.amount} along ${parsed.axis.toUpperCase()}`);
            return;

          case "rock": {
            const on = viewerRef.current?.toggleRock() ?? false;
            appendLog("ok", on ? "Camera rock enabled" : "Camera rock stopped");
            return;
          }

          case "clip":
            viewerRef.current?.clip(parsed.mode, parsed.value);
            appendLog("ok", `Clip ${parsed.mode} set to ${parsed.value}`);
            return;

          case "get_view": {
            const v = viewerRef.current?.getView() || [];
            appendLog("ok", `set_view ${JSON.stringify(v)}`);
            return;
          }

          case "set_view":
            viewerRef.current?.setView(parsed.values);
            appendLog("ok", "Restored camera view");
            return;

          case "alias":
            if (!parsed.short || !parsed.expansion) {
              const entries = Object.entries(aliasesRef.current);
              if (entries.length === 0) {
                appendLog("info", "No aliases defined. Example: alias cbc, util.cbc");
              } else {
                entries.forEach(([k, v]) => appendLog("info", `alias ${k} -> ${v}`));
              }
              return;
            }
            aliasesRef.current = { ...aliasesRef.current, [parsed.short]: parsed.expansion };
            setAliases((prev) => ({ ...prev, [parsed.short!]: parsed.expansion! }));
            appendLog("ok", `Alias '${parsed.short}' -> '${parsed.expansion}'`);
            return;

          case "run_script":
            await runScriptByPath(parsed.path);
            return;

          case "run_vmd": {
            appendLog("info", `Running VMD TCL script: ${parsed.path}`);
            const res = await runVmdScript(parsed.path);
            if (res.stdout.trim()) {
              res.stdout.trimEnd().split(/\r?\n/).forEach((ln) => appendLog("info", ln));
            }
            if (res.stderr.trim()) {
              res.stderr.trimEnd().split(/\r?\n/).forEach((ln) => appendLog("warn", ln));
            }
            if (res.found) {
              appendLog(
                res.returncode === 0 ? "ok" : "err",
                `VMD script exited with code ${res.returncode} (${res.elapsed_sec.toFixed(2)}s)`
              );
            }
            return;
          }

          case "run_pymol": {
            appendLog("info", `Running external PyMOL script: ${parsed.path}`);
            const res = await runPymolScript(parsed.path);
            if (res.stdout.trim()) {
              res.stdout.trimEnd().split(/\r?\n/).forEach((ln) => appendLog("info", ln));
            }
            if (res.stderr.trim()) {
              res.stderr.trimEnd().split(/\r?\n/).forEach((ln) => appendLog("warn", ln));
            }
            if (res.found) {
              appendLog(
                res.returncode === 0 ? "ok" : "err",
                `External PyMOL exited with code ${res.returncode} (${res.elapsed_sec.toFixed(2)}s)`
              );
            }
            return;
          }

          case "open_plot":
            if (!liveActive || !liveActive.session.editable) {
              throw new Error("Load an editable PDB/mmCIF structure before opening plots");
            }
            openPlotDrawer(parsed.tab, parsed.cutoff);
            appendLog("ok", `Opened Structural Analysis: ${parsed.tab}`);
            return;

          case "center":
            if (parsed.expr && viewerRef.current) {
              const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
              if (targetSid && innerExpr === "all") {
                viewerRef.current.center({}, targetSid);
              } else if (targetSid) {
                const keys = viewerRef.current.resolveSelection(innerExpr, targetSid);
                viewerRef.current.center(residuesToSpec(keys), targetSid);
              } else {
                viewerRef.current.center();
              }
            } else {
              viewerRef.current?.center();
            }
            return;

          case "orient":
            if (parsed.expr && viewerRef.current) {
              const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
              if (targetSid && innerExpr === "all") {
                viewerRef.current.orient(targetSid);
              } else if (targetSid) {
                const keys = viewerRef.current.resolveSelection(innerExpr, targetSid);
                viewerRef.current.orient(targetSid, residuesToSpec(keys));
              } else {
                viewerRef.current.orient();
              }
            } else {
              viewerRef.current?.orient();
            }
            return;

          case "zoom":
            if (parsed.expr && viewerRef.current) {
              const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
              if (targetSid && innerExpr === "all") {
                viewerRef.current.zoomTo({}, targetSid);
              } else if (targetSid) {
                const keys = viewerRef.current.resolveSelection(innerExpr, targetSid);
                viewerRef.current.zoomTo(residuesToSpec(keys), targetSid);
              } else {
                viewerRef.current.zoomTo();
              }
            } else {
              viewerRef.current?.zoomTo();
            }
            return;

          case "reset":
            viewerRef.current?.resetView();
            return;

          case "undo":
            await handleUndo();
            return;

          case "redo":
            await handleRedo();
            return;
        }
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Command failed");
      }
    },
    [
      addLoadedSession,
      appendLog,
      applyVisualPreset,
      captureCurrentSnapshot,
      handleAlignObjects,
      handleAsRep,
      handleCloseObject,
      handleColorLayers,
      handleCommandReferencePdf,
      handleComputeSasa,
      handleDeleteAll,
      handleHideRep,
      handleOpenPath,
      handleRedo,
      handleReinitialize,
      handleSaveAs,
      handleSavePng,
      handleSelectExpr,
      handleShowRep,
      handleUndo,
      maskSelectionOnObject,
      openPlotDrawer,
      recordUndoCheckpoint,
      runEditOp,
      runScriptByPath,
      upsertLoadedSession,
    ]
  );

  execSingleRef.current = executeSingleCommand;

  const handleExecuteCommand = useCallback(async (rawLine: string) => {
    const statements = splitCommandStatements(rawLine);
    if (statements.length === 0) return;
    for (const stmt of statements) {
      await execSingleRef.current(stmt, 0);
    }
  }, []);

  useEffect(() => {
    const bridge = { openPath: handleOpenPath, execCommand: handleExecuteCommand };
    window.__eumbra = bridge;
    window.__cherry = bridge;
    return () => {
      delete window.__eumbra;
      delete window.__cherry;
    };
  }, [handleExecuteCommand, handleOpenPath]);

  // Global keyboard shortcuts (Ctrl+O, Ctrl+S, Ctrl+Z, Ctrl+Y / Ctrl+Shift+Z, Delete, Esc)
  useEffect(() => {
    if (!isActive) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isConsoleInput = Boolean(
        target &&
          (target.getAttribute?.("data-console-input") === "true" ||
            target.closest?.('[data-console-input="true"]') !== null)
      );
      const textValue =
        target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement
          ? target.value
          : target?.isContentEditable
            ? target.textContent || ""
            : "";

      const undoRedoAction = resolveUndoRedoShortcut({
        key: e.key,
        code: e.code,
        ctrlKey: e.ctrlKey,
        metaKey: e.metaKey,
        shiftKey: e.shiftKey,
        altKey: e.altKey,
        target: target
          ? {
              isConsoleInput,
              tagName: target.tagName,
              inputType: target instanceof HTMLInputElement ? target.type : undefined,
              isContentEditable:
                target.isContentEditable ||
                target.closest?.("[contenteditable='true'], [contenteditable='']") !== null,
              textValue,
            }
          : null,
      });

      if (undoRedoAction === "undo") {
        e.preventDefault();
        e.stopPropagation();
        void undoFnRef.current();
        return;
      }
      if (undoRedoAction === "redo") {
        e.preventDefault();
        e.stopPropagation();
        void redoFnRef.current();
        return;
      }

      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable ||
          target.closest?.("[contenteditable='true'], [contenteditable='']") !== null);
      if (inInput) return;

      const keyLower = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && keyLower === "o") {
        e.preventDefault();
        handleOpenPicker();
      } else if ((e.ctrlKey || e.metaKey) && keyLower === "s") {
        e.preventDefault();
        handleSaveAs();
      } else if (e.key === "Delete") {
        if (activeObject?.session.editable && activeSele.length > 0) {
          e.preventDefault();
          handleDeleteSelected();
        }
      } else if (e.key === "Escape") {
        setSelections((prev) => {
          if (!prev["sele"] || prev["sele"].residues.length === 0) return prev;
          return { ...prev, sele: { ...prev["sele"], residues: [] } };
        });
        setPendingMeasurePt(null);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [
    activeObject,
    activeSele.length,
    handleDeleteSelected,
    handleOpenPicker,
    handleSaveAs,
    isActive,
  ]);

  // Drag-resize helper for splitters
  const startSplitterDrag = useCallback(
    (
      e: React.MouseEvent,
      axis: "x" | "y",
      initialVal: number,
      lo: number,
      hi: number,
      invertDelta: boolean,
      storageKey: string,
      setter: (next: number) => void
    ) => {
      e.preventDefault();
      const startPos = axis === "x" ? e.clientX : e.clientY;
      let latest = initialVal;
      document.body.style.userSelect = "none";
      document.body.style.cursor = axis === "x" ? "col-resize" : "row-resize";

      const onMove = (ev: MouseEvent) => {
        const curPos = axis === "x" ? ev.clientX : ev.clientY;
        const delta = curPos - startPos;
        latest = clamp(initialVal + (invertDelta ? -delta : delta), lo, hi);
        setter(latest);
      };

      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        document.body.style.userSelect = "";
        document.body.style.cursor = "";
        try {
          localStorage.setItem(storageKey, String(Math.round(latest)));
        } catch {
          // ignore storage error
        }
        requestAnimationFrame(() => viewerRef.current?.resize());
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    },
    []
  );

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-[#161210] text-[#f2eae4]">
      <MenuBar
        hasActive={Boolean(activeObject)}
        editable={Boolean(activeObject?.session.editable)}
        canUndo={historyMeta.canUndo}
        canRedo={historyMeta.canRedo}
        undoLabel={historyMeta.undoLabel}
        redoLabel={historyMeta.redoLabel}
        hasSelection={activeSele.length > 0}
        showSeq={showSeq}
        showConsole={showConsole}
        showAxes={showAxes}
        bgDark={bgColor !== "#ffffff" && bgColor !== "#f8fafc"}
        onOpenFile={handleOpenPicker}
        onRunScript={() => void handleRunScriptPicker()}
        onSaveAs={(fmt) => handleSaveAs(fmt)}
        onCloseActive={() => activeObject && handleCloseObject(activeObject.session.session_id)}
        onUndo={handleUndo}
        onRedo={handleRedo}
        onEditOp={(op) =>
          activeObject && runEditOp(activeObject.session.session_id, { op }, op)
        }
        onPromptDeleteChain={() => {
          if (!activeObject || activeObject.session.chains.length < 2) return;
          setModal({
            kind: "delete_chain",
            sid: activeObject.session.session_id,
            chosen: activeObject.session.chains[0]?.name || "A",
          });
        }}
        onPromptRenameChain={() => {
          if (!activeObject) return;
          setModal({
            kind: "rename_chain",
            sid: activeObject.session.session_id,
            oldChain: activeObject.session.chains[0]?.name || "A",
            newChain: "",
          });
        }}
        onDeleteSelected={handleDeleteSelected}
        onCropSelected={() => handleCropSelected()}
        onSelectExpr={(name, expr) => handleSelectExpr(name, expr)}
        onSelectInterface={() => handleSelectInterface()}
        onInvertSelection={() => {
          if (!activeObject) return;
          recordUndoCheckpoint("Invert selection");
          const curSet = new Set(activeSele.map((r) => `${r.chain}:${r.seq}:${r.icode}`));
          const inverted: ResidueKey[] = [];
          for (const ch of activeObject.session.chains) {
            for (const r of ch.residues) {
              const k = `${ch.name}:${r.seq}:${r.icode}`;
              if (!curSet.has(k)) {
                inverted.push({ chain: ch.name, seq: r.seq, icode: r.icode });
              }
            }
          }
          const next = {
            ...selectionsRef.current,
            sele: { name: "sele", expr: "not sele", residues: inverted, visible: true },
          };
          selectionsRef.current = next;
          setSelections(next);
        }}
        onClearSelection={() => {
          const next = {
            ...selectionsRef.current,
            sele: { name: "sele", expr: "", residues: [], visible: true },
          };
          selectionsRef.current = next;
          setSelections(next);
        }}
        onOpenPlot={(tab) => openPlotDrawer(tab)}
        onComputeSasa={() => activeObject && void handleComputeSasa(activeObject.session.session_id)}
        onToggleSeq={() => setShowSeq((v) => !v)}
        onToggleConsole={() => setShowConsole((v) => !v)}
        onToggleAxes={() => setShowAxes((v) => !v)}
        onResetCamera={() => viewerRef.current?.resetView()}
        onClearMeasurements={() => {
          if (measurementsRef.current.length > 0) {
            recordUndoCheckpoint("Clear measurements");
          }
          measurementsRef.current = [];
          setMeasurements([]);
          setPendingMeasurePt(null);
        }}
        onToggleBg={() => {
          recordUndoCheckpoint("Toggle background");
          const next = bgColorRef.current === "#000000" ? "#f8fafc" : "#000000";
          bgColorRef.current = next;
          setBgColor(next);
        }}
        onDownloadCommandPdf={() => void handleCommandReferencePdf()}
        onShowConsoleHelp={() => {
          setShowConsole(true);
          COMMAND_HELP_LINES.forEach((ln) => appendLog("info", ln));
        }}
      />

      {/* Compact Toolbar */}
      <div className="flex flex-wrap items-center gap-2 border-b border-[#362b24] bg-[#161210] px-3 py-1.5 text-[11px]">
        <button
          type="button"
          onClick={handleOpenPicker}
          className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-2.5 py-1 font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
        >
          <FolderOpen className="h-3.5 w-3.5 text-[#d9a06c]" />
          Open File
        </button>

        <FetchBox
          onLoaded={async (res) => {
            try {
              const sess = await editorFromText(res.id, res.data, res.format);
              addLoadedSession(sess);
            } catch (err) {
              appendLog("err", err instanceof Error ? err.message : "Failed to open fetched structure");
            }
          }}
          onError={(msg) => msg && appendLog("err", msg)}
        />

        <span className="mx-1 h-4 w-px bg-[#362b24]" />

        <button
          type="button"
          disabled={!activeObject}
          onClick={() => handleSaveAs()}
          className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-2.5 py-1 font-medium text-[#f2eae4] hover:border-emerald-500 hover:bg-[#2b231e] disabled:opacity-40"
        >
          <Save className="h-3.5 w-3.5 text-emerald-400" />
          Save As...
        </button>

        <button
          type="button"
          disabled={!historyMeta.canUndo}
          onClick={handleUndo}
          aria-label={historyMeta.undoLabel ? `Undo: ${historyMeta.undoLabel}` : "Undo"}
          title={
            historyMeta.undoLabel
              ? `Undo: ${historyMeta.undoLabel} (Ctrl+Z)`
              : "Undo (Ctrl+Z)"
          }
          className="flex items-center justify-center border border-[#362b24] bg-[#201a16] p-1.5 text-[#b0a195] hover:border-[#4a3b31] hover:text-[#f2eae4] disabled:opacity-35"
        >
          <Undo2 className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          disabled={!historyMeta.canRedo}
          onClick={handleRedo}
          aria-label={historyMeta.redoLabel ? `Redo: ${historyMeta.redoLabel}` : "Redo"}
          title={
            historyMeta.redoLabel
              ? `Redo: ${historyMeta.redoLabel} (Ctrl+Y / Ctrl+Shift+Z)`
              : "Redo (Ctrl+Y / Ctrl+Shift+Z)"
          }
          className="flex items-center justify-center border border-[#362b24] bg-[#201a16] p-1.5 text-[#b0a195] hover:border-[#4a3b31] hover:text-[#f2eae4] disabled:opacity-35"
        >
          <Redo2 className="h-3.5 w-3.5" />
        </button>

        <span className="mx-1 h-4 w-px bg-[#362b24]" />

        {/* Compact 1-click Visual Presets */}
        <div className="flex items-center gap-1" title="1-Click Visual Preset">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-[#7c6d62]">
            Preset
          </span>
          <div className="flex border border-[#362b24] bg-[#0e0b0a]">
            {PRESET_OPTIONS.map((p) => (
              <button
                key={p.id}
                type="button"
                data-testid={`preset-btn-${p.id}`}
                onClick={() => applyVisualPreset(p.id)}
                className={`px-2 py-0.5 text-[10px] font-medium transition ${
                  activePreset === p.id
                    ? "bg-[#8c5a32] text-[#f2eae4]"
                    : "text-[#b0a195] hover:bg-[#2b231e] hover:text-[#f2eae4]"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        <button
          type="button"
          data-testid="plots-btn"
          disabled={!activeObject?.session.editable}
          onClick={() => openPlotDrawer(plotsTab)}
          title="Open Eumbra — Fovea Plots window (Ramachandran, Contact Map & Residue Profiles)"
          className={`flex items-center gap-1 border px-2.5 py-1 font-medium transition disabled:opacity-40 ${
            plotsOpen
              ? "border-[#c68b59] bg-[#8c5a32] text-[#f2eae4]"
              : "border-[#362b24] bg-[#201a16] text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
          }`}
        >
          <BarChart3 className="h-3.5 w-3.5 text-[#c68b59]" />
          Fovea Plots
        </button>

        <input
          ref={fileInputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => {
            const list = Array.from(e.target.files || []);
            if (list.length > 0) {
              void handleUploadFiles(list);
            }
            e.target.value = "";
          }}
        />
      </div>

      {/* Top SEQ Strip */}
      {showSeq && (
        <SequenceStrip
          objectName={activeObject?.session.name || ""}
          editable={Boolean(activeObject?.session.editable)}
          chains={activeObject?.session.chains || []}
          objects={objects.map((o) => ({
            sessionId: o.session.session_id,
            name: o.session.name,
            baseColor: o.baseColor,
            chainCount: o.session.chains.length,
          }))}
          activeSessionId={activeObject?.session.session_id || ""}
          paletteIndex={activeObject?.paletteIndex ?? 0}
          colorByChain={Boolean(
            activeObject?.layers.some(
              (l) =>
                l.visible &&
                l.selection.trim().toLowerCase() !== "hetatm" &&
                l.selection.trim().toLowerCase() !== "water" &&
                l.colorMethod === "chain"
            )
          )}
          onSelectObject={(sid) => setActiveSessionId(sid)}
          selectedResidues={activeSele}
          onChangeSelection={(resList) =>
            setSelections((prev) => ({
              ...prev,
              sele: { name: "sele", expr: "seq", residues: resList, visible: true },
            }))
          }
          onDeleteSelected={handleDeleteSelected}
          onCropSelected={() => handleCropSelected()}
          onClearSelection={() =>
            setSelections((prev) => ({
              ...prev,
              sele: { name: "sele", expr: "", residues: [], visible: true },
            }))
          }
        />
      )}

      {/* Center Canvas + Right Panel */}
      <div className="flex flex-1 min-h-0 overflow-hidden">
        <div className="flex flex-1 flex-col min-w-0">
          <WorkbenchViewer
            ref={viewerRef}
            objects={objects}
            activeSessionId={activeObject?.session.session_id || ""}
            selections={selections}
            mouseMode={mouseMode}
            bgColor={bgColor}
            outlineMode={outlineMode}
            showAxes={showAxes}
            activePreset={activePreset}
            measurements={measurements}
            onPickAtom={(info) => {
              appendLog(
                "info",
                `Picked: /${info.chain}/${info.resn}\`${info.resi}/${info.atom} (${info.elem}) xyz=(${info.x.toFixed(
                  2
                )}, ${info.y.toFixed(2)}, ${info.z.toFixed(2)}) B=${info.b.toFixed(2)}`
              );
            }}
            onMeasurePoint={(pt) => {
              if (!pendingMeasurePt) {
                setPendingMeasurePt(pt);
                appendLog("info", `Measure start: ${pt.label} — click second atom...`);
              } else {
                const dx = pt.x - pendingMeasurePt.x;
                const dy = pt.y - pendingMeasurePt.y;
                const dz = pt.z - pendingMeasurePt.z;
                const dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
                recordUndoCheckpoint("Distance measurement");
                const nextMeas = [
                  ...measurementsRef.current,
                  { a: pendingMeasurePt, b: pt, distance: dist },
                ];
                measurementsRef.current = nextMeas;
                setMeasurements(nextMeas);
                appendLog(
                  "ok",
                  `Distance(${pendingMeasurePt.label}, ${pt.label}) = ${dist.toFixed(2)} Å`
                );
                setPendingMeasurePt(null);
              }
            }}
            onDropFiles={(files) => {
              void handleUploadFiles(files);
            }}
            onWarning={(msg) => appendLog("warn", msg)}
            onShowAllObjects={() => {
              recordUndoCheckpoint("Show all objects");
              const next = objectsRef.current.map((o) => ({ ...o, visible: true }));
              objectsRef.current = next;
              setObjects(next);
            }}
            onHideAllObjects={() => {
              recordUndoCheckpoint("Hide all objects");
              const next = objectsRef.current.map((o) => ({ ...o, visible: false }));
              objectsRef.current = next;
              setObjects(next);
            }}
            onChangeBgColor={(hex) => {
              recordUndoCheckpoint(`Background ${hex}`);
              bgColorRef.current = hex;
              setBgColor(hex);
            }}
            onSaveHighResPng={() => {
              void handleSavePng(undefined, true).catch((err) =>
                appendLog("err", err instanceof Error ? err.message : "Failed to save high-res PNG")
              );
            }}
            onDeleteAll={() => {
              void handleDeleteAll();
            }}
            onReinitialize={() => {
              void handleReinitialize();
            }}
          />

          {showConsole && (
            <>
              <div
                title="Drag to resize Command Console"
                onMouseDown={(e) =>
                  startSplitterDrag(
                    e,
                    "y",
                    consoleHeight,
                    90,
                    420,
                    true,
                    "eumbra_wb_console_height",
                    setConsoleHeight
                  )
                }
                className="h-1 shrink-0 cursor-row-resize bg-[#362b24] hover:bg-[#c68b59] transition-colors"
              />
              <CommandConsole
                height={consoleHeight}
                logs={logs}
                objectNames={objects.map((o) => o.session.name)}
                selectionNames={Object.keys(selections)}
                aliasNames={Object.keys(aliases)}
                onHint={(text) => appendLog("info", text)}
                onExecute={handleExecuteCommand}
                onClear={() => setLogs([])}
                onCollapse={() => setShowConsole(false)}
              />
            </>
          )}
        </div>

        {/* Vertical Splitter between 3D Canvas and Right Panel */}
        <div
          title="Drag to resize Objects / Representations panel"
          onMouseDown={(e) =>
            startSplitterDrag(
              e,
              "x",
              rightWidth,
              240,
              600,
              true,
              "eumbra_wb_right_width",
              setRightWidth
            )
          }
          className="w-1 shrink-0 cursor-col-resize bg-[#362b24] hover:bg-[#c68b59] transition-colors"
        />

        {/* Resizable Right Panel: Objects + Representations */}
        <aside
          style={{ width: rightWidth }}
          className="flex shrink-0 flex-col bg-[#161210] overflow-hidden"
        >
          <ObjectsPanel
            height={objectsHeight}
            objects={objects}
            activeSessionId={activeObject?.session.session_id || ""}
            selections={selections}
            superposeState={superposeState}
            onSuperposeModeChange={(mode) =>
              setSuperposeState((prev) => ({ ...prev, mode }))
            }
            onSuperposeChainIdxChange={(chainIdx) =>
              setSuperposeState((prev) => ({ ...prev, chainIdx }))
            }
            onSelectActive={(sid) => setActiveSessionId(sid)}
            onToggleVisible={(sid) => {
              const tgt = objectsRef.current.find((o) => o.session.session_id === sid);
              recordUndoCheckpoint(
                tgt ? `${tgt.visible ? "Hide" : "Show"} '${tgt.session.name}'` : "Toggle visibility"
              );
              const next = objectsRef.current.map((o) =>
                o.session.session_id === sid ? { ...o, visible: !o.visible } : o
              );
              objectsRef.current = next;
              setObjects(next);
            }}
            onAction={(sid, action) => {
              const target = objects.find((o) => o.session.session_id === sid);
              if (!target) return;
              switch (action) {
                case "zoom":
                  viewerRef.current?.zoomTo({}, sid);
                  break;
                case "orient":
                  viewerRef.current?.orient(sid);
                  break;
                case "remove_solvent":
                  runEditOp(sid, { op: "remove_solvent" }, "Removed solvent");
                  break;
                case "delete_chain":
                  if (target.session.chains.length < 2) {
                    appendLog("warn", "Cannot delete the only remaining chain.");
                    return;
                  }
                  setModal({
                    kind: "delete_chain",
                    sid,
                    chosen: target.session.chains[0].name,
                  });
                  break;
                case "rename_chain":
                  setModal({
                    kind: "rename_chain",
                    sid,
                    oldChain: target.session.chains[0]?.name || "A",
                    newChain: "",
                  });
                  break;
                case "select_interface":
                  setActiveSessionId(sid);
                  handleSelectInterface(sid);
                  break;
                case "compute_sasa":
                  handleComputeSasa(sid);
                  break;
                case "crop":
                  handleCropSelected(sid);
                  break;
                case "save_as":
                  setActiveSessionId(sid);
                  handleSaveAs();
                  break;
                case "close":
                  handleCloseObject(sid);
                  break;
              }
            }}
            onAlignTo={handleAlignObjects}
            onShowRep={(sid, rep) => handleShowRep(sid, rep)}
            onHideRep={(sid, rep) => handleHideRep(sid, rep)}
            onLabelMode={(sid, mode: LabelMode) => {
              recordUndoCheckpoint(`Label mode: ${mode}`);
              const next = objectsRef.current.map((o) =>
                o.session.session_id === sid
                  ? {
                      ...o,
                      labelMode: mode,
                      customLabels: mode === "none" ? [] : o.customLabels,
                    }
                  : o
              );
              objectsRef.current = next;
              setObjects(next);
            }}
            onColorAll={(sid, method, solid) => handleColorLayers(sid, method, solid)}
            onToggleSelectionVisible={(name) => {
              recordUndoCheckpoint(`Toggle selection (${name})`);
              const next = {
                ...selectionsRef.current,
                [name]: {
                  ...selectionsRef.current[name],
                  visible: !selectionsRef.current[name].visible,
                },
              };
              selectionsRef.current = next;
              setSelections(next);
            }}
            onDeleteSelection={(name) => {
              recordUndoCheckpoint(`Delete (${name})`);
              const next = { ...selectionsRef.current };
              delete next[name];
              selectionsRef.current = next;
              setSelections(next);
            }}
            onZoomSelection={(name) => {
              const sel = selections[name];
              if (sel && sel.residues.length > 0 && activeObject) {
                viewerRef.current?.zoomTo(
                  residuesToSpec(sel.residues),
                  activeObject.session.session_id
                );
              }
            }}
          />

          {/* Horizontal Splitter between Objects and Representations */}
          <div
            title="Drag to resize Objects vs Representations"
            onMouseDown={(e) =>
              startSplitterDrag(
                e,
                "y",
                objectsHeight,
                120,
                500,
                false,
                "eumbra_wb_objects_height",
                setObjectsHeight
              )
            }
            className="h-1 shrink-0 cursor-row-resize bg-[#362b24] hover:bg-[#c68b59] transition-colors"
          />

          <RepresentationsPanel
            key={activeObject?.session.session_id || "none"}
            activeObject={activeObject}
            selections={selections}
            onResetStyle={() =>
              activeObject &&
              applyVisualPreset(activePresetRef.current, activeObject.session.session_id)
            }
            onAddLayer={() => {
              if (!activeObject) return;
              recordUndoCheckpoint("Add representation layer");
              const next = objectsRef.current.map((o) =>
                o.session.session_id === activeObject.session.session_id
                  ? {
                      ...o,
                      layers: [
                        ...o.layers,
                        {
                          id: newLayerId(),
                          selection: activeSele.length > 0 ? "sele" : "protein",
                          method: "stick" as RepMethod,
                          colorMethod: (o.session.editable ? "solid" : "element") as ColorMethod,
                          solidColor: o.baseColor,
                          opacity: 1,
                          visible: true,
                        },
                      ],
                    }
                  : o
              );
              objectsRef.current = next;
              setObjects(next);
            }}
            onUpdateLayer={(layerId, patch) => {
              if (!activeObject) return;
              const now = Date.now();
              if (
                lastLayerEditRef.current.layerId !== layerId ||
                now - lastLayerEditRef.current.ts > 600
              ) {
                recordUndoCheckpoint("Edit representation layer");
              }
              lastLayerEditRef.current = { layerId, ts: now };
              const next = objectsRef.current.map((o) => {
                if (o.session.session_id !== activeObject.session.session_id) return o;
                const updatedLayers = o.layers.map((l) =>
                  l.id === layerId ? { ...l, ...patch } : l
                );
                // Prevent turning off all visible representations
                if (updatedLayers.length > 0 && !updatedLayers.some((l) => l.visible)) {
                  return o;
                }
                const targetLayer = o.layers.find((l) => l.id === layerId);
                const isPolyLayer =
                  targetLayer &&
                  targetLayer.selection.trim().toLowerCase() !== "hetatm" &&
                  targetLayer.selection.trim().toLowerCase() !== "water";
                const nextBase =
                  patch.solidColor && isPolyLayer ? patch.solidColor : o.baseColor;
                return {
                  ...o,
                  baseColor: nextBase,
                  layers: ensureNonEmptyLayers(
                    o.session,
                    updatedLayers,
                    activePresetRef.current,
                    nextBase,
                    o.paletteIndex
                  ),
                };
              });
              objectsRef.current = next;
              setObjects(next);
            }}
            onDeleteLayer={(layerId) => {
              if (!activeObject) return;
              recordUndoCheckpoint("Delete representation layer");
              const next = objectsRef.current.map((o) => {
                if (o.session.session_id !== activeObject.session.session_id) return o;
                if (o.layers.length <= 1) return o;
                const remaining = o.layers.filter((l) => l.id !== layerId);
                return {
                  ...o,
                  layers: ensureNonEmptyLayers(
                    o.session,
                    remaining,
                    activePresetRef.current,
                    o.baseColor,
                    o.paletteIndex
                  ),
                };
              });
              objectsRef.current = next;
              setObjects(next);
            }}
          />
        </aside>
      </div>

      <StatusBar
        mouseMode={mouseMode}
        onMouseModeChange={(m) => {
          setMouseMode(m);
          setPendingMeasurePt(null);
        }}
        showSeq={showSeq}
        onToggleSeq={() => setShowSeq((v) => !v)}
        showConsole={showConsole}
        onToggleConsole={() => setShowConsole((v) => !v)}
        counts={activeObject?.session.counts || null}
        selectedCount={activeSele.length}
        measureCount={measurements.length}
        onClearMeasurements={() => {
          if (measurementsRef.current.length > 0) {
            recordUndoCheckpoint("Clear measurements");
          }
          measurementsRef.current = [];
          setMeasurements([]);
          setPendingMeasurePt(null);
        }}
      />

      <PlotsModal
        open={plotsOpen}
        activeTab={plotsTab}
        initialCutoff={plotsCutoff}
        sessionId={activeObject?.session.session_id || ""}
        sessionName={activeObject?.session.name || ""}
        sessionVersion={activeObject?.version ?? 0}
        editable={Boolean(activeObject?.session.editable)}
        availableSessions={objects.map((o) => ({
          session_id: o.session.session_id,
          name: o.session.name,
          editable: o.session.editable,
          edited: o.session.edited,
          chain_count: o.session.chains.length,
          residue_count: o.session.counts.residues,
        }))}
        onSelectSession={(sid) => setActiveSessionId(sid)}
        onChangeTab={(tab) => setPlotsTab(tab)}
        onClose={() => setPlotsOpen(false)}
        onFocusResidue={(res, info) =>
          focusResidueIn3D(activeObject?.session.session_id, res, info)
        }
        onShowContactPair={(resA, resB, atomPref, distFromMap) =>
          showContactPairIn3D(activeObject?.session.session_id, resA, resB, atomPref, distFromMap)
        }
      />

      {/* Inline Chain Action Modal */}
      {modal.kind !== "none" && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75">
          <div className="w-80 border border-[#4a3b31] bg-[#201a16] p-4 shadow-2xl space-y-3 text-xs">
            {modal.kind === "delete_chain" && (
              <>
                <div className="font-bold text-[#f2eae4]">Delete Chain</div>
                <select
                  value={modal.chosen}
                  onChange={(e) => setModal({ ...modal, chosen: e.target.value })}
                  className="w-full border border-[#362b24] bg-[#0e0b0a] px-2 py-1.5 text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
                >
                  {(objects.find((o) => o.session.session_id === modal.sid)?.session.chains || []).map(
                    (c) => (
                      <option key={c.name} value={c.name}>
                        Chain {c.name} ({c.residues.length} residues)
                      </option>
                    )
                  )}
                </select>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setModal({ kind: "none" })}
                    className="border border-[#362b24] bg-[#161210] px-3 py-1 text-[#b0a195] hover:text-[#f2eae4]"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const { sid, chosen } = modal;
                      setModal({ kind: "none" });
                      runEditOp(sid, { op: "delete_chains", chains: [chosen] }, `Deleted chain ${chosen}`);
                    }}
                    className="bg-[#9e3b2c] px-3 py-1 font-semibold text-[#f2eae4] hover:bg-[#b84a39]"
                  >
                    Delete
                  </button>
                </div>
              </>
            )}

            {modal.kind === "rename_chain" && (
              <>
                <div className="font-bold text-[#f2eae4]">Rename Chain</div>
                <div className="space-y-2">
                  <label className="block text-[#b0a195]">Source Chain</label>
                  <select
                    value={modal.oldChain}
                    onChange={(e) => setModal({ ...modal, oldChain: e.target.value })}
                    className="w-full border border-[#362b24] bg-[#0e0b0a] px-2 py-1.5 text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
                  >
                    {(objects.find((o) => o.session.session_id === modal.sid)?.session.chains || []).map(
                      (c) => (
                        <option key={c.name} value={c.name}>
                          Chain {c.name}
                        </option>
                      )
                    )}
                  </select>
                  <label className="block text-[#b0a195]">New Chain ID (1-4 alphanumeric)</label>
                  <input
                    type="text"
                    maxLength={4}
                    value={modal.newChain}
                    onChange={(e) => setModal({ ...modal, newChain: e.target.value })}
                    placeholder="e.g. C"
                    className="w-full border border-[#362b24] bg-[#0e0b0a] px-2 py-1.5 font-mono text-[#f2eae4] placeholder:text-[#7c6d62] focus:border-[#c68b59] focus:outline-none"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setModal({ kind: "none" })}
                    className="border border-[#362b24] bg-[#161210] px-3 py-1 text-[#b0a195] hover:text-[#f2eae4]"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const { sid, oldChain, newChain } = modal;
                      setModal({ kind: "none" });
                      runEditOp(
                        sid,
                        { op: "rename_chain", old: oldChain, new: newChain },
                        `Renamed chain ${oldChain} -> ${newChain}`
                      );
                    }}
                    className="bg-[#8c5a32] px-3 py-1 font-semibold text-[#f2eae4] hover:bg-[#9e6639]"
                  >
                    Rename
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
