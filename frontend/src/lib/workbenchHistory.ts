/**
 * Unified Workbench Undo/Redo snapshot stack and backend session diff helper.
 */
import type { SyncSessionSnapshotPayload } from "./api";
import type { DistanceMeasurement, MeasurePoint } from "./measurements";
import type {
  NamedScene,
  NamedSelection,
  VisualPreset,
  WorkbenchObject,
  WorkbenchRepLayer,
} from "../types/api";

export const MAX_WORKBENCH_HISTORY = 50;

export type WorkbenchDistanceSnapshot = DistanceMeasurement;

export interface WorkbenchSnapshot {
  objects: WorkbenchObject[];
  activeSessionId: string;
  selections: Record<string, NamedSelection>;
  measurements: WorkbenchDistanceSnapshot[];
  bgColor: string;
  bgExplicit?: boolean;
  outlineMode: boolean;
  activePreset: VisualPreset;
  colorCounter: number;
  cameraView?: number[];
  scenes?: Record<string, NamedScene>;
}

export interface ShortcutTargetDescriptor {
  isConsoleInput?: boolean;
  tagName?: string;
  inputType?: string;
  isContentEditable?: boolean;
  textValue?: string;
}

export interface ShortcutEventDescriptor {
  key: string;
  code?: string;
  ctrlKey: boolean;
  metaKey: boolean;
  shiftKey: boolean;
  altKey?: boolean;
  target?: ShortcutTargetDescriptor | null;
}

const NON_TEXT_INPUT_TYPES = new Set([
  "checkbox",
  "radio",
  "range",
  "button",
  "submit",
  "reset",
  "color",
  "file",
  "hidden",
  "image",
]);

/**
 * Resolve whether a keydown event should invoke global Workbench Undo/Redo.
 * Command Console inputs ALWAYS route Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z to Workbench;
 * other text inputs yield only when non-empty text is actively being edited.
 */
export function resolveUndoRedoShortcut(
  ev: ShortcutEventDescriptor
): "undo" | "redo" | null {
  if (!(ev.ctrlKey || ev.metaKey) || ev.altKey) return null;

  const keyLower = (ev.key || "").toLowerCase();
  const code = ev.code || "";
  const isZ = keyLower === "z" || code === "KeyZ";
  const isY = keyLower === "y" || code === "KeyY";

  let action: "undo" | "redo" | null = null;
  if (isZ && !ev.shiftKey) {
    action = "undo";
  } else if (isY || (isZ && ev.shiftKey)) {
    action = "redo";
  }
  if (!action) return null;

  const target = ev.target;
  if (!target || target.isConsoleInput) {
    return action;
  }

  const tag = (target.tagName || "").toUpperCase();
  const inputType = (target.inputType || "text").toLowerCase();
  const isEditableTextControl =
    target.isContentEditable ||
    tag === "TEXTAREA" ||
    (tag === "INPUT" && !NON_TEXT_INPUT_TYPES.has(inputType));

  if (isEditableTextControl && (target.textValue || "").trim().length > 0) {
    return null;
  }

  return action;
}

export interface WorkbenchHistoryEntry {
  label: string;
  snapshot: WorkbenchSnapshot;
}

export interface WorkbenchHistoryStacks {
  undoStack: WorkbenchHistoryEntry[];
  redoStack: WorkbenchHistoryEntry[];
}

function cloneLayers(layers: WorkbenchRepLayer[]): WorkbenchRepLayer[] {
  return layers.map((l) => ({ ...l }));
}

export function cloneSnapshot(snap: WorkbenchSnapshot): WorkbenchSnapshot {
  const objects: WorkbenchObject[] = snap.objects.map((o) => ({
    ...o,
    layers: cloneLayers(o.layers),
    customLabels: o.customLabels ? o.customLabels.map((lbl) => ({ ...lbl })) : undefined,
  }));

  const selections: Record<string, NamedSelection> = {};
  for (const [k, sel] of Object.entries(snap.selections)) {
    selections[k] = {
      ...sel,
      residues: sel.residues.map((r) => ({ ...r })),
    };
  }

  const clonePoint = (p: MeasurePoint): MeasurePoint => ({
    ...p,
    ...(p.atom && { atom: { ...p.atom, xyz: p.atom.xyz ? [...p.atom.xyz] : undefined } }),
  });
  const measurements: WorkbenchDistanceSnapshot[] = snap.measurements.map((m) => ({
    ...m,
    a: clonePoint(m.a),
    b: clonePoint(m.b),
    ...(m.c && { c: clonePoint(m.c) }),
    ...(m.d && { d: clonePoint(m.d) }),
    ...(m.objectIds && { objectIds: [...m.objectIds] }),
  }));

  let scenes: Record<string, NamedScene> | undefined;
  if (snap.scenes) {
    scenes = {};
    for (const [k, sc] of Object.entries(snap.scenes)) {
      let clonedObjs: NamedScene["objects"];
      if (sc.objects) {
        clonedObjs = {};
        for (const [sid, st] of Object.entries(sc.objects)) {
          Object.defineProperty(clonedObjs, sid, {
            value: { ...st, layers: cloneLayers(st.layers) },
            enumerable: true,
            configurable: true,
            writable: true,
          });
        }
      }
      Object.defineProperty(scenes, k, {
        value: {
          ...sc,
          camera_view: [...sc.camera_view],
          ...(clonedObjs ? { objects: clonedObjs } : {}),
        },
        enumerable: true,
        configurable: true,
        writable: true,
      });
    }
  }

  return {
    objects,
    activeSessionId: snap.activeSessionId,
    selections,
    measurements,
    bgColor: snap.bgColor,
    ...(typeof snap.bgExplicit === "boolean" ? { bgExplicit: snap.bgExplicit } : {}),
    outlineMode: snap.outlineMode,
    activePreset: snap.activePreset,
    colorCounter: snap.colorCounter,
    cameraView: snap.cameraView ? [...snap.cameraView] : undefined,
    ...(scenes ? { scenes } : {}),
  };
}

