import { memo, useEffect, useRef, useState } from "react";
import { Plus, RotateCcw, Trash2 } from "lucide-react";
import { PYMOL_COLOR_GROUPS, findPymolColorName } from "../../lib/pymolColors";
import { validateSelectionExpr } from "../../lib/selection";
import type {
  ColorMethod,
  NamedSelection,
  RepMethod,
  WorkbenchObject,
  WorkbenchRepLayer,
} from "../../types/api";

interface RepresentationsPanelProps {
  activeObject: WorkbenchObject | null;
  selections?: Record<string, NamedSelection>;
  onAddLayer: () => void;
  onResetStyle: () => void;
  onUpdateLayer: (layerId: string, patch: Partial<WorkbenchRepLayer>) => void;
  onDeleteLayer: (layerId: string) => void;
  /** Transient viewer-only preview while a color picker is being dragged (no state, no undo). */
  onPreviewLayer?: (layerId: string, patch: Partial<WorkbenchRepLayer>) => void;
}

type LayerPatchFn = (layerId: string, patch: Partial<WorkbenchRepLayer>) => void;

/**
 * Native color picker that previews at most once per animation frame through the viewer's
 * style-only path and commits to workbench state (one undo snapshot) only when the picker
 * settles (`change`) or loses focus with an uncommitted value.
 */
function SolidColorSwatch({
  layerId,
  committedHex,
  onPreview,
  onCommit,
}: {
  layerId: string;
  committedHex: string;
  onPreview?: LayerPatchFn;
  onCommit: LayerPatchFn;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const pendingRef = useRef<string | null>(null);
  const rafRef = useRef(0);
  const live = useRef({ committedHex, onPreview, onCommit, layerId, draft });
  live.current = { committedHex, onPreview, onCommit, layerId, draft };

  // An external change (undo, preset, console `color`) supersedes any stale draft.
  useEffect(() => setDraft(null), [committedHex]);

  const flushPreview = () => {
    rafRef.current = 0;
    const hex = pendingRef.current;
    pendingRef.current = null;
    if (hex) live.current.onPreview?.(live.current.layerId, { solidColor: hex });
  };

  const commit = (hex: string) => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    pendingRef.current = null;
    const { committedHex: base, onCommit: save, layerId: id } = live.current;
    if (hex.toLowerCase() !== base.toLowerCase()) save(id, { solidColor: hex });
    setDraft(null);
  };

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    // React's onChange maps to the native `input` event; the native `change` event fires
    // once when the picker is dismissed with a value, which is the commit point.
    const onNativeChange = () => commit(el.value);
    el.addEventListener("change", onNativeChange);
    return () => {
      el.removeEventListener("change", onNativeChange);
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      // Unmounted mid-drag (object switch): put the viewer back on the committed color.
      const { draft: open, onPreview: preview, layerId: id, committedHex: base } = live.current;
      if (open !== null && open.toLowerCase() !== base.toLowerCase()) preview?.(id, { solidColor: base });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <input
      ref={inputRef}
      data-testid="rep-color-swatch"
      type="color"
      value={draft ?? committedHex}
      onChange={(e) => {
        const hex = e.target.value;
        setDraft(hex);
        if (!live.current.onPreview) {
          commit(hex);
          return;
        }
        pendingRef.current = hex;
        if (!rafRef.current) rafRef.current = requestAnimationFrame(flushPreview);
      }}
      onBlur={() => {
        // A native picker popup can blur the window mid-drag; only an in-page focus move commits.
        if (draft !== null && document.hasFocus()) commit(draft);
      }}
      className="h-6 w-6 shrink-0 cursor-pointer border border-[#362b24] bg-transparent p-0"
    />
  );
}

