import type { WorkbenchObject, WorkbenchRepLayer } from "../types/api";

// GLModel merges a style into each selected atom with Object.assign. A symbol
// survives that merge without becoming a 3Dmol option or a serialized field.
export const layerOwner = Symbol("workbenchLayer");

/**
 * 3Dmol.js treats `opacity: 0` inconsistently (often falsy -> opaque) on atom styles
 * (stick, sphere, line, cartoon). Pairing `hidden: opacity <= 0` hides 0% cleanly while
 * keeping the atom's style object and `layerOwner` symbol intact for later updates.
 */
export function atomOpacityStyle(opacity: number): { opacity: number; hidden: boolean } {
  const clamped = Number.isFinite(opacity) ? Math.max(0, Math.min(1, opacity)) : 1;
  return { opacity: clamped, hidden: clamped <= 0 };
}

export function patchAtomStyle(
  model: { setStyle: (selection: object, style: object, add: boolean) => void },
  id: string,
  keys: readonly string[],
  patch: object
) {
  for (const key of keys) {
    // Later layers can override just one component of a ball-and-stick layer.
    // Test final ownership rather than evaluating "within" or "byres" again.
    const predicate = (atom: { style?: Record<string, { [layerOwner]?: string }> }) =>
      atom.style?.[key]?.[layerOwner] === id;
    model.setStyle({ predicate }, { [key]: patch }, true);
  }
}

type Change = { obj: WorkbenchObject; layer: WorkbenchRepLayer };

/** null means structural change: use the full model/layer reconciliation. */
export function styleChanges(previous: WorkbenchObject[], next: WorkbenchObject[]): Change[] | null {
  if (previous.length !== next.length) return null;
  const changes: Change[] = [];
  for (let i = 0; i < next.length; i++) {
    const obj = next[i], old = previous[i];
    if (obj === old) continue;
    if (obj.session !== old.session || obj.version !== old.version || obj.visible !== old.visible ||
        obj.paletteIndex !== old.paletteIndex || obj.derivedFrom !== old.derivedFrom ||
        obj.customLabels !== old.customLabels || obj.labelMode !== old.labelMode ||
        obj.layers.length !== old.layers.length) return null;
    const start = changes.length;
    for (let j = 0; j < obj.layers.length; j++) {
      const layer = obj.layers[j], prior = old.layers[j];
      if (layer.id !== prior.id || layer.selection !== prior.selection || layer.method !== prior.method ||
          layer.visible !== prior.visible || layer.colorMethod !== prior.colorMethod) return null;
      if (layer.opacity !== prior.opacity || layer.solidColor !== prior.solidColor) changes.push({ obj, layer });
    }
    if (obj.baseColor !== old.baseColor && (start === changes.length ||
        obj.layers.some(l => !l.solidColor && (l.colorMethod === "solid" || l.colorMethod === "element")))) return null;
  }
  return changes;
}
