import { memo } from "react";
import type { MeasureKind } from "../../lib/measurements";
import { secondaryStructureMethodLabel, secondaryStructureMethodNote, secondaryStructureNeedsAttention } from "../../lib/secondaryStructure";
import type { EditorCounts, MouseMode, SecondaryStructureMethod } from "../../types/api";

interface StatusBarProps {
  mouseMode: MouseMode;
  measureKind: MeasureKind;
  objectName?: string;
  counts: EditorCounts | null;
  selectedCount: number;
  measureCount: number;
  spinInertia?: boolean;
  ssMethod?: SecondaryStructureMethod;
}

const MODE_LABEL: Record<string, string> = {
  rotate: "Rotate",
  pick: "Pick",
  measure: "Measure",
};

function Stat({ label, value, tone }: { label: string; value: number | string; tone?: string }) {
  return (
    <span className="flex items-baseline gap-1">
      <span className="text-ink-3">{label}</span>
      <span className={`readout ${tone ?? "text-ink-2"}`}>{value}</span>
    </span>
  );
}

/** Thin read-only studio status line. Mouse modes live in the viewport ModePalette. */
function StatusBar({ mouseMode, measureKind, objectName, counts, selectedCount, measureCount, spinInertia, ssMethod }: StatusBarProps) {
  const mode = MODE_LABEL[mouseMode] ?? mouseMode;
  return (
    <footer
      data-testid="status-line"
      className="flex h-[22px] shrink-0 items-center gap-4 overflow-hidden whitespace-nowrap border-t border-hairline bg-well px-3 text-[10px] select-none"
    >
      <span className="flex items-center gap-1.5 text-ink-2">
        <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-copper" />
        {mode}
        {mouseMode === "measure" && <span className="text-ink-3">· {measureKind}</span>}
        {spinInertia && <span className="text-ink-3">· flick spin</span>}
      </span>
      {objectName && <span className="max-w-[220px] truncate font-medium text-ink-2">{objectName}</span>}
      {ssMethod && ssMethod.status !== "not_applicable" && (
        <span
          className={`truncate ${secondaryStructureNeedsAttention(ssMethod) ? "text-warn" : "text-ink-2"}`}
          title={secondaryStructureMethodNote(ssMethod)}
        >
          {secondaryStructureMethodLabel(ssMethod)}
        </span>
      )}
      {counts ? (
        <span className="flex items-center gap-3">
          <Stat label="Atoms" value={counts.atoms} tone="text-ink" />
          <Stat label="Res" value={counts.residues} tone="text-ink" />
          <Stat label="HOH" value={counts.waters} tone="text-info" />
          <Stat label="Lig" value={counts.ligands} tone="text-warn" />
        </span>
      ) : (
        <span className="text-ink-3">Ready</span>
      )}
      {selectedCount > 0 && <Stat label="(sele)" value={`${selectedCount} res`} tone="text-copper-hi" />}
      {measureCount > 0 && <Stat label="Measurements" value={measureCount} />}
    </footer>
  );
}

export default memo(StatusBar);
