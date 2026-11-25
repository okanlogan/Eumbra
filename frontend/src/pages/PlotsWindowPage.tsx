import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import PlotsModal from "../components/workbench/PlotsModal";
import { fetchEditorSessions } from "../lib/api";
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
  const [cutoff, setCutoff] = useState<number | undefined>(() => {
    const raw = searchParams.get("cutoff");
    if (!raw) return undefined;
    const n = Number(raw);
    return Number.isFinite(n) ? n : undefined;
  });

  // Sync URL parameter changes (including programmatic hash updates from pywebview)
  useEffect(() => {
    const qSid = searchParams.get("sid");
    const qTab = searchParams.get("tab");
    const qCut = searchParams.get("cutoff");
    if (qSid !== null && qSid !== sessionId) {
      setSessionId(qSid);
    }
    if (qTab !== null) {
      setActiveTab(parseTab(qTab));
    }
    if (qCut !== null) {
      const n = Number(qCut);
      if (Number.isFinite(n)) setCutoff(n);
    }
  }, [searchParams, sessionId]);

  const refreshSessions = useCallback(async (preferredSid?: string) => {
    try {
      const res = await fetchEditorSessions();
      setSessions(res.sessions);
      setSessionId((prev) => {
        const cand = preferredSid || prev;
        if (cand && res.sessions.some((s) => s.session_id === cand)) return cand;
        const firstEditable = res.sessions.find((s) => s.editable);
        return firstEditable?.session_id || res.sessions[0]?.session_id || "";
      });
    } catch {
      // ignore transient startup fetch issues
    }
  }, []);

  useEffect(() => {
    void refreshSessions(searchParams.get("sid") || undefined);
  }, [refreshSessions]);

  useEffect(() => {
    return subscribeWorkbenchSync((msg) => {
      if (msg.type === "open-plot") {
        setActiveTab(msg.tab);
        if (msg.cutoff !== undefined) setCutoff(msg.cutoff);
        if (msg.sid) setSessionId(msg.sid);
        void refreshSessions(msg.sid);
      } else if (msg.type === "active-session") {
        setSessionId((prev) => {
          if (msg.sid && msg.sid !== prev) {
            return msg.sid;
          }
          return prev || msg.sid;
        });
        setSessionVersion((v) => v + 1);
        void refreshSessions(msg.sid);
      } else if (msg.type === "clear-all") {
        setSessions([]);
        setSessionId("");
        setSessionVersion((v) => v + 1);
      }
    });
  }, [refreshSessions]);

  const currentMeta =
    sessions.find((s) => s.session_id === sessionId) || sessions[0] || null;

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
      initialCutoff={cutoff}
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
