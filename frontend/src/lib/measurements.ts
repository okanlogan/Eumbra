import type { AtomRef } from "../types/api";

export type MeasureKind = "distance" | "angle" | "dihedral";

export interface MeasurePoint {
  x: number;
  y: number;
  z: number;
  label: string;
  atom?: AtomRef;
}

export type PickedMeasurePoint = MeasurePoint & { atom: AtomRef };

/** Original distance-only .eumbra records omit kind, visibility and atom identifiers. */
export interface DistanceMeasurement {
  name?: string;
  kind?: MeasureKind;
  a: MeasurePoint;
  b: MeasurePoint;
  c?: MeasurePoint;
  d?: MeasurePoint;
  distance: number;
  value?: number;
  visible?: boolean;
  objectIds?: string[];
}

export function measurementLabel(m: DistanceMeasurement): string {
  const prefix = m.name ? `${m.name}: ` : "";
  if (m.kind === "angle" || m.kind === "dihedral") {
    const sign = m.kind === "dihedral" && (m.value ?? 0) > 0 ? "+" : "";
    return `${prefix}${sign}${m.value?.toFixed(2) ?? "—"}°`;
  }
  return `${prefix}${m.distance.toFixed(2)} Å`;
}

export function measurementObjectIds(m: DistanceMeasurement): string[] {
  if (m.objectIds?.length) return m.objectIds;
  const ids = [m.a, m.b, m.c, m.d].map((p) => p?.atom?.sid);
  return [...new Set(ids.filter((id): id is string => !!id))];
}

// An undo can change only measurements, leaving the structure revision intact.
export function applyMeasurementSnapshot(
  values: DistanceMeasurement[], cancelMeasurement: () => void, restore: (values: DistanceMeasurement[]) => void
) {
  cancelMeasurement();
  restore(values);
}
