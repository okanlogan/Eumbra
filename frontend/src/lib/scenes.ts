/** Pure helpers for prototype-safe named scene storage and object restoration. */

import type { NamedScene, NamedSceneObjectState, WorkbenchObject } from "../types/api";

const FORBIDDEN_KEYS = new Set(["__proto__", "prototype"]);

export function hasOwnKey(obj: Record<string, unknown> | undefined | null, key: string): boolean {
  return Boolean(obj) && Object.prototype.hasOwnProperty.call(obj, key);
}

export function isValidSceneName(name: string): boolean {
  if (!name || name.length > 120 || FORBIDDEN_KEYS.has(name)) return false;
  for (let i = 0; i < name.length; i += 1) {
    if (name.charCodeAt(i) < 32) return false;
  }
  return true;
}

export function getScene(scenes: Record<string, NamedScene>, name: string): NamedScene | undefined {
  return hasOwnKey(scenes, name) ? scenes[name] : undefined;
}

export function setScene(
  scenes: Record<string, NamedScene>,
  name: string,
  entry: NamedScene
): Record<string, NamedScene> {
  const next: Record<string, NamedScene> = {};
  for (const [k, v] of Object.entries(scenes)) {
    Object.defineProperty(next, k, { value: v, enumerable: true, configurable: true, writable: true });
  }
  Object.defineProperty(next, name, { value: entry, enumerable: true, configurable: true, writable: true });
  return next;
}

export function removeScene(
  scenes: Record<string, NamedScene>,
  name: string
): Record<string, NamedScene> {
  const next: Record<string, NamedScene> = {};
  for (const [k, v] of Object.entries(scenes)) {
    if (k === name) continue;
    Object.defineProperty(next, k, { value: v, enumerable: true, configurable: true, writable: true });
  }
  return next;
}

export interface SceneRestoreResult {
  objects: WorkbenchObject[];
  /** New session_id for the scene's active_session_id (if matched). */
  resolvedActiveSid?: string;
  /** Number of extra/copy objects not in the saved scene that were hidden. */
  hiddenExtra: number;
  /** Names (or session IDs) of saved scene objects missing from the workspace. */
  missing: string[];
}

/**
 * Apply a saved scene's object visibility/layers to the live workspace without mutating atom data.
 * Matches by exact session_id first, then falls back to unique case-insensitive object name for
 * reloaded files. Extra objects (e.g. newly opened or chain copies) are hidden rather than deleted.
 */
export function applySceneToObjects(
  currentObjects: WorkbenchObject[],
  sceneObjects: Record<string, NamedSceneObjectState>,
  savedActiveSid?: string
): SceneRestoreResult {
  const liveBySid = new Map(currentObjects.map((o) => [o.session.session_id, o]));
  const matchedSavedByLiveSid = new Map<string, NamedSceneObjectState>();
  const claimedSavedSids = new Set<string>();
  const sidRemap = new Map<string, string>();

  // Pass 1: exact session_id match.
  for (const [savedSid, state] of Object.entries(sceneObjects)) {
    if (liveBySid.has(savedSid)) {
      matchedSavedByLiveSid.set(savedSid, state);
      claimedSavedSids.add(savedSid);
      sidRemap.set(savedSid, savedSid);
    }
  }

  // Pass 2: fallback by unique case-insensitive name for reloaded objects with a new session_id.
  const unmatchedLiveByName = new Map<string, WorkbenchObject[]>();
  for (const o of currentObjects) {
    if (matchedSavedByLiveSid.has(o.session.session_id)) continue;
    const key = o.session.name.trim().toLowerCase();
    if (!key) continue;
    const bucket = unmatchedLiveByName.get(key) || [];
    bucket.push(o);
    unmatchedLiveByName.set(key, bucket);
  }
  const missing: string[] = [];
  for (const [savedSid, state] of Object.entries(sceneObjects)) {
    if (claimedSavedSids.has(savedSid)) continue;
    const key = (state.name || "").trim().toLowerCase();
    const candidates = key ? unmatchedLiveByName.get(key) : undefined;
    if (candidates && candidates.length === 1) {
      const live = candidates[0];
      matchedSavedByLiveSid.set(live.session.session_id, state);
      claimedSavedSids.add(savedSid);
      sidRemap.set(savedSid, live.session.session_id);
      unmatchedLiveByName.delete(key);
    } else {
      missing.push(state.name || savedSid);
    }
  }

  let hiddenExtra = 0;
  const objects = currentObjects.map((o) => {
    const saved = matchedSavedByLiveSid.get(o.session.session_id);
    if (!saved) {
      if (o.visible) hiddenExtra += 1;
      return o.visible ? { ...o, visible: false } : o;
    }
    return {
      ...o,
      visible: saved.visible,
      layers: saved.layers.length > 0 ? saved.layers.map((l) => ({ ...l })) : o.layers,
    };
  });

  const resolvedActiveSid = savedActiveSid ? sidRemap.get(savedActiveSid) : undefined;
  return { objects, resolvedActiveSid, hiddenExtra, missing };
}
