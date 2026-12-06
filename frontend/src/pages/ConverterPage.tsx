import { useState } from "react";
import { CheckCircle2, FileCode2, FolderOpen, Play, XCircle } from "lucide-react";
import { convertFiles } from "../lib/api";
import { nativeOpenFiles, nativeOpenFolder } from "../lib/native";
import { NATIVE_ANALYSIS_FILTERS } from "../lib/structureFormats";
import type { ConvertFileResult } from "../types/api";

export default function ConverterPage() {
  const [sourcePaths, setSourcePaths] = useState<string[]>([]);
  const [outputDir, setOutputDir] = useState("");
  const [targetFormat, setTargetFormat] = useState<"pdb" | "cif">("pdb");
  const [decompressOnly, setDecompressOnly] = useState(false);
  const [running, setRunning] = useState(false);
  const [results, setResults] = useState<ConvertFileResult[]>([]);
  const [errorMsg, setErrorMsg] = useState("");

  const pickFiles = async () => {
    const picked = await nativeOpenFiles(NATIVE_ANALYSIS_FILTERS);
    if (picked && picked.length) {
      setSourcePaths(picked);
    }
  };

  const pickSourceFolder = async () => {
    const picked = await nativeOpenFolder();
    if (picked) {
      setSourcePaths([picked]);
    }
  };

  const pickOutDir = async () => {
    const picked = await nativeOpenFolder();
    if (picked) setOutputDir(picked);
  };

  const handleConvert = async () => {
    setErrorMsg("");
    if (!sourcePaths.length || !outputDir.trim()) {
      setErrorMsg("Select input files/folder and an output folder.");
      return;
    }
    setRunning(true);
    try {
      const res = await convertFiles({
        paths: sourcePaths,
        target_format: targetFormat,
        decompress_only: decompressOnly,
        output_dir: outputDir.trim(),
      });
      setResults(res.results);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Conversion failed");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <header>
        <h1 className="text-xl font-bold tracking-tight text-[#f2eae4] flex items-center gap-2">
          <FileCode2 className="h-5 w-5 text-[#c68b59]" />
          Batch Format Converter
        </h1>
        <p className="text-xs text-[#b0a195]">
          Convert between .cif/.mmcif/.bcif/PDBML .xml and legacy .pdb/.pdb1–.pdb9 (with multi-char chain auto-bridging) or batch-decompress .gz archives.
        </p>
      </header>

      <section className="space-y-4 rounded-xl border border-[#362b24] bg-[#161210] p-5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={pickFiles}
            className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
          >
            <FolderOpen className="h-3.5 w-3.5 text-[#d9a06c]" />
            Select Structure Files
          </button>
          <button
            type="button"
            onClick={pickSourceFolder}
            className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
          >
            <FolderOpen className="h-3.5 w-3.5 text-amber-400" />
            Select Input Folder
          </button>
          <span className="text-[#b0a195]">
            {sourcePaths.length ? `${sourcePaths.length} input item(s) selected` : "No inputs selected"}
          </span>
        </div>

        {sourcePaths.length > 0 && (
          <div className="max-h-24 overflow-y-auto rounded-lg border border-[#362b24] bg-[#0e0b0a] p-2 font-mono text-[11px] text-[#b0a195]">
            {sourcePaths.map((p) => (
              <div key={p}>{p}</div>
            ))}
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <label className="block font-medium text-[#b0a195]">Conversion Mode</label>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => {
                  setDecompressOnly(false);
                  setTargetFormat("pdb");
                }}
                className={`rounded-lg px-3 py-1.5 font-medium ${
                  !decompressOnly && targetFormat === "pdb"
                    ? "bg-[#8c5a32] text-[#f2eae4]"
                    : "border border-[#362b24] bg-[#201a16] text-[#b0a195] hover:text-[#f2eae4]"
                }`}
              >
                Convert to .pdb
              </button>
              <button
                type="button"
                onClick={() => {
                  setDecompressOnly(false);
                  setTargetFormat("cif");
                }}
                className={`rounded-lg px-3 py-1.5 font-medium ${
                  !decompressOnly && targetFormat === "cif"
                    ? "bg-[#8c5a32] text-[#f2eae4]"
                    : "border border-[#362b24] bg-[#201a16] text-[#b0a195] hover:text-[#f2eae4]"
                }`}
              >
                Convert to .cif
              </button>
              <button
                type="button"
                onClick={() => setDecompressOnly(true)}
                className={`rounded-lg px-3 py-1.5 font-medium ${
                  decompressOnly
                    ? "bg-[#8c5a32] text-[#f2eae4]"
                    : "border border-[#362b24] bg-[#201a16] text-[#b0a195] hover:text-[#f2eae4]"
                }`}
              >
                Decompress .gz only
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <label className="block font-medium text-[#b0a195]">Output Directory</label>
            <div className="flex gap-2">
              <input
                type="text"
                value={outputDir}
                onChange={(e) => setOutputDir(e.target.value)}
                placeholder="Choose destination folder..."
                className="flex-1 rounded-lg border border-[#362b24] bg-[#0e0b0a] px-3 py-1.5 text-[#f2eae4] placeholder:text-[#7c6d62] focus:border-[#c68b59] focus:outline-none"
              />
              <button
                type="button"
                onClick={pickOutDir}
                className="rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-1.5 font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
              >
                Browse...
              </button>
            </div>
          </div>
        </div>

        <button
          type="button"
          disabled={running}
          onClick={handleConvert}
          className="flex items-center gap-1.5 rounded-lg bg-[#8c5a32] px-4 py-2 font-semibold text-[#f2eae4] hover:bg-[#9e6639] disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" />
          {running ? "Converting..." : "Convert Batch"}
        </button>

        {errorMsg && <div className="text-[#e06c58]">{errorMsg}</div>}
      </section>

      {results.length > 0 && (
        <section className="overflow-hidden rounded-xl border border-[#362b24] bg-[#161210]">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[#362b24] bg-[#120e0c] text-[#b0a195]">
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Source</th>
                <th className="px-4 py-2.5">Output / Notes</th>
              </tr>
            </thead>
            <tbody>
              {results.map((r) => (
                <tr key={r.source} className="border-b border-[#29201b]">
                  <td className="px-4 py-2.5">
                    {r.status === "ok" ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    ) : (
                      <XCircle className="h-4 w-4 text-[#e06c58]" />
                    )}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[#f2eae4]">{r.source}</td>
                  <td className="px-4 py-2.5 text-[#b0a195]">
                    {r.status === "ok" ? (
                      <div>
                        <div className="font-mono text-emerald-300">{r.output}</div>
                        {r.warnings.length > 0 && (
                          <div className="mt-0.5 text-[11px] text-amber-300">
                            {r.warnings.join(" • ")}
                          </div>
                        )}
                      </div>
                    ) : (
                      <span className="text-[#e06c58]">{r.error}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
