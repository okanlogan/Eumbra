import { useEffect, useRef, useState } from "react";
import { ChevronDown, PanelBottom, PictureInPicture2, Terminal, Trash2 } from "lucide-react";
import { completeConsoleInput } from "../../lib/autocomplete";
import { splitConsoleScriptLines } from "../../lib/commands";
import {
  computeDefaultFloatingRect,
  exceedsDragThreshold,
  moveFloatingRect,
  rectsEqual,
  resizeFloatingRect,
  type FloatingConsoleRect,
  type FloatingResizeDir,
} from "../../lib/consoleDock";

export interface ConsoleEntry {
  id: number;
  kind: "cmd" | "info" | "ok" | "warn" | "err";
  text: string;
}

interface CommandConsoleProps {
  height?: number | string;
  detached?: boolean;
  floatingRect?: FloatingConsoleRect;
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
  onDetach?: () => void;
  onDock?: () => void;
  onFloatingRectChange?: (rect: FloatingConsoleRect) => void;
  onInteractiveDragChange?: (active: boolean) => void;
}

const RESIZE_CURSORS: Record<FloatingResizeDir, string> = {
  e: "ew-resize",
  w: "ew-resize",
  s: "ns-resize",
  se: "nwse-resize",
  sw: "nesw-resize",
};

