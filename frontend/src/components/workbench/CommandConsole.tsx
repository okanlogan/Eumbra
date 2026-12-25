import { memo, useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  ExternalLink,
  PanelBottom,
  Terminal,
  Trash2,
} from "lucide-react";
import { completeConsoleInput } from "../../lib/autocomplete";
import { splitConsoleScriptLines } from "../../lib/commands";
import type { ConsoleEntry } from "../../lib/consoleSync";
import { consoleLineHeight, CONSOLE_FONT_DEFAULT, useConsoleFontSize } from "../../lib/consoleFontSize";

export type { ConsoleEntry };

interface CommandConsoleProps {
  height?: number | string;
  /** True when rendered standalone inside the native / browser `/?popout=console` window. */
  popout?: boolean;
  logs: ConsoleEntry[];
  objectNames: string[];
  selectionNames: string[];
  aliasNames?: string[];
  commandHistory?: string[];
  onCommandHistoryChange?: (items: string[]) => void;
  onHint: (text: string) => void;
  onExecute: (cmdLine: string) => void | Promise<void>;
  onClear: () => void;
  onCollapse?: () => void;
  onDetach?: () => void;
  onDock?: () => void;
}

function CommandConsole({
  height = 150,
  popout = false,
  logs,
  objectNames,
  selectionNames,
  aliasNames = [],
  commandHistory,
  onCommandHistoryChange,
  onHint,
  onExecute,
  onClear,
  onCollapse,
  onDetach,
  onDock,
}: CommandConsoleProps) {
  const [input, setInput] = useState("");
  const [localHistory, setLocalHistory] = useState<string[]>([]);
  const cmdHistory = commandHistory ?? localHistory;
  const [histIdx, setHistIdx] = useState(-1);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const execQueueRef = useRef<Promise<void>>(Promise.resolve());
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [fontSize, setFontSize] = useConsoleFontSize();
  const fontSizeRef = useRef(fontSize);
  fontSizeRef.current = fontSize;

  // Ctrl + wheel zooms only the console text. Native non-passive listener: React's onWheel is
  // passive, so it could not stop WebView2 / the browser from zooming the whole page.
  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey || e.deltaY === 0) return;
      e.preventDefault();
      setFontSize(fontSizeRef.current + (e.deltaY < 0 ? 1 : -1));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [setFontSize]);

  const handleZoomKeys = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    if (e.key === "+" || e.key === "=" || e.code === "NumpadAdd") {
      e.preventDefault();
      setFontSize(fontSize + 1);
    } else if (e.key === "-" || e.key === "_" || e.code === "NumpadSubtract") {
      e.preventDefault();
      setFontSize(fontSize - 1);
    } else if (e.key === "0" || e.code === "Numpad0") {
      e.preventDefault();
      setFontSize(CONSOLE_FONT_DEFAULT);
    }
  };

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs]);

  useEffect(() => {
    if (popout) {
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [popout]);

  const pushHistory = (entries: string[]): string[] => {
    if (entries.length === 0) return cmdHistory;
    const nextHist = [...[...entries].reverse(), ...cmdHistory].slice(0, 50);
    if (onCommandHistoryChange) {
      onCommandHistoryChange(nextHist);
    } else {
      setLocalHistory(nextHist);
    }
    return nextHist;
  };

  const enqueueCommands = (cmds: string[]) => {
    if (cmds.length === 0) return;
    execQueueRef.current = execQueueRef.current.then(async () => {
      for (const cmd of cmds) {
        await onExecute(cmd);
      }
    });
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const val = input.trim();
    if (!val) return;
    pushHistory([val]);
    setHistIdx(-1);
    setInput("");
    enqueueCommands([val]);
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
    const pasted = e.clipboardData?.getData("text") ?? "";
    if (!/[\r\n]/.test(pasted)) return;
    e.preventDefault();
    const el = e.currentTarget;
    const start = el.selectionStart ?? input.length;
    const end = el.selectionEnd ?? input.length;
    const combined = input.slice(0, start) + pasted + input.slice(end);
    const cmds = splitConsoleScriptLines(combined);
    setHistIdx(-1);
    setInput("");
    if (cmds.length === 0) return;
    pushHistory(cmds);
    enqueueCommands(cmds);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Tab") {
      e.preventDefault();
      const liveInput = e.currentTarget.value;
      const cur = e.currentTarget.selectionStart ?? liveInput.length;
      const res = completeConsoleInput(liveInput, cur, { objectNames, selectionNames, aliasNames });
      if (res.nextInput !== liveInput) {
        setInput(res.nextInput);
        requestAnimationFrame(() => {
          inputRef.current?.setSelectionRange(res.nextCursor, res.nextCursor);
        });
      }
      if (res.hintLine) {
        onHint(res.hintLine);
      }
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (cmdHistory.length === 0) return;
      const next = Math.min(histIdx + 1, cmdHistory.length - 1);
      setHistIdx(next);
      setInput(cmdHistory[next]);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      if (histIdx <= 0) {
        setHistIdx(-1);
        setInput("");
      } else {
        const next = histIdx - 1;
        setHistIdx(next);
        setInput(cmdHistory[next]);
      }
    }
  };

  const outerClass = popout
    ? "eumbra-console-surface flex h-screen w-screen flex-col overflow-hidden font-mono text-[11px] text-ink"
    : "studio-console-docked flex shrink-0 flex-col overflow-hidden rounded-[var(--radius-lg)] bg-well font-mono text-[11px] ring-1 ring-inset ring-hairline";

  const outerStyle: React.CSSProperties | undefined = popout ? undefined : { height };

  return (
    <div
      data-testid="console"
      data-popout={popout ? "true" : "false"}
      ref={rootRef}
      onKeyDown={handleZoomKeys}
      style={outerStyle}
      className={outerClass}
    >
      <div
        className={`flex items-center justify-between border-b px-2.5 text-[10px] text-ink-2 select-none ${
          popout ? "eumbra-console-header py-1" : "h-7 shrink-0 border-hairline bg-panel font-sans"
        }`}
      >
        <span
          className={`flex items-center gap-1.5 ${
            popout ? "font-medium" : "font-semibold uppercase tracking-[0.08em]"
          }`}
        >
          <Terminal className={popout ? "h-3 w-3 text-copper" : "h-3.5 w-3.5 text-copper"} />
          {popout ? "Command console" : "Console"}
        </span>

        <div className="flex items-center gap-1">
          <button
            type="button"
            data-testid="console-clear-btn"
            onClick={onClear}
            className="flex h-5 items-center gap-1 rounded-[var(--radius-sm)] px-1 hover:bg-raised hover:text-ink"
            title="Clear console log"
          >
            <Trash2 className="h-3 w-3" />
            {popout && <span>Clear</span>}
          </button>

          {!popout && onDetach && (
            <button
              type="button"
              data-testid="console-detach-btn"
              onClick={onDetach}
              className="flex h-5 w-5 items-center justify-center rounded-[var(--radius-sm)] hover:bg-raised hover:text-ink"
              title="Detach console"
              aria-label="Detach console"
            >
              <ExternalLink className="h-3.5 w-3.5" />
            </button>
          )}

          {popout && onDock && (
            <button
              type="button"
              data-testid="console-dock-btn"
              onClick={onDock}
              className="flex items-center gap-1 rounded border border-line bg-raised px-1.5 py-0.5 text-ink hover:border-copper hover:bg-lift"
              title="Dock console back into the main Eumbra window"
            >
              <PanelBottom className="h-3 w-3 text-copper-hi" />
              <span>Dock</span>
            </button>
          )}

          {!popout && onCollapse && (
            <button
              type="button"
              onClick={onCollapse}
              className="flex h-5 w-5 items-center justify-center rounded-[var(--radius-sm)] hover:bg-raised hover:text-ink"
              title="Collapse console"
            >
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div
        ref={scrollRef}
        style={{ contain: "layout paint", fontSize, lineHeight: `${consoleLineHeight(fontSize)}px` }}
        className="flex-1 overflow-y-auto px-2.5 py-1 space-y-0.5"
      >
        {logs.map((entry) => {
          const cls =
            entry.kind === "cmd"
              ? "text-copper-hi"
              : entry.kind === "ok"
                ? "text-ok"
                : entry.kind === "warn"
                  ? "text-warn"
                  : entry.kind === "err"
                    ? "text-danger"
                    : "text-ink";
          return (
            <div key={entry.id} className={`whitespace-pre-wrap ${cls}`}>
              {entry.text}
            </div>
          );
        })}
      </div>

      <form
        onSubmit={handleSubmit}
        className={`flex items-center border-t px-2.5 ${
          popout ? "eumbra-console-input" : "border-hairline bg-canvas"
        }`}
      >
        <span className="mr-2 font-medium text-copper select-none" style={{ fontSize }}>
          Eumbra &gt;
        </span>
        <input
          ref={inputRef}
          data-testid="console-input"
          data-console-input="true"
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          placeholder="fetch 6PYU | select ligand | save lig.pdb, sele | preset ligand | pwd | Tab to autocomplete"
          style={{ fontSize }}
          className="flex-1 bg-transparent py-1.5 text-ink placeholder:text-ink-3 focus:outline-none"
        />
      </form>
    </div>
  );
}

export default memo(CommandConsole);
