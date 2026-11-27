import { useEffect, useRef, useState } from "react";
import { ChevronDown, Terminal, Trash2 } from "lucide-react";
import { completeConsoleInput } from "../../lib/autocomplete";
import { splitConsoleScriptLines } from "../../lib/commands";

export interface ConsoleEntry {
  id: number;
  kind: "cmd" | "info" | "ok" | "warn" | "err";
  text: string;
}

interface CommandConsoleProps {
  height?: number;
  logs: ConsoleEntry[];
  objectNames: string[];
  selectionNames: string[];
  aliasNames?: string[];
  commandHistory?: string[];
  onCommandHistoryChange?: (items: string[]) => void;
  onHint: (text: string) => void;
  onExecute: (cmdLine: string) => void | Promise<void>;
  onClear: () => void;
  onCollapse: () => void;
}

export default function CommandConsole({
  height = 150,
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

  const pushHistory = (entries: string[]) => {
    if (entries.length === 0) return;
    const nextHist = [...[...entries].reverse(), ...cmdHistory].slice(0, 50);
    if (onCommandHistoryChange) {
      onCommandHistoryChange(nextHist);
    } else {
      setLocalHistory(nextHist);
    }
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

  return (
    <div
      data-testid="console"
      style={{ height }}
      className="flex shrink-0 flex-col border-t border-[#362b24] bg-[#120e0c] font-mono text-[11px]"
    >
      <div className="flex items-center justify-between border-b border-[#362b24] bg-[#161210] px-2.5 py-1 text-[10px] text-[#b0a195]">
        <span className="flex items-center gap-1.5 font-semibold uppercase tracking-wider">
          <Terminal className="h-3 w-3 text-[#c68b59]" />
          Command Console
        </span>
        <div className="flex items-center gap-2">
          <button type="button" onClick={onClear} className="hover:text-[#f2eae4]" title="Clear log">
            <Trash2 className="h-3 w-3" />
          </button>
          <button
            type="button"
            onClick={onCollapse}
            className="hover:text-[#f2eae4]"
            title="Collapse console"
          >
            <ChevronDown className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto px-2.5 py-1 space-y-0.5">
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

      <form onSubmit={handleSubmit} className="flex items-center border-t border-[#362b24] bg-[#0e0b0a] px-2.5">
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
          placeholder="fetch 4L0P | preset secstruct | rms_chains | multi-line paste | Tab to autocomplete"
          className="flex-1 bg-transparent py-1 text-[11px] text-[#f2eae4] placeholder:text-[#7c6d62] focus:outline-none"
        />
      </form>
    </div>
  );
}
