import { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  FolderOpen,
  Loader2,
  Play,
  Upload,
  XCircle,
} from "lucide-react";
import { Badge, buttonClass, PageHeader, Segmented, StatTile, surfaceClass } from "../components/ui";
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

  const stageState = {
    source: sourcePaths.length ? "done" : "active",
    target: sourcePaths.length ? (report ? "done" : "active") : "todo",
    results: running ? "active" : report ? "done" : "todo",
  } as const;
  const stageBadge = (state: "todo" | "active" | "done") =>
    state === "done" ? (
      <Badge tone="ok" dot>Done</Badge>
    ) : state === "active" ? (
      <Badge tone="copper" dot>Ready</Badge>
    ) : (
      <Badge>Waiting</Badge>
    );
  const stageHeader = (n: number, title: string, state: "todo" | "active" | "done") => (
    <div className="flex items-center gap-2.5 border-b border-hairline px-4 py-2.5">
      <span
        className={`flex h-5 w-5 items-center justify-center rounded-full font-mono text-[10px] font-semibold ring-1 ring-inset ${
          state === "done"
            ? "bg-ok/10 text-ok ring-ok/30"
            : state === "active"
              ? "bg-copper-wash text-copper-hi ring-copper-glow"
              : "bg-well text-ink-3 ring-hairline"
        }`}
      >
        {n}
      </span>
      <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-2">{title}</span>
      <span className="ml-auto">{stageBadge(state)}</span>
    </div>
  );
  const fieldCls =
    "h-8 w-full rounded-[var(--radius-md)] bg-well px-3 text-[12px] text-ink ring-1 ring-inset ring-hairline placeholder:text-ink-3 focus:outline-none focus:ring-copper-md";

  return (
    <div className="mx-auto flex max-w-[1280px] flex-col gap-4 p-5">
      <PageHeader
        icon={<FileCode2 />}
        title="Batch Format Converter"
        subtitle="PDB · mmCIF · BinaryCIF · PDBML · MOL2 · SDF/MOL · PDBQT · PQR · GRO · XYZ (each also .gz). Every output is re-read and checked against the source before it is written."
      />

      <div className="grid grid-cols-1 gap-4 text-xs lg:grid-cols-2">
        {/* Stage 1: source */}
        <section className={surfaceClass("panel", "flex flex-col overflow-hidden")}>
          {stageHeader(1, "Source", stageState.source)}
          <div className="flex flex-1 flex-col gap-3 p-4">
            <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-[var(--radius-md)] border border-dashed border-line bg-well px-4 py-6 text-center">
              <span className="flex h-10 w-10 items-center justify-center rounded-[var(--radius-md)] bg-copper-wash text-copper-hi ring-1 ring-inset ring-copper-glow">
                <Upload className="h-[18px] w-[18px]" />
              </span>
              <div>
                <div className="text-[12px] font-medium text-ink">
                  {sourcePaths.length ? `${sourcePaths.length} input item(s) selected` : "No inputs selected"}
                </div>
                <div className="mt-0.5 text-[11px] text-ink-3">Choose structure files or a whole folder.</div>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-2">
                <button type="button" onClick={pickFiles} className={buttonClass("secondary", "md")}>
                  <FolderOpen className="h-3.5 w-3.5 text-copper-hi" />
                  Select Files
                </button>
                <button type="button" onClick={pickSourceFolder} className={buttonClass("secondary", "md")}>
                  <FolderOpen className="h-3.5 w-3.5 text-ink-3" />
                  Select Folder
                </button>
              </div>
            </div>
            {sourcePaths.length > 0 && (
              <div className="max-h-28 overflow-y-auto rounded-[var(--radius-md)] bg-well p-2 font-mono text-[11px] text-ink-2 shadow-[var(--shadow-inset)]">
                {sourcePaths.map((p) => (
                  <div key={p} className="truncate" title={p}>
                    {p}
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Stage 2: target */}
        <section className={surfaceClass("panel", "flex flex-col overflow-hidden")}>
          {stageHeader(2, "Target", stageState.target)}
          <div className="flex flex-1 flex-col gap-4 p-4">
            <div className="space-y-1.5">
              <label htmlFor="conv-target" className="block text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-3">
                Target Format
              </label>
              <select
                id="conv-target"
                data-testid="converter-target-select"
                value={target}
                onChange={(e) => setTarget(e.target.value as TargetChoice)}
                className={fieldCls}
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
              {targetInfo && <p className="text-[11px] text-ink-3">{targetInfo.hint}</p>}
              <label
                className={`flex items-center gap-2 pt-1 ${decompressOnly ? "opacity-40" : "text-ink-2"}`}
                title="Write <name>.<format>.gz instead of an uncompressed file"
              >
                <input
                  type="checkbox"
                  disabled={decompressOnly}
                  checked={compressOutput && !decompressOnly}
                  onChange={(e) => setCompressOutput(e.target.checked)}
                  className="h-3.5 w-3.5 accent-copper"
                />
                Compress output (.gz)
              </label>
            </div>

            <div className="space-y-1.5">
              <label className="block text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-3">Output Directory</label>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={outputDir}
                  onChange={(e) => setOutputDir(e.target.value)}
                  placeholder="Destination folder"
                  className={`${fieldCls} font-mono`}
                />
                <button type="button" onClick={pickOutDir} className={buttonClass("secondary", "md")}>
                  Browse…
                </button>
              </div>
              <p className="text-[11px] text-ink-3">Existing files are preserved, even in the input folder. Conflicting names get _1, _2, and so on.</p>
            </div>

            <div className="mt-auto space-y-2 border-t border-hairline pt-3">
              <button
                type="button"
                disabled={running}
                onClick={handleConvert}
                className={buttonClass("primary", "md", "w-full")}
              >
                {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                {running ? "Converting…" : decompressOnly ? "Decompress Batch" : `Convert Batch → .${target}${compressOutput ? ".gz" : ""}`}
              </button>
              {errorMsg && (
                <div className="flex items-center gap-2 rounded-[var(--radius-md)] bg-danger-wash px-3 py-2 text-ink ring-1 ring-inset ring-danger-line/60">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-danger" />
                  {errorMsg}
                </div>
              )}
            </div>
          </div>
        </section>
      </div>

      {/* Stage 3: results */}
      {report && (
        <section data-testid="converter-summary" className={surfaceClass("panel", "overflow-hidden text-xs")}>
          {stageHeader(3, "Results", stageState.results)}
          <div className="space-y-3 p-4">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
              {[
                { label: "Files", value: report.total, tone: "text-ink", accent: "bg-copper" },
                { label: "Converted", value: report.succeeded, tone: "text-ok", accent: "bg-ok" },
                { label: "Failed", value: report.failed, tone: report.failed ? "text-danger" : "text-ink", accent: report.failed ? "bg-danger" : "bg-line" },
                { label: "With warnings", value: report.with_warnings ?? 0, tone: "text-warn", accent: "bg-warn" },
                { label: "Atoms written", value: (report.atoms_written ?? 0).toLocaleString(), tone: "text-ink", accent: "bg-info" },
              ].map((k) => (
                <StatTile
                  key={k.label}
                  label={k.label}
                  accent={k.accent}
                  value={<span className={`readout ${k.tone}`}>{k.value}</span>}
                />
              ))}
            </div>
            <div className="text-[11px] text-ink-3">
              Target: <span className="text-ink">{report.target_format}{report.compressed ? " (.gz)" : ""}</span> · Output
              folder: <span className="font-mono text-ink">{report.output_dir}</span>
            </div>
            {(report.common_warnings?.length ?? 0) > 0 && (
              <div className="rounded-[var(--radius-md)] bg-warn/10 p-2.5 ring-1 ring-inset ring-warn/30">
                <div className="mb-1 flex items-center gap-1.5 font-medium text-warn">
                  <AlertTriangle className="h-3.5 w-3.5" /> Notes across the batch
                </div>
                <ul className="space-y-0.5 text-[11px] text-ink-2">
                  {report.common_warnings!.map((w) => (
                    <li key={w.warning}>
                      <span className="tabular-nums text-warn">{w.count}×</span> {w.warning}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>
      )}

      {report && report.results.length > 0 && (
        <section className={surfaceClass("panel", "overflow-hidden")}>
          <div className="flex items-center gap-2 border-b border-hairline px-3 py-2 text-xs">
            <Segmented
              ariaLabel="Result filter"
              value={filter}
              onChange={setFilter}
              options={(["all", "errors", "warnings"] as Filter[]).map((f) => ({
                value: f,
                label: f === "all" ? "All" : f === "errors" ? "Errors" : "Warnings",
              }))}
            />
            <span className="ml-auto font-mono text-[11px] text-ink-3">
              {visible.length} of {report.results.length}
            </span>
          </div>
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-hairline bg-raised text-[11px] text-ink-2">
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
                  <tr key={key} className="border-b border-hairline-soft align-top transition-colors hover:bg-raised">
                    <td className="px-3 py-2">
                      {r.status === "error" ? (
                        <XCircle className="h-4 w-4 text-danger" />
                      ) : hasNotes ? (
                        <AlertTriangle className="h-4 w-4 text-warn" />
                      ) : (
                        <CheckCircle2 className="h-4 w-4 text-ok" />
                      )}
                    </td>
                    <td className="px-3 py-2 font-mono text-ink" title={r.source}>
                      {baseName(r.source)}
                    </td>
                    <td className="px-3 py-2 text-ink-2">
                      {r.source_format || "?"} → {r.target_format || "—"}
                      {(r.records ?? 1) > 1 && <span className="ml-1 text-ink-3">({r.records} records)</span>}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-ink">
                      {r.status === "ok" ? (r.atoms ?? 0).toLocaleString() : "—"}
                    </td>
                    <td className="px-3 py-2 text-ink-2">
                      {r.status === "ok" ? (
                        <div>
                          {(r.outputs?.length ? r.outputs : [r.output]).map((o) => (
                            <div key={o} className="font-mono text-ok" title={o}>
                              {baseName(o)}
                            </div>
                          ))}
                          {hasNotes && (
                            <button
                              type="button"
                              onClick={() => toggle(key)}
                              className="mt-0.5 flex items-center gap-0.5 text-[11px] text-warn hover:text-ink"
                            >
                              {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                              {r.warnings.length} note{r.warnings.length > 1 ? "s" : ""}
                            </button>
                          )}
                          {open && (
                            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-ink-2">
                              {r.warnings.map((w) => (
                                <li key={w}>{w}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      ) : (
                        <span className="text-danger">{r.error}</span>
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
