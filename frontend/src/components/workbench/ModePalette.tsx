import { memo, type ReactNode, type SyntheticEvent } from "react";
import { Crosshair, MousePointer2, Rotate3d, RotateCw, Ruler, Waypoints } from "lucide-react";
import type { MeasureKind } from "../../lib/measurements";
import type { MouseMode } from "../../types/api";
import { cx } from "../ui";

interface ModePaletteProps {
  mouseMode: MouseMode;
  onMouseModeChange: (mode: MouseMode) => void;
  measureKind: MeasureKind;
  onMeasureKindChange: (kind: MeasureKind) => void;
  onOpenInteractions: () => void;
  spinInertia?: boolean;
  onToggleSpinInertia?: () => void;
  measureCount: number;
  onClearMeasurements: () => void;
}

const MEASURE_KINDS: Array<{ value: MeasureKind; label: string; atoms: number }> = [
  { value: "distance", label: "Distance", atoms: 2 },
  { value: "angle", label: "Angle", atoms: 3 },
  { value: "dihedral", label: "Dihedral", atoms: 4 },
];

// The palette floats over the 3Dmol canvas: nothing that starts on it may reach viewer handlers
// (rotate, pick, context menu, wheel zoom).
const stop = (e: SyntheticEvent) => e.stopPropagation();

function Tool({
  label,
  hint,
  active,
  onClick,
  children,
  testId,
}: {
  label: string;
  hint: string;
  active: boolean;
  onClick: () => void;
  children: ReactNode;
  testId?: string;
}) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-label={label}
      aria-pressed={active}
      title={hint}
      onClick={onClick}
      className={cx(
        "group relative flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] transition-colors",
        active
          ? "studio-active bg-copper-wash text-copper-hi ring-1 ring-inset ring-copper-glow"
          : "text-ink-2 hover:bg-raised hover:text-ink",
      )}
    >
      {children}
    </button>
  );
}

/**
 * Blender-style floating tool palette, docked top-left inside the viewport. Fully opaque (no
 * backdrop blur over WebGL); kept clear of the bottom-left orientation gizmo by its max height.
 */
function ModePalette({
  mouseMode,
  onMouseModeChange,
  measureKind,
  onMeasureKindChange,
  onOpenInteractions,
  spinInertia = false,
  onToggleSpinInertia,
  measureCount,
  onClearMeasurements,
}: ModePaletteProps) {
  const atoms = MEASURE_KINDS.find((k) => k.value === measureKind)?.atoms ?? 2;
  return (
    <div
      data-testid="mode-palette"
      role="toolbar"
      aria-label="Mouse mode"
      aria-orientation="vertical"
      onPointerDown={stop}
      onPointerUp={stop}
      onMouseDown={stop}
      onMouseUp={stop}
      onClick={stop}
      onDoubleClick={stop}
      onWheel={stop}
      onContextMenu={(e) => {
        e.preventDefault();
        e.stopPropagation();
      }}
      className="absolute left-2.5 top-2.5 z-20 flex max-h-[calc(100%-130px)] min-h-0 select-none items-start gap-1.5"
    >
      <div className="flex flex-col items-center gap-0.5 overflow-y-auto rounded-[var(--radius-md)] bg-panel p-1 shadow-[var(--shadow-float)]">
        <Tool
          label="Rotate"
          hint="3D Rotate / Zoom / Pan"
          active={mouseMode === "rotate"}
          onClick={() => onMouseModeChange("rotate")}
        >
          <Rotate3d className="h-4 w-4" />
        </Tool>
        <Tool
          label="Pick Atom"
          hint="Click any atom to inspect coordinates & B-factor"
          active={mouseMode === "pick"}
          onClick={() => onMouseModeChange("pick")}
        >
          <MousePointer2 className="h-4 w-4" />
        </Tool>
        <Tool
          label="Measure"
          hint={`Measure: pick ${atoms} atoms in order. Esc cancels the current picks.`}
          active={mouseMode === "measure"}
          onClick={() => onMouseModeChange("measure")}
        >
          <Ruler className="h-4 w-4" />
        </Tool>
        <span aria-hidden className="my-0.5 h-px w-5 bg-hairline" />
        <Tool label="Interactions" hint="Inspect interactions and measurements" active={false} onClick={onOpenInteractions}>
          <Waypoints className="h-4 w-4" />
        </Tool>
        {onToggleSpinInertia && (
          <Tool
            testId="spin-inertia-toggle"
            label="Flick Spin"
            hint={`Flick Spin (VMD-style inertia after a fast left-drag release): ${
              spinInertia ? "ON" : "OFF"
            } — same as console \`spin_inertia toggle\``}
            active={spinInertia}
            onClick={onToggleSpinInertia}
          >
            <RotateCw className="h-4 w-4" />
          </Tool>
        )}
        {measureCount > 0 && (
          <>
            <span aria-hidden className="my-0.5 h-px w-5 bg-hairline" />
            <button
              type="button"
              onClick={onClearMeasurements}
              title={`Clear measurements (${measureCount})`}
              aria-label={`Clear measurements (${measureCount})`}
              className="relative flex h-8 w-8 items-center justify-center rounded-[var(--radius-sm)] text-copper-hi hover:bg-raised hover:text-ink"
            >
              <Crosshair className="h-4 w-4" />
              <span className="absolute -right-0.5 -top-0.5 min-w-[14px] rounded-full bg-copper px-1 text-center font-mono text-[9px] font-semibold leading-[14px] text-canvas">
                {measureCount}
              </span>
            </button>
          </>
        )}
      </div>

      {mouseMode === "measure" && (
        <div
          role="group"
          aria-label="Measurement type"
          className="mt-[72px] flex items-center gap-0.5 rounded-[var(--radius-md)] bg-panel p-1 shadow-[var(--shadow-float)]"
        >
          {MEASURE_KINDS.map((k) => {
            const active = k.value === measureKind;
            return (
              <button
                key={k.value}
                type="button"
                aria-pressed={active}
                title={`${k.label}: pick ${k.atoms} atoms`}
                onClick={() => {
                  onMeasureKindChange(k.value);
                  onMouseModeChange("measure");
                }}
                className={cx(
                  "h-6 rounded-[var(--radius-sm)] px-2 text-[11px] font-medium transition-colors",
                  active ? "studio-active bg-raised text-copper-hi ring-1 ring-inset ring-hairline" : "text-ink-3 hover:text-ink",
                )}
              >
                {k.label}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default memo(ModePalette);
