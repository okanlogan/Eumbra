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

export type { ConsoleEntry };

interface CommandConsoleProps {
  height?: number | string;
  /** True when rendered standalone inside the native / browser `/?popout=console` window. */
  popout?: boolean;
  onTop?: boolean;
  onToggleOnTop?: () => void;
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
  onTop = false,
  onToggleOnTop,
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
    ? "eumbra-console-surface flex h-screen w-screen flex-col overflow-hidden font-mono text-[11px] text-[#f2eae4]"
    : "flex shrink-0 flex-col border-t border-[#362b24] bg-[#120e0c] font-mono text-[11px]";

  const outerStyle: React.CSSProperties | undefined = popout ? undefined : { height };

  return (
    <div
      data-testid="console"
      data-popout={popout ? "true" : "false"}
      style={outerStyle}
      className={outerClass}
    >
      <div
        className={`flex items-center justify-between border-b px-2.5 py-1 text-[10px] text-[#b0a195] select-none ${
          popout ? "eumbra-console-header" : "border-[#362b24] bg-[#161210]"
        }`}
      >
        <span className="flex items-center gap-1.5 font-semibold uppercase tracking-wider">
          <Terminal className="h-3 w-3 text-[#c68b59]" />
          {popout ? "Eumbra — Command Console" : "Command Console"}
          {popout && (
            <span className="rounded bg-[#2b231e] px-1.5 py-0.5 text-[9px] font-medium text-[#d9a06c]">
              Pop-Out
            </span>
          )}
        </span>

        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="console-clear-btn"
            onClick={onClear}
            className="flex items-center gap-1 hover:text-[#f2eae4]"
            title="Clear console log"
          >
            <Trash2 className="h-3 w-3" />
            {popout && <span>Clear</span>}
          </button>

          {popout && onToggleOnTop && (
            <button
              type="button"
              data-testid="console-pin-on-top-btn"
              aria-pressed={onTop}
              onClick={onToggleOnTop}
              title="Always on Top"
              aria-label="Always on Top"
              className={`flex h-5 w-6 items-center justify-center rounded border text-[11px] leading-none transition-colors ${
                onTop
                  ? "border-[#c68b59] bg-[#8c5a32]/45 opacity-100"
                  : "border-transparent bg-transparent opacity-50 grayscale hover:border-[#c68b59]/60 hover:opacity-90 hover:grayscale-0"
              }`}
            >
              <span aria-hidden="true">📌</span>
            </button>
          )}

          {!popout && onDetach && (
            <button
              type="button"
              data-testid="console-detach-btn"
              onClick={onDetach}
              className="flex items-center gap-1 hover:text-[#f2eae4]"
              title="Pop out console into a separate OS window"
            >
              <ExternalLink className="h-3.5 w-3.5" />
            </button>
          )}

          {popout && onDock && (
            <button
              type="button"
              data-testid="console-dock-btn"
              onClick={onDock}
              className="flex items-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
              title="Dock console back into the main Eumbra window"
            >
              <PanelBottom className="h-3 w-3 text-[#d9a06c]" />
              <span>Dock</span>
            </button>
          )}

          {!popout && onCollapse && (
            <button
              type="button"
              onClick={onCollapse}
              className="hover:text-[#f2eae4]"
              title="Collapse console"
            >
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div
        ref={scrollRef}
        style={{ contain: "layout paint" }}
        className="flex-1 overflow-y-auto px-2.5 py-1 space-y-0.5"
      >
        {logs.map((entry) => {
          const cls =
            entry.kind === "cmd"
              ? "text-[#d9a06c]"
              : entry.kind === "ok"
                ? "text-emerald-300"
                : entry.kind === "warn"
                  ? "text-amber-300"
                  : entry.kind === "err"
                    ? "text-[#e06c58]"
                    : "text-[#f2eae4]";
          return (
            <div key={entry.id} className={`whitespace-pre-wrap leading-4 ${cls}`}>
              {entry.text}
            </div>
          );
        })}
      </div>

      <form
        onSubmit={handleSubmit}
        className={`flex items-center border-t px-2.5 ${
          popout ? "eumbra-console-input" : "border-[#362b24] bg-[#0e0b0a]"
        }`}
      >
        <span className="mr-2 font-bold text-[#c68b59] select-none">Eumbra &gt;</span>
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
          className="flex-1 bg-transparent py-1.5 text-[11px] text-[#f2eae4] placeholder:text-[#7c6d62] focus:outline-none"
        />
      </form>
    </div>
  );
}

export default memo(CommandConsole);
