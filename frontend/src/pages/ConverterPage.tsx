import { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  FolderOpen,
  Play,
  XCircle,
} from "lucide-react";
import { convertFiles } from "../lib/api";
import { nativeOpenFiles, nativeOpenFolder } from "../lib/native";
import { NATIVE_CONVERTER_FILTERS } from "../lib/structureFormats";
import type { ConvertBatchResponse, ConvertFileResult, ConvertTargetFormat } from "../types/api";

type TargetChoice = ConvertTargetFormat | "decompress";

const TARGET_GROUPS: { group: string; items: { id: TargetChoice; label: string; hint: string }[] }[] = [
  {
    group: "Macromolecular",
    items: [
      { id: "pdb", label: "PDB (.pdb)", hint: "Legacy fixed-column PDB; multi-char chains are auto-bridged to 1 character." },
      { id: "cif", label: "mmCIF (.cif)", hint: "PDBx/mmCIF: full precision, long chain IDs, any atom count." },
      { id: "mmcif", label: "mmCIF (.mmcif)", hint: "Same as .cif with the .mmcif extension." },
      { id: "bcif", label: "BinaryCIF (.bcif)", hint: "Compact binary mmCIF (MessagePack) used by RCSB / Mol*." },
      { id: "xml", label: "PDBML (.xml)", hint: "PDBx XML (PDBML) atom_site and metadata categories." },
    ],
  },
  {
    group: "Small molecule / docking",
    items: [
      { id: "mol2", label: "Tripos MOL2 (.mol2)", hint: "SYBYL atom types, partial charges, bonds and substructures." },
      { id: "sdf", label: "MDL SDF (.sdf)", hint: "Multi-molecule SD file: bond orders, formal charges, properties." },
      { id: "mol", label: "MDL Molfile (.mol)", hint: "One molecule per file (multi-record input is split)." },
      { id: "pdbqt", label: "AutoDock PDBQT (.pdbqt)", hint: "Rigid PDBQT with partial charges and AutoDock4 atom types." },
    ],
  },
  {
    group: "Electrostatics / MD",
    items: [
      { id: "pqr", label: "PQR (.pqr)", hint: "Per-atom charge and radius for APBS / PDB2PQR workflows." },
      { id: "gro", label: "GROMACS (.gro)", hint: "Coordinates in nm with periodic box (triclinic supported)." },
      { id: "xyz", label: "XYZ (.xyz)", hint: "Elements and Cartesian coordinates (extended-XYZ lattice if a box exists)." },
    ],
  },
  {
    group: "Compression",
    items: [{ id: "decompress", label: "Decompress .gz only", hint: "Validate and write the uncompressed file unchanged." }],
  },
];

const ALL_TARGETS = TARGET_GROUPS.flatMap((g) => g.items);

type Filter = "all" | "errors" | "warnings";

function baseName(p: string): string {
  return p.split(/[\\/]/).pop() || p;
}

