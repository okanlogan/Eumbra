import { useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from "react";
import { mergeSecondaryStructure } from "../lib/secondaryStructure";
import { resolveTargetCameraView } from "../lib/cameraMath";
import { nextContactCutoff } from "../lib/plotsStability";
import { useSearchParams } from "react-router-dom";
import {
  Activity,
  BarChart3,
  ChevronDown,
  FolderOpen,
  Grid3X3,
  Layers,
  Palette,
  PanelTop,
  Redo2,
  Save,
  Sparkles,
  SquareTerminal,
  Thermometer,
  Undo2,
  Waypoints,
} from "lucide-react";
import Dropdown from "../components/workbench/Dropdown";
import ModePalette from "../components/workbench/ModePalette";
import ScenesPopover from "../components/workbench/ScenesPopover";
import { buttonClass, IconButton, Tabs, ToolbarGroup, type TabItem } from "../components/ui";
import FetchBox from "../components/viewer/FetchBox";
import CaDeviationPanel from "../components/workbench/CaDeviationPanel";
import CommandConsole, { type ConsoleEntry } from "../components/workbench/CommandConsole";
import MenuBar from "../components/workbench/MenuBar";
import ObjectsPanel from "../components/workbench/ObjectsPanel";
import PaeHeatmapPanel from "../components/workbench/PaeHeatmapPanel";
import PlotsModal from "../components/workbench/PlotsModal";
import RepresentationsPanel from "../components/workbench/RepresentationsPanel";
import InteractionsPanel from "../components/workbench/InteractionsPanel";
import { useWorkbenchAnalysis } from "../lib/useWorkbenchAnalysis";
import { useMorph } from "../lib/useMorph";
import MorphBar from "../components/workbench/MorphBar";
import { hasLigand, isLigandLayer, ligandLayersVisible, ligandPresetLayers, POCKET_SELECTION } from "../lib/ligandLayers";
import { applyMeasurementSnapshot } from "../lib/measurements";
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
  describeRmsd,
  editorApplyChainMapping,
  editorCrop,
  editorDeleteSession,
  editorDownloadBlob,
  editorExportSelectionBlob,
  editorExtract,
  editorFromText,
  editorInterface,
  editorOpenPath,
  editorRenameChains,
  editorRmsCur,
  editorRmsd,
  editorRmsdChains,
  editorSasa,
  editorSave,
  editorSplitChains,
  editorSyncSessions,
  editorUploadFile,
  exportChartToPath,
  exportWorkbenchSessionBlob,
  fetchCaDeviation,
  fetchCwd,
  fetchRecentSessions,
  fetchRemoteStructure,
  fetchSecondaryStructure,
  openWorkbenchSession,
  takeLaunchSessionFile,
  readPmlScript,
  runPymolScript,
  runPythonScript,
  runVmdScript,
  saveCommandPdfToPath,
  saveWorkbenchSession,
  superposePair,
  uploadWorkbenchSession,
} from "../lib/api";
import {
  COMMAND_HELP_LINES,
  COMMAND_TOPIC_HELP,
  EASTER_EGG_42_LINES,
  EUMBRA_EASTER_EGG_LINES,
  inferSaveFormat,
  parseCommand,
  splitCommandStatements,
} from "../lib/commands";
import {
  createInitialConsoleDockState,
  detachConsole,
  dockConsole,
  exceedsDragThreshold,
  parseStoredConsoleFlag,
  type ConsoleDockState,
} from "../lib/consoleDock";
import { postConsoleSync, subscribeConsoleSync } from "../lib/consoleSync";
import { CONSOLE_OPACITY } from "../lib/consoleOpacity";
import { useTheme } from "../lib/theme";
import { isLightViewerBackground, themedViewerBackground } from "../lib/viewerBackground";
import { superposeObjectsStoredHeight, superposeObjectsVisualHeight } from "../lib/panelLayout";
import { useStableCallbacks } from "../lib/stableCallbacks";
import { applyPickToSelection } from "../lib/pickHighlight";
import {
  ALPHAFOLD_PLDDT_BINS,
  canTogglePlddt,
  parsePlddtFromStructureText,
} from "../lib/alphafoldMetrics";
import {
  BFACTOR_ROYGB_GRADIENT,
  COULOMB_GRADIENT_CSS,
  RAINBOW_SPECTRUM_GRADIENT,
  resolveActiveLegends,
} from "../lib/colorLegend";
import { applyCoulombToLayers, hasPqrChargesInText } from "../lib/coulomb";
import {
  applySceneToObjects,
  getScene,
  isValidSceneName,
  removeScene,
  setScene,
} from "../lib/scenes";
import { applyNonDestructiveColor } from "../lib/layerStyling";
import {
  describeChainMapping,
  remapDerivedChain,
  swapDraftChains,
  validateChainRenameDraft,
} from "../lib/chainRename";
import {
  chainResidueKeys,
  deduplicateChains,
  freeObjectName,
  normalizeSequenceMode,
} from "../lib/chainSelection";
import { CORRECTION_SCOPE, correctionNotice } from "../lib/correctionNotice";
import { formatLddtLog } from "../lib/lddt";
import { mapCertainty, mapsEquivalent, pairMap } from "../lib/chainMap";
import {
  EMPTY_SUPERPOSE_STATE,
  formatPairLoadLog,
  summarizePairMetrics,
  type SuperposeViewState,
} from "../lib/pairMetrics";
import {
  PYMOL_OBJECT_SOLID_PALETTE,
  exportCustomColors,
  getPymolChainColor,
  registerCustomColor,
  replaceCustomColors,
} from "../lib/pymolColors";
import {
  isNativeDesktop,
  nativeCloseConsoleWindow,
  nativeOpenConsoleWindow,
  nativeOpenFiles,
  nativeOpenPlotsWindow,
  nativeSaveFile,
  triggerBlobDownload,
  triggerDataUrlDownload,
} from "../lib/native";
import {
  chainCopyName,
  extractSingleChainTarget,
  parseSelectionExpr,
  residuesToSpec,
  resolveObjectChainRef,
  resolveObjectPrefixExpr,
} from "../lib/selection";
import {
  NATIVE_WORKBENCH_FILTERS,
  WORKBENCH_ACCEPT_ATTR,
} from "../lib/structureFormats";
import { postWorkbenchSync, subscribeWorkbenchSync } from "../lib/workbenchSync";
import {
  createEmptyHistory,
  bumpRestoredVersions,
  diffSessionsForBackendSync,
  popRedo,
  popUndo,
  pushHistory,
  resolveUndoRedoShortcut,
  type WorkbenchHistoryStacks,
  type WorkbenchSnapshot,
} from "../lib/workbenchHistory";
import type {
  CaDeviationResponse,
  ColorMethod,
  EditorSessionSummary,
  EumbraSessionPayload,
  NamedScene,
  EumbraSessionRestoreResponse,
  LabelMode,
  MouseMode,
  NamedSelection,
  PaeData,
  PlotTabKind,
  RecentSessionEntry,
  RepMethod,
  ResidueKey,
  SequenceMode,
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

function readStoredConsoleOnTop(): boolean {
  try {
    return parseStoredConsoleFlag(localStorage.getItem("eumbra_wb_console_on_top"));
  } catch {
    return false;
  }
}

function normalizeSessionSummary(sess: EditorSessionSummary): EditorSessionSummary {
  if (!sess.chains || sess.chains.length <= 1) return sess;
  return {
    ...sess,
    chains: deduplicateChains(sess.chains),
  };
}

/** Flick-to-spin preference: explicit stored choice wins, else off when the OS asks for reduced motion. */
function persistSpinInertia(next: boolean): void {
  try {
    localStorage.setItem("eumbra_wb_spin_inertia", next ? "1" : "0");
  } catch {
    // ignore storage errors
  }
}

function readStoredSpinInertia(key: string): boolean {
  try {
    const raw = localStorage.getItem(key);
    if (raw === "1") return true;
    if (raw === "0") return false;
  } catch {
    // ignore storage access issues
  }
  try {
    return !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return true;
  }
}

interface SplitterVisualMap {
  toVisual: (stored: number) => number;
  fromVisual: (visual: number) => number;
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
    case "ligand":
      return ligandPresetLayers(sess, baseColor, paletteIndex, newLayerId);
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

const PRESET_OPTIONS: Array<{ id: VisualPreset; label: string; short: string }> = [
  { id: "pymol", label: "Cartoon", short: "Cartoon" },
  { id: "vmd", label: "SecStruct", short: "SS" },
  { id: "surface", label: "Surface (SES)", short: "SES" },
  { id: "atoms_vdw", label: "Atoms (VDW)", short: "VDW" },
  { id: "licorice", label: "Sticks", short: "Sticks" },
  { id: "ligand", label: "Ligand", short: "Ligand" },
  { id: "publication", label: "Publication", short: "Pub" },
];

type InspectorTab = "reps" | "interactions";
const INSPECTOR_TABS: ReadonlyArray<TabItem<InspectorTab>> = [
  { value: "reps", label: "Representations", icon: <Layers className="h-3.5 w-3.5" /> },
  { value: "interactions", label: "Interactions", icon: <Waypoints className="h-3.5 w-3.5" /> },
];

// Command-bar overlay chips (studio grammar). Active pLDDT / thermal tints are set inline.
const OVERLAY_CHIP =
  "inline-flex h-7 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[var(--radius-sm)] px-2 text-[11px] font-medium ring-1 ring-inset transition-colors disabled:cursor-not-allowed disabled:opacity-40";
const OVERLAY_IDLE = "text-ink-2 ring-transparent hover:bg-raised hover:text-ink";
const OVERLAY_ON = "bg-copper-wash text-copper-hi ring-copper-glow";

type ModalState =
  | { kind: "none" }
  | { kind: "delete_chain"; sid: string; chosen: string }
  | {
      kind: "rename_chains";
      sid: string;
      draft: Record<string, string>;
      swapA: string;
      swapB: string;
      focusChain?: string;
      error?: string;
      busy?: boolean;
    };

interface WorkbenchPageProps {
  isActive?: boolean;
}

export default function WorkbenchPage({ isActive = true }: WorkbenchPageProps) {
  const [searchParams] = useSearchParams();
  const jobId = searchParams.get("job_id");
  const pairId = searchParams.get("pair_id");
  const pdbIdParam = searchParams.get("pdb_id");
  // ?corrected=1 (from Batch Analysis): relabel the model's chain IDs to the optimal native mapping
  const correctedParam = searchParams.get("corrected") === "1";
  const applyChainMappingRef = useRef<
    (mobileSid: string, targetSid: string, objective?: "rmsd" | "tm", known?: Record<string, string>) => Promise<unknown>
  >(async () => undefined);
  const lastLoadedPairKeyRef = useRef<string>("");
  const appliedFallbackRef = useRef<string | null>(null);
  const [loadingPairLabel, setLoadingPairLabel] = useState<string | null>(null);

  const viewerRef = useRef<WorkbenchViewerHandle | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const sessionInputRef = useRef<HTMLInputElement | null>(null);
  const logSeqRef = useRef(1);
  const colorCounterRef = useRef(0);
  const toastTimerRef = useRef<number | null>(null);

  const [currentSessionPath, setCurrentSessionPath] = useState<string>("");
  const currentSessionPathRef = useRef<string>("");
  currentSessionPathRef.current = currentSessionPath;
  const [recentSessions, setRecentSessions] = useState<RecentSessionEntry[]>([]);
  const [consoleHistory, setConsoleHistory] = useState<string[]>([]);
  const consoleHistoryRef = useRef<string[]>([]);
  consoleHistoryRef.current = consoleHistory;
  const [toast, setToast] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const showToast = useCallback((kind: "ok" | "err", text: string) => {
    setToast({ kind, text });
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null);
      toastTimerRef.current = null;
    }, 4500);
  }, []);

  useEffect(() => {
    let active = true;
    fetchRecentSessions()
      .then((res) => {
        if (active) setRecentSessions(res.recent_sessions || []);
      })
      .catch(() => undefined);
    return () => {
      active = false;
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
      }
    };
  }, []);

  const nextObjectStyle = useCallback((explicitColor?: string) => {
    const paletteIndex = colorCounterRef.current;
    colorCounterRef.current += 1;
    const baseColor =
      explicitColor ||
      PYMOL_OBJECT_SOLID_PALETTE[paletteIndex % PYMOL_OBJECT_SOLID_PALETTE.length];
    return { paletteIndex, baseColor };
  }, []);

  const [objects, setObjects] = useState<WorkbenchObject[]>([]);
  const dsspRequests = useRef(new WeakSet<EditorSessionSummary>());
  useEffect(() => {
    for (const { session } of objects) {
      if (session.ss_method?.status !== "pending" || dsspRequests.current.has(session)) continue;
      dsspRequests.current.add(session);
      const requestedMethod = session.ss_method;
      void fetchSecondaryStructure(session.session_id)
        .catch(() => ({
          ss_method: { ...requestedMethod, status: "failed" as const, reason: "DSSP request failed" },
          residues: [],
        }))
        .then((result) => {
          setObjects((current) => current.map((object) => (
            object.session === session
              ? { ...object, session: mergeSecondaryStructure(session, result) }
              : object
          )));
        });
    }
  }, [objects]);
  const [activeSessionId, setActiveSessionId] = useState<string>("");
  const [selections, setSelections] = useState<Record<string, NamedSelection>>({});
  const [mouseMode, setMouseMode] = useState<MouseMode>("rotate");
  const [showSeq, setShowSeq] = useState(true);
  const [sequenceMode, setSequenceMode] = useState<SequenceMode>("residues");
  const [showConsole, setShowConsole] = useState(true);
  const [showAxes, setShowAxes] = useState(true);
  const [plotsOpen, setPlotsOpen] = useState(false);
  const [plotsTab, setPlotsTab] = useState<PlotTabKind>("ramachandran");
  const [plotsCutoff, setPlotsCutoff] = useReducer(nextContactCutoff, 8);
  const [aliases, setAliases] = useState<Record<string, string>>({});
  const aliasesRef = useRef<Record<string, string>>(aliases);
  aliasesRef.current = aliases;
  const [scenes, setScenes] = useState<Record<string, NamedScene>>({});
  const scenesRef = useRef<Record<string, NamedScene>>(scenes);
  scenesRef.current = scenes;
  const execSingleRef = useRef<(line: string, depth?: number) => Promise<void>>(async () => {});
  const [activePreset, setActivePreset] = useState<VisualPreset>("pymol");
  const activePresetRef = useRef<VisualPreset>(activePreset);
  activePresetRef.current = activePreset;
  const [bgColor, setBgColor] = useState("#000000");
  // Daylight themes show a matte backdrop instead of the default black, until the user
  // explicitly picks a background (Display menu, bg_color command, colour picker) this session.
  const theme = useTheme();
  const [bgExplicit, setBgExplicit] = useState(false);
  const bgExplicitRef = useRef(bgExplicit);
  bgExplicitRef.current = bgExplicit;
  const effectiveBg = themedViewerBackground(bgColor, theme, bgExplicit);
  // Camera restore queued for the next frame; afterwards the viewer knows its own target.
  const pendingCameraTargetRef = useRef<number[] | null>(null);
  const [outlineMode, setOutlineMode] = useState(false);

  const workbenchRootRef = useRef<HTMLDivElement | null>(null);
  const viewportWrapperRef = useRef<HTMLDivElement | null>(null);
  const [isDraggingLayout, setIsDraggingLayout] = useState(false);
  const [spinInertia, setSpinInertia] = useState<boolean>(() =>
    readStoredSpinInertia("eumbra_wb_spin_inertia")
  );
  // The command handler is memoized; read the live value through a ref.
  const spinInertiaRef = useRef(spinInertia);
  spinInertiaRef.current = spinInertia;
  // Last Pick Atom residue: drives the one-shot SEQ strip scroll (3D shows it via (sele) dots).
  const [pickedAtom, setPickedAtom] = useState<{
    sessionId: string;
    chain: string;
    resi: number;
    icode: string;
    x: number;
    y: number;
    z: number;
    nonce: number;
  } | null>(null);
  const pickNonceRef = useRef(0);
  // Window height drives the superpose Objects-height cap; tracked so it reacts to window resizes.
  const [windowHeight, setWindowHeight] = useState<number>(() =>
    typeof window !== "undefined" ? window.innerHeight : 900
  );
  const popoutWinRef = useRef<Window | null>(null);

  const [rightWidth, setRightWidth] = useState<number>(() =>
    readStoredInt("eumbra_wb_right_width", 320, 240, 600)
  );
  const [objectsHeight, setObjectsHeight] = useState<number>(() =>
    readStoredInt("eumbra_wb_objects_height", 220, 120, 500)
  );
  // The docked console height & native pop-out state live in consoleDock (single source of truth).
  const [consoleDock, setConsoleDock] = useState<ConsoleDockState>(() =>
    createInitialConsoleDockState(
      readStoredInt("eumbra_wb_console_height", 150, 90, 420),
      readStoredConsoleOnTop(),
      false
    )
  );
  const consoleDetachedRef = useRef(consoleDock.detached);
  consoleDetachedRef.current = consoleDock.detached;
  const consoleHeight = consoleDock.dockedHeight;
  const setConsoleHeight = useCallback((next: number) => {
    setConsoleDock((prev) => (prev.dockedHeight === next ? prev : { ...prev, dockedHeight: next }));
  }, []);

  const [measurements, setMeasurements] = useState<DistanceMeasurement[]>([]);
  const [modal, setModal] = useState<ModalState>({ kind: "none" });
  const [logs, setLogs] = useState<ConsoleEntry[]>([
    {
      id: 0,
      kind: "info",
      text: "Eumbra — Fovea 3D Workbench ready. Type 'help' for console commands.",
    },
  ]);
  const logsRef = useRef<ConsoleEntry[]>(logs);
  logsRef.current = logs;

  const [superposeState, setSuperposeState] = useState<SuperposeViewState>(EMPTY_SUPERPOSE_STATE);
  const [paeOpen, setPaeOpen] = useState(false);
  const [paeData, setPaeData] = useState<PaeData | null>(null);
  const [paeLabel, setPaeLabel] = useState("");
  const [caDevOpen, setCaDevOpen] = useState(false);
  const [caDevData, setCaDevData] = useState<CaDeviationResponse | null>(null);
  const [caDevLoading, setCaDevLoading] = useState(false);
  const [caDevError, setCaDevError] = useState("");
  const lastLddtLogRef = useRef("");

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
    const entry: ConsoleEntry = { id, kind, text };
    setLogs((prev) => {
      const next = [...prev.slice(-199), entry];
      logsRef.current = next;
      return next;
    });
    if (consoleDetachedRef.current) {
      postConsoleSync({ type: "console:log", entry });
    }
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

  const getTargetCamera = useCallback(
    () =>
      resolveTargetCameraView(
        pendingCameraTargetRef.current,
        viewerRef.current?.getAnimationTarget(),
        viewerRef.current?.getView()
      ),
    []
  );

  const queueCameraRestore = useCallback((view: number[], animateMs = 0) => {
    const cam = [...view];
    pendingCameraTargetRef.current = cam;
    requestAnimationFrame(() => {
      // A newer restore or an explicit set_view supersedes this one.
      if (pendingCameraTargetRef.current !== cam) return;
      pendingCameraTargetRef.current = null;
      if (animateMs > 0) viewerRef.current?.animateView(cam, animateMs);
      else viewerRef.current?.setView(cam);
    });
  }, []);

  const captureCurrentSnapshot = useCallback((): WorkbenchSnapshot => {
    return {
      objects: objectsRef.current,
      activeSessionId: activeObjectRef.current?.session.session_id || "",
      selections: selectionsRef.current,
      measurements: measurementsRef.current,
      bgColor: bgColorRef.current,
      bgExplicit: bgExplicitRef.current,
      outlineMode: outlineModeRef.current,
      activePreset: activePresetRef.current,
      colorCounter: colorCounterRef.current,
      cameraView: getTargetCamera(),
      scenes: scenesRef.current,
    };
  }, [getTargetCamera]);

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

  const morphing = useMorph(objects, viewerRef, isActive, appendLog);
  const { start: startMorph, stop: stopMorph, setPlaying: setMorphPlaying, seek: seekMorph } = morphing;

  const analysis = useWorkbenchAnalysis({
    activeId: activeObject?.session.session_id || "", activate: setActiveSessionId, objects, measurements,
    viewerRef, measurementsRef, setMeasurements, recordUndoCheckpoint, appendLog,
  });
  const { setPending: setPendingMeasurePt, reset: resetAnalysis, setKind: setMeasureKind, cancelMeasurement,
    run: runInteractions, geometry: measureGeometry } = analysis;

  const applySnapshotTransition = useCallback(
    (
      restored: WorkbenchSnapshot,
      prevObjs: WorkbenchObject[],
      verb: "Undo" | "Redo",
      label: string
    ): Promise<void> => {
      // Versions must exceed both the snapshot's and the live object's so the viewer reloads atoms.
      const syncedObjects = bumpRestoredVersions(restored.objects, prevObjs);
      objectsRef.current = syncedObjects;
      selectionsRef.current = restored.selections;
      measurementsRef.current = restored.measurements;
      bgColorRef.current = restored.bgColor;
      const nextBgExplicit =
        typeof restored.bgExplicit === "boolean"
          ? restored.bgExplicit
          : restored.bgColor.toLowerCase() !== "#000000";
      bgExplicitRef.current = nextBgExplicit;
      outlineModeRef.current = restored.outlineMode;
      activePresetRef.current = restored.activePreset;
      colorCounterRef.current = restored.colorCounter;
      const restoredScenes = restored.scenes || {};
      scenesRef.current = restoredScenes;

      const nextActive =
        syncedObjects.find((o) => o.session.session_id === restored.activeSessionId) ||
        syncedObjects[0] ||
        null;
      activeObjectRef.current = nextActive;

      setObjects(syncedObjects);
      setActiveSessionId(nextActive?.session.session_id || "");
      setSelections(restored.selections);
      applyMeasurementSnapshot(restored.measurements, cancelMeasurement, setMeasurements);
      setBgColor(restored.bgColor);
      setBgExplicit(nextBgExplicit);
      setOutlineMode(restored.outlineMode);
      setActivePreset(restored.activePreset);
      setScenes(restoredScenes);

      if (
        (prevObjs.length === 0 ||
          label === "Reinitialize" ||
          label.startsWith("Align ") ||
          label.startsWith("Restore scene")) &&
        restored.cameraView &&
        restored.cameraView.length >= 8
      ) {
        queueCameraRestore(restored.cameraView);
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
    [appendLog, cancelMeasurement, queueCameraRestore]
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
          { name: "Contact", a: ptA, b: ptB, distance: distFromMap ?? d, objectIds: [sid] },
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

  // Publish membership changes too. A deleted inactive object doesn't change
  // the active ID, and closing the last object leaves no active object.
  const [restoreEpoch, setRestoreEpoch] = useState(0);
  const plotRoster = useMemo(() => objects.map(({ session, version }) => ({
    session_id: session.session_id, name: session.name, editable: session.editable,
    edited: session.edited, chain_count: session.chains.length,
    residue_count: session.counts.residues, version,
  })), [objects]);
  const rosterKey = JSON.stringify(plotRoster);
  const plotSid = activeObject?.session.session_id || "";
  useEffect(() => {
    let live = true;
    const publish = async () => {
      await syncQueueRef.current;
      if (live) postWorkbenchSync({ type: "plot-sessions", sid: plotSid, sessions: plotRoster });
    };
    const unsubscribe = subscribeWorkbenchSync((msg) => {
      if (msg.type === "request-plot-sessions") void publish();
      if (msg.type === "focus-residue") {
        focusResidueIn3D(msg.sid, msg.residue, msg.info);
      } else if (msg.type === "show-contact-pair") {
        showContactPairIn3D(msg.sid, msg.resA, msg.resB, msg.atomPref, msg.distance);
      }
    });
    void publish();
    return () => { live = false; unsubscribe(); };
  }, [rosterKey, plotSid, restoreEpoch, focusResidueIn3D, showContactPairIn3D]);

  const openPlotDrawer = useCallback(async (tab: PlotTabKind, cutoff?: number) => {
    setPlotsTab(tab);
    setPlotsCutoff(cutoff);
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
      rawSess: EditorSessionSummary,
      opts?: {
        explicitColor?: string;
        colorMethod?: ColorMethod;
        solidColor?: string;
        silent?: boolean;
        skipHistory?: boolean;
      }
    ) => {
      const sess = normalizeSessionSummary(rawSess);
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

  const replaceSessionSummary = useCallback((rawUpdated: EditorSessionSummary) => {
    const updated = normalizeSessionSummary(rawUpdated);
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
    const pairKey = `${jobId}:${pairId}${correctedParam ? ":corrected" : ""}`;
    // Reflecting a server-side fallback in state must not reopen the same pair.
    const appliedFallback = appliedFallbackRef.current;
    appliedFallbackRef.current = null;
    if (appliedFallback === pairKey && superposeState.frame === "rmsd" && superposeState.mode === "complex") return;
    const isNewPair = lastLoadedPairKeyRef.current !== pairKey;
    lastLoadedPairKeyRef.current = pairKey;
    const effMode: "complex" | "chain" = isNewPair ? "complex" : superposeState.mode;
    const effFrame: "tm" | "rmsd" = isNewPair ? (correctedParam ? "rmsd" : "tm") : superposeState.frame;
    const effIdx = isNewPair ? 0 : superposeState.chainIdx;

    const loadPair = async () => {
      setLoadingPairLabel(
        pdbIdParam ? `Loading ${pdbIdParam} into Fovea 3D…` : "Loading superposition into Fovea 3D…"
      );
      try {
        const selectedPair = superposeState.chains[effIdx];
        const sup = await superposePair({
          job_id: jobId,
          pair_id: pairId,
          mode: effMode,
          frame: effFrame,
          model_chain: effMode === "chain" ? selectedPair?.model_chain : undefined,
          native_chain: effMode === "chain" ? selectedPair?.native_chain : undefined,
          open_sessions: true,
        });
        if (cancelled) {
          // A newer View click superseded this load: drop the sessions the backend opened for it.
          for (const s of [sup.native_session, sup.model_session]) {
            if (s?.session_id) void editorDeleteSession(s.session_id).catch(() => undefined);
          }
          return;
        }

        // Frame / mode switch on the same pair: the native is untouched, so keep the existing native
        // object (no 3Dmol re-parse, user styling kept) and drop the duplicate the backend opened.
        const prevNatObj =
          !isNewPair && sup.native_untransformed && sup.native_session
            ? objectsRef.current.find(
                (o) =>
                  o.session.session_id === superposeState.pairSids[0] &&
                  !o.session.edited &&
                  o.session.counts.atoms === sup.native_session!.counts.atoms
              )
            : undefined;
        if (prevNatObj && sup.native_session) {
          void editorDeleteSession(sup.native_session.session_id).catch(() => undefined);
        }
        const natSess = normalizeSessionSummary(
          prevNatObj?.session ||
            sup.native_session ||
            (await editorFromText(`${sup.pdb_id}_native`, sup.native_data, sup.native_format))
        );
        const modSess = normalizeSessionSummary(
          sup.model_session ||
            (await editorFromText(`${sup.pdb_id}_model`, sup.model_data, sup.model_format))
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
          prevNatObj || {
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
        // The replaced pair objects are gone from the scene: free their backend sessions too, so a
        // storm of View clicks does not accumulate full structures in SESSIONS.
        for (const oldSid of oldIds) {
          if (oldSid !== natSess.session_id && oldSid !== modSess.session_id) {
            void editorDeleteSession(oldSid).catch(() => undefined);
          }
        }
        const metrics = summarizePairMetrics(sup);
        const actualFrame = sup.complex_tm == null ? "rmsd" : sup.frame ?? effFrame;
        if (effMode === "complex" && actualFrame !== superposeState.frame && actualFrame === "rmsd") {
          appliedFallbackRef.current = pairKey;
        }
        setSuperposeState({
          active: true,
          mode: effMode,
          frame: actualFrame,
          tmFrameAvailable: sup.tm_frame_available ?? (sup.complex_tm != null),
          mappingsDiverge: Boolean(sup.mappings_diverge),
          mapDetail: sup.mapping_detail,
          topologyStatus: sup.topology_status,
          tmMapping: sup.complex_tm == null ? "" : sup.tm_chain_mapping || sup.chain_mapping || "",
          rmsdMapping: sup.rmsd_chain_mapping || sup.chain_mapping || "",
          chains: sup.chains,
          chainIdx: effIdx,
          info: `${sup.category} • ${sup.alignment_info}`,
          pairSids: [natSess.session_id, modSess.session_id],
          metrics,
        });
        // Here and not only in `finally`: a frame change in the state above cancels this effect run.
        setLoadingPairLabel(null);
        appendLog("ok", formatPairLoadLog(metrics, actualFrame, effMode, Boolean(sup.mappings_diverge), mapsEquivalent(sup.mapping_detail)));
        if (correctedParam) {
          // Coordinates and chain IDs come from the same method: the map of the frame that is shown.
          const source = effMode === "complex" && actualFrame === "tm" ? "tm" : "rmsd";
          await applyChainMappingRef.current(modSess.session_id, natSess.session_id, source, pairMap(sup, source));
          const notice = correctionNotice(
            sup.topology_status,
            Boolean(sup.mappings_diverge),
            mapsEquivalent(sup.mapping_detail),
            source === "tm" ? "TM" : "RMSD"
          );
          appendLog(
            "info",
            `The whole model was superposed as one rigid body (${source === "tm" ? "TM frame, USalign" : "RMSD frame, Kabsch"}); chain IDs follow the ${source.toUpperCase()} map. ${CORRECTION_SCOPE}`
          );
          if (notice) appendLog("warn", `${notice.title}. ${notice.text}`);
        }
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Superposition load failed");
      } finally {
        if (!cancelled) setLoadingPairLabel(null);
      }
    };

    loadPair();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, pairId, correctedParam, superposeState.mode, superposeState.frame, superposeState.chainIdx]);

  const buildSessionPayload = useCallback((): EumbraSessionPayload => {
    return {
      schema_version: 1,
      active_session_id: activeObjectRef.current?.session.session_id || "",
      active_preset: activePresetRef.current,
      bg_color: bgColorRef.current,
      bg_explicit: bgExplicitRef.current,
      outline_mode: outlineModeRef.current,
      show_seq: showSeq,
      sequence_mode: sequenceMode,
      show_console: showConsole,
      show_axes: showAxes,
      mouse_mode: mouseMode,
      color_counter: colorCounterRef.current,
      camera_view: getTargetCamera() || [],
      custom_colors: exportCustomColors(),
      aliases: { ...aliasesRef.current },
      console_history: consoleHistoryRef.current.slice(0, 50),
      selections: selectionsRef.current,
      measurements: measurementsRef.current,
      scenes: scenesRef.current,
      objects: objectsRef.current.map((o) => ({
        session: o.session,
        baseColor: o.baseColor,
        paletteIndex: o.paletteIndex,
        visible: o.visible,
        labelMode: o.labelMode,
        customLabels: o.customLabels || [],
        layers: o.layers,
        ...(o.derivedFrom ? { derivedFrom: { ...o.derivedFrom } } : {}),
      })),
    };
  }, [getTargetCamera, mouseMode, sequenceMode, showAxes, showConsole, showSeq]);

  const applyRestoredSession = useCallback(
    (res: EumbraSessionRestoreResponse) => {
      const s = res.session;
      replaceCustomColors(s.custom_colors);
      const restoredObjs: WorkbenchObject[] = (s.objects || []).map((o, idx) => {
        const normSess = normalizeSessionSummary(o.session);
        return {
          session: normSess,
          baseColor: o.baseColor || PYMOL_OBJECT_SOLID_PALETTE[idx % PYMOL_OBJECT_SOLID_PALETTE.length],
          paletteIndex: o.paletteIndex ?? idx,
          visible: o.visible ?? true,
          labelMode: o.labelMode || "none",
          customLabels: o.customLabels || [],
          layers:
            o.layers && o.layers.length > 0
              ? o.layers
              : buildPresetLayers(
                  normSess,
                  s.active_preset || "pymol",
                  o.baseColor || "#26e626",
                  o.paletteIndex ?? idx
                ),
          version: 1,
          ...(o.derivedFrom ? { derivedFrom: { ...o.derivedFrom } } : {}),
        };
      });

      objectsRef.current = restoredObjs;
      const nextActive =
        restoredObjs.find((o) => o.session.session_id === s.active_session_id) ||
        restoredObjs[0] ||
        null;
      activeObjectRef.current = nextActive;
      selectionsRef.current = s.selections || {};
      resetAnalysis();
      measurementsRef.current = s.measurements || [];
      bgColorRef.current = s.bg_color || "#000000";
      const restoredBgExplicit =
        typeof s.bg_explicit === "boolean"
          ? s.bg_explicit
          : (s.bg_color || "#000000").toLowerCase() !== "#000000";
      bgExplicitRef.current = restoredBgExplicit;
      outlineModeRef.current = Boolean(s.outline_mode);
      activePresetRef.current = s.active_preset || "pymol";
      colorCounterRef.current = s.color_counter ?? restoredObjs.length;
      aliasesRef.current = s.aliases || {};
      scenesRef.current = s.scenes || {};
      consoleHistoryRef.current = s.console_history || [];

      historyRef.current = createEmptyHistory();
      syncHistoryMeta();

      setObjects(restoredObjs);
      setActiveSessionId(nextActive?.session.session_id || "");
      setSelections(s.selections || {});
      setMeasurements(s.measurements || []);
      setPendingMeasurePt(null);
      setBgColor(s.bg_color || "#000000");
      setBgExplicit(restoredBgExplicit);
      setOutlineMode(Boolean(s.outline_mode));
      setActivePreset(s.active_preset || "pymol");
      setShowSeq(s.show_seq ?? true);
      setSequenceMode(normalizeSequenceMode(s.sequence_mode));
      setShowConsole(s.show_console ?? true);
      setShowAxes(s.show_axes ?? true);
      setMouseMode(s.mouse_mode || "rotate");
      setAliases(s.aliases || {});
      setScenes(s.scenes || {});
      setConsoleHistory(s.console_history || []);
      setCurrentSessionPath(res.path || "");
      if (res.recent_sessions) setRecentSessions(res.recent_sessions);

      setRestoreEpoch(v => v + 1);

      if (s.camera_view && s.camera_view.length >= 8) {
        queueCameraRestore(s.camera_view, 500);
      }

      const label = res.path || res.filename || "session";
      appendLog("ok", `Restored session '${label}' (${restoredObjs.length} object(s))`);
      showToast("ok", `Restored session (${restoredObjs.length} object(s))`);
    },
    [appendLog, queueCameraRestore, showToast, syncHistoryMeta]
  );

  const handleOpenSessionPath = useCallback(
    async (path: string) => {
      try {
        const res = await openWorkbenchSession(path);
        applyRestoredSession(res);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to open .eumbra session";
        appendLog("err", msg);
        showToast("err", msg);
      }
    },
    [appendLog, applyRestoredSession, showToast]
  );

  const handleOpenSessionPicker = useCallback(async () => {
    const picked = await nativeOpenFiles(["Eumbra Session (*.eumbra)"]);
    if (picked !== null) {
      if (picked[0]) {
        await handleOpenSessionPath(picked[0]);
      }
      return;
    }
    sessionInputRef.current?.click();
  }, [handleOpenSessionPath]);

  // Desktop launch with a `.eumbra` argument (Windows file association): open it once on startup.
  const launchFileCheckedRef = useRef(false);
  useEffect(() => {
    if (launchFileCheckedRef.current) return;
    launchFileCheckedRef.current = true;
    void takeLaunchSessionFile()
      .then((res) => {
        if (res?.path) void handleOpenSessionPath(res.path);
      })
      .catch(() => undefined);
  }, [handleOpenSessionPath]);

  const handleUploadSessionFile = useCallback(
    async (file: File) => {
      try {
        const res = await uploadWorkbenchSession(file);
        applyRestoredSession(res);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Corrupted or invalid .eumbra session";
        appendLog("err", msg);
        showToast("err", msg);
      }
    },
    [appendLog, applyRestoredSession, showToast]
  );

  const handleSaveSessionAs = useCallback(
    async (explicitPath?: string) => {
      if (objectsRef.current.length === 0) {
        showToast("err", "Load at least one structure before saving a session.");
        return;
      }
      const payload = buildSessionPayload();
      const baseName =
        activeObjectRef.current?.session.name ||
        objectsRef.current[0]?.session.name ||
        "eumbra_workspace";
      const defaultName = `${baseName}.eumbra`;

      if (explicitPath) {
        try {
          const res = await saveWorkbenchSession(explicitPath, payload);
          setCurrentSessionPath(res.path);
          setRecentSessions(res.recent_sessions);
          appendLog("ok", `Saved session to ${res.path}`);
          showToast("ok", `Session saved: ${res.path}`);
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Failed to save session";
          appendLog("err", msg);
          showToast("err", msg);
        }
        return;
      }

      const chosen = await nativeSaveFile(defaultName, ["Eumbra Session (*.eumbra)"]);
      if (chosen === undefined) {
        try {
          const blob = await exportWorkbenchSessionBlob(payload);
          triggerBlobDownload(blob, defaultName);
          appendLog("ok", `Downloaded session ${defaultName}`);
          showToast("ok", `Downloaded ${defaultName}`);
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Failed to export session";
          appendLog("err", msg);
          showToast("err", msg);
        }
      } else if (chosen) {
        try {
          const res = await saveWorkbenchSession(chosen, payload);
          setCurrentSessionPath(res.path);
          setRecentSessions(res.recent_sessions);
          appendLog("ok", `Saved session to ${res.path}`);
          showToast("ok", `Session saved: ${res.path}`);
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Failed to save session";
          appendLog("err", msg);
          showToast("err", msg);
        }
      }
    },
    [appendLog, buildSessionPayload, showToast]
  );

  const handleSaveSession = useCallback(
    async (explicitPath?: string) => {
      const target = explicitPath || currentSessionPathRef.current;
      await handleSaveSessionAs(target || undefined);
    },
    [handleSaveSessionAs]
  );

  const handleOpenPath = useCallback(
    async (path: string) => {
      if (path.trim().toLowerCase().endsWith(".eumbra")) {
        await handleOpenSessionPath(path);
        return;
      }
      try {
        const sess = await editorOpenPath(path);
        addLoadedSession(sess);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to open structure";
        appendLog("err", msg);
        showToast("err", msg);
      }
    },
    [addLoadedSession, appendLog, handleOpenSessionPath, showToast]
  );

  const handleOpenPicker = useCallback(async () => {
    const picked = await nativeOpenFiles(NATIVE_WORKBENCH_FILTERS);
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
      if (file.name.trim().toLowerCase().endsWith(".eumbra")) {
        await handleUploadSessionFile(file);
        return;
      }
      try {
        const sess = await editorUploadFile(file);
        addLoadedSession(sess);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to upload structure";
        appendLog("err", msg);
        showToast("err", msg);
      }
    },
    [addLoadedSession, appendLog, handleUploadSessionFile, showToast]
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

  const openRenameChainsModal = useCallback((sid: string, chainsHint?: string[]) => {
    const obj = objectsRef.current.find((o) => o.session.session_id === sid);
    if (!obj || !obj.session.editable) return;
    const names = obj.session.chains.map((c) => c.name);
    if (names.length === 0) return;
    const draft: Record<string, string> = {};
    for (const c of names) {
      draft[c] = c;
    }
    const hint = (chainsHint || []).filter((c) => names.includes(c));
    const swapA = hint[0] || names[0] || "";
    const swapB = hint[1] || names.find((c) => c !== swapA) || swapA;
    setModal({
      kind: "rename_chains",
      sid,
      draft,
      swapA,
      swapB,
      focusChain: hint[0],
    });
  }, []);

  const handleRenameChains = useCallback(
    async (sid: string, mapping: Record<string, string>) => {
      setModal((prev) =>
        prev.kind === "rename_chains" ? { ...prev, busy: true, error: undefined } : prev
      );
      try {
        const beforeSnap = captureCurrentSnapshot();
        const updated = await editorRenameChains(sid, mapping);
        const desc = describeChainMapping(mapping);
        recordUndoCheckpoint(`Rename chains ${desc}`, beforeSnap);
        replaceSessionSummary(updated);
        const nextObjs = objectsRef.current.map((o) =>
          o.derivedFrom?.parentSid === sid
            ? {
                ...o,
                derivedFrom: {
                  ...o.derivedFrom,
                  chain: remapDerivedChain(o.derivedFrom.chain, mapping),
                },
              }
            : o
        );
        objectsRef.current = nextObjs;
        setObjects(nextObjs);
        setSelections((prev) => ({
          ...prev,
          sele: { name: "sele", expr: "", residues: [], visible: true },
        }));
        appendLog("ok", `${updated.name}: Renamed chains (${desc})`);
        setModal({ kind: "none" });
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to rename chains";
        setModal((prev) =>
          prev.kind === "rename_chains" ? { ...prev, busy: false, error: msg } : prev
        );
        appendLog("err", msg);
      }
    },
    [appendLog, captureCurrentSnapshot, recordUndoCheckpoint, replaceSessionSummary]
  );

  /** Relabel `mobileSid`'s chain IDs to its optimal partners in `targetSid` (one atomic, undoable step). */
  const handleApplyChainMapping = useCallback(
    async (mobileSid: string, targetSid: string, objective: "rmsd" | "tm" = "rmsd", known?: Record<string, string>) => {
      const mob = objectsRef.current.find((o) => o.session.session_id === mobileSid);
      const tgt = objectsRef.current.find((o) => o.session.session_id === targetSid);
      if (!mob || !tgt) {
        appendLog("err", "match_chains: both objects must be loaded");
        return null;
      }
      try {
        const beforeSnap = captureCurrentSnapshot();
        const res = await editorApplyChainMapping(mobileSid, targetSid, objective, known);
        const objLabel = known
          ? `${objective.toUpperCase()} map of the batch result`
          : `${objective === "tm" ? "TM-like" : "RMSD"} map: ${mapCertainty(res.mapping_detail)}`;
        if (!res.changed) {
          appendLog(
            "info",
            `'${mob.session.name}' chain IDs already match '${tgt.session.name}' (${objLabel})`
          );
          return res;
        }
        recordUndoCheckpoint(
          `Match chains (${objective.toUpperCase()}) '${mob.session.name}' -> '${tgt.session.name}'`,
          beforeSnap
        );
        replaceSessionSummary(res.mobile);
        const moved = Object.entries(res.displaced || {})
          .map(([a, b]) => `${a}->${b}`)
          .join(", ");
        appendLog(
          "ok",
          `Relabelled '${mob.session.name}' chains (${objLabel}) to match '${tgt.session.name}': ${res.description}${
            moved ? ` (unmapped chain(s) moved out of the way: ${moved})` : ""
          }`
        );
        return res;
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Chain mapping failed");
        return null;
      }
    },
    [appendLog, captureCurrentSnapshot, recordUndoCheckpoint, replaceSessionSummary]
  );
  applyChainMappingRef.current = handleApplyChainMapping;

  /** Save an object as `<name>_corrected.pdb` (native dialog in the desktop app, download in a browser). */
  const handleSaveCorrected = useCallback(
    async (sid: string) => {
      const obj = objectsRef.current.find((o) => o.session.session_id === sid);
      if (!obj) return;
      const base = obj.session.name.replace(/_corrected$/i, "");
      const defaultName = `${base}_corrected.pdb`;
      const pairRef = jobId && pairId ? { job_id: jobId, pair_id: pairId } : undefined;
      const scope = "Coordinates and chain IDs are saved as shown; run Apply Chain Mapping first to match the native's IDs.";
      const chosen = await nativeSaveFile(defaultName, ["PDB Structure (*.pdb)", "mmCIF Structure (*.cif)"]);
      try {
        if (chosen === undefined) {
          const blob = await editorExportSelectionBlob(sid, { filename: defaultName, format: "pdb", corrected_pair: pairRef });
          triggerBlobDownload(blob, defaultName);
          appendLog("ok", `Downloaded ${defaultName}. ${scope}`);
          const notice = correctionNotice(superposeState.topologyStatus, superposeState.mappingsDiverge, mapsEquivalent(superposeState.mapDetail));
          if (notice) appendLog("warn", `${notice.title}. ${notice.text}`);
        } else if (chosen) {
          const fmt = /\.(cif|mmcif)$/i.test(chosen) ? "cif" : "pdb";
          const res = await editorSave(sid, chosen, fmt, undefined, pairRef);
          appendLog("ok", `Saved corrected model to ${res.path} (${res.format.toUpperCase()}). ${scope}`);
          if (res.warnings?.length) appendLog("warn", res.warnings.join(" | "));
        }
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Save failed");
      }
    },
    [appendLog, jobId, pairId, superposeState.topologyStatus, superposeState.mappingsDiverge, superposeState.mapDetail]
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

  // Drop the pick highlight once its residue leaves (sele), Pick mode ends, or its object is gone.
  useEffect(() => {
    if (!pickedAtom) return;
    const stillSelected = activeSele.some(
      (r) =>
        r.chain === pickedAtom.chain &&
        r.seq === pickedAtom.resi &&
        (r.icode || "") === (pickedAtom.icode || "")
    );
    const objectAlive = objects.some((o) => o.session.session_id === pickedAtom.sessionId);
    if (!stillSelected || mouseMode !== "pick" || !objectAlive) setPickedAtom(null);
  }, [pickedAtom, activeSele, mouseMode, objects]);

  const handleToggleSpinInertia = useCallback(() => {
    const next = !spinInertiaRef.current;
    spinInertiaRef.current = next;
    setSpinInertia(next);
    persistSpinInertia(next);
    appendLog("ok", `Flick-to-spin inertia ${next ? "enabled" : "disabled"}`);
  }, [appendLog]);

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
          `Aligned '${mobObj.session.name}' onto '${tgtObj.session.name}': ${describeRmsd(res.rmsd, res.aligned_ca_count, res)}; chain pairs ${res.chain_pairs.join("; ")}`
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
      if (preset === "ligand") {
        const target = targetSid
          ? objectsRef.current.find(o => o.session.session_id === targetSid)
          : activeObjectRef.current;
        if (target?.session.editable && !hasLigand(target.session)) {
          showToast("ok", "No ligand detected in active structure");
        }
      }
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
    [recordUndoCheckpoint, showToast]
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
            const has = obj.layers.some(isLigandLayer);
            const nextLayers = has
              ? ligandLayersVisible(obj.layers, true)
              : [
                  ...ligandLayersVisible(obj.layers, true),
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
              return !isLigandLayer({ selection: s }) && s !== "water" && s !== POCKET_SELECTION;
            });
            const inheritedColor =
              poly?.colorMethod === "coulomb" && repMethod !== "surface"
                ? undefined
                : poly?.colorMethod;
            const defaultMethodColor: ColorMethod =
              inheritedColor ||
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
            const next = ligandLayersVisible(obj.layers, false);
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
      const updated = objectsRef.current.map((obj) =>
        obj.session.session_id === sid
          ? applyNonDestructiveColor(obj, colorMethod, solidColor, expr, newLayerId)
          : obj
      );
      objectsRef.current = updated;
      setObjects(updated);
    },
    [recordUndoCheckpoint]
  );

  const isPlddtActive = useMemo(
    () => Boolean(activeObject?.layers.some((l) => l.visible && l.colorMethod === "plddt")),
    [activeObject]
  );

  const plddtSummary = useMemo(
    () =>
      isPlddtActive && activeObject?.session.data
        ? parsePlddtFromStructureText(activeObject.session.data, activeObject.session.format)
        : null,
    [isPlddtActive, activeObject]
  );

  const activePolymerResidueCount = useMemo(() => {
    if (!activeObject) return 0;
    return activeObject.session.chains.reduce(
      (sum, ch) => sum + ch.residues.filter((r) => !r.het && !r.water).length,
      0
    );
  }, [activeObject]);

  const isThermalActive = useMemo(
    () => Boolean(activeObject?.layers.some((l) => l.visible && l.colorMethod === "bfactor_thermal")),
    [activeObject]
  );
  const activeBfactor = activeObject?.session.bfactor;
  const plddtUnverified = isPlddtActive && activeBfactor?.kind !== "plddt";
  const activeLegends = useMemo(
    () =>
      resolveActiveLegends(
        activeObject?.layers,
        activeBfactor,
        Boolean(plddtSummary && plddtSummary.residue_count > 0)
      ),
    [activeObject?.layers, activeBfactor, plddtSummary]
  );
  const plddtToggleEnabled = canTogglePlddt(activeObject?.session, isPlddtActive);

  const activeHasPqrCharges = useMemo(
    () => hasPqrChargesInText(activeObject?.session.data, activeObject?.session.format),
    [activeObject?.session.data, activeObject?.session.format]
  );

  const handleTogglePlddt = useCallback(() => {
    const ao = activeObjectRef.current;
    if (!ao) return;
    const currentlyPlddt = ao.layers.some((l) => l.visible && l.colorMethod === "plddt");
    if (!canTogglePlddt(ao.session, currentlyPlddt)) return;
    handleColorLayers(ao.session.session_id, currentlyPlddt ? "chain" : "plddt", undefined, "protein");
  }, [handleColorLayers]);

  const handleToggleThermal = useCallback(() => {
    const ao = activeObjectRef.current;
    if (!ao || !ao.session.editable) return;
    const current = ao.layers.some((l) => l.visible && l.colorMethod === "bfactor_thermal");
    handleColorLayers(ao.session.session_id, current ? "chain" : "bfactor_thermal", undefined, "protein");
  }, [handleColorLayers]);

  const handleFocusPaeResidueIndex = useCallback(
    (zeroIdx: number) => {
      const ao = activeObjectRef.current;
      if (!ao) return;
      const flat: ResidueKey[] = [];
      for (const ch of ao.session.chains) {
        for (const r of ch.residues) {
          if (!r.het && !r.water) {
            flat.push({ chain: ch.name, seq: r.seq, icode: r.icode || "" });
          }
        }
      }
      const target = flat[zeroIdx] || flat[flat.length - 1];
      if (target) {
        focusResidueIn3D(
          ao.session.session_id,
          target,
          `PAE residue #${zeroIdx + 1} (${target.chain}:${target.seq}${target.icode})`
        );
      }
    },
    [focusResidueIn3D]
  );

  const refreshCaDeviation = useCallback(async () => {
    const editableObjs = objectsRef.current.filter((o) => o.session.editable);
    let natSid = "";
    let modSid = "";
    let shouldFit = true;

    if (superposeState.active && superposeState.pairSids.length === 2) {
      const [s0, s1] = superposeState.pairSids;
      const has0 = editableObjs.some((o) => o.session.session_id === s0);
      const has1 = editableObjs.some((o) => o.session.session_id === s1);
      if (has0 && has1) {
        natSid = s0;
        modSid = s1;
        shouldFit = false;
      }
    }

    if (!natSid && editableObjs.length >= 2) {
      natSid = editableObjs[0].session.session_id;
      modSid = editableObjs[1].session.session_id;
      shouldFit = true;
    }

    if (!natSid || !modSid) {
      setCaDevData(null);
      setCaDevError("Load at least 2 protein structures to plot Cα deviation.");
      return;
    }

    setCaDevLoading(true);
    setCaDevError("");
    try {
      const res = await fetchCaDeviation({
        native_sid: natSid,
        model_sid: modSid,
        fit: shouldFit,
        objective: superposeState.frame === "tm" ? "tm" : "rmsd",
      });
      setCaDevData(res);
      if (res.lddt) {
        const line = `${res.model_name} vs ${res.native_name}: ${formatLddtLog(res.lddt)}`;
        if (line !== lastLddtLogRef.current) appendLog("info", line);
        lastLddtLogRef.current = line;
      }
    } catch (err) {
      setCaDevError(err instanceof Error ? err.message : "Failed to compute Cα deviation");
    } finally {
      setCaDevLoading(false);
    }
  }, [appendLog, superposeState.active, superposeState.pairSids, superposeState.frame]);

  useEffect(() => {
    if (!caDevOpen) return;
    void refreshCaDeviation();
  }, [caDevOpen, superposeState.pairSids, superposeState.frame, superposeState.mode, objects.length, refreshCaDeviation]);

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
          Object.keys(selectionsRef.current).length > 0 ||
          Object.keys(scenesRef.current).length > 0)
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
      scenesRef.current = {};
      resetAnalysis();
      setPaeData(null);
      setPaeLabel("");
      setCaDevData(null);
      colorCounterRef.current = 0;
      setObjects([]);
      setActiveSessionId("");
      setCurrentSessionPath("");
      currentSessionPathRef.current = "";
      setSelections({});
      setMeasurements([]);
      setScenes({});
      setPendingMeasurePt(null);
      setSuperposeState(EMPTY_SUPERPOSE_STATE);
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
      Object.keys(beforeSnap.scenes || {}).length > 0 ||
      beforeSnap.bgColor !== "#000000" ||
      beforeSnap.outlineMode ||
      beforeSnap.activePreset !== "pymol";
    await handleDeleteAll({ silent: true, skipHistory: true });
    bgColorRef.current = "#000000";
    bgExplicitRef.current = false;
    setBgExplicit(false);
    outlineModeRef.current = false;
    activePresetRef.current = "pymol";
    setBgColor("#000000");
    setOutlineMode(false);
    setActivePreset("pymol");
    setMouseMode("rotate");
    aliasesRef.current = {};
    setAliases({});
    scenesRef.current = {};
    setScenes({});
    viewerRef.current?.resetView();
    logsRef.current = [];
    setLogs([]);
    if (consoleDetachedRef.current) {
      postConsoleSync({ type: "console:clear" });
    }
    if (hadChanges) {
      recordUndoCheckpoint("Reinitialize", beforeSnap);
    }
  }, [captureCurrentSnapshot, handleDeleteAll, recordUndoCheckpoint]);

  const saveNamedScene = useCallback(
    (rawName: string) => {
      const name = rawName.trim();
      if (!isValidSceneName(name)) {
        throw new Error(`Invalid scene name '${name || rawName}'.`);
      }
      const cam = getTargetCamera();
      if (!cam) throw new Error("3D viewer camera is not ready.");
      const objState: NonNullable<NamedScene["objects"]> = {};
      for (const o of objectsRef.current) {
        Object.defineProperty(objState, o.session.session_id, {
          value: {
            name: o.session.name,
            visible: o.visible,
            layers: o.layers.map((l) => ({ ...l })),
          },
          enumerable: true,
          configurable: true,
          writable: true,
        });
      }
      const entry: NamedScene = {
        name,
        camera_view: cam,
        bg_color: bgColorRef.current,
        bg_explicit: bgExplicitRef.current,
        outline_mode: outlineModeRef.current,
        active_preset: activePresetRef.current,
        active_session_id: activeObjectRef.current?.session.session_id || undefined,
        objects: objState,
      };
      recordUndoCheckpoint(`Save scene '${name}'`);
      const next = setScene(scenesRef.current, name, entry);
      scenesRef.current = next;
      setScenes(next);
      appendLog("ok", `Saved scene '${name}'`);
    },
    [appendLog, getTargetCamera, recordUndoCheckpoint]
  );

  const restoreNamedScene = useCallback(
    (rawName: string) => {
      const name = rawName.trim();
      const sc = getScene(scenesRef.current, name);
      if (!sc) throw new Error(`Unknown scene '${name}'. Run 'scene list' to see saved scenes.`);
      recordUndoCheckpoint(`Restore scene '${name}'`);
      if (sc.bg_color) {
        bgColorRef.current = sc.bg_color;
        setBgColor(sc.bg_color);
      }
      if (typeof sc.bg_explicit === "boolean") {
        bgExplicitRef.current = sc.bg_explicit;
        setBgExplicit(sc.bg_explicit);
      } else if (sc.bg_color) {
        const inferred = sc.bg_color.toLowerCase() !== "#000000";
        bgExplicitRef.current = inferred;
        setBgExplicit(inferred);
      }
      if (typeof sc.outline_mode === "boolean") {
        outlineModeRef.current = sc.outline_mode;
        setOutlineMode(sc.outline_mode);
      }
      if (sc.active_preset) {
        activePresetRef.current = sc.active_preset;
        setActivePreset(sc.active_preset);
      }
      const notes: string[] = [];
      let nextActiveSid: string | undefined;
      if (sc.objects) {
        const res = applySceneToObjects(objectsRef.current, sc.objects, sc.active_session_id);
        objectsRef.current = res.objects;
        setObjects(res.objects);
        nextActiveSid = res.resolvedActiveSid;
        if (res.hiddenExtra > 0) notes.push(`hid ${res.hiddenExtra} extra object(s)`);
        if (res.missing.length > 0) notes.push(`${res.missing.length} missing: ${res.missing.join(", ")}`);
      }
      if (objectsRef.current.length === 0) {
        notes.push("no objects currently loaded");
      } else if (nextActiveSid) {
        setActiveSessionId(nextActiveSid);
      } else if (
        sc.active_session_id &&
        objectsRef.current.some((o) => o.session.session_id === sc.active_session_id)
      ) {
        setActiveSessionId(sc.active_session_id);
      }
      queueCameraRestore(sc.camera_view, 400);
      appendLog(
        notes.length > 0 && objectsRef.current.length === 0 ? "warn" : "ok",
        `Restored scene '${name}'${notes.length > 0 ? ` (${notes.join("; ")})` : ""}`
      );
    },
    [appendLog, queueCameraRestore, recordUndoCheckpoint]
  );

  const deleteNamedScene = useCallback(
    (rawName: string) => {
      const name = rawName.trim();
      if (!getScene(scenesRef.current, name)) {
        throw new Error(`Unknown scene '${name}'.`);
      }
      recordUndoCheckpoint(`Delete scene '${name}'`);
      const next = removeScene(scenesRef.current, name);
      scenesRef.current = next;
      setScenes(next);
      appendLog("ok", `Deleted scene '${name}'`);
    },
    [appendLog, recordUndoCheckpoint]
  );

  const clearNamedScenes = useCallback(() => {
    const count = Object.keys(scenesRef.current).length;
    if (!count) {
      appendLog("info", "No saved scenes to clear.");
      return;
    }
    recordUndoCheckpoint("Clear scenes");
    scenesRef.current = {};
    setScenes({});
    appendLog("ok", `Cleared ${count} scene(s)`);
  }, [appendLog, recordUndoCheckpoint]);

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
      appendLog("ok", `Executing ${pml.name} (${pml.commands.length} command(s))…`);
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
      if (!trimmedLine || trimmedLine.startsWith("#")) return;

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
        logsRef.current = [];
        setLogs([]);
        if (consoleDetachedRef.current) {
          postConsoleSync({ type: "console:clear" });
        }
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

        type PairObjectRef = { sessionId: string; name: string; chain?: string };
        const resolvePairObjectRefs = (
          aTok?: string,
          bTok?: string
        ): [PairObjectRef, PairObjectRef] => {
          const objList = liveObjects.map((o) => ({
            sessionId: o.session.session_id,
            name: o.session.name,
          }));
          if (aTok && bTok) {
            const r1 = resolveObjectChainRef(aTok, objList);
            const r2 = resolveObjectChainRef(bTok, objList);
            if (!r1 || !r2) {
              throw new Error(`Could not find both objects '${aTok}' and '${bTok}'`);
            }
            return [r1, r2];
          }
          if (liveObjects.length === 2) {
            return [
              { sessionId: liveObjects[1].session.session_id, name: liveObjects[1].session.name },
              { sessionId: liveObjects[0].session.session_id, name: liveObjects[0].session.name },
            ];
          }
          throw new Error("Specify <obj1[/ch]>, <obj2[/ch]> (or load exactly 2 objects).");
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

          case "eumbra":
            EUMBRA_EASTER_EGG_LINES.forEach((ln) => appendLog("info", ln));
            return;

          case "easter_42":
            EASTER_EGG_42_LINES.forEach((ln) => appendLog("info", ln));
            return;

          case "gpu": {
            const info = viewerRef.current?.getGpuInfo();
            if (!info) {
              appendLog("warn", "WebGL context unavailable — could not query active GPU.");
              return;
            }
            const badge =
              info.hardwareHint === "discrete"
                ? "[Discrete GPU]"
                : info.hardwareHint === "integrated"
                  ? "[Integrated GPU]"
                  : info.hardwareHint === "software"
                    ? "[Software Renderer]"
                    : "[GPU]";
            const activeRenderer = info.unmaskedRenderer || info.renderer;
            const activeVendor = info.unmaskedVendor || info.vendor;
            const dpr = typeof window !== "undefined" ? (window.devicePixelRatio || 1).toFixed(2) : "1.00";
            appendLog("ok", `GPU ${badge}: ${activeRenderer}`);
            appendLog("info", `  Vendor: ${activeVendor}`);
            appendLog(
              "info",
              `  Context: ${info.contextType} (${info.webglVersion}) | GLSL: ${info.shadingLanguageVersion} | MaxTex: ${info.maxTextureSize ?? "n/a"} | DPR: ${dpr}`
            );
            if (!info.unmaskedRenderer) {
              appendLog(
                "warn",
                "  Note: WEBGL_debug_renderer_info extension unavailable; showing masked WebGL RENDERER."
              );
            }
            return;
          }

          case "pwd": {
            const res = await fetchCwd();
            appendLog("ok", res.cwd);
            return;
          }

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
            const [r1, r2] = resolvePairObjectRefs(parsed.objA, parsed.objB);
            const res = await editorRmsd(r1.sessionId, r2.sessionId, {
              chain_a: r1.chain,
              chain_b: r2.chain,
              objective: "rmsd",
            });
            const label1 = r1.chain ? `${r1.name}/${r1.chain}` : r1.name;
            const label2 = r2.chain ? `${r2.name}/${r2.chain}` : r2.name;
            appendLog(
              "ok",
              `RMS(${label1}, ${label2}): ${describeRmsd(res.rmsd, res.aligned_ca, res)}; chain pairs ${res.chain_pairs.join("; ")}`
            );
            return;
          }

          case "rms_cur": {
            const [r1, r2] = resolvePairObjectRefs(parsed.objA, parsed.objB);
            const res = await editorRmsCur(r1.sessionId, r2.sessionId, {
              chain_a: r1.chain,
              chain_b: r2.chain,
              objective: "rmsd",
            });
            const label1 = r1.chain ? `${r1.name}/${r1.chain}` : r1.name;
            const label2 = r2.chain ? `${r2.name}/${r2.chain}` : r2.name;
            appendLog(
              "ok",
              `RMS_cur(${label1}, ${label2}) = ${res.rmsd.toFixed(
                3
              )} Å (${res.aligned_ca} Cα, current coordinates)`
            );
            return;
          }

          case "rms_chains": {
            const [mob, tgt] = resolvePairObjects(parsed.mobile, parsed.target);
            const objMode = parsed.objective || "rmsd";
            const res = await editorRmsdChains(mob.session.session_id, tgt.session.session_id, objMode);
            const lines = [
              `Per-chain Cα RMSD (${mob.session.name} -> ${tgt.session.name}, ${objMode === "tm" ? "TM-like" : "RMSD"} map: ${res.chain_pairs.join("; ")}; ${mapCertainty(res.mapping_detail)}):`,
              ...res.chains.map((c) => {
                const pct = c.aligned_ca > 0 ? Math.round((100 * c.pruned_ca) / c.aligned_ca) : 0;
                return `  ${c.model_chain} -> ${c.native_chain}: Full = ${c.rmsd.toFixed(3)} Å (${c.aligned_ca} Cα) | Pruned = ${c.pruned_rmsd.toFixed(3)} Å (${c.pruned_ca}/${c.aligned_ca}, ${pct}%)`;
              }),
              `  Mean (per-chain): Full = ${res.mean_rmsd.toFixed(3)} Å | Pruned = ${res.mean_pruned_rmsd.toFixed(3)} Å`,
              `  Complex (one rigid fit): Full = ${res.complex_rmsd.toFixed(3)} Å (${res.complex_aligned_ca} Cα) | Pruned = ${res.complex_pruned_rmsd.toFixed(3)} Å (${res.complex_pruned_ca}/${res.complex_aligned_ca})`,
            ];
            appendLog("ok", lines.join("\n"));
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

          case "select": {
            // Same object routing as color/create: `select s, 5FJV and resi 10-40`, `5FJV/A`.
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            assertValidSelection(innerExpr);
            if (targetSid && targetSid !== activeObjectRef.current?.session.session_id) {
              setActiveSessionId(targetSid);
            }
            handleSelectExpr(parsed.name, innerExpr, targetSid);
            return;
          }

          case "create":
          case "extract": {
            if (!viewerRef.current) throw new Error("3D viewer not ready");
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            // Objects are matched by name when upserting, so reusing a name would silently replace
            // that object (e.g. `create 5FJV, chain A` would swap the parent for a one-chain crop).
            const clash = liveObjects.find(
              (o) => o.session.name.toLowerCase() === parsed.name.trim().toLowerCase()
            );
            if (clash) {
              throw new Error(
                `Object '${clash.session.name}' already exists. Choose another name or 'delete ${clash.session.name}' first.`
              );
            }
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
            if (parsed.type === "extract") {
              const res = await editorExtract(targetSid, keys, parsed.name);
              replaceSessionSummary(res.source);
              upsertLoadedSession(res.extracted, { skipHistory: true });
              recordUndoCheckpoint(`Extract '${parsed.name}'`, beforeSnap);
              appendLog(
                "ok",
                `Extracted '${parsed.name}' (${keys.length} residue(s) removed from '${res.source.name}')`
              );
            } else {
              const newSess = await editorCrop(targetSid, keys, parsed.name);
              upsertLoadedSession(newSess, { skipHistory: true });
              recordUndoCheckpoint(`Create '${parsed.name}'`, beforeSnap);
            }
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
            if (parsed.colorMethod === "coulomb" && targetObj) {
              const hasCharges = hasPqrChargesInText(targetObj.session.data, targetObj.session.format);
              const scopeExpr = (innerExpr || "all").trim() || "all";
              recordUndoCheckpoint(`Color ${targetObj.session.name} coulomb`);
              const nextObjs = objectsRef.current.map((o) =>
                o.session.session_id === targetSid
                  ? {
                      ...o,
                      layers: applyCoulombToLayers(o.layers, scopeExpr, o.baseColor, newLayerId),
                    }
                  : o
              );
              objectsRef.current = nextObjs;
              setObjects(nextObjs);
              const scopeSuffix = scopeExpr.toLowerCase() === "all" ? "" : ` (${scopeExpr})`;
              if (hasCharges) {
                appendLog(
                  "ok",
                  `Applied Coulombic ESP surface coloring (-10 to +10 kcal/(mol·e)) on ${targetObj.session.name}${scopeSuffix}`
                );
              } else {
                appendLog(
                  "warn",
                  `Applied Coulombic ESP surface on ${targetObj.session.name}${scopeSuffix}, but no PQR partial charges were found (load a .pqr file).`
                );
              }
              return;
            }
            const singleChain = extractSingleChainTarget(innerExpr);
            if (singleChain && targetObj) {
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
              const colorDesc = effSolid || effMethod;
              const scopeNote = objName ? "" : " (active object)";

              // Every chain color (`color green, chain A`, bare `colour chain A`, `5FJV/A`, ...) goes to
              // a `<obj>_chain_<X>` copy object. The only in-place case is when the target already IS
              // that chain object (a linked copy, or a split_chains child named `<obj>_chain_<X>`).
              const alreadyChainObject =
                targetObj.derivedFrom?.chain === actualChain ||
                (targetObj.session.chains.length === 1 &&
                  targetObj.session.name.toLowerCase().endsWith(`_chain_${actualChain}`.toLowerCase()));
              if (alreadyChainObject) {
                handleColorLayers(targetObj.session.session_id, effMethod, effSolid, "all");
                appendLog(
                  "ok",
                  `Colored chain object '${targetObj.session.name}'${scopeNote} by ${colorDesc}`
                );
                return;
              }
              if (!targetObj.session.editable) {
                // View-only formats (SDF/MOL2/...) cannot be cropped into a copy; style the chain instead.
                handleColorLayers(targetObj.session.session_id, effMethod, effSolid, `chain ${actualChain}`);
                appendLog(
                  "warn",
                  `'${targetObj.session.name}' is view-only, so no '${chainCopyName(
                    targetObj.session.name,
                    actualChain
                  )}' copy was made; colored chain ${actualChain} in place by ${colorDesc}`
                );
                return;
              }

              // Non-destructive chain copy: the parent keeps every atom; `<parent>_chain_<X>` is a
              // separate object. Only `extract` ever removes atoms from the parent.
              const copyName = chainCopyName(targetObj.session.name, actualChain);
              const parentAtoms = targetObj.session.counts.atoms;
              const existingCopy = objectsRef.current.find(
                (o) => o.session.name.toLowerCase() === copyName.toLowerCase()
              );
              const beforeSnap = captureCurrentSnapshot();
              if (existingCopy) {
                const link = existingCopy.derivedFrom || {
                  parentSid: targetObj.session.session_id,
                  parentName: targetObj.session.name,
                  chain: actualChain,
                };
                const next = objectsRef.current.map((o) =>
                  o.session.session_id === existingCopy.session.session_id
                    ? {
                        ...applyNonDestructiveColor(o, effMethod, effSolid, "all", newLayerId),
                        visible: true,
                        derivedFrom: link,
                      }
                    : o
                );
                objectsRef.current = next;
                setObjects(next);
                recordUndoCheckpoint(`Color '${copyName}'`, beforeSnap);
                appendLog(
                  "ok",
                  `Updated '${copyName}' to ${colorDesc} (target '${targetObj.session.name}'${scopeNote}; parent intact: ${parentAtoms} atoms, ${targetObj.session.chains.length} chains)`
                );
                return;
              }

              const residues: ResidueKey[] = matchedChain.residues.map((r) => ({
                chain: actualChain,
                seq: r.seq,
                icode: r.icode || "",
              }));
              if (residues.length === 0) {
                throw new Error(`Chain '${actualChain}' of '${targetObj.session.name}' has no residues`);
              }
              const copySess = await editorCrop(targetObj.session.session_id, residues, copyName);
              upsertLoadedSession(copySess, {
                explicitColor: effSolid,
                colorMethod: effMethod,
                solidColor: effSolid,
                silent: true,
                skipHistory: true,
              });
              const linked = objectsRef.current.map((o) =>
                o.session.session_id === copySess.session_id
                  ? {
                      ...o,
                      derivedFrom: {
                        parentSid: targetObj.session.session_id,
                        parentName: targetObj.session.name,
                        chain: actualChain,
                      },
                    }
                  : o
              );
              objectsRef.current = linked;
              setObjects(linked);
              // Keep the parent active so follow-up `color X, chain B` keeps targeting it.
              const parentNow = linked.find((o) => o.session.session_id === targetObj.session.session_id);
              if (parentNow) {
                activeObjectRef.current = parentNow;
                setActiveSessionId(parentNow.session.session_id);
              }
              recordUndoCheckpoint(`Color chain copy '${copyName}'`, beforeSnap);
              appendLog(
                "ok",
                `Created '${copyName}' (${copySess.counts.atoms} atoms) colored ${colorDesc} from '${targetObj.session.name}'${scopeNote}; parent intact: ${parentAtoms} atoms, ${targetObj.session.chains.length} chains`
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

          case "alter": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            const targetObj = liveObjects.find((o) => o.session.session_id === targetSid);
            if (!targetObj?.session.editable) {
              throw new Error(`alter: '${targetObj?.session.name ?? "object"}' is view-only`);
            }
            const named = Object.values(liveSelections).find(
              (sel) => sel.name.toLowerCase() === innerExpr.toLowerCase()
            );
            let keys: ResidueKey[];
            if (named) {
              keys = named.residues;
            } else {
              if (!viewerRef.current) throw new Error("3D viewer not ready");
              assertValidSelection(innerExpr);
              keys = viewerRef.current.resolveSelection(innerExpr, targetSid);
            }
            if (keys.length === 0) throw new Error(`alter: selection '${parsed.expr}' matched 0 residues`);
            const beforeSnap = captureCurrentSnapshot();
            const updated = await editorApplyOp(targetSid, {
              op: "alter_chain",
              residues: keys,
              new: parsed.value,
            });
            recordUndoCheckpoint(`Alter chain='${parsed.value}'`, beforeSnap);
            const { op_info: opInfo, ...summary } = updated;
            replaceSessionSummary(summary);
            if (named) {
              // residue keys of the selection now point at the old chain ID
              setSelections((prev) => ({ ...prev, [named.name]: { ...named, residues: [] } }));
            }
            appendLog("ok", `Alter: modified ${opInfo?.atoms ?? 0} atoms.`);
            return;
          }

          case "match_chains": {
            const [mob, tgt] = resolvePairObjects(parsed.mobile, parsed.target);
            await handleApplyChainMapping(
              mob.session.session_id,
              tgt.session.session_id,
              parsed.objective || "rmsd"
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

          case "save": {
            if (!parsed.path && !parsed.selection) {
              await handleSaveAs();
              return;
            }
            let targetObj = liveActive;
            let residuesFilter: ResidueKey[] | undefined;
            let selectionDesc = "";

            if (parsed.selection) {
              const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.selection);
              if (!targetSid) throw new Error("No active structure loaded");
              targetObj =
                liveObjects.find((o) => o.session.session_id === targetSid) || null;
              if (!targetObj) {
                throw new Error(`Object '${parsed.selection}' not found`);
              }
              if (innerExpr !== "all") {
                if (!targetObj.session.editable) {
                  throw new Error(
                    `'${targetObj.session.name}' is view-only (${targetObj.session.format}) and does not support selection-scoped export.`
                  );
                }
                const named = Object.values(liveSelections).find(
                  (sel) => sel.name.toLowerCase() === innerExpr.toLowerCase()
                );
                if (named) {
                  if (named.residues.length === 0) {
                    throw new Error(
                      `Selection '(${named.name})' is empty (0 residues); nothing to save.`
                    );
                  }
                  residuesFilter = named.residues;
                  selectionDesc = `(${named.name}, ${named.residues.length} residue(s))`;
                } else {
                  assertValidSelection(innerExpr);
                  if (!viewerRef.current) throw new Error("3D viewer not ready");
                  const resolved = viewerRef.current.resolveSelectionForSave(
                    innerExpr,
                    targetObj.session.session_id
                  );
                  if (resolved.length === 0) {
                    throw new Error(
                      `Selection '${parsed.selection}' matched 0 atoms/residues; nothing to save.`
                    );
                  }
                  residuesFilter = resolved;
                  selectionDesc = `('${parsed.selection}', ${resolved.length} residue(s))`;
                }
              }
            }

            if (!targetObj) {
              throw new Error("No active structure loaded");
            }
            if (!parsed.path) {
              await handleSaveAs();
              return;
            }

            if (targetObj.session.editable) {
              const { format: inferredFmt } = inferSaveFormat(parsed.path);
              const res = await editorSave(
                targetObj.session.session_id,
                parsed.path,
                inferredFmt,
                residuesFilter
              );
              appendLog(
                "ok",
                `Saved ${targetObj.session.name}${selectionDesc ? ` ${selectionDesc}` : ""} to ${res.path} (${res.format.toUpperCase()})`
              );
              if (res.warnings?.length) appendLog("warn", res.warnings.join(" | "));
            } else {
              const res = await editorSave(targetObj.session.session_id, parsed.path);
              appendLog(
                "ok",
                `Saved ${targetObj.session.name} to ${res.path} (${res.format.toUpperCase()})`
              );
              if (res.warnings?.length) appendLog("warn", res.warnings.join(" | "));
            }
            return;
          }

          case "save_session":
            await handleSaveSession(parsed.path);
            return;

          case "load_session":
            await handleOpenSessionPath(parsed.path);
            return;

          case "bg_color":
            recordUndoCheckpoint(`Background ${parsed.color}`);
            bgColorRef.current = parsed.color;
            bgExplicitRef.current = true;
            setBgExplicit(true);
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
            const [r1, r2] = resolvePairObjectRefs(parsed.objA, parsed.objB);
            const res = await editorRmsd(r1.sessionId, r2.sessionId, {
              chain_a: r1.chain,
              chain_b: r2.chain,
              objective: "rmsd",
            });
            const label1 = r1.chain ? `${r1.name}/${r1.chain}` : r1.name;
            const label2 = r2.chain ? `${r2.name}/${r2.chain}` : r2.name;
            appendLog(
              "ok",
              `RMSD(${label1}, ${label2}): ${describeRmsd(res.rmsd, res.aligned_ca, res)}; chain pairs ${res.chain_pairs.join("; ")}`
            );
            return;
          }

          case "measure_geometry":
            if (!parsed.queryOnly && !parsed.selections.length) {
              setMouseMode("measure");
              setMeasureKind(parsed.kind);
              setPendingMeasurePt(null);
              appendLog(
                "info",
                parsed.kind === "angle"
                  ? "Measure Angle tool active — click three atoms in the 3D canvas."
                  : "Measure Dihedral tool active — click four atoms in the 3D canvas."
              );
              return;
            }
            await measureGeometry(parsed.kind, parsed.selections, parsed.queryOnly, parsed.name);
            break;
          case "measure_inertia":
            await analysis.inertia(parsed.expr, {
              include_solvent: parsed.include_solvent,
              include_hetero: parsed.include_hetero,
            });
            break;
          case "interactions":
            await runInteractions(parsed.kind, parsed.selections, parsed.options, parsed.clear);
            break;
          case "measure_dist": {
            if (!parsed.exprA || !parsed.exprB) {
              setMouseMode("measure");
              setMeasureKind("distance");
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
              { name: parsed.name, a: ptA, b: ptB, distance: dist,
                objectIds: [...new Set([rA.targetSid, rB.targetSid].filter((id): id is string => !!id))] },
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
            const on = viewerRef.current?.toggleMotion({ kind: "rock", axis: "y" }) ?? false;
            appendLog("ok", on ? "Camera rock enabled" : "Camera rock stopped");
            return;
          }

          case "roll": {
            if (parsed.action === "stop") {
              appendLog("info", viewerRef.current?.stopMotion() ? "Roll stopped" : "Nothing is rolling");
              return;
            }
            if (objectsRef.current.length === 0) throw new Error("Load a structure first.");
            const { axis, degPerSec } = parsed;
            const on = viewerRef.current?.toggleMotion({ kind: "roll", axis, degPerSec }) ?? false;
            appendLog("ok", on ? `Rolling about ${axis} at ${degPerSec}°/s` : "Roll stopped");
            return;
          }

          case "movie": {
            if (parsed.action === "stop") {
              appendLog("info", viewerRef.current?.stopCameraTour() ? "Movie stopped" : "No movie is playing");
              return;
            }
            const names = parsed.scenes.length ? parsed.scenes : Object.keys(scenesRef.current);
            if (names.length < 2) {
              throw new Error("A movie needs at least two saved scenes. Save one with: scene save <name>");
            }
            const views = names.map((name) => {
              const sc = getScene(scenesRef.current, name);
              if (!sc) throw new Error(`Unknown scene '${name}'. Run 'scene list' to see saved scenes.`);
              return sc.camera_view;
            });
            viewerRef.current?.playCameraTour(views, (parsed.seconds ?? 3) * 1000, parsed.loop ?? false);
            appendLog("ok", `Playing ${names.join(" → ")}${parsed.loop ? " (loop)" : ""}`);
            return;
          }

          case "morph":
            if (parsed.action === "stop") {
              appendLog("info", stopMorph() ? "Morph stopped" : "No morph is active");
            } else if (parsed.action === "seek") {
              seekMorph(parsed.fraction);
              appendLog("ok", `Morph at ${Math.round(parsed.fraction * 100)}%`);
            } else if (parsed.action === "start") {
              // Without names, morph from the first loaded object to the second.
              const [o1, o2] = parsed.objA
                ? resolvePairObjects(parsed.objA, parsed.objB)
                : [...resolvePairObjects()].reverse();
              startMorph(o1, o2, parsed);
            } else {
              setMorphPlaying(parsed.action === "play");
              appendLog("ok", parsed.action === "play" ? "Morph playing" : "Morph paused");
            }
            return;

          case "spin_inertia": {
            if (!parsed.mode) {
              appendLog("info", `Flick-to-spin inertia is ${spinInertiaRef.current ? "ON" : "OFF"}`);
              return;
            }
            const next = parsed.mode === "toggle" ? !spinInertiaRef.current : parsed.mode === "on";
            spinInertiaRef.current = next;
            setSpinInertia(next);
            persistSpinInertia(next);
            appendLog("ok", `Flick-to-spin inertia ${next ? "enabled" : "disabled"}`);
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
            pendingCameraTargetRef.current = null;
            viewerRef.current?.setView(parsed.values);
            appendLog("ok", "Restored camera view");
            return;

          case "set_opacity": {
            const targetObj = parsed.expr
              ? objectsRef.current.find(
                  (o) => o.session.name.toLowerCase() === parsed.expr!.trim().toLowerCase()
                ) || activeObjectRef.current
              : activeObjectRef.current;
            if (!targetObj) throw new Error("Load a structure first.");
            if (
              parsed.expr &&
              targetObj.session.name.toLowerCase() !== parsed.expr.trim().toLowerCase()
            ) {
              throw new Error(`Unknown object '${parsed.expr}'.`);
            }
            const matching = targetObj.layers.filter((l) => !parsed.rep || l.method === parsed.rep);
            if (matching.length === 0) {
              throw new Error(
                parsed.rep
                  ? `No '${parsed.rep}' layer on '${targetObj.session.name}'.`
                  : `No representation layers on '${targetObj.session.name}'.`
              );
            }
            recordUndoCheckpoint(`Set opacity ${Math.round(parsed.opacity * 100)}%`);
            const next = objectsRef.current.map((o) =>
              o.session.session_id === targetObj.session.session_id
                ? {
                    ...o,
                    layers: o.layers.map((l) =>
                      !parsed.rep || l.method === parsed.rep
                        ? { ...l, opacity: parsed.opacity }
                        : l
                    ),
                  }
                : o
            );
            objectsRef.current = next;
            setObjects(next);
            appendLog(
              "ok",
              `Opacity set to ${Math.round(parsed.opacity * 100)}% (transparency ${Math.round((1 - parsed.opacity) * 100)}%) on ${targetObj.session.name}${parsed.rep ? ` (${parsed.rep})` : ""}`
            );
            return;
          }

          case "scene":
            if (parsed.action === "list") {
              const names = Object.keys(scenesRef.current);
              if (!names.length) {
                appendLog("info", "No saved scenes. Example: scene save overview");
              } else {
                appendLog("info", `Saved scenes (${names.length}): ${names.join(", ")}`);
              }
              return;
            }
            if (parsed.action === "clear") {
              clearNamedScenes();
              return;
            }
            if (parsed.action === "save") {
              saveNamedScene(parsed.name || "");
              return;
            }
            if (parsed.action === "recall") {
              restoreNamedScene(parsed.name || "");
              return;
            }
            if (parsed.action === "delete") {
              deleteNamedScene(parsed.name || "");
              return;
            }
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
      handleOpenSessionPath,
      handleRedo,
      handleReinitialize,
      handleSaveAs,
      handleSavePng,
      handleSaveSession,
      handleSelectExpr,
      handleShowRep,
      handleUndo,
      openPlotDrawer,
      runInteractions,
      measureGeometry,
      setMeasureKind,
      recordUndoCheckpoint,
      replaceSessionSummary,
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
        if (e.shiftKey) {
          void handleSaveSessionAs();
        } else {
          void handleSaveSession();
        }
      } else if (e.key === "Delete") {
        if (activeObject?.session.editable && activeSele.length > 0) {
          e.preventDefault();
          handleDeleteSelected();
        }
      } else if (e.key === "Escape") {
        setPickedAtom(null);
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
    handleSaveSession,
    handleSaveSessionAs,
    isActive,
  ]);

  // Track window height only while it matters (superpose Objects cap); rAF-throttled, no-op if unchanged.
  // Layout effect: the height is synced before the first paint with superpose active, so the
  // Objects panel never shows one frame computed from a stale window height.
  useLayoutEffect(() => {
    if (!superposeState.active) return;
    const h0 = window.innerHeight;
    setWindowHeight((prev) => (prev === h0 ? prev : h0));
    let raf: number | null = null;
    const onWinResize = () => {
      if (raf !== null) return;
      raf = requestAnimationFrame(() => {
        raf = null;
        const h = window.innerHeight;
        setWindowHeight((prev) => (prev === h ? prev : h));
      });
    };
    window.addEventListener("resize", onWinResize);
    return () => {
      window.removeEventListener("resize", onWinResize);
      if (raf !== null) cancelAnimationFrame(raf);
    };
  }, [superposeState.active]);

  const broadcastConsoleState = useCallback(() => {
    postConsoleSync({
      type: "console:state",
      logs: logsRef.current,
      commandHistory: consoleHistoryRef.current,
      objectNames: objectsRef.current.map((o) => o.session.name),
      selectionNames: Object.keys(selectionsRef.current),
      aliasNames: Object.keys(aliasesRef.current),
    });
  }, []);

  const handleDockConsole = useCallback(() => {
    setConsoleDock(dockConsole);
    setShowConsole(true);
    void nativeCloseConsoleWindow();
    try {
      if (popoutWinRef.current && !popoutWinRef.current.closed) {
        popoutWinRef.current.close();
      }
    } catch {
      // ignore cross-window close errors
    }
    popoutWinRef.current = null;
  }, []);

  const handleDetachConsole = useCallback(async () => {
    if (isNativeDesktop()) {
      // No pin UI any more: always open unpinned (a stale stored pin must not stick), at 95 %.
      const ok = await nativeOpenConsoleWindow(false, CONSOLE_OPACITY);
      if (ok) {
        setConsoleDock((prev) => detachConsole(prev, prev.dockedHeight));
        broadcastConsoleState();
      }
      return;
    }
    const win = window.open("/?popout=console", "eumbra-console", "width=760,height=340");
    if (win) {
      popoutWinRef.current = win;
      setConsoleDock((prev) => detachConsole(prev, prev.dockedHeight));
      try {
        win.focus();
      } catch {
        // ignore focus issues
      }
    } else {
      appendLog("warn", "Pop-out console window was blocked by the browser. Allow pop-ups for this site.");
    }
  }, [appendLog, broadcastConsoleState]);

  useEffect(() => {
    const unsubscribe = subscribeConsoleSync((msg) => {
      switch (msg.type) {
        case "console:ready":
          setConsoleDock((prev) => detachConsole(prev, prev.dockedHeight));
          broadcastConsoleState();
          break;
        case "console:exec":
          if (msg.commandHistory) {
            consoleHistoryRef.current = msg.commandHistory;
            setConsoleHistory(msg.commandHistory);
          }
          void handleExecuteCommand(msg.command);
          break;
        case "console:clear":
          logsRef.current = [];
          setLogs([]);
          break;
        case "console:dock":
          handleDockConsole();
          break;
        case "console:closed":
          popoutWinRef.current = null;
          setConsoleDock(dockConsole);
          setShowConsole(true);
          break;
        default:
          break;
      }
    });

    const onNativeConsoleClosed = () => {
      popoutWinRef.current = null;
      setConsoleDock(dockConsole);
      setShowConsole(true);
    };

    const onMainUnload = () => {
      postConsoleSync({ type: "console:close" });
      try {
        if (popoutWinRef.current && !popoutWinRef.current.closed) {
          popoutWinRef.current.close();
        }
      } catch {
        // ignore
      }
      popoutWinRef.current = null;
    };

    window.addEventListener("eumbra:console-window-closed", onNativeConsoleClosed);
    window.addEventListener("beforeunload", onMainUnload);
    return () => {
      window.removeEventListener("eumbra:console-window-closed", onNativeConsoleClosed);
      window.removeEventListener("beforeunload", onMainUnload);
      unsubscribe();
    };
  }, [broadcastConsoleState, handleDockConsole, handleExecuteCommand]);

  // Push fresh autocomplete context & history whenever scene objects, selections, aliases, or history change while popped out.
  const objectNamesKey = objects.map((o) => o.session.name).join("\0");
  const selectionNamesKey = Object.keys(selections).join("\0");
  const aliasNamesKey = Object.keys(aliases).join("\0");
  useEffect(() => {
    if (!consoleDock.detached) return;
    broadcastConsoleState();
  }, [
    consoleDock.detached,
    objectNamesKey,
    selectionNamesKey,
    aliasNamesKey,
    consoleHistory,
    broadcastConsoleState,
  ]);

  // Aborts a splitter drag still in progress (unmount or page deactivation).
  const splitterDragCleanupRef = useRef<(() => void) | null>(null);
  useEffect(() => () => splitterDragCleanupRef.current?.(), []);
  useEffect(() => {
    if (isActive) return;
    splitterDragCleanupRef.current?.();
    setIsDraggingLayout(false);
  }, [isActive]);

  // Drag-resize helper for splitters (60fps rAF CSS custom-property updates; state committed once on pointerup)
  const startSplitterDrag = useCallback(
    (
      e: React.PointerEvent<HTMLDivElement>,
      axis: "x" | "y",
      cssVar: "--wb-right-w" | "--wb-console-h" | "--wb-objects-h",
      initialVal: number,
      lo: number,
      hi: number,
      invertDelta: boolean,
      storageKey: string,
      setter: (next: number) => void,
      visualMap?: SplitterVisualMap
    ) => {
      if (e.button !== 0) return;
      e.preventDefault();
      splitterDragCleanupRef.current?.();
      const startPos = axis === "x" ? e.clientX : e.clientY;
      // The drag runs in visible-pixel space so the handle stays under the cursor even when the
      // rendered size is derived from the stored value (superpose bonus on the Objects list).
      const toVisual = visualMap?.toVisual ?? ((v: number) => v);
      const fromVisual = visualMap?.fromVisual ?? ((v: number) => v);
      const visualInit = toVisual(initialVal);
      const visualLo = toVisual(lo);
      const visualHi = toVisual(hi);
      let latest = initialVal;
      let latestVisual = visualInit;
      let rafId: number | null = null;
      let started = false;
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        // ignore if pointer capture unavailable
      }

      const applyCssVar = (visual: number) => {
        workbenchRootRef.current?.style.setProperty(cssVar, `${Math.round(visual)}px`);
      };

      const onMove = (ev: PointerEvent) => {
        const curPos = axis === "x" ? ev.clientX : ev.clientY;
        const delta = curPos - startPos;
        if (!started) {
          // A plain click on the splitter must not re-render the page.
          if (!exceedsDragThreshold(delta, 0)) return;
          started = true;
          setIsDraggingLayout(true);
          document.body.style.userSelect = "none";
          document.body.style.cursor = axis === "x" ? "col-resize" : "row-resize";
        }
        latestVisual = clamp(visualInit + (invertDelta ? -delta : delta), visualLo, visualHi);
        latest = clamp(fromVisual(latestVisual), lo, hi);
        if (rafId !== null) return;
        rafId = requestAnimationFrame(() => {
          rafId = null;
          applyCssVar(latestVisual);
        });
      };

      // Escape aborts an active drag and restores the size it started from.
      const onKeyDown = (ev: KeyboardEvent) => {
        if (ev.key !== "Escape") return;
        if (started) {
          ev.preventDefault();
          ev.stopPropagation();
        }
        finish(false);
      };

      const finish = (commit: boolean) => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onEnd);
        window.removeEventListener("pointercancel", onEnd);
        window.removeEventListener("keydown", onKeyDown, true);
        splitterDragCleanupRef.current = null;
        if (rafId !== null) cancelAnimationFrame(rafId);
        rafId = null;
        if (!started) return;
        document.body.style.userSelect = "";
        document.body.style.cursor = "";
        // Releasing suspendResize lets the viewer flush its pending resize exactly once.
        setIsDraggingLayout(false);
        const committed = commit ? Math.round(latest) : initialVal;
        applyCssVar(toVisual(committed));
        if (!commit || committed === initialVal) return;
        setter(committed);
        try {
          localStorage.setItem(storageKey, String(committed));
        } catch {
          // ignore storage error
        }
      };
      const onEnd = () => finish(true);

      splitterDragCleanupRef.current = () => finish(false);
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onEnd);
      window.addEventListener("pointercancel", onEnd);
      window.addEventListener("keydown", onKeyDown, true);
    },
    []
  );

  const seqObjects = useMemo(
    () =>
      objects.map((o) => ({
        sessionId: o.session.session_id,
        name: o.session.name,
        baseColor: o.baseColor,
        chainCount: o.session.chains.length,
      })),
    [objects]
  );

  const activeColorByChain = useMemo(
    () =>
      Boolean(
        activeObject?.layers.some(
          (l) =>
            l.visible &&
            l.selection.trim().toLowerCase() !== "hetatm" &&
            l.selection.trim().toLowerCase() !== "water" &&
            l.colorMethod === "chain"
        )
      ),
    [activeObject]
  );

  const handleSelectSeqObject = useCallback((sid: string) => setActiveSessionId(sid), []);

  const handleChangeSeqSelection = useCallback((resList: ResidueKey[]) => {
    setSelections((prev) => ({
      ...prev,
      sele: { name: "sele", expr: "seq", residues: resList, visible: true },
    }));
  }, []);

  const handleClearSeqSelection = useCallback(() => {
    setPickedAtom(null);
    setSelections((prev) => ({
      ...prev,
      sele: { name: "sele", expr: "", residues: [], visible: true },
    }));
  }, []);

  const handleSeqChainAction = useCallback(
    (action: "rename" | "zoom" | "copy" | "hide" | "show", chainIds: string[]) => {
      const obj = activeObjectRef.current;
      if (!obj || chainIds.length === 0) return;
      const name = obj.session.name;
      if (action === "rename") {
        openRenameChainsModal(obj.session.session_id, chainIds);
        return;
      }
      if (action === "zoom") {
        const resList = chainResidueKeys(obj.session.chains, chainIds);
        if (resList.length > 0) {
          viewerRef.current?.zoomTo(residuesToSpec(resList), obj.session.session_id);
        } else {
          viewerRef.current?.zoomTo({ chain: chainIds }, obj.session.session_id);
        }
        return;
      }
      const run = async () => {
        for (const ch of chainIds) {
          if (action === "copy") {
            const copyName = freeObjectName(
              `${name}_chain_${ch}`,
              objectsRef.current.map((o) => o.session.name)
            );
            await execSingleRef.current(`create ${copyName}, ${name} and chain ${ch}`);
          } else if (action === "hide") {
            for (const rep of ["cartoon", "sticks", "spheres", "lines", "surface"]) {
              await execSingleRef.current(`hide ${rep}, ${name} and chain ${ch}`);
            }
          } else if (action === "show") {
            await execSingleRef.current(`show cartoon, ${name} and chain ${ch}`);
          }
        }
      };
      void run();
    },
    [openRenameChainsModal]
  );

  const effectiveObjectsHeight = superposeState.active
    ? superposeObjectsVisualHeight(objectsHeight, windowHeight)
    : objectsHeight;

  // Stable props for the memoized side panels: inline handlers keep one identity per key
  // and derived name lists only change with their source, so unrelated workbench renders
  // (picks, status updates, transient previews) skip those subtrees.
  const stable = useStableCallbacks();
  // Studio chrome handlers (stable identities for the memoized ModePalette / Tabs).
  const handleMouseModeChange = stable("palette.mode", (m: MouseMode) => {
    setMouseMode(m);
    setPendingMeasurePt(null);
  });
  const handleOpenInteractions = stable("palette.interactions", () => analysis.setOpen(true));
  const handleClearMeasurements = stable("palette.clearMeasurements", () => {
    cancelMeasurement();
    if (measurementsRef.current.length > 0) {
      recordUndoCheckpoint("Clear measurements");
    }
    measurementsRef.current = [];
    setMeasurements([]);
    setPendingMeasurePt(null);
  });
  const handleInspectorTab = stable("inspector.tab", (tab: InspectorTab) => analysis.setOpen(tab === "interactions"));
  const consoleObjectNames = useMemo(() => objects.map((o) => o.session.name), [objects]);
  const consoleSelectionNames = useMemo(() => Object.keys(selections), [selections]);
  const consoleAliasNames = useMemo(() => Object.keys(aliases), [aliases]);

  return (
    <div
      ref={workbenchRootRef}
      style={
        {
          "--wb-right-w": `${rightWidth}px`,
          "--wb-console-h": `${consoleHeight}px`,
          "--wb-objects-h": `${effectiveObjectsHeight}px`,
        } as React.CSSProperties
      }
      className="flex h-full w-full flex-col overflow-hidden bg-panel text-ink"
    >
      {/* Studio command bar: one 40px row. Container queries compact labels on narrow windows. */}
      <header
        data-testid="workbench-command-bar"
        className="@container relative z-30 flex h-10 shrink-0 items-center border-b border-hairline bg-panel px-2 text-[11px]"
      >
      <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto overflow-y-hidden [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
      <MenuBar
        sequenceMode={sequenceMode}
        onSetSequenceMode={(mode) => {
          setSequenceMode(mode);
          setShowSeq(true);
        }}
        hasActive={Boolean(activeObject)}
        hasObjects={objects.length > 0}
        editable={Boolean(activeObject?.session.editable)}
        canUndo={historyMeta.canUndo}
        canRedo={historyMeta.canRedo}
        undoLabel={historyMeta.undoLabel}
        redoLabel={historyMeta.redoLabel}
        hasSelection={activeSele.length > 0}
        showSeq={showSeq}
        showConsole={showConsole}
        showAxes={showAxes}
        bgDark={!isLightViewerBackground(effectiveBg)}
        recentSessions={recentSessions}
        onOpenFile={handleOpenPicker}
        onOpenSession={() => void handleOpenSessionPicker()}
        onOpenRecentSession={(p) => void handleOpenSessionPath(p)}
        onSaveSession={() => void handleSaveSession()}
        onSaveSessionAs={() => void handleSaveSessionAs()}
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
          if (activeObject) openRenameChainsModal(activeObject.session.session_id);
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
        onToggleConsole={() => {
          if (consoleDock.detached) {
            handleDockConsole();
          } else {
            setShowConsole((v) => !v);
          }
        }}
        onToggleAxes={() => setShowAxes((v) => !v)}
        onResetCamera={() => viewerRef.current?.resetView()}
        onClearMeasurements={() => {
          cancelMeasurement();
          if (measurementsRef.current.length > 0) {
            recordUndoCheckpoint("Clear measurements");
          }
          measurementsRef.current = [];
          setMeasurements([]);
          setPendingMeasurePt(null);
        }}
        onToggleBg={() => {
          recordUndoCheckpoint("Toggle background");
          const next = isLightViewerBackground(themedViewerBackground(bgColorRef.current, theme, bgExplicit))
            ? "#000000"
            : "#f8fafc";
          bgColorRef.current = next;
          bgExplicitRef.current = true;
          setBgExplicit(true);
          setBgColor(next);
        }}
        onDownloadCommandPdf={() => void handleCommandReferencePdf()}
        onShowConsoleHelp={() => {
          setShowConsole(true);
          COMMAND_HELP_LINES.forEach((ln) => appendLog("info", ln));
        }}
      />

      <ToolbarGroup label="File">
        <IconButton label="Open File…" onClick={handleOpenPicker}>
          <FolderOpen className="h-4 w-4 text-copper-hi" />
        </IconButton>
          <FetchBox
            onLoaded={async (res) => {
              try {
                const sess = await editorFromText(res.id, res.data, res.format);
                addLoadedSession(sess);
                if (res.source === "AlphaFold DB") {
                  handleColorLayers(sess.session_id, "plddt", undefined, "protein", {
                    skipHistory: true,
                  });
                }
                if (res.pae) {
                  setPaeData(res.pae);
                  setPaeLabel(res.filename || res.id);
                  setPaeOpen(true);
                }
                if (res.pae_warning) {
                  appendLog("warn", res.pae_warning);
                }
                if (res.warnings?.length) {
                  res.warnings.forEach((w) => appendLog("warn", w));
                }
              } catch (err) {
                appendLog("err", err instanceof Error ? err.message : "Failed to open fetched structure");
              }
            }}
            onError={(msg) => msg && appendLog("err", msg)}
          />

        <IconButton label="Save As…" disabled={!activeObject} onClick={() => handleSaveAs()}>
          <Save className="h-4 w-4" />
        </IconButton>
      </ToolbarGroup>

      <ToolbarGroup label="History">
        <IconButton
          label={historyMeta.undoLabel ? `Undo: ${historyMeta.undoLabel} (Ctrl+Z)` : "Undo (Ctrl+Z)"}
          aria-label={historyMeta.undoLabel ? `Undo: ${historyMeta.undoLabel}` : "Undo"}
          disabled={!historyMeta.canUndo}
          onClick={handleUndo}
        >
          <Undo2 className="h-4 w-4" />
        </IconButton>
        <IconButton
          label={
            historyMeta.redoLabel
              ? `Redo: ${historyMeta.redoLabel} (Ctrl+Y / Ctrl+Shift+Z)`
              : "Redo (Ctrl+Y / Ctrl+Shift+Z)"
          }
          aria-label={historyMeta.redoLabel ? `Redo: ${historyMeta.redoLabel}` : "Redo"}
          disabled={!historyMeta.canRedo}
          onClick={handleRedo}
        >
          <Redo2 className="h-4 w-4" />
        </IconButton>
      </ToolbarGroup>

      {/* 1-click visual presets: segmented on wide bars, a dropdown below 1280px (buttons stay mounted). */}
      <ToolbarGroup label="1-Click Visual Preset">
        <span className="pr-0.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-3 @max-[2200px]:hidden">
          Preset
        </span>
        <div
          title="1-Click Visual Preset"
          className="inline-flex items-center gap-0.5 rounded-[var(--radius-md)] bg-well p-0.5 ring-1 ring-inset ring-hairline @max-[1400px]:hidden"
        >
          {PRESET_OPTIONS.map((p) => (
            <button
              key={p.id}
              type="button"
              data-testid={`preset-btn-${p.id}`}
              aria-pressed={activePreset === p.id}
              title={p.label}
              onClick={() => applyVisualPreset(p.id)}
              className={`h-6 whitespace-nowrap rounded-[var(--radius-sm)] px-2 text-[11px] font-medium transition-colors ${
                activePreset === p.id
                  ? "studio-active bg-raised text-copper-hi shadow-[var(--shadow-raised)] ring-1 ring-inset ring-hairline"
                  : "text-ink-3 hover:text-ink"
              }`}
            >
              <span className="@max-[2200px]:hidden">{p.label}</span>
              <span className="hidden @max-[2200px]:inline">{p.short}</span>
            </button>
          ))}
        </div>
        <div className="hidden @max-[1400px]:block">
          <Dropdown
            title="1-Click Visual Preset"
            trigger={
              <span className="flex items-center gap-1">
                <Sparkles className="h-3.5 w-3.5 text-copper" />
                {PRESET_OPTIONS.find((p) => p.id === activePreset)?.short ?? "Preset"}
                <ChevronDown className="h-3 w-3 text-ink-3" />
              </span>
            }
            triggerClassName="flex h-7 items-center rounded-[var(--radius-sm)] px-2 text-[11px] font-medium text-ink-2 ring-1 ring-inset ring-hairline hover:bg-raised hover:text-ink"
            items={PRESET_OPTIONS.map((p) => ({
              id: p.id,
              label: p.label,
              checked: activePreset === p.id,
              onClick: () => applyVisualPreset(p.id),
            }))}
          />
        </div>
      </ToolbarGroup>

      {/* Scientific overlays. Active tints keep their encoding colours (pLDDT blue, thermal red). */}
      <ToolbarGroup label="Overlays">
        <button
          type="button"
          data-testid="plddt-toggle-btn"
          aria-pressed={isPlddtActive}
          disabled={!plddtToggleEnabled}
          onClick={handleTogglePlddt}
          title={
            !activeObject?.session.editable || plddtToggleEnabled
              ? "Color active structure by AlphaFold pLDDT confidence score (B-factor)"
              : "pLDDT unavailable: this structure has no verified pLDDT values. Use B-Factor (Thermal) instead."
          }
          className={`${OVERLAY_CHIP} ${
            isPlddtActive ? "bg-[#0053D6]/25 text-ink ring-[#0053D6]/70" : OVERLAY_IDLE
          }`}
        >
          <Palette className="studio-plddt-ink h-3.5 w-3.5 text-[#65CBF3]" />
          <span className="@max-[2200px]:hidden">pLDDT Color</span>
          <span className="hidden @max-[2200px]:inline @max-[1400px]:hidden">pLDDT</span>
        </button>

        <button
          type="button"
          data-testid="bfactor-thermal-btn"
          aria-pressed={isThermalActive}
          disabled={!activeObject?.session.editable}
          onClick={handleToggleThermal}
          title={
            activeBfactor?.kind === "experimental"
              ? `Color by crystallographic / cryo-EM B-factor (thermal displacement), scaled to this structure (${activeBfactor.p05 ?? activeBfactor.min}–${activeBfactor.p95 ?? activeBfactor.max} Å²)`
              : "Color by B-factor column scaled to this structure's range (blue = rigid, red = mobile)"
          }
          className={`${OVERLAY_CHIP} ${isThermalActive ? "bg-danger/20 text-ink ring-danger/70" : OVERLAY_IDLE}`}
        >
          <Thermometer className="h-3.5 w-3.5 text-danger" />
          <span className="@max-[2200px]:hidden">B-Factor (Thermal)</span>
          <span className="hidden @max-[2200px]:inline @max-[1400px]:hidden">B-Factor</span>
        </button>

        <button
          type="button"
          data-testid="pae-toggle-btn"
          aria-pressed={paeOpen}
          onClick={() => setPaeOpen((v) => !v)}
          title="Open AlphaFold PAE (Predicted Aligned Error) 2D Heatmap panel"
          className={`${OVERLAY_CHIP} ${paeOpen ? OVERLAY_ON : OVERLAY_IDLE}`}
        >
          <Grid3X3 className="h-3.5 w-3.5" />
          <span className="@max-[1400px]:hidden">PAE</span>
        </button>

        <button
          type="button"
          data-testid="ca-dev-toggle-btn"
          aria-pressed={caDevOpen}
          disabled={objects.filter((o) => o.session.editable).length < 2}
          onClick={() => {
            const next = !caDevOpen;
            setCaDevOpen(next);
            if (next) void refreshCaDeviation();
          }}
          title="Plot interactive per-residue Cα deviation (Å) between two loaded structures"
          className={`${OVERLAY_CHIP} ${caDevOpen ? OVERLAY_ON : OVERLAY_IDLE}`}
        >
          <Activity className="h-3.5 w-3.5" />
          <span className="@max-[1400px]:hidden">Cα Dev</span>
        </button>
      </ToolbarGroup>
      </div>

      {/* Pinned right: never scrolls away. */}
      <div className="ml-2 flex shrink-0 items-center gap-1 border-l border-hairline pl-2">
        <ScenesPopover
          sceneNames={Object.keys(scenes)}
          onSave={saveNamedScene}
          onRestore={restoreNamedScene}
          onDelete={deleteNamedScene}
          onError={(msg) => appendLog("err", msg)}
          triggerClassName={OVERLAY_CHIP}
          activeClassName={OVERLAY_ON}
          idleClassName={OVERLAY_IDLE}
        />
        <button
          type="button"
          data-testid="plots-btn"
          aria-pressed={plotsOpen}
          disabled={!activeObject?.session.editable}
          onClick={() => openPlotDrawer(plotsTab)}
          title="Open Eumbra — Fovea Plots window (Ramachandran, Contact Map & Residue Profiles)"
          className={buttonClass(plotsOpen ? "primary" : "secondary", "sm")}
        >
          <BarChart3 className="h-3.5 w-3.5" />
          <span className="@max-[1500px]:hidden">Fovea Plots</span>
        </button>
        <span aria-hidden className="mx-0.5 h-4 w-px bg-hairline" />
        <IconButton
          label={showSeq ? "Hide sequence drawer" : "Show sequence drawer"}
          active={showSeq}
          onClick={() => setShowSeq((v) => !v)}
        >
          <PanelTop className="h-4 w-4" />
        </IconButton>
        <IconButton
          label={
            consoleDock.detached
              ? "Dock Command Console"
              : showConsole
                ? "Hide Command Console"
                : "Show Command Console"
          }
          active={showConsole || consoleDock.detached}
          onClick={() => {
            if (consoleDock.detached) {
              handleDockConsole();
            } else {
              setShowConsole((v) => !v);
            }
          }}
        >
          <SquareTerminal className="h-4 w-4" />
        </IconButton>

        <input
          ref={fileInputRef}
          type="file"
          accept={WORKBENCH_ACCEPT_ATTR}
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
        <input
          ref={sessionInputRef}
          type="file"
          accept=".eumbra"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) {
              void handleUploadSessionFile(f);
            }
            e.target.value = "";
          }}
        />
      </div>
      </header>

      {/* Studio body: drawers + recessed viewport on a well gutter, inspector dock on the right. */}
      <div className="flex flex-1 min-h-0 overflow-hidden bg-well">
        <div className="flex flex-1 flex-col min-w-0 p-1.5 pr-0">
          {/* SEQ drawer */}
          {showSeq && (
            <div className="mb-1.5 shrink-0 overflow-hidden rounded-[var(--radius-lg)] ring-1 ring-inset ring-hairline">
            <SequenceStrip
              sequenceMode={sequenceMode}
              onChangeSequenceMode={setSequenceMode}
              onChainAction={handleSeqChainAction}
              objectName={activeObject?.session.name || ""}
              editable={Boolean(activeObject?.session.editable)}
              chains={activeObject?.session.chains || []}
              objects={seqObjects}
              activeSessionId={activeObject?.session.session_id || ""}
              paletteIndex={activeObject?.paletteIndex ?? 0}
              colorByChain={activeColorByChain}
              onSelectObject={handleSelectSeqObject}
              selectedResidues={activeSele}
              onChangeSelection={handleChangeSeqSelection}
              onDeleteSelected={handleDeleteSelected}
              onCropSelected={handleCropSelected}
              onClearSelection={handleClearSeqSelection}
              focusResidue={pickedAtom}
            />
            </div>
          )}

          <div className="relative flex flex-1 min-h-0 overflow-hidden rounded-[var(--radius-lg)] bg-canvas">
            <div
              ref={viewportWrapperRef}
              className={`relative flex flex-1 flex-col min-w-0 min-h-0 overflow-hidden ${
                isDraggingLayout ? "pointer-events-none select-none" : ""
              }`}
              style={{ contain: "layout style" }}
            >
              {morphing.morph && (
                <MorphBar
                  ref={morphing.barRef}
                  first={morphing.morph.first.session.name}
                  second={morphing.morph.second.session.name}
                  playing={morphing.morph.playing}
                  onPlayingChange={setMorphPlaying}
                  onSeek={seekMorph}
                  onClose={stopMorph}
                />
              )}
              <WorkbenchViewer
                ref={viewerRef}
                suspendResize={isDraggingLayout}
                isActive={isActive}
                spinInertia={spinInertia}
                objects={morphing.viewerObjects}
                activeSessionId={activeObject?.session.session_id || ""}
                selections={selections}
                mouseMode={mouseMode}
                bgColor={effectiveBg}
                outlineMode={outlineMode}
                showAxes={showAxes}
                activePreset={activePreset}
                measurements={analysis.visibleMeasurements}
                interactionLines={analysis.rendered}
                focusedInteraction={analysis.focused}
                onPickEmpty={() => {
                  setPickedAtom(null);
                  setSelections((prev) => {
                    if (!prev["sele"] || prev["sele"].residues.length === 0) return prev;
                    return { ...prev, sele: { ...prev["sele"], residues: [] } };
                  });
                }}
                onPickAtom={(info) => {
                  // PyMOL-style direct toggle: clicking any residue toggles it in/out of (sele)
                  // on the same object without requiring Ctrl/Cmd. Focused in the SEQ strip.
                  const sameObject =
                    !info.sessionId || info.sessionId === activeObjectRef.current?.session.session_id;
                  if (!sameObject) {
                    setActiveSessionId(info.sessionId);
                  }
                  const { sele, removed } = applyPickToSelection(
                    selectionsRef.current["sele"],
                    { chain: info.chain, seq: info.resi, icode: info.icode },
                    sameObject
                  );
                  const nextSelections = { ...selectionsRef.current, sele };
                  selectionsRef.current = nextSelections;
                  setSelections(nextSelections);
                  pickNonceRef.current += 1;
                  setPickedAtom(
                    removed
                      ? null
                      : {
                          sessionId: info.sessionId,
                          chain: info.chain,
                          resi: info.resi,
                          icode: info.icode,
                          x: info.x,
                          y: info.y,
                          z: info.z,
                          nonce: pickNonceRef.current,
                        }
                  );
                  const where = `/${info.chain}/${info.resn}\`${info.resi}${info.icode || ""}`;
                  if (removed) {
                    appendLog(
                      "info",
                      `Removed from (sele): ${where} — ${sele.residues.length} residue(s)`
                    );
                  } else {
                    appendLog(
                      "info",
                      `Picked: ${where}/${info.atom} (${info.elem}) xyz=(${info.x.toFixed(
                        2
                      )}, ${info.y.toFixed(2)}, ${info.z.toFixed(2)}) B=${info.b.toFixed(2)} — (sele): ${sele.residues.length} residue(s)`
                    );
                  }
                }}
                onMeasurePoint={analysis.pick}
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
                  bgExplicitRef.current = true;
                  setBgExplicit(true);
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
                lastRecentSession={recentSessions.find((r) => r.exists) || null}
                onResumeLastSession={() => {
                  const latest = recentSessions.find((r) => r.exists);
                  if (latest) void handleOpenSessionPath(latest.path);
                }}
                loadingMessage={loadingPairLabel}
              />

              <ModePalette
                mouseMode={mouseMode}
                onMouseModeChange={handleMouseModeChange}
                measureKind={analysis.kind}
                onMeasureKindChange={setMeasureKind}
                onOpenInteractions={handleOpenInteractions}
                spinInertia={spinInertia}
                onToggleSpinInertia={handleToggleSpinInertia}
                measureCount={measurements.length}
                onClearMeasurements={handleClearMeasurements}
              />

              {toast && (
                <div
                  data-testid="workbench-toast"
                  role="status"
                  className={`absolute left-1/2 top-14 z-30 flex max-w-[min(560px,calc(100%-140px))] -translate-x-1/2 items-center gap-3 rounded-[var(--radius-md)] px-3 py-1.5 text-[11px] font-medium shadow-[var(--shadow-float)] ${
                    toast.kind === "err" ? "bg-danger-wash text-ink ring-1 ring-inset ring-danger-line" : "bg-raised text-ink"
                  }`}
                >
                  <span
                    aria-hidden
                    className={`h-1.5 w-1.5 shrink-0 rounded-full ${toast.kind === "err" ? "bg-danger" : "bg-copper"}`}
                  />
                  <span className="min-w-0 truncate">{toast.text}</span>
                  <button
                    type="button"
                    onClick={() => setToast(null)}
                    className="shrink-0 text-[10px] text-ink-3 hover:text-ink"
                  >
                    Dismiss
                  </button>
                </div>
              )}

            </div>

            {activeLegends.length > 0 && (
              <div
                data-testid="color-legend-stack"
                className="pointer-events-none absolute bottom-3 right-3 z-20 flex flex-col items-end gap-2"
              >
                {activeLegends.includes("plddt") && plddtSummary && plddtSummary.residue_count > 0 && (
                  <div
                    data-testid="plddt-legend-overlay"
                    className="pointer-events-auto w-56 rounded-[var(--radius-md)] bg-panel p-2.5 text-[10px] shadow-[var(--shadow-float)]"
                  >
                    <div className="mb-1.5 flex items-center justify-between">
                      <span className="font-medium text-ink">
                        {plddtUnverified ? "B column" : "pLDDT"}
                      </span>
                      <span className="studio-plddt-ink font-mono font-medium text-[#65CBF3]">
                        {plddtUnverified
                          ? activeBfactor?.mean != null
                            ? `Mean ${activeBfactor.mean.toFixed(1)}${activeBfactor.kind === "experimental" ? " Å²" : ""}`
                            : "Unverified"
                          : `Mean ${plddtSummary.mean_plddt.toFixed(1)}`}
                      </span>
                    </div>
                    {plddtUnverified && (
                      <div
                        data-testid="plddt-experimental-notice"
                        className="mb-1.5 rounded border border-warn/30 bg-warn/10 p-1.5 text-[10px] leading-snug text-ink"
                      >
                        {activeBfactor?.kind === "experimental"
                          ? `Experimental B-factors (${activeBfactor.min ?? "?"}–${activeBfactor.max ?? "?"} Å²${activeBfactor.method ? `, ${activeBfactor.method}` : ""}) — not pLDDT confidence.`
                          : `No pLDDT metadata (B: ${activeBfactor?.min ?? "?"}–${activeBfactor?.max ?? "?"}). Confidence is unverified; palette reflects raw B values.`}
                        <button
                          type="button"
                          onClick={handleToggleThermal}
                          className="ml-1 font-medium text-warn underline hover:text-ink"
                        >
                          Use B-Factor (Thermal)
                        </button>
                      </div>
                    )}
                    <div className="space-y-1">
                      {ALPHAFOLD_PLDDT_BINS.map((bin) => {
                        const st = plddtSummary.bins[bin.key];
                        const label = plddtUnverified
                          ? bin.key === "very_high"
                            ? "B ≥ 90"
                            : bin.key === "confident"
                              ? "B 70–90"
                              : bin.key === "low"
                                ? "B 50–70"
                                : "B < 50"
                          : bin.label;
                        const showPct = !plddtUnverified || plddtSummary.scale !== "0-1";
                        return (
                          <div key={bin.key} className="flex items-center justify-between gap-2">
                            <span className="flex items-center gap-1.5 text-ink">
                              <span
                                className="inline-block h-2.5 w-2.5 rounded-sm border border-white/20"
                                style={{ backgroundColor: bin.color }}
                              />
                              {label}
                            </span>
                            {showPct && (
                              <span className="font-mono tabular-nums text-ink-2">
                                {st.pct.toFixed(0)}%
                              </span>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {activeLegends.includes("bfactor_thermal") && activeBfactor && activeBfactor.min !== null && (
                  <div
                    data-testid="bfactor-thermal-legend"
                    className="pointer-events-auto w-56 rounded-[var(--radius-md)] bg-panel p-2.5 text-[10px] shadow-[var(--shadow-float)]"
                  >
                    <div className="mb-1.5 flex items-center justify-between">
                      <span className="font-medium text-ink">B-factor (thermal)</span>
                      <span className="font-mono text-ink-2">Å²</span>
                    </div>
                    <div className="h-2.5 w-full rounded-sm border border-white/20 bg-gradient-to-r from-[#0000ff] via-white to-[#ff0000]" />
                    <div className="mt-1 flex justify-between font-mono tabular-nums text-ink-2">
                      <span>≤{activeBfactor.p05 ?? activeBfactor.min}</span>
                      <span>mean {activeBfactor.mean}</span>
                      <span>≥{activeBfactor.p95 ?? activeBfactor.max}</span>
                    </div>
                    <div className="mt-1 text-ink-3">Blue = rigid, red = mobile (5th–95th percentile of Cα B).</div>
                  </div>
                )}

                {activeLegends.includes("bfactor") && (
                  <div
                    data-testid="bfactor-spectrum-legend"
                    className="pointer-events-auto w-56 rounded-[var(--radius-md)] bg-panel p-2.5 text-[10px] shadow-[var(--shadow-float)]"
                  >
                    <div className="mb-1.5 flex items-center justify-between">
                      <span className="font-medium text-ink">B-factor</span>
                      <span className="font-mono text-ink-2">
                        {activeBfactor?.kind === "experimental" ? "Å²" : "0–100"}
                      </span>
                    </div>
                    <div
                      className="h-2.5 w-full rounded-sm border border-white/20"
                      style={{ background: BFACTOR_ROYGB_GRADIENT }}
                    />
                    <div className="mt-1 flex justify-between font-mono tabular-nums text-ink-2">
                      <span>0</span>
                      <span>50</span>
                      <span>100</span>
                    </div>
                    <div className="mt-1 text-ink-3">Fixed ROYGB scale (0–100).</div>
                  </div>
                )}

                {activeLegends.includes("coulomb") && (
                  <div
                    data-testid="coulomb-legend"
                    className="pointer-events-auto w-56 rounded-[var(--radius-md)] bg-panel p-2.5 text-[10px] shadow-[var(--shadow-float)]"
                  >
                    <div className="mb-1.5 flex items-center justify-between">
                      <span className="font-medium text-ink">Coulombic ESP</span>
                      <span className="font-mono text-ink-2">kcal/(mol·e)</span>
                    </div>
                    {!activeHasPqrCharges && (
                      <div className="mb-1.5 rounded border border-warn/30 bg-warn/10 p-1.5 text-[10px] leading-snug text-ink">
                        No PQR partial charges found. Load a .pqr file to compute electrostatic potential.
                      </div>
                    )}
                    <div
                      className="h-2.5 w-full rounded-sm border border-white/20"
                      style={{ background: COULOMB_GRADIENT_CSS }}
                    />
                    <div className="mt-1 flex justify-between font-mono tabular-nums text-ink-2">
                      <span>−10</span>
                      <span>0</span>
                      <span>+10</span>
                    </div>
                    <div className="mt-1 text-ink-3">Red = negative, blue = positive (surface only, ε = 4r).</div>
                  </div>
                )}

                {activeLegends.includes("rainbow") && (
                  <div
                    data-testid="spectrum-legend"
                    className="pointer-events-auto w-56 rounded-[var(--radius-md)] bg-panel p-2.5 text-[10px] shadow-[var(--shadow-float)]"
                  >
                    <div className="mb-1.5 flex items-center justify-between">
                      <span className="font-medium text-ink">Spectrum (Rainbow)</span>
                      <span className="font-mono text-ink-2">N → C</span>
                    </div>
                    <div
                      className="h-2.5 w-full rounded-sm border border-white/20"
                      style={{ background: RAINBOW_SPECTRUM_GRADIENT }}
                    />
                    <div className="mt-1 flex justify-between font-mono text-ink-2">
                      <span>N-term</span>
                      <span>C-term</span>
                    </div>
                  </div>
                )}
              </div>
            )}
            <PaeHeatmapPanel
              open={paeOpen}
              paeData={paeData}
              sourceLabel={paeLabel}
              activeSessionId={activeObject?.session.session_id}
              activeResidueCount={activePolymerResidueCount}
              onLoaded={(data, label) => {
                setPaeData(data);
                setPaeLabel(label);
                appendLog(
                  "ok",
                  `Loaded PAE heatmap (${data.schema.toUpperCase()} ${data.length}×${data.length}, mean ${data.mean_pae.toFixed(2)} Å)`
                );
              }}
              onSelectResidueIndex={handleFocusPaeResidueIndex}
              onClose={() => setPaeOpen(false)}
              onError={(msg) => appendLog("err", msg)}
            />
            {/* Recessed canvas edge: inset shadow + hairline drawn above the WebGL surface (no blur). */}
            <div
              aria-hidden
              className="studio-viewport-frame pointer-events-none absolute inset-0 z-[25] rounded-[var(--radius-lg)] shadow-[var(--shadow-inset)]"
            />
          </div>

          <CaDeviationPanel
            open={caDevOpen}
            data={caDevData}
            loading={caDevLoading}
            errorMsg={caDevError}
            onRefresh={() => void refreshCaDeviation()}
            onFocusResidue={(res, info) => {
              const targetSid =
                (superposeState.active && superposeState.pairSids[0]) ||
                activeObject?.session.session_id;
              focusResidueIn3D(targetSid, res, info);
            }}
            onClose={() => setCaDevOpen(false)}
            onError={(msg) => appendLog("err", msg)}
          />

          {showConsole && !consoleDock.detached && (
            <>
              <div
                title="Drag to resize Command Console"
                onPointerDown={(e) =>
                  startSplitterDrag(
                    e,
                    "y",
                    "--wb-console-h",
                    consoleHeight,
                    90,
                    420,
                    true,
                    "eumbra_wb_console_height",
                    setConsoleHeight
                  )
                }
                className="studio-grab studio-grab-row h-1.5 cursor-row-resize"
              />
              <CommandConsole
                height="var(--wb-console-h)"
                logs={logs}
                objectNames={consoleObjectNames}
                selectionNames={consoleSelectionNames}
                aliasNames={consoleAliasNames}
                commandHistory={consoleHistory}
                onCommandHistoryChange={setConsoleHistory}
                onHint={stable("console.hint", (text: string) => appendLog("info", text))}
                onExecute={handleExecuteCommand}
                onClear={stable("console.clear", () => {
                  logsRef.current = [];
                  setLogs([]);
                  if (consoleDetachedRef.current) {
                    postConsoleSync({ type: "console:clear" });
                  }
                })}
                onCollapse={stable("console.collapse", () => setShowConsole(false))}
                onDetach={stable("console.detach", () => void handleDetachConsole())}
              />
            </>
          )}
        </div>

        {/* Vertical Splitter between 3D Canvas and Right Panel */}
        <div
          title="Drag to resize Objects / Representations panel"
          onPointerDown={(e) =>
            startSplitterDrag(
              e,
              "x",
              "--wb-right-w",
              rightWidth,
              240,
              600,
              true,
              "eumbra_wb_right_width",
              setRightWidth
            )
          }
          className="studio-grab studio-grab-col w-1.5 cursor-col-resize"
        />

        {/* Resizable Right Panel: Objects + Representations */}
        <aside
          style={{ width: "var(--wb-right-w)" }}
          aria-label="Inspector"
          className="flex shrink-0 flex-col overflow-hidden border-l border-hairline bg-panel"
        >
          <ObjectsPanel
            // The pair summary card gets its own room so the object list keeps the user's height.
            height="var(--wb-objects-h)"
            objects={objects}
            activeSessionId={activeObject?.session.session_id || ""}
            selections={selections}
            superposeState={superposeState}
            onMatchChains={stable("objects.matchChains", () => {
              const [natSid, modSid] = superposeState.pairSids;
              if (!natSid || !modSid) return;
              void handleApplyChainMapping(modSid, natSid, "rmsd");
              if (superposeState.mode === "complex" && superposeState.frame === "tm" && superposeState.mappingsDiverge && !mapsEquivalent(superposeState.mapDetail)) {
                appendLog("warn", "Shown in the TM frame, but the chain IDs follow the RMSD map. Switch to the RMSD frame to see both from one method.");
              }
            })}
            onSaveCorrected={stable("objects.saveCorrected", () => {
              const modSid = superposeState.pairSids[1];
              if (modSid) void handleSaveCorrected(modSid);
            })}
            onSuperposeModeChange={stable("objects.superposeMode", (mode) =>
              setSuperposeState((prev) => ({ ...prev, mode }))
            )}
            onSuperposeFrameChange={stable("objects.superposeFrame", (frame) =>
              setSuperposeState((prev) => ({ ...prev, frame }))
            )}
            onSuperposeChainIdxChange={stable("objects.superposeChainIdx", (chainIdx) =>
              setSuperposeState((prev) => ({ ...prev, chainIdx }))
            )}
            onPairCommand={stable("objects.pairCommand", (kind) => {
              if (kind === "ca_deviation") {
                setCaDevOpen(true);
                void refreshCaDeviation();
                return;
              }
              const [natSid, modSid] = superposeState.pairSids;
              const byId = (sid: string) => objectsRef.current.find((o) => o.session.session_id === sid)?.session.name;
              const modName = byId(modSid);
              const natName = byId(natSid);
              if (!modName) {
                appendLog("warn", "The superposed model is no longer loaded.");
                return;
              }
              const cmd =
                kind === "split_chains" ? `split_chains ${modName}` : natName ? `rms_chains ${modName}, ${natName}` : "";
              if (!cmd) return;
              void handleExecuteCommand(cmd);
            })}
            onSelectActive={stable("objects.selectActive", (sid) => setActiveSessionId(sid))}
            onToggleVisible={stable("objects.toggleVisible", (sid) => {
              const tgt = objectsRef.current.find((o) => o.session.session_id === sid);
              recordUndoCheckpoint(
                tgt ? `${tgt.visible ? "Hide" : "Show"} '${tgt.session.name}'` : "Toggle visibility"
              );
              const next = objectsRef.current.map((o) =>
                o.session.session_id === sid ? { ...o, visible: !o.visible } : o
              );
              objectsRef.current = next;
              setObjects(next);
            })}
            onAction={stable("objects.action", (sid, action) => {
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
                  openRenameChainsModal(sid);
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
            })}
            onAlignTo={handleAlignObjects}
            onShowRep={stable("objects.showRep", (sid, rep) => handleShowRep(sid, rep))}
            onHideRep={stable("objects.hideRep", (sid, rep) => handleHideRep(sid, rep))}
            onLabelMode={stable("objects.labelMode", (sid, mode: LabelMode) => {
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
            })}
            onColorAll={stable("objects.colorAll", (sid, method, solid) => handleColorLayers(sid, method, solid))}
            onToggleSelectionVisible={stable("objects.toggleSelectionVisible", (name) => {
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
            })}
            onDeleteSelection={stable("objects.deleteSelection", (name) => {
              recordUndoCheckpoint(`Delete (${name})`);
              const next = { ...selectionsRef.current };
              delete next[name];
              selectionsRef.current = next;
              setSelections(next);
            })}
            onZoomSelection={stable("objects.zoomSelection", (name) => {
              const sel = selections[name];
              if (sel && sel.residues.length > 0 && activeObject) {
                viewerRef.current?.zoomTo(
                  residuesToSpec(sel.residues),
                  activeObject.session.session_id
                );
              }
            })}
          />

          {/* Horizontal Splitter between Objects and Representations */}
          <div
            title="Drag to resize Objects vs Representations"
            onPointerDown={(e) =>
              startSplitterDrag(
                e,
                "y",
                "--wb-objects-h",
                objectsHeight,
                120,
                500,
                false,
                "eumbra_wb_objects_height",
                setObjectsHeight,
                superposeState.active
                  ? {
                      toVisual: (val) => superposeObjectsVisualHeight(val, windowHeight),
                      fromVisual: (vis) => superposeObjectsStoredHeight(vis, windowHeight, 120, 500),
                    }
                  : undefined
              )
            }
            className="studio-grab studio-grab-row h-1.5 cursor-row-resize border-t border-hairline"
          />

          <Tabs
            ariaLabel="Object tools"
            value={analysis.open ? "interactions" : "reps"}
            onChange={handleInspectorTab}
            items={INSPECTOR_TABS}
          />
          {analysis.open ? (
            <InteractionsPanel key={activeObject?.session.session_id || "none"} analysis={analysis}
              measurements={measurements} activeId={activeObject?.session.session_id || ""}
              activeEditable={Boolean(activeObject?.session.editable)}
              activeFormat={activeObject?.session.format}
              measuring={mouseMode === "measure"}
              onStart={stable("interactions.start", (kind) => { setPendingMeasurePt(null); setMeasureKind(kind); setMouseMode("measure"); })} />
          ) : <RepresentationsPanel
            key={activeObject?.session.session_id || "none"}
            activeObject={activeObject}
            selections={selections}
            onResetStyle={stable("reps.reset", () =>
              activeObject &&
              applyVisualPreset(activePresetRef.current, activeObject.session.session_id)
            )}
            onPreviewLayer={stable("reps.preview", (layerId, patch) => {
              // Viewer-only, rAF-coalesced by the swatch: no React state, no undo snapshot.
              for (const o of objectsRef.current) {
                const layer = o.layers.find((l) => l.id === layerId);
                if (layer) {
                  viewerRef.current?.previewLayer(o.session.session_id, { ...layer, ...patch });
                  return;
                }
              }
            })}
            onAddLayer={stable("reps.add", () => {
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
            })}
            onUpdateLayer={stable("reps.update", (layerId, patch) => {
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
            })}
            onDeleteLayer={stable("reps.delete", (layerId) => {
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
            })}
          />}
        </aside>
      </div>

      <StatusBar
        mouseMode={mouseMode}
        measureKind={analysis.kind}
        objectName={activeObject?.session.name}
        ssMethod={activeObject?.session.ss_method}
        counts={activeObject?.session.counts || null}
        selectedCount={activeSele.length}
        measureCount={measurements.length}
        spinInertia={spinInertia}
      />

      <PlotsModal
        open={plotsOpen}
        activeTab={plotsTab}
        cmCutoff={plotsCutoff}
        onCutoffChange={setPlotsCutoff}
        sessionId={activeObject?.session.session_id || ""}
        sessionName={activeObject?.session.name || ""}
        sessionVersion={activeObject?.version ?? 0}
        restoreEpoch={restoreEpoch}
        pendingSync={syncQueueRef.current}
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
          <div
            className={`${
              modal.kind === "rename_chains" ? "w-[420px] max-w-[95vw]" : "w-80"
            } border border-line-strong bg-raised p-4 rounded-lg shadow-lg shadow-black/40 space-y-3 text-xs`}
          >
            {modal.kind === "delete_chain" && (
              <>
                <div className="font-medium text-ink">Delete Chain</div>
                <select
                  value={modal.chosen}
                  onChange={(e) => setModal({ ...modal, chosen: e.target.value })}
                  className="w-full rounded border border-line bg-canvas px-2 py-1.5 text-ink focus:border-copper focus:outline-none"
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
                    className="rounded border border-line bg-panel px-3 py-1 text-ink-2 hover:text-ink"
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
                    className="bg-danger-fill px-3 py-1 font-medium text-ink hover:bg-danger-line"
                  >
                    Delete
                  </button>
                </div>
              </>
            )}

            {modal.kind === "rename_chains" && (() => {
              const targetObj = objects.find((o) => o.session.session_id === modal.sid);
              const chainNames = (targetObj?.session.chains || []).map((c) => c.name);
              const validation = validateChainRenameDraft(chainNames, modal.draft);
              const summary = describeChainMapping(validation.mapping);
              const resetDraft = () => {
                const fresh: Record<string, string> = {};
                for (const c of chainNames) fresh[c] = c;
                setModal({ ...modal, draft: fresh, error: undefined });
              };
              return (
                <>
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-ink">
                      Rename / Swap Chains — {targetObj?.session.name || "Object"}
                    </span>
                    <span className="text-[10px] text-ink-3">Atomic · Undoable</span>
                  </div>

                  {chainNames.length >= 2 && (
                    <div className="flex items-center gap-1.5 rounded border border-line bg-panel p-2">
                      <span className="text-[10px] font-medium text-ink-2">
                        Quick swap
                      </span>
                      <select
                        value={modal.swapA}
                        onChange={(e) => setModal({ ...modal, swapA: e.target.value })}
                        className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink focus:border-copper focus:outline-none"
                      >
                        {chainNames.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                      <span className="text-ink-2">↔</span>
                      <select
                        value={modal.swapB}
                        onChange={(e) => setModal({ ...modal, swapB: e.target.value })}
                        className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink focus:border-copper focus:outline-none"
                      >
                        {chainNames.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        data-testid="rename-chain-swap-btn"
                        disabled={!modal.swapA || !modal.swapB || modal.swapA === modal.swapB}
                        onClick={() =>
                          setModal({
                            ...modal,
                            draft: swapDraftChains(modal.draft, chainNames, modal.swapA, modal.swapB),
                            error: undefined,
                          })
                        }
                        className="ml-auto rounded border border-line bg-raised px-2 py-0.5 text-[11px] font-medium text-copper-hi hover:border-copper disabled:opacity-40"
                      >
                        Swap ↔
                      </button>
                    </div>
                  )}

                  <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
                    {chainNames.map((c) => {
                      const err = validation.errors[c];
                      const val = modal.draft[c] ?? c;
                      return (
                        <div key={c} className="flex items-center gap-2">
                          <span
                            className="inline-block min-w-[28px] rounded px-1.5 py-0.5 text-center font-mono text-[11px] font-medium text-canvas"
                            style={{ backgroundColor: getPymolChainColor(c, 0) }}
                          >
                            {c}
                          </span>
                          <span className="text-ink-3">→</span>
                          <input
                            type="text"
                            maxLength={c.length <= 1 ? 1 : 4}
                            autoFocus={modal.focusChain === c}
                            data-testid={`rename-chain-input-${c}`}
                            value={val}
                            onChange={(e) =>
                              setModal({
                                ...modal,
                                draft: { ...modal.draft, [c]: e.target.value },
                                error: undefined,
                              })
                            }
                            className={`w-16 border bg-canvas px-2 py-1 font-mono text-ink focus:outline-none ${
                              err
                                ? "border-danger-line focus:border-danger"
                                : "border-line focus:border-copper"
                            }`}
                          />
                          {err && <span className="text-[10px] text-danger">{err}</span>}
                        </div>
                      );
                    })}
                  </div>

                  {summary && (
                    <div className="rounded border border-line bg-panel px-2.5 py-1.5 font-mono text-[11px] text-copper-hi">
                      Pending: {summary}
                    </div>
                  )}

                  {modal.error && (
                    <div className="rounded border border-danger-line bg-danger-wash px-2.5 py-1.5 text-[11px] text-ink">
                      {modal.error}
                    </div>
                  )}

                  <div className="flex items-center justify-between pt-1">
                    <button
                      type="button"
                      onClick={resetDraft}
                      disabled={modal.busy || !validation.changed}
                      className="rounded border border-line bg-panel px-2.5 py-1 text-ink-2 hover:text-ink disabled:opacity-40"
                    >
                      Reset
                    </button>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => setModal({ kind: "none" })}
                        disabled={modal.busy}
                        className="rounded border border-line bg-panel px-3 py-1 text-ink-2 hover:text-ink disabled:opacity-40"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        data-testid="rename-chains-apply"
                        disabled={!validation.ok || !validation.changed || modal.busy}
                        onClick={() => void handleRenameChains(modal.sid, validation.mapping)}
                        className="bg-copper-lo px-3 py-1 font-medium text-ink hover:bg-copper-md disabled:opacity-40"
                      >
                        {modal.busy ? "Applying…" : "Apply"}
                      </button>
                    </div>
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}
    </div>
  );
}
