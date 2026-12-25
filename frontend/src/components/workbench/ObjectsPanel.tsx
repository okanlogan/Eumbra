import { memo } from "react";
import { Boxes, Eye, EyeOff, Trash2 } from "lucide-react";
import { deduplicateChains } from "../../lib/chainSelection";
import { PYMOL_COLOR_GROUPS, getPymolChainColor } from "../../lib/pymolColors";
import type {
  ColorMethod,
  LabelMode,
  NamedSelection,
  RepMethod,
  WorkbenchObject,
} from "../../types/api";
import type { SuperposeViewState } from "../../lib/pairMetrics";
import Dropdown, { type DropdownItem } from "./Dropdown";
import PairSummaryCard, { type PairCommandKind } from "./PairSummaryCard";

interface ObjectsPanelProps {
  height: number | string;
  objects: WorkbenchObject[];
  activeSessionId: string;
  selections: Record<string, NamedSelection>;
  superposeState: SuperposeViewState;
  onSuperposeModeChange: (mode: "complex" | "chain") => void;
  onSuperposeFrameChange?: (frame: "tm" | "rmsd") => void;
  /** Relabel the superposed model's chain IDs to the optimal native mapping (undoable). */
  onMatchChains?: () => void;
  /** Save the (corrected) model as <name>_corrected.pdb. */
  onSaveCorrected?: () => void;
  onSuperposeChainIdxChange: (idx: number) => void;
  /** Run a console command for the loaded pair (split_chains, rms_chains...). */
  onPairCommand?: (kind: PairCommandKind) => void;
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

function ObjectsPanel({
  height,
  objects,
  activeSessionId,
  selections,
  superposeState,
  onMatchChains,
  onSaveCorrected,
  onSuperposeModeChange,
  onSuperposeFrameChange,
  onSuperposeChainIdxChange,
  onPairCommand,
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
    "flex h-5 w-5 items-center justify-center rounded-[var(--radius-xs)] font-mono text-[10px] font-semibold text-ink-3 transition-colors hover:bg-lift hover:text-copper-hi";

  const selectionList = Object.values(selections).filter((s) => s.residues.length > 0);

  return (
    <section
      data-testid="objects-panel"
      style={{ height }}
      className="flex shrink-0 flex-col bg-panel"
    >
      <div className="flex h-8 shrink-0 items-center justify-between gap-2 px-3">
        <span className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-2">
          <Boxes className="h-3.5 w-3.5 text-copper" />
          Scene
        </span>
        <span className="rounded-full bg-well px-1.5 py-px font-mono text-[10px] text-ink-3 ring-1 ring-inset ring-hairline">
          {objects.length} {objects.length === 1 ? "object" : "objects"}
        </span>
      </div>

      {superposeState.active && (
        <PairSummaryCard
          state={superposeState}
          onModeChange={onSuperposeModeChange}
          onFrameChange={onSuperposeFrameChange}
          onChainIdxChange={onSuperposeChainIdxChange}
          onMatchChains={onMatchChains}
          onSaveCorrected={onSaveCorrected}
          onPairCommand={onPairCommand}
        />
      )}

      <div className="flex-1 space-y-px overflow-y-auto px-1.5 pb-1.5">
        {objects.length === 0 && (
          <div className="mx-1.5 mt-1 rounded-[var(--radius-md)] border border-dashed border-line px-3 py-5 text-center text-[11px] leading-relaxed text-ink-3">
            No structures loaded.
            <br />
            Drop a file on the viewport or fetch a PDB ID.
          </div>
        )}

        {objects.map((obj) => {
          const s = obj.session;
          const uniqueChains = deduplicateChains(s.chains);
          const uniqueChainIds = uniqueChains.map((c) => c.name);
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
              label: "Delete Chain…",
              disabled: !s.editable || uniqueChains.length < 2,
              onClick: () => onAction(s.session_id, "delete_chain"),
            },
            {
              label: "Rename / Swap Chains…",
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
            { label: "Save As…", onClick: () => onAction(s.session_id, "save_as") },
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
            { label: "By B-Factor (Thermal)", onClick: () => onColorAll(s.session_id, "bfactor_thermal") },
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
              className={`group/obj relative cursor-pointer rounded-[var(--radius-md)] py-1.5 pl-2.5 pr-1.5 text-[11px] transition-colors ${
                isActive ? "bg-raised ring-1 ring-inset ring-hairline" : "hover:bg-raised/60"
              }`}
            >
              <span
                aria-hidden
                className={`absolute left-0 top-2 bottom-2 w-[2px] rounded-full ${isActive ? "bg-copper" : "bg-transparent"}`}
              />
              <div className="flex items-center justify-between gap-1">
                <div className="flex min-w-0 items-center gap-2">
                  <button
                    type="button"
                    title={obj.visible ? "Hide object" : "Show object"}
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleVisible(s.session_id);
                    }}
                    className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-[var(--radius-xs)] hover:bg-lift ${
                      obj.visible ? "text-ink-2 hover:text-ink" : "text-ink-3/60 hover:text-ink-2"
                    }`}
                  >
                    {obj.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                  </button>
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-[3px] ring-1 ring-white/15"
                    style={{ backgroundColor: obj.baseColor }}
                    title={`Object color (${obj.baseColor})`}
                  />
                  <span
                    className={`truncate font-mono text-[12px] font-medium ${
                      isActive ? "text-ink" : "text-ink-2"
                    }`}
                    title={s.name}
                  >
                    {s.name}
                  </span>
                  {s.edited && (
                    <span className="shrink-0 rounded-full bg-warn/10 px-1.5 text-[9px] font-semibold uppercase tracking-wide text-warn ring-1 ring-inset ring-warn/25">
                      edited
                    </span>
                  )}
                  {!s.editable && (
                    <span className="shrink-0 rounded-full bg-well px-1.5 text-[9px] font-semibold uppercase tracking-wide text-ink-3 ring-1 ring-inset ring-hairline">
                      view-only
                    </span>
                  )}
                </div>

                <div
                  className={`flex shrink-0 items-center rounded-[var(--radius-sm)] bg-well/70 p-px ring-1 ring-inset ring-hairline-soft transition-opacity ${
                    isActive ? "opacity-100" : "opacity-60 group-hover/obj:opacity-100"
                  }`}
                  onClick={(e) => e.stopPropagation()}
                >
                  <Dropdown title="Action" trigger="A" items={actionItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Show" trigger="S" items={showItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Hide" trigger="H" items={hideItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Label" trigger="L" items={labelItems} align="right" triggerClassName={pillCls} />
                  <Dropdown title="Color" trigger="C" items={colorItems} align="right" triggerClassName={pillCls} />
                </div>
              </div>
              <div className="mt-0.5 truncate pl-[46px] font-mono text-[10px] leading-tight text-ink-3">
                {s.editable
                  ? `${uniqueChains.length} ch${
                      uniqueChainIds.length > 0 && uniqueChainIds.length <= 8
                        ? `: ${uniqueChainIds.join(", ")}`
                        : ""
                    } • ${s.counts.residues} res • ${s.counts.atoms} atoms`
                  : `${s.format.toUpperCase()} view-only structure`}
              </div>
            </div>
          );
        })}

        {selectionList.map((sel) => (
          <div
            key={`sel-${sel.name}`}
            className="flex items-center justify-between rounded-[var(--radius-md)] bg-copper-wash/50 py-1 pl-2.5 pr-1.5 text-[11px]"
          >
            <div className="flex items-center gap-1.5 min-w-0">
              <button
                type="button"
                onClick={() => onToggleSelectionVisible(sel.name)}
                className={sel.visible ? "text-copper-hi" : "text-ink-3"}
                title="Toggle selection highlight"
              >
                {sel.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                onClick={() => onZoomSelection(sel.name)}
                className="truncate font-mono font-medium text-copper-soft hover:underline"
                title={`Click to zoom (${sel.expr})`}
              >
                ({sel.name})
              </button>
              <span className="text-[10px] text-ink-3">{sel.residues.length} res</span>
            </div>
            <button
              type="button"
              onClick={() => onDeleteSelection(sel.name)}
              className="flex h-5 w-5 items-center justify-center rounded-[var(--radius-xs)] text-ink-3 hover:bg-lift hover:text-danger"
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

export default memo(ObjectsPanel);