export function createEmptyHistory(): WorkbenchHistoryStacks {
  return { undoStack: [], redoStack: [] };
}

export function pushHistory(
  stacks: WorkbenchHistoryStacks,
  label: string,
  beforeSnap: WorkbenchSnapshot,
  maxEntries = MAX_WORKBENCH_HISTORY
): WorkbenchHistoryStacks {
  const nextUndo = [...stacks.undoStack, { label, snapshot: cloneSnapshot(beforeSnap) }];
  if (nextUndo.length > maxEntries) {
    nextUndo.splice(0, nextUndo.length - maxEntries);
  }
  return {
    undoStack: nextUndo,
    redoStack: [],
  };
}

export function popUndo(
  stacks: WorkbenchHistoryStacks,
  currentSnap: WorkbenchSnapshot
): { stacks: WorkbenchHistoryStacks; restored: WorkbenchSnapshot; label: string } | null {
  if (stacks.undoStack.length === 0) return null;
  const nextUndo = [...stacks.undoStack];
  const entry = nextUndo.pop()!;
  const nextRedo = [...stacks.redoStack, { label: entry.label, snapshot: cloneSnapshot(currentSnap) }];
  if (nextRedo.length > MAX_WORKBENCH_HISTORY) {
    nextRedo.splice(0, nextRedo.length - MAX_WORKBENCH_HISTORY);
  }
  return {
    stacks: { undoStack: nextUndo, redoStack: nextRedo },
    restored: cloneSnapshot(entry.snapshot),
    label: entry.label,
  };
}

export function popRedo(
  stacks: WorkbenchHistoryStacks,
  currentSnap: WorkbenchSnapshot
): { stacks: WorkbenchHistoryStacks; restored: WorkbenchSnapshot; label: string } | null {
  if (stacks.redoStack.length === 0) return null;
  const nextRedo = [...stacks.redoStack];
  const entry = nextRedo.pop()!;
  const nextUndo = [...stacks.undoStack, { label: entry.label, snapshot: cloneSnapshot(currentSnap) }];
  if (nextUndo.length > MAX_WORKBENCH_HISTORY) {
    nextUndo.splice(0, nextUndo.length - MAX_WORKBENCH_HISTORY);
  }
  return {
    stacks: { undoStack: nextUndo, redoStack: nextRedo },
    restored: cloneSnapshot(entry.snapshot),
    label: entry.label,
  };
}

/**
 * Compare previous and target Workbench objects to determine whether backend sessions changed.
 * Returns null if all session payloads/IDs match (no backend call required); otherwise returns the
 * minimal `/api/editor/sync-sessions` payload needed to bring backend `SESSIONS` into sync.
 */
export function diffSessionsForBackendSync(
  prevObjs: WorkbenchObject[],
  nextObjs: WorkbenchObject[]
): SyncSessionSnapshotPayload[] | null {
  const sameSet =
    prevObjs.length === nextObjs.length &&
    prevObjs.every(
      (p, idx) =>
        p.session.session_id === nextObjs[idx].session.session_id &&
        p.session.name === nextObjs[idx].session.name &&
        p.session.data === nextObjs[idx].session.data
    );
  if (sameSet) return null;

  const prevById = new Map<string, WorkbenchObject>();
  for (const p of prevObjs) {
    prevById.set(p.session.session_id, p);
  }

  return nextObjs.map((o) => {
    const prev = prevById.get(o.session.session_id);
    const dataUnchanged = Boolean(prev && prev.session.data === o.session.data);
    return {
      session_id: o.session.session_id,
      name: o.session.name,
      editable: o.session.editable,
      edited: o.session.edited,
      source_path: o.session.source_path,
      format: o.session.format,
      data: dataUnchanged ? null : o.session.data,
      warnings: o.session.warnings,
      history: o.session.history,
    };
  });
}

/**
 * Objects restored by undo/redo whose coordinates differ from the live ones must get a version the
 * viewer has never seen for that session, or it keeps the stale 3D model (the snapshot's version can
 * equal the live one: align bumps v -> v+1 while the undo snapshot still holds v).
 */
export function bumpRestoredVersions(
  restored: WorkbenchObject[],
  live: WorkbenchObject[]
): WorkbenchObject[] {
  const liveById = new Map(live.map((o) => [o.session.session_id, o]));
  return restored.map((o) => {
    const prev = liveById.get(o.session.session_id);
    const dataChanged = prev === undefined || prev.session.data !== o.session.data;
    return dataChanged ? { ...o, version: Math.max(o.version, prev?.version ?? 0) + 1 } : o;
  });
}
