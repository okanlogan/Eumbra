import { useCallback, useEffect, useRef, useState } from "react";
import CommandConsole from "../components/workbench/CommandConsole";
import {
  appendConsoleLogEntry,
  createInitialConsoleMirrorState,
  postConsoleSync,
  reduceConsoleMirrorState,
  subscribeConsoleSync,
  type ConsoleMirrorState,
} from "../lib/consoleSync";
import {
  nativeCloseConsoleWindow,
  nativeCloseCurrentWindow,
} from "../lib/native";

export default function ConsolePopoutPage() {
  const [mirror, setMirror] = useState<ConsoleMirrorState>(() =>
    createInitialConsoleMirrorState()
  );
  const historyRef = useRef<string[]>([]);
  historyRef.current = mirror.commandHistory;
  const localHintSeqRef = useRef(-1);
  const receivedStateRef = useRef(false);
  const closedNotifiedRef = useRef(false);

  useEffect(() => {
    document.title = "Eumbra — Console";
  }, []);

  useEffect(() => {
    const unsubscribe = subscribeConsoleSync((msg) => {
      if (msg.type === "console:state") {
        receivedStateRef.current = true;
      }
      if (msg.type === "console:close") {
        closedNotifiedRef.current = true;
        void nativeCloseCurrentWindow();
        return;
      }
      setMirror((prev) => reduceConsoleMirrorState(prev, msg));
    });

    postConsoleSync({ type: "console:ready" });
    const retryTimer = window.setTimeout(() => {
      if (!receivedStateRef.current) {
        postConsoleSync({ type: "console:ready" });
      }
    }, 150);

    const notifyClosedOnce = () => {
      if (closedNotifiedRef.current) return;
      closedNotifiedRef.current = true;
      postConsoleSync({ type: "console:closed" });
    };

    window.addEventListener("pagehide", notifyClosedOnce);
    window.addEventListener("beforeunload", notifyClosedOnce);

    return () => {
      window.clearTimeout(retryTimer);
      window.removeEventListener("pagehide", notifyClosedOnce);
      window.removeEventListener("beforeunload", notifyClosedOnce);
      unsubscribe();
    };
  }, []);

  useEffect(() => {
    // Solid Eumbra surface behind the console (the window itself is made translucent natively).
    const prevBg = document.body.style.backgroundColor;
    document.body.style.backgroundColor = "var(--console-surface)";
    return () => {
      document.body.style.backgroundColor = prevBg;
    };
  }, []);

  const handleCommandHistoryChange = useCallback((items: string[]) => {
    historyRef.current = items;
    setMirror((prev) => ({ ...prev, commandHistory: items }));
  }, []);

  const handleExecute = useCallback((cmdLine: string) => {
    postConsoleSync({
      type: "console:exec",
      command: cmdLine,
      commandHistory: historyRef.current,
    });
  }, []);

  const handleClear = useCallback(() => {
    setMirror((prev) => ({ ...prev, logs: [] }));
    postConsoleSync({ type: "console:clear" });
  }, []);

  const handleHint = useCallback((text: string) => {
    const id = localHintSeqRef.current--;
    setMirror((prev) => ({
      ...prev,
      logs: appendConsoleLogEntry(prev.logs, { id, kind: "info", text }),
    }));
  }, []);

  const handleDock = useCallback(async () => {
    closedNotifiedRef.current = true;
    postConsoleSync({ type: "console:dock" });
    const closedByCoordinator = await nativeCloseConsoleWindow();
    if (!closedByCoordinator) {
      await nativeCloseCurrentWindow();
    }
  }, []);

  return (
    <CommandConsole
      popout
      logs={mirror.logs}
      objectNames={mirror.objectNames}
      selectionNames={mirror.selectionNames}
      aliasNames={mirror.aliasNames}
      commandHistory={mirror.commandHistory}
      onCommandHistoryChange={handleCommandHistoryChange}
      onHint={handleHint}
      onExecute={handleExecute}
      onClear={handleClear}
      onDock={() => void handleDock()}
    />
  );
}
