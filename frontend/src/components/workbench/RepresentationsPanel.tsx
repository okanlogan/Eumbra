import { memo, useEffect, useRef, useState } from "react";
import { ChevronDown, Eye, EyeOff, Plus, RotateCcw, Trash2 } from "lucide-react";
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
  const previewedRef = useRef(false);
  const rafRef = useRef(0);
  const live = useRef({ committedHex, onPreview, onCommit, layerId, draft });
  live.current = { committedHex, onPreview, onCommit, layerId, draft };

  // An external change (undo, preset, console `color`) supersedes any stale draft.
  useEffect(() => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    pendingRef.current = null;
    previewedRef.current = false;
    setDraft(null);
  }, [committedHex]);

  const flushPreview = () => {
    rafRef.current = 0;
    const hex = pendingRef.current;
    pendingRef.current = null;
    if (hex && live.current.onPreview) {
      previewedRef.current = true;
      live.current.onPreview(live.current.layerId, { solidColor: hex });
    }
  };

  const revertPreview = () => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    pendingRef.current = null;
    const wasPreviewed = previewedRef.current;
    previewedRef.current = false;
    if (wasPreviewed) {
      live.current.onPreview?.(live.current.layerId, { solidColor: live.current.committedHex });
    }
    setDraft(null);
  };

  const commit = (hex: string) => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    pendingRef.current = null;
    const wasPreviewed = previewedRef.current;
    previewedRef.current = false;
    const { committedHex: base, onCommit: save, onPreview: preview, layerId: id } = live.current;
    if (hex.toLowerCase() !== base.toLowerCase()) save(id, { solidColor: hex });
    else if (wasPreviewed) preview?.(id, { solidColor: base });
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
      if (previewedRef.current || (open !== null && open.toLowerCase() !== base.toLowerCase())) {
        preview?.(id, { solidColor: base });
      }
      previewedRef.current = false;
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
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          revertPreview();
        }
      }}
      className="h-7 w-7 shrink-0 cursor-pointer overflow-hidden rounded-[var(--radius-sm)] border border-hairline bg-transparent p-0"
    />
  );
}

/**
 * Per-layer opacity slider reusing the viewer's rAF-coalesced preview path on drag and
 * committing a single undo checkpoint when released (`change` / blur).
 */
