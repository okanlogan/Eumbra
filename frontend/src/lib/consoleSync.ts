/**
 * Cross-window Command Console synchronization over BroadcastChannel("eumbra-console-sync").
 *
 * Pop-out -> Main:
 *   - console:ready   (pop-out mounted and requests initial snapshot)
 *   - console:exec    (execute command string in the main Workbench)
 *   - console:clear   (clear console log in both windows)
 *   - console:dock    (re-dock console into main Workbench and close pop-out)
 *   - console:closed  (pop-out window closed via OS titlebar / unload)
 *
 * Main -> Pop-out:
 *   - console:state   (full snapshot: logs, commandHistory, object/selection/alias autocomplete context)
 *   - console:log     (incremental log entry append)
 *   - console:close   (main Workbench closing or docking; pop-out must close)
 */

export const CONSOLE_SYNC_CHANNEL = "eumbra-console-sync";
export const CONSOLE_LOG_LIMIT = 200;

export interface ConsoleEntry {
  id: number;
  kind: "cmd" | "info" | "ok" | "warn" | "err";
  text: string;
}

export type PopoutToMainConsoleMessage =
  | { type: "console:ready" }
  | { type: "console:exec"; command: string; commandHistory?: string[] }
  | { type: "console:clear" }
  | { type: "console:dock" }
  | { type: "console:closed" };

export type MainToPopoutConsoleMessage =
  | {
      type: "console:state";
      logs: ConsoleEntry[];
      commandHistory: string[];
      objectNames: string[];
      selectionNames: string[];
      aliasNames: string[];
    }
  | {
      type: "console:log";
      entry: ConsoleEntry;
    }
  | {
      type: "console:close";
    };

export type ConsoleSyncMessage = PopoutToMainConsoleMessage | MainToPopoutConsoleMessage;

export interface ConsoleMirrorState {
  logs: ConsoleEntry[];
  commandHistory: string[];
  objectNames: string[];
  selectionNames: string[];
  aliasNames: string[];
  shouldClose: boolean;
}

const VALID_LOG_KINDS = new Set<ConsoleEntry["kind"]>(["cmd", "info", "ok", "warn", "err"]);

function isConsoleEntry(raw: unknown): raw is ConsoleEntry {
  if (!raw || typeof raw !== "object") return false;
  const obj = raw as Record<string, unknown>;
  return (
    typeof obj.id === "number" &&
    Number.isFinite(obj.id) &&
    typeof obj.kind === "string" &&
    VALID_LOG_KINDS.has(obj.kind as ConsoleEntry["kind"]) &&
    typeof obj.text === "string"
  );
}

function isStringArray(raw: unknown): raw is string[] {
  return Array.isArray(raw) && raw.every((item) => typeof item === "string");
}

export function isConsoleSyncMessage(raw: unknown): raw is ConsoleSyncMessage {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return false;
  const msg = raw as Record<string, unknown>;
  switch (msg.type) {
    case "console:ready":
    case "console:clear":
    case "console:dock":
    case "console:closed":
    case "console:close":
      return true;
    case "console:exec":
      return (
        typeof msg.command === "string" &&
        (msg.commandHistory === undefined || isStringArray(msg.commandHistory))
      );
    case "console:log":
      return isConsoleEntry(msg.entry);
    case "console:state":
      return (
        Array.isArray(msg.logs) &&
        msg.logs.every(isConsoleEntry) &&
        isStringArray(msg.commandHistory) &&
        isStringArray(msg.objectNames) &&
        isStringArray(msg.selectionNames) &&
        isStringArray(msg.aliasNames)
      );
    default:
      return false;
  }
}

export function appendConsoleLogEntry(
  logs: ReadonlyArray<ConsoleEntry>,
  entry: ConsoleEntry,
  limit = CONSOLE_LOG_LIMIT
): ConsoleEntry[] {
  if (logs.some((item) => item.id === entry.id)) {
    return [...logs];
  }
  const next = [...logs, entry];
  return next.length > limit ? next.slice(next.length - limit) : next;
}

export function createInitialConsoleMirrorState(): ConsoleMirrorState {
  return {
    logs: [],
    commandHistory: [],
    objectNames: [],
    selectionNames: [],
    aliasNames: [],
    shouldClose: false,
  };
}

export function reduceConsoleMirrorState(
  state: ConsoleMirrorState,
  msg: ConsoleSyncMessage
): ConsoleMirrorState {
  switch (msg.type) {
    case "console:state":
      return {
        ...state,
        logs: msg.logs.slice(-CONSOLE_LOG_LIMIT),
        commandHistory: msg.commandHistory.slice(0, 50),
        objectNames: [...msg.objectNames],
        selectionNames: [...msg.selectionNames],
        aliasNames: [...msg.aliasNames],
      };
    case "console:log":
      return {
        ...state,
        logs: appendConsoleLogEntry(state.logs, msg.entry),
      };
    case "console:clear":
      return {
        ...state,
        logs: [],
      };
    case "console:close":
      return {
        ...state,
        shouldClose: true,
      };
    default:
      return state;
  }
}

export function postConsoleSync(msg: ConsoleSyncMessage): void {
  if (typeof BroadcastChannel === "undefined") return;
  try {
    const ch = new BroadcastChannel(CONSOLE_SYNC_CHANNEL);
    ch.postMessage(msg);
    ch.close();
  } catch {
    // Ignore sync errors when channel is unavailable
  }
}

export function subscribeConsoleSync(
  handler: (msg: ConsoleSyncMessage) => void
): () => void {
  if (typeof BroadcastChannel === "undefined") {
    return () => {};
  }
  let ch: BroadcastChannel;
  try {
    ch = new BroadcastChannel(CONSOLE_SYNC_CHANNEL);
  } catch {
    return () => {};
  }
  const onMessage = (ev: MessageEvent) => {
    if (isConsoleSyncMessage(ev.data)) {
      handler(ev.data);
    }
  };
  ch.addEventListener("message", onMessage);
  return () => {
    ch.removeEventListener("message", onMessage);
    ch.close();
  };
}
