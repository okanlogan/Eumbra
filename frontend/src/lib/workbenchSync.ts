import type { EditorSessionBrief, PlotTabKind, ResidueKey } from "../types/api";

export const WORKBENCH_SYNC_CHANNEL = "eumbra-fovea-sync";

export type WorkbenchSyncMessage =
  | { type: "request-plot-sessions" }
  | { type: "plot-sessions"; sid: string; sessions: EditorSessionBrief[] }
  | {
      type: "focus-residue";
      sid: string;
      residue: ResidueKey;
      info?: string;
    }
  | {
      type: "show-contact-pair";
      sid: string;
      resA: ResidueKey;
      resB: ResidueKey;
      atomPref: "CA" | "CB";
      distance?: number;
    }
  | {
      type: "active-session";
      sid: string;
      name: string;
      editable: boolean;
      version: number;
    }
  | {
      type: "open-plot";
      sid: string;
      tab: PlotTabKind;
      cutoff?: number;
    }
  | {
      type: "clear-all";
    };

export function postWorkbenchSync(msg: WorkbenchSyncMessage): void {
  if (typeof BroadcastChannel === "undefined") return;
  try {
    const ch = new BroadcastChannel(WORKBENCH_SYNC_CHANNEL);
    ch.postMessage(msg);
    ch.close();
  } catch {
    // Ignore sync errors if channel unavailable
  }
}

export function subscribeWorkbenchSync(
  handler: (msg: WorkbenchSyncMessage) => void
): () => void {
  if (typeof BroadcastChannel === "undefined") {
    return () => {};
  }
  const ch = new BroadcastChannel(WORKBENCH_SYNC_CHANNEL);
  const onMessage = (ev: MessageEvent) => {
    const data = ev.data as WorkbenchSyncMessage | null;
    if (data && typeof data === "object" && "type" in data) {
      handler(data);
    }
  };
  ch.addEventListener("message", onMessage);
  return () => {
    ch.removeEventListener("message", onMessage);
    ch.close();
  };
}
