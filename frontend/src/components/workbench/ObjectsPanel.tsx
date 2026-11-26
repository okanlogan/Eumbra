import { Eye, EyeOff, Trash2 } from "lucide-react";
import { PYMOL_COLOR_GROUPS, getPymolChainColor } from "../../lib/pymolColors";
import type {
  ColorMethod,
  LabelMode,
  NamedSelection,
  RepMethod,
  WorkbenchObject,
} from "../../types/api";
import Dropdown, { type DropdownItem } from "./Dropdown";

interface ObjectsPanelProps {
  height: number;
  objects: WorkbenchObject[];
  activeSessionId: string;
  selections: Record<string, NamedSelection>;
  superposeState: {
    active: boolean;
    mode: "complex" | "chain";
    chains: Array<{ model_chain: string; native_chain: string; tm_score: number | null }>;
    chainIdx: number;
    info: string;
  };
  onSuperposeModeChange: (mode: "complex" | "chain") => void;
  /** Relabel the superposed model's chain IDs to the optimal native mapping (undoable). */
  onMatchChains?: () => void;
  /** Save the (corrected) model as <name>_corrected.pdb. */
  onSaveCorrected?: () => void;
  onSuperposeChainIdxChange: (idx: number) => void;
  onSelectActive: (sid: string) => void;
  onToggleVisible: (sid: string) => void;
  onAction: (
    sid: string,
    action:
      | "zoom"
      | "orient"
      | "remove_solvent"
      | "delete_chain"
      | "rename_chain"
      | "select_interface"
      | "compute_sasa"
      | "crop"
      | "save_as"
      | "close"
  ) => void;
  onAlignTo: (mobileSid: string, targetSid: string) => void;
  onShowRep: (sid: string, rep: RepMethod | "waters" | "ligands") => void;
  onHideRep: (sid: string, rep: RepMethod | "waters" | "ligands") => void;
  onLabelMode: (sid: string, mode: LabelMode) => void;
  onColorAll: (sid: string, method: ColorMethod, solidColor?: string) => void;
  onToggleSelectionVisible: (name: string) => void;
  onDeleteSelection: (name: string) => void;
  onZoomSelection: (name: string) => void;
}

