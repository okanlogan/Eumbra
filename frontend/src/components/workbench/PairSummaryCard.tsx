import { ChevronDown } from "lucide-react";
import { fmtRmsd, fmtTm, type SuperposeViewState } from "../../lib/pairMetrics";
import Dropdown, { type DropdownItem } from "./Dropdown";

export type PairCommandKind = "split_chains" | "rms_chains" | "ca_deviation";

interface PairSummaryCardProps {
  state: SuperposeViewState;
  onModeChange: (mode: "complex" | "chain") => void;
  onFrameChange?: (frame: "tm" | "rmsd") => void;
  onChainIdxChange: (idx: number) => void;
  onMatchChains?: () => void;
  onSaveCorrected?: () => void;
  onPairCommand?: (kind: PairCommandKind) => void;
}

function Segmented<T extends string>({
  value,
  options,
  onChange,
  disabled,
  testId,
  title,
}: {
  value: T;
  options: Array<{ value: T; label: string; testId?: string; activeCls?: string }>;
  onChange?: (v: T) => void;
  disabled?: boolean;
  testId?: string;
  title?: string;
}) {
  return (
    <div
      data-testid={testId}
      title={title}
      className={`inline-flex overflow-hidden rounded border border-[#362b24] ${disabled ? "opacity-40" : ""}`}
    >
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            data-testid={o.testId}
            disabled={disabled}
            aria-pressed={active}
            onClick={() => !active && onChange?.(o.value)}
            className={`px-2 py-0.5 text-[10px] font-semibold transition-colors ${
              active
                ? o.activeCls || "bg-[#8c5a32] text-[#f2eae4]"
                : "bg-[#201a16] text-[#b0a195] hover:bg-[#2b231e] hover:text-[#f2eae4]"
            } ${disabled ? "cursor-not-allowed" : ""}`}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function StatPill({
  label,
  value,
  sub,
  accent,
  testId,
  title,
}: {
  label: string;
  value: string;
  sub?: string;
  accent: string;
  testId: string;
  title?: string;
}) {
  return (
    <div
      data-testid={testId}
      title={title}
      className="min-w-0 rounded border border-[#2f2520] bg-[#0e0b0a] px-1.5 py-1"
    >
      <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-wide text-[#7c6d62]">
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${accent}`} />
        <span className="truncate">{label}</span>
      </div>
      <div className="truncate font-mono text-[13px] font-bold leading-tight text-[#f2eae4]">{value}</div>
      {sub && <div className="truncate text-[9px] leading-tight text-[#7c6d62]">{sub}</div>}
    </div>
  );
}

/**
 * Compact Native/Model pair summary: TM-score and RMSD side by side, one row of view controls,
 * and secondary tools behind a single "Actions" menu.
 */
export default function PairSummaryCard({
  state,
  onModeChange,
  onFrameChange,
  onChainIdxChange,
  onMatchChains,
  onSaveCorrected,
  onPairCommand,
}: PairSummaryCardProps) {
  const m = state.metrics;
  const isChain = state.mode === "chain";
  const sel = isChain ? state.chains[state.chainIdx] : undefined;
  const nChains = state.chains.length;

  const actions: DropdownItem[] = [
    { header: "Chain IDs" },
    {
      id: "pair-action-match-chains",
      label: "Apply Chain Mapping",
      shortcut: state.rmsdMapping ? undefined : "auto",
      disabled: !onMatchChains,
      onClick: onMatchChains,
    },
    {
      id: "pair-action-save-corrected",
      label: "Save Corrected PDB…",
      disabled: !onSaveCorrected,
      onClick: onSaveCorrected,
    },
    { divider: true },
    { header: "Superposition" },
    {
      id: "pair-action-switch-frame",
      label: state.frame === "rmsd" ? "Switch to TM Frame (USalign)" : "Switch to RMSD Frame (Kabsch)",
      disabled: isChain || !onFrameChange,
      onClick: () => onFrameChange?.(state.frame === "rmsd" ? "tm" : "rmsd"),
    },
    {
      id: "pair-action-ca-dev",
      label: "Per-Residue Cα Deviation Plot",
      disabled: !onPairCommand,
      onClick: () => onPairCommand?.("ca_deviation"),
    },
    {
      id: "pair-action-rms-chains",
      label: "Per-Chain RMSD Report",
      disabled: !onPairCommand,
      onClick: () => onPairCommand?.("rms_chains"),
    },
    {
      id: "pair-action-split-chains",
      label: "Split Model Chains",
      disabled: !onPairCommand,
      onClick: () => onPairCommand?.("split_chains"),
    },
  ];

  const mapTitle = `TM map (USalign): ${state.tmMapping || "—"}\nRMSD map (Kabsch): ${state.rmsdMapping || "—"}`;

  return (
    <div
      data-testid="pair-summary"
      className="space-y-1.5 border-b border-[#362b24] bg-[#120e0c] px-2.5 py-2"
      title={state.info}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0 truncate text-[11px]">
          <span className="font-mono font-bold text-[#e6b88a]">{m?.pdbId || "Pair"}</span>
          {m?.category && <span className="text-[#7c6d62]"> · {m.category}</span>}
        </div>
        <Dropdown
          title="Pair actions"
          align="right"
          items={actions}
          triggerClassName="inline-flex items-center gap-0.5 rounded border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-semibold text-[#b0a195] hover:border-[#c68b59] hover:text-[#f2eae4]"
          trigger={
            <span data-testid="pair-actions" className="inline-flex items-center gap-0.5">
              Actions <ChevronDown className="h-3 w-3" />
            </span>
          }
        />
      </div>

      <div className="grid grid-cols-3 gap-1" data-testid="pair-metrics">
        <StatPill
          testId="metric-tm"
          label="TM-score"
          accent="bg-emerald-400"
          value={fmtTm(isChain ? sel?.tm_score : m?.complexTm)}
          sub={isChain ? `chain ${sel?.model_chain ?? "?"}→${sel?.native_chain ?? "?"}` : `complex · USalign`}
          title={`Complex TM ${fmtTm(m?.complexTm)} (normalised by native)\nMean per-chain TM ${fmtTm(m?.perChainTmMean)}`}
        />
        <StatPill
          testId="metric-rmsd"
          label="RMSD"
          accent="bg-sky-400"
          value={fmtRmsd(isChain ? sel?.rmsd : m?.complexRmsd)}
          sub={
            isChain
              ? "chain · full-length"
              : m?.complexPrunedRmsd != null
              ? `pruned ${fmtRmsd(m.complexPrunedRmsd)}`
              : "complex · full"
          }
          title={`Complex RMSD ${fmtRmsd(m?.complexRmsd)} — full-length, all sequence-matched Cα, one float64 Kabsch fit\nPyMOL-style pruned RMSD ${fmtRmsd(m?.complexPrunedRmsd)} (5 cycles, reject > 2×RMSD)`}
        />
        <StatPill
          testId="metric-chain-rmsd"
          label="Chain RMSD"
          accent="bg-amber-400"
          value={fmtRmsd(m?.perChainRmsdMean)}
          sub={m?.perChainPrunedMean != null ? `pruned ${fmtRmsd(m.perChainPrunedMean)}` : `mean · ${nChains} ch`}
          title={`Mean per-chain RMSD over ${nChains} chain pairs: ${fmtRmsd(m?.perChainRmsdMean)} (independent fit per chain pair)\nMean per-chain pruned ${fmtRmsd(m?.perChainPrunedMean)}`}
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-1">
        <Segmented
          testId="pair-mode-toggle"
          value={state.mode}
          onChange={onModeChange}
          options={[
            { value: "complex", label: "Complex", testId: "pair-mode-complex" },
            { value: "chain", label: "Chain", testId: "pair-mode-chain" },
          ]}
        />
        <div className="flex items-center gap-1">
          <span className="text-[10px] text-[#7c6d62]">Align</span>
          <Segmented
            testId="superpose-frame-toggle"
            value={state.frame}
            onChange={onFrameChange}
            disabled={isChain || !onFrameChange}
            title={
              isChain
                ? "Single-chain view uses the per-chain fit"
                : `Superposition frame (cached, no re-computation).\n${mapTitle}`
            }
            options={[
              { value: "tm", label: "TM", testId: "superpose-frame-tm", activeCls: "bg-emerald-600/30 text-emerald-200" },
              { value: "rmsd", label: "RMSD", testId: "superpose-frame-rmsd", activeCls: "bg-sky-600/30 text-sky-200" },
            ]}
          />
          {state.mappingsDiverge && (
            <span
              data-testid="pair-maps-diverge"
              title={`TM and RMSD chain mappings differ — the two frames place chains differently.\n${mapTitle}`}
              className="rounded border border-amber-500/50 bg-amber-500/15 px-1 text-[9px] font-bold text-amber-300"
            >
              maps ≠
            </span>
          )}
        </div>
      </div>

      {isChain && nChains > 0 && (
        <select
          data-testid="pair-chain-select"
          value={state.chainIdx}
          onChange={(e) => onChainIdxChange(Number(e.target.value))}
          className="w-full border border-[#362b24] bg-[#0e0b0a] px-1.5 py-0.5 font-mono text-[11px] text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
        >
          {state.chains.map((cp, idx) => (
            <option key={`${cp.model_chain}-${cp.native_chain}`} value={idx}>
              {cp.model_chain} → {cp.native_chain} · TM {fmtTm(cp.tm_score)} · {fmtRmsd(cp.rmsd)}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}