export default function ConverterPage() {
  const [sourcePaths, setSourcePaths] = useState<string[]>([]);
  const [outputDir, setOutputDir] = useState("");
  const [target, setTarget] = useState<TargetChoice>("cif");
  const [compressOutput, setCompressOutput] = useState(false);
  const [running, setRunning] = useState(false);
  const [report, setReport] = useState<ConvertBatchResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const targetInfo = ALL_TARGETS.find((t) => t.id === target);
  const decompressOnly = target === "decompress";

  const pickFiles = async () => {
    const picked = await nativeOpenFiles(NATIVE_CONVERTER_FILTERS);
    if (picked && picked.length) setSourcePaths(picked);
  };
  const pickSourceFolder = async () => {
    const picked = await nativeOpenFolder();
    if (picked) setSourcePaths([picked]);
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
    setReport(null);
    setExpanded(new Set());
    try {
      const res = await convertFiles({
        paths: sourcePaths,
        target_format: decompressOnly ? "pdb" : (target as ConvertTargetFormat),
        decompress_only: decompressOnly,
        compress_output: !decompressOnly && compressOutput,
        output_dir: outputDir.trim(),
      });
      setReport(res);
      setFilter(res.failed > 0 ? "errors" : "all");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Conversion failed");
    } finally {
      setRunning(false);
    }
  };

  const visible = useMemo<ConvertFileResult[]>(() => {
    if (!report) return [];
    if (filter === "errors") return report.results.filter((r) => r.status === "error");
    if (filter === "warnings") return report.results.filter((r) => r.status === "ok" && r.warnings.length > 0);
    return report.results;
  }, [report, filter]);

  const toggle = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const card = "rounded-xl border border-[#362b24] bg-[#161210]";
  const btn =
    "flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]";

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <header>
        <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-[#f2eae4]">
          <FileCode2 className="h-5 w-5 text-[#c68b59]" />
          Batch Format Converter
        </h1>
        <p className="text-xs text-[#b0a195]">
          PDB · mmCIF · BinaryCIF · PDBML · MOL2 · SDF/MOL · PDBQT · PQR · GRO · XYZ (each also .gz). Every output is
          re-read and checked against the source before it is written.
        </p>
      </header>

      <section className={`${card} space-y-4 p-5 text-xs`}>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={pickFiles} className={btn}>
            <FolderOpen className="h-3.5 w-3.5 text-[#d9a06c]" />
            Select Files
          </button>
          <button type="button" onClick={pickSourceFolder} className={btn}>
            <FolderOpen className="h-3.5 w-3.5 text-amber-400" />
            Select Folder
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
            <label htmlFor="conv-target" className="block font-medium text-[#b0a195]">
              Target Format
            </label>
            <select
              id="conv-target"
              data-testid="converter-target-select"
              value={target}
              onChange={(e) => setTarget(e.target.value as TargetChoice)}
              className="w-full rounded-lg border border-[#362b24] bg-[#0e0b0a] px-3 py-2 text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
            >
              {TARGET_GROUPS.map((g) => (
                <optgroup key={g.group} label={g.group}>
                  {g.items.map((it) => (
                    <option key={it.id} value={it.id}>
                      {it.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            {targetInfo && <p className="text-[11px] text-[#8a7b70]">{targetInfo.hint}</p>}
            <label
              className={`flex items-center gap-2 ${decompressOnly ? "opacity-40" : "text-[#d8cbc0]"}`}
              title="Write <name>.<format>.gz instead of an uncompressed file"
            >
              <input
                type="checkbox"
                disabled={decompressOnly}
                checked={compressOutput && !decompressOnly}
                onChange={(e) => setCompressOutput(e.target.checked)}
                className="h-3.5 w-3.5 accent-[#c68b59]"
              />
              Compress output (.gz)
            </label>
          </div>

          <div className="space-y-2">
            <label className="block font-medium text-[#b0a195]">Output Directory</label>
            <p className="text-[11px] text-[#bcac9d]">Existing files are preserved, even in the input folder. Conflicting names get _1, _2, and so on.</p>
            <div className="flex gap-2">
              <input
                type="text"
                value={outputDir}
                onChange={(e) => setOutputDir(e.target.value)}
                placeholder="Choose destination folder..."
                className="flex-1 rounded-lg border border-[#362b24] bg-[#0e0b0a] px-3 py-1.5 text-[#f2eae4] placeholder:text-[#7c6d62] focus:border-[#c68b59] focus:outline-none"
              />
              <button type="button" onClick={pickOutDir} className={btn}>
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
          {running ? "Converting…" : decompressOnly ? "Decompress Batch" : `Convert Batch → .${target}${compressOutput ? ".gz" : ""}`}
        </button>

        {errorMsg && <div className="text-[#e06c58]">{errorMsg}</div>}
      </section>

      {report && (
        <section data-testid="converter-summary" className={`${card} space-y-3 p-4 text-xs`}>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            {[
              { label: "Files", value: report.total, tone: "text-[#f2eae4]" },
              { label: "Converted", value: report.succeeded, tone: "text-emerald-300" },
              { label: "Failed", value: report.failed, tone: report.failed ? "text-[#e06c58]" : "text-[#f2eae4]" },
              { label: "With warnings", value: report.with_warnings ?? 0, tone: "text-amber-300" },
              { label: "Atoms written", value: (report.atoms_written ?? 0).toLocaleString(), tone: "text-[#f2eae4]" },
            ].map((k) => (
              <div key={k.label} className="rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2">
                <div className="text-[10px] uppercase tracking-wider text-[#8a7b70]">{k.label}</div>
                <div className={`text-lg font-semibold tabular-nums ${k.tone}`}>{k.value}</div>
              </div>
            ))}
          </div>
          <div className="text-[11px] text-[#8a7b70]">
            Target: <span className="text-[#d8cbc0]">{report.target_format}{report.compressed ? " (.gz)" : ""}</span> · Output
            folder: <span className="font-mono text-[#d8cbc0]">{report.output_dir}</span>
          </div>
          {(report.common_warnings?.length ?? 0) > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5">
              <div className="mb-1 flex items-center gap-1.5 font-medium text-amber-200">
                <AlertTriangle className="h-3.5 w-3.5" /> Notes across the batch
              </div>
              <ul className="space-y-0.5 text-[11px] text-amber-100/80">
                {report.common_warnings!.map((w) => (
                  <li key={w.warning}>
                    <span className="tabular-nums text-amber-300">{w.count}×</span> {w.warning}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {report && report.results.length > 0 && (
        <section className={`${card} overflow-hidden`}>
          <div className="flex items-center gap-1 border-b border-[#362b24] bg-[#120e0c] px-3 py-2 text-xs">
            {(["all", "errors", "warnings"] as Filter[]).map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFilter(f)}
                className={`rounded px-2.5 py-1 capitalize ${
                  filter === f ? "bg-[#8c5a32] text-[#f2eae4]" : "text-[#b0a195] hover:text-[#f2eae4]"
                }`}
              >
                {f}
              </button>
            ))}
            <span className="ml-auto text-[11px] text-[#8a7b70]">
              {visible.length} of {report.results.length}
            </span>
          </div>
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[#362b24] text-[#b0a195]">
                <th className="w-8 px-3 py-2" />
                <th className="px-3 py-2">Source</th>
                <th className="px-3 py-2">Conversion</th>
                <th className="px-3 py-2 text-right">Atoms</th>
                <th className="px-3 py-2">Output / Notes</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((r) => {
                const key = r.source;
                const open = expanded.has(key);
                const hasNotes = r.warnings.length > 0;
                return (
                  <tr key={key} className="border-b border-[#29201b] align-top">
                    <td className="px-3 py-2">
                      {r.status === "error" ? (
                        <XCircle className="h-4 w-4 text-[#e06c58]" />
                      ) : hasNotes ? (
                        <AlertTriangle className="h-4 w-4 text-amber-300" />
                      ) : (
                        <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                      )}
                    </td>
                    <td className="px-3 py-2 font-mono text-[#f2eae4]" title={r.source}>
                      {baseName(r.source)}
                    </td>
                    <td className="px-3 py-2 text-[#b0a195]">
                      {r.source_format || "?"} → {r.target_format || "—"}
                      {(r.records ?? 1) > 1 && <span className="ml-1 text-[#8a7b70]">({r.records} records)</span>}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-[#d8cbc0]">
                      {r.status === "ok" ? (r.atoms ?? 0).toLocaleString() : "—"}
                    </td>
                    <td className="px-3 py-2 text-[#b0a195]">
                      {r.status === "ok" ? (
                        <div>
                          {(r.outputs?.length ? r.outputs : [r.output]).map((o) => (
                            <div key={o} className="font-mono text-emerald-300" title={o}>
                              {baseName(o)}
                            </div>
                          ))}
                          {hasNotes && (
                            <button
                              type="button"
                              onClick={() => toggle(key)}
                              className="mt-0.5 flex items-center gap-0.5 text-[11px] text-amber-300 hover:text-amber-200"
                            >
                              {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                              {r.warnings.length} note{r.warnings.length > 1 ? "s" : ""}
                            </button>
                          )}
                          {open && (
                            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-amber-100/80">
                              {r.warnings.map((w) => (
                                <li key={w}>{w}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      ) : (
                        <span className="text-[#e06c58]">{r.error}</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
