import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { MorphBarHandle } from "../components/workbench/MorphBar";
import type { WorkbenchViewerHandle } from "../components/workbench/WorkbenchViewer";
import type { WorkbenchObject } from "../types/api";
import { morphElapsed, morphFraction } from "./movie";

interface MorphState {
  first: WorkbenchObject;
  second: WorkbenchObject;
  seconds: number;
  loop: boolean;
  playing: boolean;
}

/**
 * Transient morph between two objects. The viewer draws an overlay model and the sources are
 * hidden only in `viewerObjects`, so scene state, undo and saved sessions never see the morph.
 */
export function useMorph(
  objects: WorkbenchObject[],
  viewerRef: RefObject<WorkbenchViewerHandle | null>,
  isActive: boolean,
  appendLog: (level: "ok" | "info" | "warn", message: string) => void
) {
  const [morph, setMorph] = useState<MorphState | null>(null);
  const morphRef = useRef<MorphState | null>(null);
  const elapsed = useRef(0);
  const barRef = useRef<MorphBarHandle | null>(null);

  const update = useCallback((next: MorphState | null) => {
    morphRef.current = next;
    setMorph(next);
  }, []);

  const show = useCallback((t: number) => {
    viewerRef.current?.setMorphFraction(t);
    barRef.current?.setProgress(t);
  }, [viewerRef]);

  const stop = useCallback((): boolean => {
    if (!morphRef.current) return false;
    viewerRef.current?.clearMorph();
    update(null);
    return true;
  }, [update, viewerRef]);

  const start = useCallback(
    (first: WorkbenchObject, second: WorkbenchObject, opts: { seconds?: number; loop?: boolean }) => {
      if (first.session.session_id === second.session.session_id) {
        throw new Error("Morph needs two different objects.");
      }
      const viewer = viewerRef.current;
      if (!viewer) throw new Error("3D viewer is not ready.");
      const info = viewer.startMorph(first.session.session_id, second.session.session_id);
      elapsed.current = 0;
      update({ first, second, seconds: opts.seconds ?? 4, loop: opts.loop ?? false, playing: true });
      barRef.current?.setProgress(0);
      appendLog(
        "ok",
        `Morph ${first.session.name} → ${second.session.name}: ${info.matched} matched atoms ` +
          `(${info.firstTotal} / ${info.secondTotal}), CA/P RMSD ${info.traceRmsd.toFixed(2)} Å as displayed, ` +
          `${info.bodies} rigid ${info.bodies === 1 ? "body" : "bodies"}`
      );
      if (info.traceRmsd > 8) {
        appendLog("warn", "The structures are far apart. Run 'align' first to see only the change in shape.");
      }
    },
    [appendLog, update, viewerRef]
  );

  const requireMorph = useCallback(() => {
    const current = morphRef.current;
    if (!current) throw new Error("No morph is active. Start one with: morph <obj1>, <obj2>");
    return current;
  }, []);

  const setPlaying = useCallback((playing: boolean) => {
    const current = requireMorph();
    if (playing && morphFraction(elapsed.current, current.seconds, current.loop).done) elapsed.current = 0;
    update({ ...current, playing });
  }, [requireMorph, update]);

  const seek = useCallback((t: number) => {
    const current = requireMorph();
    elapsed.current = morphElapsed(t, current.seconds);
    if (current.playing) update({ ...current, playing: false });
    show(t);
  }, [requireMorph, show, update]);

  // Any edit, restyle, undo or removal of a source makes the overlay stale.
  useEffect(() => {
    const current = morphRef.current;
    if (!current || (objects.includes(current.first) && objects.includes(current.second))) return;
    stop();
    appendLog("info", "Morph stopped because one of its objects changed.");
  }, [objects, stop, appendLog]);

  const running = Boolean(morph?.playing) && isActive;
  useEffect(() => {
    if (!running) return;
    let last = performance.now();
    let raf = requestAnimationFrame(function tick(now) {
      const current = morphRef.current;
      if (!current?.playing) return;
      // Clamped, so a hidden window resumes where it was instead of jumping ahead.
      elapsed.current += Math.min(0.25, Math.max(0, (now - last) / 1000));
      last = now;
      const { t, done } = morphFraction(elapsed.current, current.seconds, current.loop);
      show(t);
      if (done) update({ ...current, playing: false });
      else raf = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(raf);
  }, [running, show, update]);

  const first = morph?.first;
  const second = morph?.second;
  const viewerObjects = useMemo(
    () => (first ? objects.map((o) => (o === first || o === second ? { ...o, visible: false } : o)) : objects),
    [objects, first, second]
  );

  return { morph, viewerObjects, barRef, start, stop, setPlaying, seek };
}
