import { useCallback, useEffect, useRef, useState } from "react";
import CommandConsole from "../components/workbench/CommandConsole";
import { parseStoredConsoleFlag } from "../lib/consoleDock";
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
  nativeGetConsoleOnTop,
  nativeSetConsoleOnTop,
} from "../lib/native";

const ON_TOP_STORAGE_KEY = "eumbra_wb_console_on_top";

export default function ConsolePopoutPage() {
  const [mirror, setMirror] = useState<ConsoleMirrorState>(() =>
    createInitialConsoleMirrorState()
  );
  const [onTop, setOnTop] = useState<boolean>(() => {
    try {
      return parseStoredConsoleFlag(localStorage.getItem(ON_TOP_STORAGE_KEY));
    } catch {
      return false;
    }
  });

  const historyRef = useRef<string[]>([]);
  historyRef.current = mirror.commandHistory;
  const localHintSeqRef = useRef(-1);
  const receivedStateRef = useRef(false);
  const closedNotifiedRef = useRef(false);

  useEffect(() => {
    document.title = "Eumbra — Console";
  }, []);

  useEffect(() => {
    let active = true;
    void nativeGetConsoleOnTop()
      .then((val) => {
        if (active && val !== null) {
          setOnTop(val);
          try {
            localStorage.setItem(ON_TOP_STORAGE_KEY, val ? "1" : "0");
          } catch {
            // ignore storage errors
          }
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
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
    document.body.style.backgroundColor = "#14110e";
    return () => {
      document.body.style.backgroundColor = prevBg;
    };
  }, []);

  const handleToggleOnTop = useCallback(async () => {
    const next = !onTop;
    setOnTop(next);
    try {
      localStorage.setItem(ON_TOP_STORAGE_KEY, next ? "1" : "0");
    } catch {
      // ignore storage errors
    }
    const applied = await nativeSetConsoleOnTop(next);
    if (applied !== null && applied !== next) {
      setOnTop(applied);
    }
  }, [onTop]);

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
      onTop={onTop}
      onToggleOnTop={() => void handleToggleOnTop()}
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