export default function CommandConsole({
  height = 150,
  detached = false,
  floatingRect,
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
  onFloatingRectChange,
  onInteractiveDragChange,
}: CommandConsoleProps) {
  const [input, setInput] = useState("");
  const [localHistory, setLocalHistory] = useState<string[]>([]);
  const cmdHistory = commandHistory ?? localHistory;
  const [histIdx, setHistIdx] = useState(-1);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const execQueueRef = useRef<Promise<void>>(Promise.resolve());

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs, detached]);

  const resolvedRect: FloatingConsoleRect =
    floatingRect ??
    computeDefaultFloatingRect(
      typeof window !== "undefined" ? window.innerWidth : 1280,
      typeof window !== "undefined" ? window.innerHeight : 800
    );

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

  // Cancels a floating drag that is still in progress (dock, detach toggle or unmount).
  const dragCleanupRef = useRef<(() => void) | null>(null);
  const onInteractiveDragChangeRef = useRef(onInteractiveDragChange);
  onInteractiveDragChangeRef.current = onInteractiveDragChange;
  const onFloatingRectChangeRef = useRef(onFloatingRectChange);
  onFloatingRectChangeRef.current = onFloatingRectChange;

  useEffect(() => () => dragCleanupRef.current?.(), [detached]);

  const beginFloatingDrag = (
    e: React.PointerEvent<HTMLDivElement>,
    cursor: string,
    compute: (origin: FloatingConsoleRect, dx: number, dy: number) => FloatingConsoleRect
  ) => {
    dragCleanupRef.current?.();
    const origin = { ...resolvedRect };
    const startX = e.clientX;
    const startY = e.clientY;
    let latest = origin;
    let rafId: number | null = null;
    let started = false;
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore if capture unsupported
    }

    let appliedWidth = origin.width;
    let appliedHeight = origin.height;
    const applyRectDom = (r: FloatingConsoleRect) => {
      const node = rootRef.current;
      if (!node) return;
      node.style.transform = `translate3d(${r.x}px, ${r.y}px, 0)`;
      if (r.width !== appliedWidth) {
        node.style.width = `${r.width}px`;
        appliedWidth = r.width;
      }
      if (r.height !== appliedHeight) {
        node.style.height = `${r.height}px`;
        appliedHeight = r.height;
      }
    };

    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - startX;
      const dy = ev.clientY - startY;
      if (!started) {
        // A plain click (or double-click to dock) must not re-render the page or persist anything.
        if (!exceedsDragThreshold(dx, dy)) return;
        started = true;
        document.body.style.userSelect = "none";
        document.body.style.cursor = cursor;
        onInteractiveDragChangeRef.current?.(true);
      }
      latest = compute(origin, dx, dy);
      if (rafId !== null) return;
      rafId = requestAnimationFrame(() => {
        rafId = null;
        applyRectDom(latest);
      });
    };

    // Escape aborts an active move/resize and snaps back to the starting rect.
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape") return;
      if (started) {
        ev.preventDefault();
        ev.stopPropagation();
      }
      finish(false);
    };

    const finish = (commit: boolean) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onEnd);
      window.removeEventListener("pointercancel", onEnd);
      window.removeEventListener("keydown", onKeyDown, true);
      dragCleanupRef.current = null;
      if (rafId !== null) cancelAnimationFrame(rafId);
      rafId = null;
      if (!started) return;
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      onInteractiveDragChangeRef.current?.(false);
      if (commit && !rectsEqual(latest, origin)) {
        applyRectDom(latest);
        onFloatingRectChangeRef.current?.(latest);
      } else if (!commit) {
        applyRectDom(origin);
      }
    };
    const onEnd = () => finish(true);

    dragCleanupRef.current = () => finish(false);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onEnd);
    window.addEventListener("pointercancel", onEnd);
    window.addEventListener("keydown", onKeyDown, true);
  };

  const startFloatingMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!detached || e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button")) return;
    e.preventDefault();
    beginFloatingDrag(e, "move", (origin, dx, dy) =>
      moveFloatingRect(origin, dx, dy, window.innerWidth, window.innerHeight)
    );
  };

  const startFloatingResize = (e: React.PointerEvent<HTMLDivElement>, dir: FloatingResizeDir) => {
    if (!detached || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    beginFloatingDrag(e, RESIZE_CURSORS[dir], (origin, dx, dy) =>
      resizeFloatingRect(origin, dir, dx, dy, window.innerWidth, window.innerHeight)
    );
  };

  const outerClass = detached
    ? "fixed z-40 flex flex-col overflow-hidden rounded-lg border border-[#c68b59]/55 bg-[#120e0c]/98 font-mono text-[11px] shadow-2xl"
    : "flex shrink-0 flex-col border-t border-[#362b24] bg-[#120e0c] font-mono text-[11px]";

  const outerStyle: React.CSSProperties = detached
    ? {
        left: 0,
        top: 0,
        transform: `translate3d(${resolvedRect.x}px, ${resolvedRect.y}px, 0)`,
        willChange: "transform",
        contain: "layout style paint",
        width: resolvedRect.width,
        height: resolvedRect.height,
      }
    : { height };

  return (
    <div
      ref={rootRef}
      data-testid="console"
      data-detached={detached ? "true" : "false"}
      style={outerStyle}
      className={outerClass}
    >
      <div
        onPointerDown={startFloatingMove}
        onDoubleClick={(e) => {
          if (!detached) return;
          const target = e.target as HTMLElement | null;
          if (target?.closest("button")) return;
          onDock?.();
        }}
        title={detached ? "Drag to move • Double-click header to dock back" : undefined}
        className={`flex items-center justify-between border-b border-[#362b24] bg-[#161210] px-2.5 py-1 text-[10px] text-[#b0a195] ${
          detached ? "cursor-move select-none" : ""
        }`}
      >
        <span className="flex items-center gap-1.5 font-semibold uppercase tracking-wider">
          <Terminal className="h-3 w-3 text-[#c68b59]" />
          Command Console
          {detached && (
            <span className="rounded bg-[#2b231e] px-1.5 py-0.5 text-[9px] font-medium text-[#d9a06c]">
              Floating
            </span>
          )}
        </span>
        <div className="flex items-center gap-2">
          <button type="button" onClick={onClear} className="hover:text-[#f2eae4]" title="Clear log">
            <Trash2 className="h-3 w-3" />
          </button>
          {!detached && onDetach && (
            <button
              type="button"
              data-testid="console-detach-btn"
              onClick={() => {
                onDetach();
                requestAnimationFrame(() => inputRef.current?.focus());
              }}
              className="hover:text-[#f2eae4]"
              title="Detach console into floating window"
            >
              <PictureInPicture2 className="h-3.5 w-3.5" />
            </button>
          )}
          {detached && onDock && (
            <button
              type="button"
              data-testid="console-dock-btn"
              onClick={() => {
                onDock();
                requestAnimationFrame(() => inputRef.current?.focus());
              }}
              className="hover:text-[#f2eae4]"
              title="Dock console back to bottom (or double-click header)"
            >
              <PanelBottom className="h-3.5 w-3.5" />
            </button>
          )}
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

      <div
        ref={scrollRef}
        style={{ contain: "layout paint" }}
        // When floating, the right/left 6px strips are resize handles: inset the scroller so its
        // scrollbar stays fully grabbable instead of sitting under the east handle.
        className={`flex-1 overflow-y-auto px-2.5 py-1 space-y-0.5 ${detached ? "mx-1.5" : ""}`}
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

      {detached && (
        <>
          <div
            onPointerDown={(e) => startFloatingResize(e, "w")}
            className="absolute inset-y-6 left-0 w-1.5 cursor-ew-resize"
            title="Resize left edge"
          />
          <div
            onPointerDown={(e) => startFloatingResize(e, "e")}
            className="absolute inset-y-6 right-0 w-1.5 cursor-ew-resize"
            title="Resize right edge"
          />
          <div
            onPointerDown={(e) => startFloatingResize(e, "s")}
            className="absolute inset-x-3 bottom-0 h-1.5 cursor-ns-resize"
            title="Resize bottom edge"
          />
          <div
            onPointerDown={(e) => startFloatingResize(e, "sw")}
            className="absolute bottom-0 left-0 h-3 w-3 cursor-nesw-resize"
            title="Resize corner"
          />
          <div
            onPointerDown={(e) => startFloatingResize(e, "se")}
            className="absolute bottom-0 right-0 flex h-3.5 w-3.5 cursor-nwse-resize items-end justify-end p-0.5 text-[#7c6d62] hover:text-[#c68b59]"
            title="Drag to resize"
          >
            <svg viewBox="0 0 10 10" className="h-2.5 w-2.5" aria-hidden="true">
              <path d="M9 1L1 9M9 5L5 9" stroke="currentColor" strokeWidth="1.25" />
            </svg>
          </div>
        </>
      )}
    </div>
  );
}