export default function ObjectsPanel({
  height,
  objects,
  activeSessionId,
  selections,
  superposeState,
  onMatchChains,
  onSaveCorrected,
  onSuperposeModeChange,
  onSuperposeChainIdxChange,
  onSelectActive,
  onToggleVisible,
  onAction,
  onAlignTo,
  onShowRep,
  onHideRep,
  onLabelMode,
  onColorAll,
  onToggleSelectionVisible,
  onDeleteSelection,
  onZoomSelection,
}: ObjectsPanelProps) {
  const pillCls =
    "border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-bold text-[#b0a195] hover:border-[#c68b59] hover:bg-[#2b231e] hover:text-[#f2eae4]";

  const selectionList = Object.values(selections).filter((s) => s.residues.length > 0);

  return (
    <section
      data-testid="objects-panel"
      style={{ height }}
      className="flex shrink-0 flex-col border-b border-[#362b24] bg-[#161210]"
    >
      <div className="flex items-center justify-between border-b border-[#362b24] bg-[#120e0c] px-2.5 py-1.5">
        <span className="text-[11px] font-bold uppercase tracking-wider text-[#b0a195]">
          Objects
        </span>
        <span className="text-[10px] text-[#7c6d62]">{objects.length} loaded</span>
      </div>

      {superposeState.active && (
        <div className="border-b border-[#362b24] bg-[#120e0c] px-2.5 py-2 space-y-1.5 text-[11px]">
          <div className="text-[10px] font-semibold text-[#d9a06c] truncate" title={superposeState.info}>
            Superposition: {superposeState.info}
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => onSuperposeModeChange("complex")}
              className={`flex-1 border px-1.5 py-0.5 text-[10px] font-medium ${
                superposeState.mode === "complex"
                  ? "border-[#c68b59] bg-[#8c5a32] text-[#f2eae4]"
                  : "border-[#362b24] bg-[#201a16] text-[#b0a195]"
              }`}
            >
              Complex
            </button>
            <button
              type="button"
              onClick={() => onSuperposeModeChange("chain")}
              className={`flex-1 border px-1.5 py-0.5 text-[10px] font-medium ${
                superposeState.mode === "chain"
                  ? "border-[#c68b59] bg-[#8c5a32] text-[#f2eae4]"
                  : "border-[#362b24] bg-[#201a16] text-[#b0a195]"
              }`}
            >
              Single-Chain
            </button>
          </div>
          {(onMatchChains || onSaveCorrected) && (
            <div className="flex items-center gap-1">
              {onMatchChains && (
                <button
                  type="button"
                  data-testid="superpose-match-chains"
                  onClick={onMatchChains}
                  title="Relabel the model's chain IDs to the optimal native mapping in one atomic, undoable step (swaps like A<->B need no temporary IDs; coordinates unchanged)"
                  className="flex-1 border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-medium text-[#f2eae4] hover:border-[#c68b59]"
                >
                  Apply Chain Mapping
                </button>
              )}
              {onSaveCorrected && (
                <button
                  type="button"
                  data-testid="superpose-save-corrected"
                  onClick={onSaveCorrected}
                  title="Save the model as <name>_corrected.pdb"
                  className="flex-1 border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-medium text-[#f2eae4] hover:border-[#c68b59]"
                >
                  Save Corrected…
                </button>
              )}
            </div>
          )}
          {superposeState.mode === "chain" && superposeState.chains.length > 0 && (
            <select
              value={superposeState.chainIdx}
              onChange={(e) => onSuperposeChainIdxChange(Number(e.target.value))}
              className="w-full border border-[#362b24] bg-[#0e0b0a] px-1.5 py-1 text-[11px] text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
            >
              {superposeState.chains.map((cp, idx) => (
                <option key={`${cp.model_chain}-${cp.native_chain}`} value={idx}>
                  {cp.model_chain} → {cp.native_chain} (TM={cp.tm_score?.toFixed(3) ?? "—"})
                </option>
              ))}
            </select>
          )}
        </div>
      )}

      <div className="flex-1 overflow-y-auto divide-y divide-[#29201b]">
        {objects.length === 0 && (
          <div className="px-3 py-4 text-center text-[11px] text-[#7c6d62]">
            No structures loaded. Drop a file or click Open File.
          </div>
        )}

        {objects.map((obj) => {
          const s = obj.session;
          const isActive = s.session_id === activeSessionId;

          const otherEditable = objects.filter(
            (o) => o.session.session_id !== s.session_id && o.session.editable
          );
          const alignItems: DropdownItem[] =
            !s.editable || otherEditable.length === 0
              ? [{ label: "Align to... (load 2+ objects)", disabled: true }]
              : otherEditable.map((other) => ({
                  label: `Align to ${other.session.name}`,
                  onClick: () => onAlignTo(s.session_id, other.session.session_id),
                }));

          const actionItems: DropdownItem[] = [
            { label: "Zoom", onClick: () => onAction(s.session_id, "zoom") },
            { label: "Orient", onClick: () => onAction(s.session_id, "orient") },
            { divider: true },
            { header: "Alignment" },
            ...alignItems,
            { divider: true },
            {
              label: "Remove Solvent",
              disabled: !s.editable,
              onClick: () => onAction(s.session_id, "remove_solvent"),
            },
            {
              label: "Delete Chain...",
              disabled: !s.editable || s.chains.length < 2,
              onClick: () => onAction(s.session_id, "delete_chain"),
            },
            {
              label: "Rename Chain...",
              disabled: !s.editable,
              onClick: () => onAction(s.session_id, "rename_chain"),
            },
            {
              label: "Crop to Selection",
              disabled: !s.editable,
              onClick: () => onAction(s.session_id, "crop"),
            },
            { divider: true },
            {
              label: "Select Interface (< 4.5 Å)",
              disabled: !s.editable,
              onClick: () => onAction(s.session_id, "select_interface"),
            },
            {
              label: "Compute SASA",
              disabled: !s.editable,
              onClick: () => onAction(s.session_id, "compute_sasa"),
            },
            { divider: true },
            { label: "Save As...", onClick: () => onAction(s.session_id, "save_as") },
            { label: "Close Object", danger: true, onClick: () => onAction(s.session_id, "close") },
          ];

          const showItems: DropdownItem[] = [
            { label: "Cartoon", onClick: () => onShowRep(s.session_id, "cartoon") },
            { label: "Sticks", onClick: () => onShowRep(s.session_id, "stick") },
            { label: "Surface", onClick: () => onShowRep(s.session_id, "surface") },
            { label: "Spheres", onClick: () => onShowRep(s.session_id, "sphere") },
            { label: "Lines", onClick: () => onShowRep(s.session_id, "line") },
            { divider: true },
            { label: "Waters (HOH)", onClick: () => onShowRep(s.session_id, "waters") },
            { label: "Ligands (HETATM)", onClick: () => onShowRep(s.session_id, "ligands") },
          ];

          const hideItems: DropdownItem[] = [
            { label: "Cartoon", onClick: () => onHideRep(s.session_id, "cartoon") },
            { label: "Sticks", onClick: () => onHideRep(s.session_id, "stick") },
            { label: "Surface", onClick: () => onHideRep(s.session_id, "surface") },
            { label: "Spheres", onClick: () => onHideRep(s.session_id, "sphere") },
            { label: "Lines", onClick: () => onHideRep(s.session_id, "line") },
            { divider: true },
            { label: "Waters (HOH)", onClick: () => onHideRep(s.session_id, "waters") },
            { label: "Ligands (HETATM)", onClick: () => onHideRep(s.session_id, "ligands") },
          ];

          const labelItems: DropdownItem[] = [
            { label: "Residues (CA)", onClick: () => onLabelMode(s.session_id, "residue") },
            { label: "Atoms", onClick: () => onLabelMode(s.session_id, "atom") },
            { divider: true },
            { label: "Clear Labels", onClick: () => onLabelMode(s.session_id, "none") },
          ];

          const colorItems: DropdownItem[] = [
            { label: "By Element (CHONPS)", onClick: () => onColorAll(s.session_id, "element") },
            {
              label: "By Chain (Vibrant)",
              swatch: getPymolChainColor("A", obj.paletteIndex),
              onClick: () => onColorAll(s.session_id, "chain"),
            },
            { label: "By SecStruct (3-State)", onClick: () => onColorAll(s.session_id, "ss") },
            {
              label: "By SecStruct (5-State)",
              swatch: "#a01496",
              onClick: () => onColorAll(s.session_id, "ss_vmd"),
            },
            { label: "By B-Factor", onClick: () => onColorAll(s.session_id, "bfactor") },
            { label: "By pLDDT", onClick: () => onColorAll(s.session_id, "plddt") },
            { label: "Rainbow (N->C)", onClick: () => onColorAll(s.session_id, "rainbow") },
            { divider: true },
            { header: "Standard Palette" },
            ...PYMOL_COLOR_GROUPS.map((grp) => ({
              label: grp.label,
              swatch: grp.swatch,
              children: grp.colors.map((c) => ({
                label: c.name,
                swatch: c.hex,
                shortcut: c.hex,
                onClick: () => onColorAll(s.session_id, "solid", c.hex),
              })),
            })),
          ];

          return (
            <div
              key={s.session_id}
              data-testid="object-row"
              data-object-name={s.name}
              onClick={() => onSelectActive(s.session_id)}
              className={`cursor-pointer px-2 py-1.5 text-[11px] transition-colors ${
                isActive
                  ? "bg-[#2b231e] border-l-[3px] border-l-[#c68b59] ring-1 ring-inset ring-[#c68b59]/25"
                  : "border-l-[3px] border-l-transparent hover:bg-[#201a16]"
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <div className="flex min-w-0 items-center gap-1.5">
                  <button
                    type="button"
                    title={obj.visible ? "Hide object" : "Show object"}
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleVisible(s.session_id);
                    }}
                    className={obj.visible ? "text-emerald-400 hover:text-emerald-300" : "text-[#7c6d62] hover:text-[#b0a195]"}
                  >
                    {obj.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                  </button>
                  <span
                    className="h-2 w-2 shrink-0 rounded-full border border-white/20"
                    style={{ backgroundColor: obj.baseColor }}
                    title={`Object color (${obj.baseColor})`}
                  />
                  <span
                    className={`truncate font-mono text-[12px] font-semibold ${
                      isActive ? "text-[#f2eae4]" : "text-[#b0a195]"
                    }`}
                    title={s.name}
                  >
                    {s.name}
                  </span>
                  {s.edited && (
                    <span className="border border-amber-500/40 bg-amber-500/15 px-1 text-[9px] text-amber-300">
                      edited
                    </span>
                  )}
                  {!s.editable && (
                    <span className="border border-[#4a3b31] bg-[#201a16] px-1 text-[9px] text-[#b0a195]">
                      view-only
                    </span>
                  )}
                </div>

                <div
                  className="flex shrink-0 items-center gap-0.5"
                  onClick={(e) => e.stopPropagation()}
                >
                  <Dropdown title="Action" trigger="A" items={actionItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Show" trigger="S" items={showItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Hide" trigger="H" items={hideItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Label" trigger="L" items={labelItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Color" trigger="C" items={colorItems} align="right" triggerClassName={pillCls} />
                </div>
              </div>
              <div className="mt-0.5 pl-5 text-[10px] text-[#b0a195]">
                {s.editable
                  ? `${s.chains.length} ch • ${s.counts.residues} res • ${s.counts.atoms} atoms`
                  : `${s.format.toUpperCase()} view-only structure`}
              </div>
            </div>
          );
        })}

        {selectionList.map((sel) => (
          <div
            key={`sel-${sel.name}`}
            className="flex items-center justify-between bg-[#120e0c] px-2 py-1 text-[11px]"
          >
            <div className="flex items-center gap-1.5 min-w-0">
              <button
                type="button"
                onClick={() => onToggleSelectionVisible(sel.name)}
                className={sel.visible ? "text-[#d9a06c]" : "text-[#7c6d62]"}
                title="Toggle selection highlight"
              >
                {sel.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                onClick={() => onZoomSelection(sel.name)}
                className="truncate font-mono font-semibold text-[#e6b88a] hover:underline"
                title={`Click to zoom (${sel.expr})`}
              >
                ({sel.name})
              </button>
              <span className="text-[10px] text-[#7c6d62]">{sel.residues.length} res</span>
            </div>
            <button
              type="button"
              onClick={() => onDeleteSelection(sel.name)}
              className="text-[#7c6d62] hover:text-[#e06c58]"
              title="Clear selection"
            >
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}
