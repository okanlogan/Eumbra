import { useCallback, useEffect, useReducer, useState } from "react";
import { useSearchParams } from "react-router-dom";
import PlotsModal from "../components/workbench/PlotsModal";
import { fetchEditorSessions } from "../lib/api";
import { choosePlotSession, nextContactCutoff } from "../lib/plotsStability";
import { nativeCloseCurrentWindow } from "../lib/native";
import { postWorkbenchSync, subscribeWorkbenchSync } from "../lib/workbenchSync";
import type { EditorSessionBrief, PlotTabKind, ResidueKey } from "../types/api";

function parseTab(raw: string | null): PlotTabKind {
  if (raw === "contact_map" || raw === "profiles" || raw === "ramachandran") {
    return raw;
  }
  return "ramachandran";
}

export default function PlotsWindowPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [sessions, setSessions] = useState<EditorSessionBrief[]>([]);
  const [sessionId, setSessionId] = useState<string>(() => searchParams.get("sid") || "");
  const [sessionVersion, setSessionVersion] = useState<number>(1);
  const [activeTab, setActiveTab] = useState<PlotTabKind>(() => parseTab(searchParams.get("tab")));
  const [cutoff, setCutoff] = useReducer(nextContactCutoff, searchParams,
    params => nextContactCutoff(8, Number(params.get("cutoff"))));

  // The query string seeds a new window only. Subsequent navigation is
  // controlled by Workbench broadcasts and the local object picker.
  useEffect(() => {
    let live = true;
    let generation = 0;
    const refresh = (sid?: string) => {
      const token = ++generation;
      void fetchEditorSessions().then(({ sessions: list }) => {
        if (!live || token !== generation) return;
        setSessions(list);
        setSessionId(prev => choosePlotSession(list, sid || prev));
      }).catch(() => { /* A live Workbench can still supply the roster. */ });
    };
    const unsubscribe = subscribeWorkbenchSync((msg) => {
      if (msg.type === "open-plot") {
        setActiveTab(msg.tab);
        setCutoff(msg.cutoff);
        if (msg.sid) setSessionId(msg.sid);
      } else if (msg.type === "active-session") {
        setSessionId(msg.sid);
        setSessionVersion(v => v + 1);
        refresh(msg.sid);
      } else if (msg.type === "plot-sessions" || msg.type === "clear-all") {
        generation++;
        const roster = msg.type === "clear-all" ? [] : msg.sessions;
        setSessions(roster);
        setSessionId(choosePlotSession(roster, msg.type === "clear-all" ? "" : msg.sid));
        setSessionVersion(v => v + 1);
      }
    });
    postWorkbenchSync({ type: "request-plot-sessions" });
    // Standalone browser use or platforms without BroadcastChannel.
    refresh();
    return () => { live = false; unsubscribe(); };
  }, []);
  const currentMeta =
    sessions.find((s) => s.session_id === sessionId) || null;

  useEffect(() => {
    if (currentMeta?.name) {
      document.title = `Eumbra — Fovea Plots (${currentMeta.name})`;
    } else {
      document.title = "Eumbra — Fovea Plots";
    }
  }, [currentMeta?.name]);

  const handleSelectSession = (sid: string) => {
    setSessionId(sid);
    const next = new URLSearchParams(searchParams);
    next.set("sid", sid);
    next.set("tab", activeTab);
    setSearchParams(next, { replace: true });
  };

  const handleChangeTab = (tab: PlotTabKind) => {
    setActiveTab(tab);
    const next = new URLSearchParams(searchParams);
    if (sessionId) next.set("sid", sessionId);
    next.set("tab", tab);
    setSearchParams(next, { replace: true });
  };

  const handleFocusResidue = useCallback(
    (residue: ResidueKey, info?: string) => {
      postWorkbenchSync({
        type: "focus-residue",
        sid: currentMeta?.session_id || sessionId,
        residue,
        info,
      });
    },
    [currentMeta?.session_id, sessionId]
  );

  const handleShowContactPair = useCallback(
    (resA: ResidueKey, resB: ResidueKey, atomPref: "CA" | "CB", dist?: number) => {
      postWorkbenchSync({
        type: "show-contact-pair",
        sid: currentMeta?.session_id || sessionId,
        resA,
        resB,
        atomPref,
        distance: dist,
      });
    },
    [currentMeta?.session_id, sessionId]
  );

  return (
    <PlotsModal
      open
      standalone
      activeTab={activeTab}
      cmCutoff={cutoff}
      onCutoffChange={setCutoff}
      sessionId={currentMeta?.session_id || sessionId}
      sessionName={currentMeta?.name || ""}
      sessionVersion={sessionVersion}
      editable={Boolean(currentMeta?.editable)}
      availableSessions={sessions}
      onSelectSession={handleSelectSession}
      onChangeTab={handleChangeTab}
      onClose={() => void nativeCloseCurrentWindow()}
      onFocusResidue={handleFocusResidue}
      onShowContactPair={handleShowContactPair}
    />
  );
}
