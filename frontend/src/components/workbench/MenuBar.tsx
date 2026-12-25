import Dropdown, { type DropdownItem } from "./Dropdown";
import type { PlotTabKind, RecentSessionEntry } from "../../types/api";

interface MenuBarProps {
  hasActive: boolean;
  hasObjects: boolean;
  editable: boolean;
  canUndo: boolean;
  canRedo: boolean;
  undoLabel?: string;
  redoLabel?: string;
  hasSelection: boolean;
  showSeq: boolean;
  sequenceMode?: "residues" | "chains";
  onSetSequenceMode?: (mode: "residues" | "chains") => void;
  showConsole: boolean;
  showAxes: boolean;
  bgDark: boolean;
  recentSessions: RecentSessionEntry[];
  onOpenFile: () => void;
  onOpenSession: () => void;
  onOpenRecentSession: (path: string) => void;
  onSaveSession: () => void;
  onSaveSessionAs: () => void;
  onRunScript: () => void;
  onSaveAs: (fmt?: "pdb" | "cif") => void;
  onCloseActive: () => void;
  onUndo: () => void;
  onRedo: () => void;
  onEditOp: (
    op: "remove_solvent" | "remove_hydrogens" | "remove_ligands" | "keep_standard_aa"
  ) => void;
  onPromptDeleteChain: () => void;
  onPromptRenameChain: () => void;
  onDeleteSelected: () => void;
  onCropSelected: () => void;
  onSelectExpr: (name: string, expr: string) => void;
  onSelectInterface: () => void;
  onInvertSelection: () => void;
  onClearSelection: () => void;
  onOpenPlot: (tab: PlotTabKind) => void;
  onComputeSasa: () => void;
  onToggleSeq: () => void;
  onToggleConsole: () => void;
  onToggleAxes: () => void;
  onResetCamera: () => void;
  onClearMeasurements: () => void;
  onToggleBg: () => void;
  onDownloadCommandPdf: () => void;
  onShowConsoleHelp: () => void;
}

