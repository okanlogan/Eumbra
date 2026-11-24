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
  editorCrop,
  editorDeleteSession,
  editorDownloadBlob,
  editorFromText,
  editorInterface,
  editorOpenPath,
  editorRedo,
  editorRmsCur,
  editorRmsd,
  editorSasa,
  editorSave,
  editorUndo,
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
import { PYMOL_OBJECT_SOLID_PALETTE, registerCustomColor } from "../lib/pymolColors";
import {
  nativeOpenFiles,
  nativeOpenPlotsWindow,
  nativeSaveFile,
  triggerBlobDownload,
  triggerDataUrlDownload,
} from "../lib/native";
import { residuesToSpec } from "../lib/selection";
import { postWorkbenchSync, subscribeWorkbenchSync } from "../lib/workbenchSync";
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
        setMeasurements((prev) => [
          ...prev,
          { name: "Contact", a: ptA, b: ptB, distance: distFromMap ?? d },
        ]);
        appendLog(
          "ok",
          `Contact(${ptA.label}, ${ptB.label}) = ${(distFromMap ?? d).toFixed(2)} Å`
        );
      }
      viewerRef.current.zoomTo(residuesToSpec([resA, resB]), sid);
    },
    [appendLog]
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

  const addLoadedSession = useCallback(
    (sess: EditorSessionSummary, explicitColor?: string) => {
      const { paletteIndex, baseColor } = nextObjectStyle(explicitColor);
      const wbObj: WorkbenchObject = {
        session: sess,
        baseColor,
        paletteIndex,
        visible: true,
        labelMode: "none",
        layers: buildPresetLayers(sess, activePresetRef.current, baseColor, paletteIndex),
        version: 1,
      };
      objectsRef.current = [...objectsRef.current, wbObj];
      setObjects((prev) => [...prev, wbObj]);
      setActiveSessionId(sess.session_id);
      activeObjectRef.current = wbObj;
      if (sess.warnings.length > 0) {
        appendLog("warn", `${sess.name}: ${sess.warnings.join(" | ")}`);
      }
      appendLog(
        "ok",
        `Loaded '${sess.name}' (${sess.chains.length} ch, ${sess.counts.residues} res, ${sess.counts.atoms} atoms${
          sess.editable ? "" : ", view-only"
        })`
      );
    },
    [appendLog, nextObjectStyle]
  );

  const replaceSessionSummary = useCallback((updated: EditorSessionSummary) => {
    setObjects((prev) =>
      prev.map((obj) =>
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
      )
    );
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
        setObjects((prev) => {
          const oldIds = new Set(superposeState.pairSids);
          const filtered = prev.filter((o) => !oldIds.has(o.session.session_id));
          const curPreset = activePresetRef.current;
          return [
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
            {
              session: modSess,
              baseColor: "#ff3333",
              paletteIndex: 1,
              visible: true,
              labelMode: "none",
              layers: buildPresetLayers(modSess, curPreset, "#ff3333", 1),
              version: 1,
            },
          ];
        });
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
        const updated = await editorApplyOp(sid, payload);
        replaceSessionSummary(updated);
        appendLog("ok", `${updated.name}: ${desc}`);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : `Edit failed: ${desc}`);
      }
    },
    [appendLog, replaceSessionSummary]
  );

  const handleUndo = useCallback(async () => {
    if (!activeObject?.session.can_undo) return;
    try {
      const updated = await editorUndo(activeObject.session.session_id);
      replaceSessionSummary(updated);
      appendLog("info", `${updated.name}: Undo`);
    } catch (err) {
      appendLog("err", err instanceof Error ? err.message : "Undo failed");
    }
  }, [activeObject, appendLog, replaceSessionSummary]);

  const handleRedo = useCallback(async () => {
    if (!activeObject?.session.can_redo) return;
    try {
      const updated = await editorRedo(activeObject.session.session_id);
      replaceSessionSummary(updated);
      appendLog("info", `${updated.name}: Redo`);
    } catch (err) {
      appendLog("err", err instanceof Error ? err.message : "Redo failed");
    }
  }, [activeObject, appendLog, replaceSessionSummary]);

  const handleSelectExpr = useCallback(
    (name: string, expr: string, sid?: string) => {
      const targetSid = sid || activeObject?.session.session_id;
      if (!targetSid || !viewerRef.current) return;
      try {
        const residues = viewerRef.current.resolveSelection(expr, targetSid);
        setSelections((prev) => ({
          ...prev,
          [name]: { name, expr, residues, visible: true },
        }));
        appendLog("info", `(${name}) = '${expr}' matched ${residues.length} residue(s)`);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Selection failed");
      }
    },
    [activeObject, appendLog]
  );

  const handleSelectInterface = useCallback(
    async (sid?: string) => {
      const targetSid = sid || activeObject?.session.session_id;
      if (!targetSid) return;
      try {
        const res = await editorInterface(targetSid, 4.5);
        const keys: ResidueKey[] = res.residues.map((r) => ({
          chain: r.chain,
          seq: r.seq,
          icode: r.icode,
        }));
        setSelections((prev) => ({
          ...prev,
          sele: { name: "sele", expr: "interface < 4.5 Å", residues: keys, visible: true },
        }));
        appendLog("ok", `Interface (< 4.5 Å): selected ${keys.length} residue(s) into (sele)`);
      } catch (err) {
        appendLog("err", err instanceof Error ? err.message : "Interface query failed");
      }
    },
    [activeObject, appendLog]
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
    setSelections((prev) => ({
      ...prev,
      sele: { name: "sele", expr: "", residues: [], visible: true },
    }));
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
        const res = await editorAlign(mobileSid, targetSid);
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
    [appendLog, objects, replaceSessionSummary]
  );

  const applyVisualPreset = useCallback(
    (preset: VisualPreset, targetSid?: string) => {
      activePresetRef.current = preset;
      setActivePreset(preset);
      if (preset === "publication") {
        setOutlineMode(true);
        setBgColor("#ffffff");
      } else if (preset === "vmd") {
        setOutlineMode(false);
        setBgColor("#000000");
      } else {
        setOutlineMode(false);
        setBgColor((curr) => (curr === "#ffffff" ? "#000000" : curr));
      }
      setObjects((prev) =>
        prev.map((obj) =>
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
        )
      );
    },
    []
  );

  const handleShowRep = useCallback(
    (sid: string, rep: RepMethod | "waters" | "ligands", expr = "all") => {
      setObjects((prev) =>
        prev.map((obj) => {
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
                colorMethod: "solid",
                solidColor: obj.baseColor,
                opacity: rep === "surface" ? 1 : 1,
                visible: true,
              },
            ],
          };
        })
      );
    },
    []
  );

  const handleAsRep = useCallback(
    (sid: string, rep: RepMethod | "waters" | "ligands", expr = "all") => {
      const repMethod: RepMethod =
        rep === "waters" ? "sphere" : rep === "ligands" ? "ball_stick" : rep;
      const normExpr = expr.trim().toLowerCase();
      setObjects((prev) =>
        prev.map((obj) => {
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
        })
      );
    },
    []
  );

  const handleHideRep = useCallback(
    (sid: string, rep: RepMethod | "waters" | "ligands", expr = "all") => {
      setObjects((prev) =>
        prev.map((obj) => {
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
        })
      );
    },
    []
  );

  const handleColorLayers = useCallback(
    (sid: string, colorMethod: ColorMethod, solidColor?: string, expr = "all") => {
      const normExpr = expr.trim().toLowerCase();
      setObjects((prev) =>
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
          return {
            ...obj,
            layers: [
              ...obj.layers,
              {
                id: newLayerId(),
                selection: expr,
                method: obj.layers[0]?.method || "cartoon",
                colorMethod,
                solidColor: nextSolid,
                opacity: 1,
                visible: true,
              },
            ],
          };
        })
      );
    },
    []
  );

  const handleCloseObject = useCallback(async (sid: string) => {
    try {
      await editorDeleteSession(sid);
    } catch {
      // ignore if already gone
    }
    setObjects((prev) => {
      const next = prev.filter((o) => o.session.session_id !== sid);
      setActiveSessionId((curr) => (curr === sid ? next[0]?.session.session_id || "" : curr));
      return next;
    });
  }, []);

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
        ): { targetSid: string | undefined; innerExpr: string; objName?: string } => {
          const trimmed = rawExpr.trim();
          if (!trimmed || trimmed.toLowerCase() === "all") {
            return { targetSid: liveActive?.session.session_id, innerExpr: "all" };
          }
          const exactObj = liveObjects.find(
            (o) => o.session.name.toLowerCase() === trimmed.toLowerCase()
          );
          if (exactObj) {
            return {
              targetSid: exactObj.session.session_id,
              innerExpr: "all",
              objName: exactObj.session.name,
            };
          }
          const andMatch = /^([^\s]+)\s+and\s+(.+)$/i.exec(trimmed);
          if (andMatch) {
            const prefixObj = liveObjects.find(
              (o) => o.session.name.toLowerCase() === andMatch[1].toLowerCase()
            );
            if (prefixObj) {
              return {
                targetSid: prefixObj.session.session_id,
                innerExpr: andMatch[2].trim(),
                objName: prefixObj.session.name,
              };
            }
          }
          return { targetSid: liveActive?.session.session_id, innerExpr: trimmed };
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
            handleSelectExpr(parsed.name, parsed.expr);
            return;

          case "extract": {
            if (!viewerRef.current) throw new Error("3D viewer not ready");
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            const namedExact = Object.values(liveSelections).find(
              (s) => s.name.toLowerCase() === innerExpr.toLowerCase()
            );
            const keys = namedExact
              ? namedExact.residues
              : viewerRef.current.resolveSelection(innerExpr, targetSid);
            if (keys.length === 0) {
              throw new Error(`Selection '${parsed.expr}' matched 0 residues`);
            }
            const newSess = await editorCrop(targetSid, keys, parsed.name);
            addLoadedSession(newSess);
            return;
          }

          case "show": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            handleShowRep(targetSid, parsed.rep, innerExpr);
            appendLog("ok", `Showing ${parsed.rep} for '${parsed.expr}'`);
            return;
          }

          case "hide": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            handleHideRep(targetSid, parsed.rep, innerExpr);
            appendLog("ok", `Hid ${parsed.rep} for '${parsed.expr}'`);
            return;
          }

          case "as": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            handleAsRep(targetSid, parsed.rep, innerExpr);
            appendLog("ok", `Set representation as ${parsed.rep} for '${parsed.expr}'`);
            return;
          }

          case "color": {
            const { targetSid, innerExpr, objName } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            handleColorLayers(targetSid, parsed.colorMethod, parsed.solidColor, innerExpr);
            appendLog(
              "ok",
              `Colored '${objName ? objName + (innerExpr === "all" ? "" : ` and ${innerExpr}`) : parsed.expr}' by ${
                parsed.solidColor || parsed.colorMethod
              }`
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
              setObjects((prev) => prev.map((o) => ({ ...o, visible: vis })));
              appendLog("ok", `${vis ? "Enabled" : "Disabled"} all objects`);
              return;
            }
            const targetObj = liveObjects.find((o) => o.session.name.toLowerCase() === tok);
            if (targetObj) {
              setObjects((prev) =>
                prev.map((o) =>
                  o.session.session_id === targetObj.session.session_id ? { ...o, visible: vis } : o
                )
              );
              appendLog("ok", `${vis ? "Enabled" : "Disabled"} '${targetObj.session.name}'`);
              return;
            }
            const selKey = Object.keys(liveSelections).find((k) => k.toLowerCase() === tok);
            if (selKey) {
              setSelections((prev) => ({
                ...prev,
                [selKey]: { ...prev[selKey], visible: vis },
              }));
              appendLog("ok", `${vis ? "Enabled" : "Disabled"} selection (${selKey})`);
              return;
            }
            throw new Error(`Object or selection '${parsed.target}' not found`);
          }

          case "label": {
            const { targetSid, innerExpr } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            setObjects((prev) =>
              prev.map((o) =>
                o.session.session_id === targetSid
                  ? {
                      ...o,
                      customLabels: [
                        ...(o.customLabels || []),
                        { id: newLayerId(), selection: innerExpr, prop: parsed.prop },
                      ],
                    }
                  : o
              )
            );
            appendLog("ok", `Labeled '${parsed.expr}' (${parsed.prop})`);
            return;
          }

          case "unlabel": {
            if (!parsed.expr || parsed.expr.trim().toLowerCase() === "all") {
              setObjects((prev) => prev.map((o) => ({ ...o, labelMode: "none", customLabels: [] })));
              appendLog("ok", "Cleared labels on all objects");
              return;
            }
            const { targetSid } = resolveTargetAndExpr(parsed.expr);
            if (!targetSid) throw new Error("No active structure loaded");
            setObjects((prev) =>
              prev.map((o) =>
                o.session.session_id === targetSid
                  ? { ...o, labelMode: "none", customLabels: [] }
                  : o
              )
            );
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

          case "png": {
            if (!viewerRef.current) throw new Error("3D viewer not ready");
            const dataUrl = viewerRef.current.capturePngDataUrl();
            if (!dataUrl) throw new Error("Failed to capture PNG snapshot");
            const baseName = liveActive?.session.name || "fovea_view";
            const rawName = parsed.filename?.trim();
            const defaultName = rawName
              ? rawName.toLowerCase().endsWith(".png")
                ? rawName
                : `${rawName}.png`
              : `${baseName}.png`;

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
            return;
          }

          case "delete": {
            const targetObj = liveObjects.find(
              (o) => o.session.name.toLowerCase() === parsed.target.toLowerCase()
            );
            if (targetObj) {
              await handleCloseObject(targetObj.session.session_id);
              appendLog("ok", `Deleted object '${targetObj.session.name}'`);
              return;
            }
            const selKey = Object.keys(liveSelections).find(
              (k) => k.toLowerCase() === parsed.target.toLowerCase()
            );
            if (selKey) {
              setSelections((prev) => {
                const next = { ...prev };
                delete next[selKey];
                return next;
              });
              appendLog("ok", `Deleted selection (${selKey})`);
              return;
            }
            throw new Error(`Object or selection '${parsed.target}' not found`);
          }

          case "save":
            await handleSaveAs(undefined, parsed.path);
            return;

          case "bg_color":
            setBgColor(parsed.color);
            appendLog("ok", `Background set to ${parsed.color}`);
            return;

          case "measure_sasa": {
            if (!liveActive) throw new Error("No active structure loaded");
            let keys: ResidueKey[] | undefined;
            if (parsed.expr && viewerRef.current) {
              keys = viewerRef.current.resolveSelection(
                parsed.expr,
                liveActive.session.session_id
              );
            }
            await handleComputeSasa(liveActive.session.session_id, keys);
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
            setMeasurements((prev) => [
              ...prev,
              { name: parsed.name, a: ptA, b: ptB, distance: dist },
            ]);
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
            viewerRef.current?.zoomTo();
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
      handleAlignObjects,
      handleAsRep,
      handleCloseObject,
      handleColorLayers,
      handleCommandReferencePdf,
      handleComputeSasa,
      handleHideRep,
      handleOpenPath,
      handleRedo,
      handleSaveAs,
      handleSelectExpr,
      handleShowRep,
      handleUndo,
      openPlotDrawer,
      runEditOp,
      runScriptByPath,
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

  // Global keyboard shortcuts (Ctrl+O, Ctrl+S, Ctrl+Z, Ctrl+Y, Delete, Esc)
  useEffect(() => {
    if (!isActive) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      if (inInput) return;

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "o") {
        e.preventDefault();
        handleOpenPicker();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        handleSaveAs();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        handleUndo();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
        e.preventDefault();
        handleRedo();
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
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    activeObject,
    activeSele.length,
    handleDeleteSelected,
    handleOpenPicker,
    handleRedo,
    handleSaveAs,
    handleUndo,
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
        canUndo={Boolean(activeObject?.session.can_undo)}
        canRedo={Boolean(activeObject?.session.can_redo)}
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
          setSelections((prev) => ({
            ...prev,
            sele: { name: "sele", expr: "not sele", residues: inverted, visible: true },
          }));
        }}
        onClearSelection={() =>
          setSelections((prev) => ({
            ...prev,
            sele: { name: "sele", expr: "", residues: [], visible: true },
          }))
        }
        onOpenPlot={(tab) => openPlotDrawer(tab)}
        onComputeSasa={() => activeObject && void handleComputeSasa(activeObject.session.session_id)}
        onToggleSeq={() => setShowSeq((v) => !v)}
        onToggleConsole={() => setShowConsole((v) => !v)}
        onToggleAxes={() => setShowAxes((v) => !v)}
        onResetCamera={() => viewerRef.current?.zoomTo()}
        onClearMeasurements={() => {
          setMeasurements([]);
          setPendingMeasurePt(null);
        }}
        onToggleBg={() => setBgColor((b) => (b === "#000000" ? "#f8fafc" : "#000000"))}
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
          disabled={!activeObject?.session.can_undo}
          onClick={handleUndo}
          title="Undo (Ctrl+Z)"
          className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-2 py-1 text-[#b0a195] hover:border-[#4a3b31] hover:text-[#f2eae4] disabled:opacity-35"
        >
          <Undo2 className="h-3.5 w-3.5" />
          Undo
        </button>

        <button
          type="button"
          disabled={!activeObject?.session.can_redo}
          onClick={handleRedo}
          title="Redo (Ctrl+Y)"
          className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-2 py-1 text-[#b0a195] hover:border-[#4a3b31] hover:text-[#f2eae4] disabled:opacity-35"
        >
          <Redo2 className="h-3.5 w-3.5" />
          Redo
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
                setMeasurements((prev) => [
                  ...prev,
                  { a: pendingMeasurePt, b: pt, distance: dist },
                ]);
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
            onToggleVisible={(sid) =>
              setObjects((prev) =>
                prev.map((o) =>
                  o.session.session_id === sid ? { ...o, visible: !o.visible } : o
                )
              )
            }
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
            onLabelMode={(sid, mode: LabelMode) =>
              setObjects((prev) =>
                prev.map((o) =>
                  o.session.session_id === sid
                    ? {
                        ...o,
                        labelMode: mode,
                        customLabels: mode === "none" ? [] : o.customLabels,
                      }
                    : o
                )
              )
            }
            onColorAll={(sid, method, solid) => handleColorLayers(sid, method, solid)}
            onToggleSelectionVisible={(name) =>
              setSelections((prev) => ({
                ...prev,
                [name]: { ...prev[name], visible: !prev[name].visible },
              }))
            }
            onDeleteSelection={(name) =>
              setSelections((prev) => {
                const next = { ...prev };
                delete next[name];
                return next;
              })
            }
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
            onResetStyle={() =>
              activeObject &&
              applyVisualPreset(activePresetRef.current, activeObject.session.session_id)
            }
            onAddLayer={() => {
              if (!activeObject) return;
              setObjects((prev) =>
                prev.map((o) =>
                  o.session.session_id === activeObject.session.session_id
                    ? {
                        ...o,
                        layers: [
                          ...o.layers,
                          {
                            id: newLayerId(),
                            selection: activeSele.length > 0 ? "sele" : "protein",
                            method: "stick",
                            colorMethod: o.session.editable ? "solid" : "element",
                            solidColor: o.baseColor,
                            opacity: 1,
                            visible: true,
                          },
                        ],
                      }
                    : o
                )
              );
            }}
            onUpdateLayer={(layerId, patch) => {
              if (!activeObject) return;
              setObjects((prev) =>
                prev.map((o) => {
                  if (o.session.session_id !== activeObject.session.session_id) return o;
                  const next = o.layers.map((l) => (l.id === layerId ? { ...l, ...patch } : l));
                  // Prevent turning off all visible representations
                  if (next.length > 0 && !next.some((l) => l.visible)) {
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
                      next,
                      activePresetRef.current,
                      nextBase,
                      o.paletteIndex
                    ),
                  };
                })
              );
            }}
            onDeleteLayer={(layerId) => {
              if (!activeObject) return;
              setObjects((prev) =>
                prev.map((o) => {
                  if (o.session.session_id !== activeObject.session.session_id) return o;
                  if (o.layers.length <= 1) return o;
                  const next = o.layers.filter((l) => l.id !== layerId);
                  return {
                    ...o,
                    layers: ensureNonEmptyLayers(
                      o.session,
                      next,
                      activePresetRef.current,
                      o.baseColor,
                      o.paletteIndex
                    ),
                  };
                })
              );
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
