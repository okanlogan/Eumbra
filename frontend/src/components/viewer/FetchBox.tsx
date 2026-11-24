import { useState } from "react";
import { Globe, Loader2 } from "lucide-react";
import { fetchRemoteStructure } from "../../lib/api";

interface FetchBoxProps {
  onLoaded: (res: {
    source: string;
    id: string;
    filename: string;
    format: string;
    data: string;
    organism?: string;
    gene?: string;
  }) => void;
  onError: (msg: string) => void;
}

export default function FetchBox({ onLoaded, onError }: FetchBoxProps) {
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);

  const handleFetch = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setLoading(true);
    onError("");
    try {
      const res = await fetchRemoteStructure(q);
      onLoaded(res);
      setQuery("");
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to fetch structure");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleFetch} className="flex items-center gap-1">
      <div className="relative">
        <Globe className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-[#b0a195]" />
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="PDB / UniProt ID"
          className="w-36 border border-[#362b24] bg-[#0e0b0a] py-1 pl-6 pr-2 text-[11px] text-[#f2eae4] placeholder:text-[#7c6d62] focus:border-[#c68b59] focus:outline-none"
        />
      </div>
      <button
        type="submit"
        disabled={loading || !query.trim()}
        className="flex items-center gap-1 border border-[#362b24] bg-[#201a16] px-2.5 py-1 text-[11px] font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e] disabled:opacity-40"
      >
        {loading && <Loader2 className="h-3 w-3 animate-spin" />}
        Fetch
      </button>
    </form>
  );
}
