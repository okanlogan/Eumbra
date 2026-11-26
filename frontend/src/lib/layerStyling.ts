/**
 * Pure non-destructive representation styling helpers for Workbench objects.
 *
 * Coloring a chain or selection scopes/adds style layers on the parent object
 * without mutating existing layers with `and not (...)` exclusions or cutting
 * atoms out of the parent molecule.
 */
import type { ColorMethod, RepMethod, WorkbenchObject, WorkbenchRepLayer } from "../types/api";

export function applyNonDestructiveColor(
  obj: WorkbenchObject,
  colorMethod: ColorMethod,
  solidColor: string | undefined,
  expr: string,
  idFactory: () => string
): WorkbenchObject {
  const cleanExpr = expr.trim();
  const normExpr = cleanExpr.toLowerCase();
  const nextSolid = solidColor || obj.baseColor;

  if (!normExpr || normExpr === "all") {
    const polyLayers = obj.layers.filter((l) => {
      const s = l.selection.trim().toLowerCase();
      return s !== "hetatm" && s !== "water";
    });
    const updateAll = polyLayers.length === 0;
    const nextBase = colorMethod === "solid" && solidColor ? solidColor : obj.baseColor;
    return {
      ...obj,
      baseColor: nextBase,
      layers: obj.layers.map((l) => {
        const s = l.selection.trim().toLowerCase();
        if (!updateAll && (s === "hetatm" || s === "water")) return l;
        return { ...l, colorMethod, solidColor: nextSolid };
      }),
    };
  }

  const polyLayer =
    obj.layers.find((l) => {
      const s = l.selection.trim().toLowerCase();
      return l.visible && s !== "hetatm" && s !== "water";
    }) ||
    obj.layers.find((l) => {
      const s = l.selection.trim().toLowerCase();
      return s !== "hetatm" && s !== "water";
    });
  const primaryMethod: RepMethod = polyLayer?.method || obj.layers[0]?.method || "cartoon";

  let hasPrimaryMatch = false;
  const updatedLayers: WorkbenchRepLayer[] = obj.layers.map((l) => {
    if (l.selection.trim().toLowerCase() !== normExpr) {
      return l;
    }
    if (l.method === primaryMethod) {
      hasPrimaryMatch = true;
    }
    return {
      ...l,
      colorMethod,
      solidColor: nextSolid,
      visible: true,
    };
  });

  if (hasPrimaryMatch) {
    return {
      ...obj,
      layers: updatedLayers,
    };
  }

  return {
    ...obj,
    layers: [
      ...updatedLayers,
      {
        id: idFactory(),
        selection: cleanExpr,
        method: primaryMethod,
        colorMethod,
        solidColor: nextSolid,
        opacity: polyLayer?.opacity ?? 1,
        visible: true,
      },
    ],
  };
}
