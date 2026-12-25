/**
 * Console font zoom (Ctrl + wheel, Ctrl + +/-/0), like Windows Terminal / PowerShell.
 * Persisted in localStorage (`eumbra_console_font_size`) and kept in sync between the docked and
 * detached console windows through `storage` events (plus a BroadcastChannel fallback).
 */
import { useCallback, useEffect, useState } from "react";

export const CONSOLE_FONT_SIZE_KEY = "eumbra_console_font_size";
export const CONSOLE_FONT_MIN = 10;
export const CONSOLE_FONT_MAX = 22;
export const CONSOLE_FONT_DEFAULT = 11;
const CHANNEL_NAME = "eumbra-console-font";

/** Integer px clamped to 10-22; anything non-numeric gives the 11px default. */
export function clampConsoleFontSize(value: unknown): number {
  const n = typeof value === "number" ? value : typeof value === "string" && value.trim() !== "" ? Number(value) : NaN;
  if (!Number.isFinite(n)) return CONSOLE_FONT_DEFAULT;
  return Math.min(CONSOLE_FONT_MAX, Math.max(CONSOLE_FONT_MIN, Math.round(n)));
}

/** Log line height that keeps the shipped 11px / 16px rhythm and scales with the font. */
export function consoleLineHeight(fontSize: number): number {
  return Math.round(fontSize * (16 / 11));
}

function readStored(): number {
  try {
    return clampConsoleFontSize(localStorage.getItem(CONSOLE_FONT_SIZE_KEY));
  } catch {
    return CONSOLE_FONT_DEFAULT;
  }
}

export function useConsoleFontSize(): [number, (next: number) => void] {
  const [size, setSize] = useState<number>(readStored);

  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === CONSOLE_FONT_SIZE_KEY) setSize(clampConsoleFontSize(e.newValue));
    };
    window.addEventListener("storage", onStorage);
    let channel: BroadcastChannel | null = null;
    try {
      channel = new BroadcastChannel(CHANNEL_NAME);
      channel.onmessage = (e: MessageEvent) => setSize(clampConsoleFontSize((e.data as { size?: unknown })?.size));
    } catch {
      channel = null;
    }
    return () => {
      window.removeEventListener("storage", onStorage);
      channel?.close();
    };
  }, []);

  const update = useCallback((next: number) => {
    const v = clampConsoleFontSize(next);
    setSize(v);
    try {
      localStorage.setItem(CONSOLE_FONT_SIZE_KEY, String(v));
    } catch {
      // ignore storage errors
    }
    try {
      const ch = new BroadcastChannel(CHANNEL_NAME);
      ch.postMessage({ size: v });
      ch.close();
    } catch {
      // ignore
    }
  }, []);

  return [size, update];
}