export default function MenuBar(props: MenuBarProps) {
  const {
    hasActive,
    hasObjects,
    editable,
    canUndo,
    canRedo,
    hasSelection,
    showSeq,
    showConsole,
    showAxes,
    bgDark,
    recentSessions,
  } = props;

  const menuBtnCls =
    "h-7 rounded-[var(--radius-sm)] px-2 text-[12px] font-medium text-ink-2 transition-colors hover:bg-raised hover:text-ink aria-expanded:bg-raised aria-expanded:text-ink";

  const recentChildren: DropdownItem[] =
    recentSessions.length > 0
      ? recentSessions.map((entry) => ({
          id: entry.path,
          label: entry.exists ? entry.name : `${entry.name} (missing)`,
          disabled: !entry.exists,
          onClick: () => props.onOpenRecentSession(entry.path),
        }))
      : [{ label: "No recent sessions", disabled: true }];

  const fileItems: DropdownItem[] = [
    { label: "Open Structure…", shortcut: "Ctrl+O", onClick: props.onOpenFile },
    { label: "Open Session (.eumbra)…", onClick: props.onOpenSession },
    { label: "Recent Sessions", children: recentChildren },
    {
      label: "Save Session",
      shortcut: "Ctrl+S",
      disabled: !hasObjects,
      onClick: props.onSaveSession,
    },
    {
      label: "Save Session As…",
      shortcut: "Ctrl+Shift+S",
      disabled: !hasObjects,
      onClick: props.onSaveSessionAs,
    },
    { divider: true },
    {
      label: "Save Structure As…",
      disabled: !hasActive,
      onClick: () => props.onSaveAs(),
    },
    {
      label: "Export as mmCIF (.cif)…",
      disabled: !hasActive || !editable,
      onClick: () => props.onSaveAs("cif"),
    },
    {
      label: "Export as PDB (.pdb)…",
      disabled: !hasActive || !editable,
      onClick: () => props.onSaveAs("pdb"),
    },
    {
      label: "Copy Selection to New Object",
      disabled: !hasActive || !editable || !hasSelection,
      onClick: props.onCropSelected,
    },
    { divider: true },
    { label: "Run Script (.pml / .py / .tcl)…", onClick: props.onRunScript },
    { divider: true },
    { label: "Close Active Object", disabled: !hasActive, danger: true, onClick: props.onCloseActive },
  ];

  const editItems: DropdownItem[] = [
    {
      label: props.undoLabel ? `Undo ${props.undoLabel}` : "Undo",
      shortcut: "Ctrl+Z",
      disabled: !canUndo,
      onClick: props.onUndo,
    },
    {
      label: props.redoLabel ? `Redo ${props.redoLabel}` : "Redo",
      shortcut: "Ctrl+Y / Ctrl+Shift+Z",
      disabled: !canRedo,
      onClick: props.onRedo,
    },
    { divider: true },
    { header: "Cleanup" },
    {
      label: "Remove Solvent (HOH)",
      disabled: !editable,
      onClick: () => props.onEditOp("remove_solvent"),
    },
    {
      label: "Remove Hydrogens",
      disabled: !editable,
      onClick: () => props.onEditOp("remove_hydrogens"),
    },
    {
      label: "Remove Ligands / HETATM",
      disabled: !editable,
      onClick: () => props.onEditOp("remove_ligands"),
    },
    {
      label: "Keep Only Standard AA",
      disabled: !editable,
      onClick: () => props.onEditOp("keep_standard_aa"),
    },
    { divider: true },
    { header: "Chains & Residues" },
    { label: "Delete Chain…", disabled: !editable, onClick: props.onPromptDeleteChain },
    { label: "Rename / Swap Chains…", disabled: !editable, onClick: props.onPromptRenameChain },
    {
      label: "Delete Selected Residues",
      disabled: !editable || !hasSelection,
      danger: true,
      onClick: props.onDeleteSelected,
    },
  ];

  const selectItems: DropdownItem[] = [
    { label: "All", disabled: !hasActive, onClick: () => props.onSelectExpr("sele", "all") },
    { label: "Protein / Polymer", disabled: !hasActive, onClick: () => props.onSelectExpr("sele", "protein") },
    { label: "Water / Solvent", disabled: !hasActive, onClick: () => props.onSelectExpr("sele", "water") },
    { label: "Ligands (non-water HETATM)", disabled: !hasActive, onClick: () => props.onSelectExpr("sele", "ligand") },
    { label: "Interface (< 4.5 Å)", disabled: !editable, onClick: props.onSelectInterface },
    { divider: true },
    { label: "Invert Selection", disabled: !hasActive, onClick: props.onInvertSelection },
    { label: "Clear Selection", shortcut: "Esc", disabled: !hasSelection, onClick: props.onClearSelection },
  ];

  const analysisItems: DropdownItem[] = [
    {
      label: "Ramachandran Plot (φ / ψ)…",
      disabled: !editable,
      onClick: () => props.onOpenPlot("ramachandran"),
    },
    {
      label: "Contact Map / Distance Matrix…",
      disabled: !editable,
      onClick: () => props.onOpenPlot("contact_map"),
    },
    {
      label: "Residue Profiles (pLDDT / B / SASA / SS)…",
      disabled: !editable,
      onClick: () => props.onOpenPlot("profiles"),
    },
    { divider: true },
    {
      label: "Select Interface (< 4.5 Å)",
      disabled: !editable,
      onClick: props.onSelectInterface,
    },
    {
      label: "Compute SASA (Complex & Interface)",
      disabled: !editable,
      onClick: props.onComputeSasa,
    },
  ];

  const displayItems: DropdownItem[] = [
    {
      label: showSeq ? "Hide Sequence Strip (SEQ)" : "Show Sequence Strip (SEQ)",
      onClick: props.onToggleSeq,
    },
    {
      label: "Sequence Mode → Residue Codes",
      checked: props.sequenceMode !== "chains",
      disabled: !props.onSetSequenceMode,
      onClick: () => props.onSetSequenceMode?.("residues"),
    },
    {
      label: "Sequence Mode → Chain Identifiers",
      checked: props.sequenceMode === "chains",
      disabled: !props.onSetSequenceMode,
      onClick: () => props.onSetSequenceMode?.("chains"),
    },
    { divider: true },
    {
      label: showConsole ? "Hide Command Console" : "Show Command Console",
      onClick: props.onToggleConsole,
    },
    {
      label: showAxes ? "Hide Orientation Axes (X/Y/Z)" : "Show Orientation Axes (X/Y/Z)",
      onClick: props.onToggleAxes,
    },
    { divider: true },
    { label: "Reset Camera / Zoom All", disabled: !hasActive, onClick: props.onResetCamera },
    { label: "Clear Measurements", onClick: props.onClearMeasurements },
    {
      label: bgDark ? "Light Background (#f8fafc)" : "Black Background (#000000)",
      onClick: props.onToggleBg,
    },
  ];

  const helpItems: DropdownItem[] = [
    { label: "Command Reference (PDF)…", onClick: props.onDownloadCommandPdf },
    { label: "Print Console Help", onClick: props.onShowConsoleHelp },
  ];

  return (
    <nav aria-label="Application menu" className="flex shrink-0 items-center select-none">
      <Dropdown trigger="File" items={fileItems} triggerClassName={menuBtnCls} />
      <Dropdown trigger="Edit" items={editItems} triggerClassName={menuBtnCls} />
      <Dropdown trigger="Select" items={selectItems} triggerClassName={menuBtnCls} />
      <Dropdown trigger="Analysis" items={analysisItems} triggerClassName={menuBtnCls} />
      <Dropdown trigger="Display" items={displayItems} triggerClassName={menuBtnCls} />
      <Dropdown trigger="Help" items={helpItems} triggerClassName={menuBtnCls} />
    </nav>
  );
}
