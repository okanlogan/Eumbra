import { useCallback, useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import type { WorkbenchViewerHandle } from "../components/workbench/WorkbenchViewer";
import { analyzeInteractions, fetchMassProperties, measureGeometry } from "./api";
import { clashCaveats, createMassRequestTracker, formatInteractionSummary, formatMassPropertiesSummary, selectInteractionLines, type InteractionLine } from "./interactions";
import { measurementObjectIds, type DistanceMeasurement, type MeasureKind, type PickedMeasurePoint } from "./measurements";
import { resolveObjectPrefixExpr } from "./selection";
import type { AtomRef, InteractionKind, InteractionOptions, InteractionPair, InteractionSummary, MassPropertiesResult } from "../types/api";

interface SceneObject {
  session: { session_id: string; name: string; data: unknown; editable: boolean; format?: string };
  visible: boolean;
}
interface Context {
  objects: SceneObject[];
  activeId: string;
  activate: (sid: string) => void;
  viewerRef: { readonly current: WorkbenchViewerHandle | null };
  measurements: DistanceMeasurement[];
  measurementsRef: MutableRefObject<DistanceMeasurement[]>;
  setMeasurements: (values: DistanceMeasurement[]) => void;
  recordUndoCheckpoint: (label: string) => void;
  appendLog: (level: "err" | "info" | "ok", message: string) => void;
}
export type ResultSet = {
  kind: InteractionKind;
  owner: string;
  ids: string[];
  visible: boolean;
  pairs: InteractionPair[];
  summary?: InteractionSummary;
  selections: string[];
  options: InteractionOptions;
};
const keyFor = (id: string, kind: InteractionKind) => id + "/" + kind;
const unique = (ids: string[]) => [...new Set(ids)];
const messageOf = (err: unknown) => err instanceof Error ? err.message : "Analysis failed";

export function useWorkbenchAnalysis(ctx: Context) {
  const { activeId, activate, objects, measurements, viewerRef, measurementsRef, setMeasurements,
    recordUndoCheckpoint, appendLog } = ctx;
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<MeasureKind>("distance");
  const [pending, setPending] = useState<PickedMeasurePoint[] | null>(null);
  const [selected, setSelected] = useState<InteractionKind>("hbonds");
  const [results, setResults] = useState<ResultSet[]>([]);
  const [focus, setFocus] = useState<InteractionLine | null>(null);
  const [loading, setLoading] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [massProps, setMassProps] = useState<{ owner: string; expr: string; data: MassPropertiesResult } | null>(null);
  const [massPropsBusy, setMassPropsBusy] = useState(false);
  const requests = useRef(new Map<string, { ids: string[] }>());
  const geometryEpoch = useRef(0);
  const massTrackerRef = useRef(createMassRequestTracker());
  const activeRef = useRef(activeId);
  activeRef.current = activeId;
  const cancelMeasurement = useCallback(() => {
    geometryEpoch.current++;
    setPending(null);
  }, []);
  const previous = useRef({ objects, measurements });
  const reset = useCallback(() => {
    requests.current.clear();
    geometryEpoch.current++;
    massTrackerRef.current.cancelAll();
    setLoading([]);
    setResults([]);
    setFocus(null);
    setPending(null);
    setError("");
    setMassProps(null);
    setMassPropsBusy(false);
  }, []);
  useEffect(() => {
    setPending(null);
    setFocus(null);
    setError("");
  }, [activeId]);
  useEffect(() => () => {
    requests.current.clear();
    geometryEpoch.current++;
    massTrackerRef.current.cancelAll();
  }, []);

  const commit = useCallback((next: DistanceMeasurement[], label?: string) => {
    if (label) recordUndoCheckpoint(label);
    measurementsRef.current = next;
    setMeasurements(next);
  }, [measurementsRef, setMeasurements, recordUndoCheckpoint]);

  // Visibility and style edits preserve results. Replacing a structure invalidates
  // all pairs using it, including requests that are still in flight.
  useEffect(() => {
    const prev = previous.current;
    previous.current = { objects, measurements };
    if (prev.objects === objects) return;
    const now = new Map(objects.map(o => [o.session.session_id, o.session.data]));
    const stale = new Set(prev.objects.filter(o => !now.has(o.session.session_id) ||
      now.get(o.session.session_id) !== o.session.data).map(o => o.session.session_id));
    if (!stale.size) return;
    geometryEpoch.current++;
    setPending(null);
    setFocus(null);
    const invalid = (id: string) => stale.has(id);
    for (const [key, req] of requests.current) if (req.ids.some(invalid)) requests.current.delete(key);
    setLoading([...requests.current.keys()]);
    setResults(old => old.filter(r => !r.ids.some(invalid)));
    if (massTrackerRef.current.cancelIfInvalid(invalid)) {
      setMassPropsBusy(false);
    }
    setMassProps(old => (old && invalid(old.owner) ? null : old));
    // An undo or session restore supplies fresh, already matching measurements.
    const kept = objects.length ? measurements.filter(m => !prev.measurements.includes(m) ||
      !measurementObjectIds(m).some(invalid)) : [];
    if (kept.length !== measurements.length) commit(kept);
  }, [objects, measurements, commit]);

  const shown = useMemo(() => new Set(objects.filter(o => o.visible).map(o => o.session.session_id)), [objects]);
  const current = useMemo(() => results.filter(r => r.owner === activeId), [results, activeId]);
  const visibleMeasurements = useMemo(() => measurements.filter(m => {
    const ids = measurementObjectIds(m);
    return m.visible !== false && (!ids.length || (ids.includes(activeId) && ids.every(id => shown.has(id))));
  }), [measurements, activeId, shown]);
  const lines = useMemo(() => current.filter(r => r.visible && r.ids.every(id => shown.has(id)))
    .flatMap(r => r.pairs.map(pair => ({ kind: r.kind, pair }))), [current, shown]);
  const focused = focus && lines.some(l => l.pair === focus.pair) ? focus : null;
  const ranked = useMemo(() => selectInteractionLines(lines), [lines]);
  const rendered = useMemo(() => {
    if (!focused || ranked.some(line => line.pair === focused.pair)) return ranked;
    // Only the lowest-ranked slot changes when inspecting a pair beyond the cap.
    return [...ranked.slice(0, -1), focused];
  }, [ranked, focused]);

  const resolve = useCallback((expr: string, single: boolean) => {
    const { targetSid: sid, innerExpr } = resolveObjectPrefixExpr(expr,
      objects.map(o => ({ sessionId: o.session.session_id, name: o.session.name })), activeId);
    const obj = objects.find(o => o.session.session_id === sid);
    if (!sid || !obj) throw new Error("Load a structure first.");
    if (!obj.session.editable) throw new Error(obj.session.name + " has no editable structure for analysis.");
    if (!single && innerExpr.toLowerCase() === "all") return { sid };
    const atoms = viewerRef.current?.resolveAtoms(innerExpr, sid) || [];
    if (!atoms.length) throw new Error("No atoms matched “" + expr + "”.");
    if (single && atoms.length !== 1) throw new Error("“" + expr + "” matched " + atoms.length + " atoms. Specify exactly one atom.");
    return { sid, atoms };
  }, [objects, activeId, viewerRef]);

  const geometry = useCallback(async (mode: "angle" | "dihedral", input: string[] | AtomRef[], queryOnly: boolean, name?: string) => {
    const atoms = input.map(a => typeof a === "string" ? resolve(a, true).atoms![0] : a);
    const ids = unique(atoms.map(a => a.sid || activeId));
    const epoch = geometryEpoch.current;
    const { value, points } = await measureGeometry(ids[0], mode, atoms);
    if (epoch !== geometryEpoch.current) return;
    const title = mode === "angle" ? "Angle" : "Dihedral";
    if (!queryOnly) {
      if (activeRef.current === activeId && !ids.includes(activeId)) activate(ids[0]);
      const [a, b, c, d] = points;
      commit([...measurementsRef.current, { ...(name ? { name } : {}), kind: mode, a, b, c, d, value, distance: 0, objectIds: ids }], title + " measurement");
    }
    const sign = mode === "dihedral" && value > 0 ? "+" : "";
    appendLog("ok", (name ? name + ": " : "") + title + "(" + points.map(p => p.label).join(", ") + ") = " + sign + value.toFixed(2) + "°");
  }, [resolve, activeId, activate, commit, measurementsRef, appendLog]);

  const pick = useCallback((point: PickedMeasurePoint) => {
    const pts = [...(pending || []), point];
    const total = kind === "distance" ? 2 : kind === "angle" ? 3 : 4;
    if (pts.length < total) {
      setPending(pts);
      appendLog("info", "Measure " + pts.length + "/" + total + " · " + point.label + " · pick the next atom");
      return;
    }
    setPending(null);
    if (kind !== "distance") {
      void geometry(kind, pts.map(p => p.atom), false).catch(e => appendLog("err", messageOf(e)));
      return;
    }
    const [a, b] = pts;
    const distance = Math.hypot(a.x-b.x, a.y-b.y, a.z-b.z);
    commit([...measurementsRef.current, { a, b, distance,
      objectIds: unique(pts.map(p => p.atom.sid || activeId)) }], "Distance measurement");
    appendLog("ok", "Distance(" + a.label + ", " + b.label + ") = " + distance.toFixed(2) + " Å");
  }, [pending, kind, activeId, geometry, appendLog, commit, measurementsRef]);

  const run = useCallback(async (type: InteractionKind, selections: string[], options: InteractionOptions, clear = false) => {
    setError("");
    if (clear) {
      const key = keyFor(activeId, type);
      requests.current.delete(key);
      setLoading([...requests.current.keys()]);
      setResults(old => old.filter(r => r.owner !== activeId || r.kind !== type));
      setFocus(old => old?.kind === type ? null : old);
      appendLog("info", type + " cleared.");
      return;
    }
    if (!activeId) throw new Error("Load a structure first.");
    const sel1 = resolve(selections[0] || "all", false);
    const sel2 = selections[1] ? resolve(selections[1], false) : undefined;
    const ids = unique([sel1.sid, ...(sel2 ? [sel2.sid] : [])]);
    const owner = ids.includes(activeId) ? activeId : sel1.sid;
    if (owner !== activeId) activate(owner);
    const key = keyFor(owner, type);
    const req = { ids };
    requests.current.set(key, req);
    setLoading([...requests.current.keys()]);
    setSelected(type);
    setOpen(true);
    try {
      const { pairs, summary } = await analyzeInteractions(sel1.sid, type, { ...options, sel1, sel2 });
      if (requests.current.get(key) !== req) return;
      const next = { owner, ids, kind: type, visible: true, pairs, summary, options, selections };
      setResults(old => [...old.filter(r => r.owner !== owner || r.kind !== type), next]);
      if (activeRef.current === owner) setFocus(old => old?.kind === type ? null : old);
      appendLog("ok", formatInteractionSummary(type, pairs, summary));
      if (type === "clashes") for (const note of clashCaveats(summary)) appendLog("info", "  " + note);
    } catch (e) {
      if (requests.current.get(key) === req) {
        if (activeRef.current === owner) throw e;
        appendLog("err", messageOf(e));
      }
    } finally {
      if (requests.current.get(key) === req) {
        requests.current.delete(key);
        setLoading([...requests.current.keys()]);
      }
    }
  }, [activeId, activate, resolve, appendLog]);

  const inertia = useCallback(
    async (expr?: string, options?: { include_solvent?: boolean; include_hetero?: boolean }) => {
      setError("");
      const rawExpr = (expr || "all").trim() || "all";
      const { targetSid: sid, innerExpr } = resolveObjectPrefixExpr(
        rawExpr,
        objects.map((o) => ({ sessionId: o.session.session_id, name: o.session.name })),
        activeId
      );
      const obj = objects.find((o) => o.session.session_id === sid);
      if (!sid || !obj) throw new Error("Load a structure first.");
      if (!obj.session.editable) {
        const fmt = (obj.session.format || "view-only").toUpperCase();
        throw new Error(
          `${obj.session.name} (${fmt}) is view-only without backend atom records. Center of mass, Rg, and inertia require an editable PDB or mmCIF structure.`
        );
      }
      const sel =
        innerExpr.toLowerCase() === "all"
          ? { sid }
          : (() => {
              const atoms = viewerRef.current?.resolveAtoms(innerExpr, sid) || [];
              if (!atoms.length) throw new Error(`No atoms matched “${rawExpr}”.`);
              return { sid, atoms };
            })();
      const reqId = massTrackerRef.current.start(sid);
      setMassPropsBusy(true);
      setOpen(true);
      try {
        const data = await fetchMassProperties(sid, {
          sel,
          include_solvent: Boolean(options?.include_solvent),
          include_hetero: Boolean(options?.include_hetero),
        });
        if (!massTrackerRef.current.isCurrent(reqId)) return;
        setMassProps({ owner: sid, expr: rawExpr, data });
        const label = innerExpr.toLowerCase() === "all" ? obj.session.name : `${obj.session.name} (${innerExpr})`;
        appendLog("ok", formatMassPropertiesSummary(data, label));
      } catch (e) {
        if (!massTrackerRef.current.isCurrent(reqId)) return;
        throw e;
      } finally {
        if (massTrackerRef.current.finish(reqId)) setMassPropsBusy(false);
      }
    },
    [objects, activeId, viewerRef, appendLog]
  );

  const total = lines.length;
  const activeMassProps = massProps && massProps.owner === activeId ? massProps : null;
  // One identity per meaningful change, so the memoized InteractionsPanel skips
  // unrelated Workbench renders (picks, status updates, color previews).
  return useMemo(() => ({ open, setOpen, kind, setKind, pending, setPending, pick, geometry, run, inertia, reset, commit,
    cancelMeasurement, current, visibleMeasurements, rendered, focused, selected, setSelected, total, error,
    massProps: activeMassProps, massPropsBusy,
    busy: (type: InteractionKind) => loading.includes(keyFor(activeId, type)),
    report: (e: unknown) => { setError(messageOf(e)); appendLog("err", messageOf(e)); },
    toggle: (type: InteractionKind) => {
      setSelected(type);
      setResults(old => old.map(r => r.kind === type && r.owner === activeId ? { ...r, visible: !r.visible } : r));
    },
    inspect: (line: InteractionLine) => {
      if (!current.find(r => r.kind === line.kind)?.visible) {
        setResults(old => old.map(r => r.kind === line.kind && r.owner === activeId ? { ...r, visible: true } : r));
      }
      setFocus(line);
      viewerRef.current?.focusInteraction(line.pair);
    },
  }), [open, kind, pending, pick, geometry, run, inertia, reset, commit, cancelMeasurement, current, visibleMeasurements,
    rendered, focused, selected, total, error, activeMassProps, massPropsBusy, loading, activeId, appendLog, viewerRef]);
}
export type WorkbenchAnalysis = ReturnType<typeof useWorkbenchAnalysis>;
