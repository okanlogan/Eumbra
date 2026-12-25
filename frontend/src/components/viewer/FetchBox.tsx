import { useState } from "react";
import { Globe, Loader2 } from "lucide-react";
import { fetchRemoteStructure } from "../../lib/api";
import type { PaeData } from "../../types/api";

interface FetchBoxProps {
  onLoaded: (res: {
    source: string;
    id: string;
    uniprot?: string;
    filename: string;
    format: string;
    assembly?: string;
    data: string;
    organism?: string;
    gene?: string;
    warnings?: string[];
    pae?: PaeData | null;
    pae_warning?: string | null;
  }) => void;
  onError: (msg: string) => void;
}

type FetchSourceMode = "auto" | "rcsb_asm" | "rcsb_asym" | "alphafold";

export default function FetchBox({ onLoaded, onError }: FetchBoxProps) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<FetchSourceMode>("auto");
  const [fmt, setFmt] = useState<"cif" | "pdb">("cif");
  const [loading, setLoading] = useState(false);

  const handleFetch = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setLoading(true);
    onError("");
    try {
      const source =
        mode === "alphafold"
          ? "alphafold"
          : mode === "rcsb_asm" || mode === "rcsb_asym"
            ? "rcsb"
            : "auto";
      const assembly = mode === "rcsb_asym" ? "asymmetric" : "assembly1";
      const res = await fetchRemoteStructure(q, {
        source,
        assembly,
        fmt,
        includePae: true,
      });
      onLoaded(res);
      setQuery("");
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to fetch structure");
    } finally {
      setLoading(false);
    }
  };

  // One unified command field: query | source | format | Fetch. Selects compact on narrow bars.
  const selectCls =
    "h-full cursor-pointer border-l border-hairline bg-transparent px-1.5 text-[11px] text-ink-2 hover:text-ink focus:outline-none [&>option]:bg-raised";
  return (
    <form
      onSubmit={handleFetch}
      data-testid="fetch-form"
      className="flex h-7 shrink-0 items-stretch overflow-hidden rounded-[var(--radius-md)] bg-well ring-1 ring-inset ring-hairline focus-within:ring-copper-md"
    >
      <div className="relative flex items-center">
        <Globe className="pointer-events-none absolute left-2 h-3.5 w-3.5 text-ink-3" />
        <input
          type="text"
          data-testid="fetch-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="PDB / UniProt ID"
          title="4-char RCSB PDB ID (e.g. 8WWE) or UniProt ID (e.g. P00533)"
          className="h-full w-40 bg-transparent pl-7 pr-2 text-[12px] text-ink placeholder:text-ink-3 focus:outline-none @max-[2200px]:w-32"
        />
      </div>
      <select
        data-testid="fetch-source-select"
        value={mode}
        onChange={(e) => setMode(e.target.value as FetchSourceMode)}
        title="Source & Assembly Mode"
        className={`${selectCls} max-w-[150px] @max-[2200px]:max-w-[118px] @max-[1500px]:max-w-[84px]`}
      >
        <option value="auto">Auto (BioAsm 1)</option>
        <option value="rcsb_asm">RCSB: Bio Assembly 1</option>
        <option value="rcsb_asym">RCSB: Asym. Unit</option>
        <option value="alphafold">AlphaFold DB (+PAE)</option>
      </select>
      <select
        data-testid="fetch-format-select"
        value={fmt}
        onChange={(e) => setFmt(e.target.value as "cif" | "pdb")}
        title="Preferred Download Format"
        className={selectCls}
      >
        <option value="cif">CIF</option>
        <option value="pdb">PDB</option>
      </select>
      <button
        type="submit"
        data-testid="fetch-submit-btn"
        disabled={loading || !query.trim()}
        className="flex items-center gap-1 border-l border-hairline bg-raised px-2.5 text-[11px] font-semibold text-copper-hi transition-colors hover:bg-lift hover:text-copper-soft disabled:cursor-not-allowed disabled:text-ink-3 disabled:hover:bg-raised"
      >
        {loading && <Loader2 className="h-3 w-3 animate-spin" />}
        Fetch
      </button>
    </form>
  );
}