function OpacitySlider({
  layerId,
  committed,
  onPreview,
  onCommit,
}: {
  layerId: string;
  committed: number;
  onPreview?: LayerPatchFn;
  onCommit: LayerPatchFn;
}) {
  const safeBase = Number.isFinite(committed) ? Math.max(0, Math.min(1, committed)) : 1;
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState<number | null>(null);
  const pendingRef = useRef<number | null>(null);
  const previewedRef = useRef(false);
  const rafRef = useRef(0);
  const live = useRef({ safeBase, onPreview, onCommit, layerId, draft });
  live.current = { safeBase, onPreview, onCommit, layerId, draft };

  useEffect(() => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    pendingRef.current = null;
    previewedRef.current = false;
    setDraft(null);
  }, [safeBase]);

  const flushPreview = () => {
    rafRef.current = 0;
    const val = pendingRef.current;
    pendingRef.current = null;
    if (val !== null && live.current.onPreview) {
      previewedRef.current = true;
      live.current.onPreview(live.current.layerId, { opacity: val });
    }
  };

  const revertPreview = () => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    pendingRef.current = null;
    const wasPreviewed = previewedRef.current;
    previewedRef.current = false;
    if (wasPreviewed) {
      live.current.onPreview?.(live.current.layerId, { opacity: live.current.safeBase });
    }
    setDraft(null);
  };

  const commit = (val: number) => {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = 0;
    pendingRef.current = null;
    const wasPreviewed = previewedRef.current;
    previewedRef.current = false;
    const { safeBase: base, onCommit: save, onPreview: preview, layerId: id } = live.current;
    if (Math.abs(val - base) >= 0.005) save(id, { opacity: val });
    else if (wasPreviewed) preview?.(id, { opacity: base });
    setDraft(null);
  };

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    const onNativeChange = () => commit(Math.round(Number(el.value)) / 100);
    el.addEventListener("change", onNativeChange);
    return () => {
      el.removeEventListener("change", onNativeChange);
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      const { draft: open, onPreview: preview, layerId: id, safeBase: base } = live.current;
      if (previewedRef.current || (open !== null && Math.abs(open - base) >= 0.005)) {
        preview?.(id, { opacity: base });
      }
      previewedRef.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const currentPct = Math.round((draft ?? safeBase) * 100);
  return (
    <label className="flex items-center gap-2 text-[10px] text-ink-2">
      <span className="shrink-0">Opacity</span>
      <input
        ref={inputRef}
        data-testid="rep-opacity-slider"
        type="range"
        min={0}
        max={100}
        step={1}
        value={currentPct}
        aria-label="Layer opacity"
        onChange={(e) => {
          const val = Math.round(Number(e.target.value)) / 100;
          setDraft(val);
          if (!live.current.onPreview) {
            commit(val);
            return;
          }
          pendingRef.current = val;
          if (!rafRef.current) rafRef.current = requestAnimationFrame(flushPreview);
        }}
        onBlur={() => {
          if (draft !== null && document.hasFocus()) commit(draft);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            revertPreview();
          }
        }}
        className="h-1.5 min-w-0 flex-1 cursor-pointer accent-copper"
      />
      <span className="w-8 shrink-0 text-right font-mono tabular-nums text-ink-3">
        {currentPct}%
      </span>
    </label>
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
  // Accordion state is purely presentational: collapsed bodies stay mounted (CSS hidden).
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(() => new Set());
  const toggleCollapsed = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const fieldCls =
    "h-7 rounded-[var(--radius-sm)] bg-well px-1.5 text-[11px] text-ink ring-1 ring-inset ring-hairline focus:outline-none focus:ring-copper-md";

  return (
    <section
      data-testid="reps-panel"
      className="flex flex-1 min-h-0 flex-col overflow-hidden bg-panel"
    >
      <div className="flex h-9 shrink-0 items-center justify-between gap-2 px-3">
        <span className="min-w-0 truncate text-[10px] text-ink-3">
          {activeObject ? (
            <>
              <span className="font-mono font-medium text-ink-2">{activeObject.session.name}</span>
              <span> · {activeObject.layers.length} {activeObject.layers.length === 1 ? "layer" : "layers"}</span>
            </>
          ) : (
            "No active object"
          )}
        </span>
        {activeObject && (
          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              onClick={onResetStyle}
              title="Reset to default style"
              className="flex h-6 items-center gap-1 rounded-[var(--radius-sm)] px-1.5 text-[10px] font-medium text-ink-3 hover:bg-raised hover:text-ink"
            >
              <RotateCcw className="h-3 w-3" />
              Reset Style
            </button>
            <button
              type="button"
              onClick={onAddLayer}
              className="flex h-6 items-center gap-1 rounded-[var(--radius-sm)] bg-copper-wash px-2 text-[10px] font-semibold text-copper-hi ring-1 ring-inset ring-copper-glow hover:bg-copper/20"
            >
              <Plus className="h-3 w-3" />
              Create Rep
            </button>
          </div>
        )}
      </div>

      {!activeObject ? (
        <div className="mx-3 rounded-[var(--radius-md)] border border-dashed border-line p-4 text-center text-[11px] text-ink-3">
          Select an object in the Scene to configure representation layers.
        </div>
      ) : (
        <div className="flex-1 space-y-1.5 overflow-y-auto px-2 pb-2">
          {activeObject.layers.map((layer) => {
            const isOnlyLayer = activeObject.layers.length <= 1;
            const isLastVisible = layer.visible && visibleCount <= 1;
            const isCollapsed = collapsed.has(layer.id);
            return (
              <div
                key={layer.id}
                className={`overflow-hidden rounded-[var(--radius-md)] text-[11px] ring-1 ring-inset ring-hairline transition-colors ${
                  layer.visible ? "bg-raised" : "bg-raised/50"
                }`}
              >
                <div className="flex h-8 items-center justify-between gap-1 pl-1.5 pr-1">
                  <label
                    className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] hover:bg-lift ${
                      isLastVisible ? "cursor-not-allowed" : "cursor-pointer"
                    } ${layer.visible ? "text-ink-2" : "text-ink-3/60"}`}
                  >
                    {layer.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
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
                      className="sr-only"
                    />
                  </label>
                  <button
                    type="button"
                    aria-expanded={!isCollapsed}
                    onClick={() => toggleCollapsed(layer.id)}
                    className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                  >
                    <span
                      className={`truncate text-[10px] font-semibold uppercase tracking-[0.06em] ${
                        layer.visible ? "text-ink" : "text-ink-3"
                      }`}
                    >
                      {layer.method.replace("_", " & ")}
                    </span>
                    <span className="truncate text-[10px] text-ink-3">· {layer.colorMethod}</span>
                    {layer.colorMethod === "solid" && (
                      <span
                        className="inline-block h-2.5 w-2.5 shrink-0 rounded-[3px] ring-1 ring-white/20"
                        style={{ backgroundColor: layer.solidColor || activeObject.baseColor }}
                      />
                    )}
                    {isCollapsed && (
                      <span className="min-w-0 truncate font-mono text-[10px] text-ink-3/80">{layer.selection}</span>
                    )}
                    <ChevronDown
                      aria-hidden
                      className={`ml-auto h-3.5 w-3.5 shrink-0 text-ink-3 transition-transform ${isCollapsed ? "-rotate-90" : ""}`}
                    />
                  </button>

                  <button
                    type="button"
                    disabled={isOnlyLayer}
                    onClick={() => onDeleteLayer(layer.id)}
                    title={isOnlyLayer ? "Cannot delete last representation" : "Delete layer"}
                    className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-ink-3 hover:bg-lift hover:text-danger disabled:cursor-not-allowed disabled:opacity-30"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                <div className={isCollapsed ? "hidden" : "space-y-1.5 border-t border-hairline-soft px-2 pb-2 pt-1.5"}>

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
                        className={`h-7 w-full rounded-[var(--radius-sm)] bg-well px-2 font-mono text-[11px] text-ink ring-1 ring-inset placeholder:text-ink-3 focus:outline-none ${
                          check.ok
                            ? "ring-hairline focus:ring-copper-md"
                            : "ring-danger-line focus:ring-danger"
                        }`}
                      />
                      {!check.ok && (
                        <div className="mt-0.5 text-[10px] text-danger">{check.error}</div>
                      )}
                    </div>
                  );
                })()}

                <div className="grid grid-cols-2 gap-1.5">
                  <select
                    data-testid="rep-method-select"
                    value={layer.method}
                    onChange={(e) => {
                      const nextMethod = e.target.value as RepMethod;
                      if (nextMethod !== "surface" && layer.colorMethod === "coulomb") {
                        onUpdateLayer(layer.id, {
                          method: nextMethod,
                          colorMethod: activeObject.session.editable ? "chain" : "element",
                        });
                      } else {
                        onUpdateLayer(layer.id, { method: nextMethod });
                      }
                    }}
                    className={fieldCls}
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
                    className={fieldCls}
                  >
                    <option value="chain">By Chain (Vibrant)</option>
                    <option value="element">By Element (CHONPS)</option>
                    <option value="ss">By SecStruct (3-State)</option>
                    <option value="ss_vmd">By SecStruct (5-State)</option>
                    <option value="bfactor">By B-Factor</option>
                    <option value="plddt">By pLDDT</option>
                    <option value="coulomb" disabled={layer.method !== "surface"}>
                      Coulombic ESP (PQR{layer.method !== "surface" ? " · surface only" : ""})
                    </option>
                    <option value="bfactor_thermal">By B-Factor (Thermal)</option>
                    <option value="rainbow">Rainbow (N-&gt;C)</option>
                    <option value="solid">Solid</option>
                  </select>
                </div>

                <OpacitySlider
                  layerId={layer.id}
                  committed={layer.opacity}
                  onPreview={onPreviewLayer}
                  onCommit={onUpdateLayer}
                />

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
                        className={`${fieldCls} min-w-0 flex-1 font-mono text-[10px]`}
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
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
});
