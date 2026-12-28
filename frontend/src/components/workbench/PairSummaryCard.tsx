import { ChevronDown } from "lucide-react";
import { fmtRmsd, fmtTm, type SuperposeViewState } from "../../lib/pairMetrics";
import Dropdown, { type DropdownItem } from "./Dropdown";
import { Readout } from "../Readout";
import { mapDetails, mapsEquivalent } from "../../lib/chainMap";
import { CORRECTION_SCOPE, correctionNotice } from "../../lib/correctionNotice";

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
      className={`inline-flex items-center gap-0.5 rounded-[var(--radius-md)] bg-well p-0.5 ring-1 ring-inset ring-hairline ${disabled ? "opacity-40" : ""}`}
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
            className={`h-5 rounded-[var(--radius-sm)] px-2 text-[10px] font-medium transition-colors ${
              active
                ? o.activeCls || "bg-raised text-copper-hi ring-1 ring-inset ring-hairline"
                : "text-ink-3 hover:text-ink"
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
      className="min-w-0 rounded-[var(--radius-md)] bg-well px-2 py-1.5 shadow-[var(--shadow-inset)]"
    >
      <div className="flex items-center gap-1 text-[9px] font-semibold uppercase tracking-[0.06em] text-ink-3">
        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${accent}`} />
        <span className="truncate">{label}</span>
      </div>
      <div className="mt-0.5 truncate text-[14px] font-medium leading-tight text-ink"><Readout value={value} /></div>
      {sub && <div className="truncate text-[10px] leading-tight text-ink-3">{sub}</div>}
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
  const mismatch = state.topologyStatus === "quaternary_mismatch" ? correctionNotice(state.topologyStatus, state.mappingsDiverge) : null;
  const isChain = state.mode === "chain";
  const tmUnavailable = state.tmFrameAvailable === false || m?.complexTm == null;
  const sel = isChain ? state.chains[state.chainIdx] : undefined;
  const nChains = state.chains.length;

  const actions: DropdownItem[] = [
    { header: "Chain IDs" },
    {
      id: "pair-action-match-chains",
      label: "Apply Chain Mapping (RMSD map)",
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
      disabled: isChain || tmUnavailable || !onFrameChange,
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

  const mapTitle = `TM map (USalign): ${state.tmMapping || "—"}\nRMSD map (Kabsch): ${state.rmsdMapping || "—"}${state.mapDetail ? `\n${mapDetails(state.mapDetail)}` : ""}`;
  const equivalent = mapsEquivalent(state.mapDetail);

  return (
    <div
      data-testid="pair-summary"
      className="mx-2 mb-1.5 space-y-2 rounded-[var(--radius-lg)] bg-raised p-2.5 ring-1 ring-inset ring-hairline shadow-[var(--shadow-raised)]"
      title={state.info}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0 truncate text-[11px]">
          <span className="font-mono font-medium text-copper-soft">{m?.pdbId || "Pair"}</span>
          {m?.category && <span className="text-ink-3"> · {m.category}</span>}
        </div>
        <Dropdown
          title="Pair actions"
          align="right"
          items={actions}
          triggerClassName="inline-flex h-6 items-center gap-0.5 rounded-[var(--radius-sm)] px-1.5 text-[10px] font-medium text-ink-2 ring-1 ring-inset ring-hairline hover:bg-lift hover:text-ink"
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
          <span className="text-[10px] text-ink-3">Align</span>
          <Segmented
            testId="superpose-frame-toggle"
            value={state.frame}
            onChange={onFrameChange}
            disabled={isChain || tmUnavailable || !onFrameChange}
            title={
              isChain
                ? "Single-chain view uses the per-chain fit"
                : tmUnavailable
                ? "TM frame unavailable. Showing the RMSD fit (Kabsch)."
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
              title={`${equivalent ? "The TM and RMSD chain maps differ only by the symmetry of the complex." : "TM and RMSD chain maps differ: the two frames place chains differently."}\n${mapTitle}`}
              className={`rounded-full px-1.5 text-[10px] font-medium ring-1 ring-inset ${
                equivalent ? "bg-well text-ink-2 ring-hairline" : "bg-warn/10 text-warn ring-warn/30"
              }`}
            >
              {equivalent ? "maps ≙" : "maps ≠"}
            </span>
          )}
        </div>
      </div>

      {mismatch && (
        <div
          data-testid="pair-quaternary-warning"
          title={`${mismatch.text} ${CORRECTION_SCOPE}`}
          className="rounded-[var(--radius-sm)] border border-danger/30 bg-danger/10 px-2 py-1 text-[10px] leading-snug text-danger"
        >
          {mismatch.title}. Chain mapping only renames chain IDs.
        </div>
      )}

      {isChain && nChains > 0 && (
        <select
          data-testid="pair-chain-select"
          value={state.chainIdx}
          onChange={(e) => onChainIdxChange(Number(e.target.value))}
          className="h-6 w-full rounded-[var(--radius-sm)] bg-well px-1.5 font-mono text-[11px] text-ink ring-1 ring-inset ring-hairline focus:outline-none focus:ring-copper-md"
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
