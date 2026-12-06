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

  return (
    <form onSubmit={handleFetch} className="flex items-center gap-1" data-testid="fetch-form">
      <div className="relative">
        <Globe className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-[#b0a195]" />
        <input
          type="text"
          data-testid="fetch-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="PDB / UniProt ID"
          title="4-char RCSB PDB ID (e.g. 8WWE) or UniProt ID (e.g. P00533)"
          className="w-28 border border-[#362b24] bg-[#0e0b0a] py-1 pl-6 pr-1.5 text-[11px] text-[#f2eae4] placeholder:text-[#7c6d62] focus:border-[#c68b59] focus:outline-none"
        />
      </div>
      <select
        data-testid="fetch-source-select"
        value={mode}
        onChange={(e) => setMode(e.target.value as FetchSourceMode)}
        title="Source & Assembly Mode"
        className="border border-[#362b24] bg-[#0e0b0a] px-1.5 py-1 text-[10px] text-[#d6c8bd] focus:border-[#c68b59] focus:outline-none"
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
        className="border border-[#362b24] bg-[#0e0b0a] px-1 py-1 text-[10px] text-[#d6c8bd] focus:border-[#c68b59] focus:outline-none"
      >
        <option value="cif">CIF</option>
        <option value="pdb">PDB</option>
      </select>
      <button
        type="submit"
        data-testid="fetch-submit-btn"
        disabled={loading || !query.trim()}
        className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-[11px] font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e] disabled:opacity-40"
      >
        {loading && <Loader2 className="h-3 w-3 animate-spin" />}
        Fetch
      </button>
    </form>
  );
}