export default memo(function RepresentationsPanel({
  activeObject,
  selections = {},
  onAddLayer,
  onResetStyle,
  onUpdateLayer,
  onDeleteLayer,
  onPreviewLayer,
}: RepresentationsPanelProps) {
  const visibleCount = activeObject
    ? activeObject.layers.filter((l) => l.visible).length
    : 0;

  return (
    <section
      data-testid="reps-panel"
      className="flex flex-1 min-h-0 flex-col overflow-hidden bg-[#161210]"
    >
      <div className="flex items-center justify-between border-b border-[#362b24] bg-[#120e0c] px-2.5 py-1.5">
        <span className="text-[11px] font-bold uppercase tracking-wider text-[#b0a195]">
          Representations
        </span>
        {activeObject && (
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onResetStyle}
              title="Reset to default style"
              className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-medium text-[#b0a195] hover:border-[#c68b59] hover:text-[#f2eae4]"
            >
              <RotateCcw className="h-2.5 w-2.5" />
              Reset Style
            </button>
            <button
              type="button"
              onClick={onAddLayer}
              className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-semibold text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <Plus className="h-3 w-3 text-[#c68b59]" />
              Create Rep
            </button>
          </div>
        )}
      </div>

      {!activeObject ? (
        <div className="p-3 text-center text-[11px] text-[#7c6d62]">
          Select an object above to configure representation layers.
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto p-2 space-y-2">
          {activeObject.layers.map((layer) => {
            const isOnlyLayer = activeObject.layers.length <= 1;
            const isLastVisible = layer.visible && visibleCount <= 1;
            return (
              <div
                key={layer.id}
                className="border border-[#362b24] bg-[#201a16] p-2 space-y-1.5 text-[11px]"
              >
                <div className="flex items-center justify-between gap-2">
                  <label className="flex items-center gap-1.5 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={layer.visible}
                      disabled={isLastVisible}
                      title={
                        isLastVisible
                          ? "At least one representation stays visible (or click Reset Style)"
                          : "Enable representation"
                      }
                      onChange={(e) => onUpdateLayer(layer.id, { visible: e.target.checked })}
                      className="h-3.5 w-3.5 accent-[#c68b59] disabled:opacity-50"
                    />
                    <span className="font-semibold uppercase text-[10px] text-[#f2eae4]">
                      {layer.method.replace("_", " & ")} • {layer.colorMethod}
                    </span>
                    {layer.colorMethod === "solid" && (
                      <span
                        className="inline-block h-2 w-2 shrink-0 rounded-full border border-white/25"
                        style={{ backgroundColor: layer.solidColor || activeObject.baseColor }}
                      />
                    )}
                  </label>

                  <button
                    type="button"
                    disabled={isOnlyLayer}
                    onClick={() => onDeleteLayer(layer.id)}
                    title={isOnlyLayer ? "Cannot delete last representation" : "Delete layer"}
                    className="text-[#b0a195] hover:text-[#e06c58] disabled:cursor-not-allowed disabled:opacity-30"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                {(() => {
                  const check = validateSelectionExpr(layer.selection, {
                    namedSelections: selections,
                  });
                  return (
                    <div>
                      <input
                        type="text"
                        value={layer.selection}
                        onChange={(e) => onUpdateLayer(layer.id, { selection: e.target.value })}
                        placeholder="Selection (e.g. protein, chain A, hetatm, sele)"
                        className={`w-full border bg-[#0e0b0a] px-2 py-1 font-mono text-[11px] text-[#f2eae4] placeholder:text-[#7c6d62] focus:outline-none ${
                          check.ok
                            ? "border-[#362b24] focus:border-[#c68b59]"
                            : "border-[#b84a39] focus:border-[#e06c58]"
                        }`}
                      />
                      {!check.ok && (
                        <div className="mt-0.5 text-[10px] text-[#e06c58]">{check.error}</div>
                      )}
                    </div>
                  );
                })()}

                <div className="grid grid-cols-2 gap-1.5">
                  <select
                    data-testid="rep-method-select"
                    value={layer.method}
                    onChange={(e) =>
                      onUpdateLayer(layer.id, { method: e.target.value as RepMethod })
                    }
                    className="border border-[#362b24] bg-[#0e0b0a] px-1.5 py-1 text-[11px] text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
                  >
                    <option value="cartoon">Cartoon</option>
                    <option value="stick">Sticks</option>
                    <option value="ball_stick">Ball &amp; Stick</option>
                    <option value="line">Lines</option>
                    <option value="sphere">Spheres</option>
                    <option value="surface">Surface</option>
                  </select>

                  <select
                    data-testid="rep-color-select"
                    value={layer.colorMethod}
                    onChange={(e) =>
                      onUpdateLayer(layer.id, { colorMethod: e.target.value as ColorMethod })
                    }
                    className="border border-[#362b24] bg-[#0e0b0a] px-1.5 py-1 text-[11px] text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
                  >
                    <option value="chain">By Chain (Vibrant)</option>
                    <option value="element">By Element (CHONPS)</option>
                    <option value="ss">By SecStruct (3-State)</option>
                    <option value="ss_vmd">By SecStruct (5-State)</option>
                    <option value="bfactor">By B-Factor</option>
                    <option value="plddt">By pLDDT</option>
                    <option value="bfactor_thermal">By B-Factor (Thermal)</option>
                    <option value="rainbow">Rainbow (N-&gt;C)</option>
                    <option value="solid">Solid</option>
                  </select>
                </div>

                {layer.colorMethod === "solid" && (() => {
                  const effectiveHex = (layer.solidColor || activeObject.baseColor).toLowerCase();
                  const namedMatch = findPymolColorName(effectiveHex);
                  return (
                    <div className="flex items-center gap-1.5">
                      <select
                        data-testid="rep-pymol-color-select"
                        value={namedMatch ? effectiveHex : "__custom__"}
                        onChange={(e) => {
                          if (e.target.value !== "__custom__") {
                            onUpdateLayer(layer.id, { solidColor: e.target.value });
                          }
                        }}
                        title="Pick Color from Standard Palette"
                        className="flex-1 border border-[#362b24] bg-[#0e0b0a] px-1.5 py-1 font-mono text-[10px] text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
                      >
                        {!namedMatch && (
                          <option value="__custom__">Custom ({effectiveHex})</option>
                        )}
                        {PYMOL_COLOR_GROUPS.map((grp) => (
                          <optgroup key={grp.label} label={grp.label}>
                            {grp.colors.map((c) => (
                              <option key={c.name} value={c.hex}>
                                {c.name} ({c.hex})
                              </option>
                            ))}
                          </optgroup>
                        ))}
                      </select>
                      <SolidColorSwatch
                        layerId={layer.id}
                        committedHex={effectiveHex}
                        onPreview={onPreviewLayer}
                        onCommit={onUpdateLayer}
                      />
                    </div>
                  );
                })()}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
});
