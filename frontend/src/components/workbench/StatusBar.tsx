import { Crosshair, MousePointer2, Rotate3d, RotateCw, Ruler, Waypoints } from "lucide-react";
import type { MeasureKind } from "../../lib/measurements";
import type { EditorCounts, MouseMode } from "../../types/api";

interface StatusBarProps {
  mouseMode: MouseMode;
  onMouseModeChange: (mode: MouseMode) => void;
  showSeq: boolean;
  onToggleSeq: () => void;
  showConsole: boolean;
  onToggleConsole: () => void;
  /** VMD-style flick-to-spin inertia (synced with `spin_inertia` console command). */
  spinInertia?: boolean;
  onToggleSpinInertia?: () => void;
  counts: EditorCounts | null;
  selectedCount: number;
  measureCount: number;
  measureKind: MeasureKind;
  onMeasureKindChange: (kind: MeasureKind) => void;
  onOpenInteractions: () => void;
  onClearMeasurements: () => void;
}

export default function StatusBar({
  mouseMode,
  onMouseModeChange,
  showSeq,
  onToggleSeq,
  showConsole,
  onToggleConsole,
  spinInertia = false,
  onToggleSpinInertia,
  counts,
  selectedCount,
  measureCount,
  measureKind,
  onMeasureKindChange,
  onOpenInteractions,
  onClearMeasurements,
}: StatusBarProps) {
  const modeCls = (active: boolean) =>
    `flex items-center gap-1 border px-2 py-0.5 text-[11px] font-medium transition-colors ${
      active
        ? "border-[#c68b59] bg-[#8c5a32]/40 text-[#f2eae4]"
        : "border-[#362b24] bg-[#201a16] text-[#b0a195] hover:border-[#4a3b31] hover:text-[#f2eae4]"
    }`;

  return (
    <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-[#362b24] bg-[#120e0c] px-3 py-1 text-[11px] text-[#b0a195] select-none">
      <div className="flex items-center gap-3 font-mono text-[10px]">
        {counts ? (
          <span>
            Atoms: <strong className="text-[#f2eae4]">{counts.atoms}</strong> • Res:{" "}
            <strong className="text-[#f2eae4]">{counts.residues}</strong> • HOH:{" "}
            <strong className="text-sky-300">{counts.waters}</strong> • Lig:{" "}
            <strong className="text-amber-300">{counts.ligands}</strong>
          </span>
        ) : (
          <span>Ready</span>
        )}
        {selectedCount > 0 && (
          <span className="text-[#d9a06c]">• (sele): {selectedCount} res</span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => onMouseModeChange("rotate")}
          className={modeCls(mouseMode === "rotate")}
          title="3D Rotate / Zoom / Pan"
        >
          <Rotate3d className="h-3 w-3" />
          Rotate
        </button>
        <button
          type="button"
          onClick={() => onMouseModeChange("pick")}
          className={modeCls(mouseMode === "pick")}
          title="Click any atom to inspect coordinates & B-factor"
        >
          <MousePointer2 className="h-3 w-3" />
          Pick Atom
        </button>
        <div className={modeCls(mouseMode === "measure")}>
          <button
            type="button"
            onClick={() => onMouseModeChange("measure")}
            className="flex items-center gap-1"
            aria-pressed={mouseMode === "measure"}
            title={`Pick ${{ distance: 2, angle: 3, dihedral: 4 }[measureKind]} atoms in order. Esc cancels the current picks.`}
          >
            <Ruler className="h-3 w-3" />
            Measure
          </button>
          <select
            aria-label="Measurement type"
            value={measureKind}
            className="cursor-pointer border-l border-[#4a3b31] bg-transparent pl-1 [&>option]:bg-[#201a16]"
            onChange={(event) => {
              onMeasureKindChange(event.target.value as MeasureKind);
              onMouseModeChange("measure");
            }}
          >
            <option value="distance">Distance</option>
            <option value="angle">Angle</option>
            <option value="dihedral">Dihedral</option>
          </select>
        </div>
        <button
          type="button"
          onClick={onOpenInteractions}
          className={modeCls(false)}
          title="Inspect interactions and measurements"
        >
          <Waypoints className="h-3 w-3" />
          Interactions
        </button>
        {onToggleSpinInertia && (
          <button
            type="button"
            data-testid="spin-inertia-toggle"
            aria-pressed={spinInertia}
            onClick={onToggleSpinInertia}
            className={modeCls(spinInertia)}
            title={`Flick Spin (VMD-style inertia after a fast left-drag release): ${
              spinInertia ? "ON" : "OFF"
            } — same as console \`spin_inertia toggle\``}
          >
            <RotateCw className="h-3 w-3" />
            Flick Spin
          </button>
        )}
        {measureCount > 0 && (
          <button
            type="button"
            onClick={onClearMeasurements}
            className="border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] text-[#d9a06c] hover:text-[#f2eae4]"
            title="Clear measurements"
          >
            <Crosshair className="inline h-3 w-3 mr-0.5" />
            Clear ({measureCount})
          </button>
        )}

        <span className="mx-1 h-4 w-px bg-[#362b24]" />

        <button
          type="button"
          onClick={onToggleSeq}
          className={modeCls(showSeq)}
        >
          SEQ
        </button>
        <button
          type="button"
          onClick={onToggleConsole}
          className={modeCls(showConsole)}
        >
          Console
        </button>
      </div>
    </footer>
  );
}
