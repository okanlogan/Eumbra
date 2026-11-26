import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowUpDown,
  Box,
  ChevronDown,
  ChevronRight,
  Download,
  FileArchive,
  Files,
  FolderOpen,
  Play,
  Sparkles,
  Upload,
} from "lucide-react";
import ChartsPanel from "../components/ChartsPanel";
import SubunitTopologyDiagram from "../components/SubunitTopologyDiagram";
import {
  exportDataAsBlob,
  exportDataToPath,
  fetchHealth,
  fetchCorrectedModel,
  fetchJob,
  startBatch,
  uploadFiles,
} from "../lib/api";
import {
  nativeOpenFiles,
  nativeOpenFolder,
  nativeSaveFile,
  triggerBlobDownload,
} from "../lib/native";
import type { BatchJob, PairResult } from "../types/api";

type SortKey =
  | "pdb_id"
  | "chain_count"
  | "per_chain_tm_mean"
  | "complex_tm"
  | "per_chain_rmsd_mean"
  | "complex_rmsd"
  | "native_complex_sasa"
  | "native_interface_sasa";

async function collectDroppedFiles(
  dataTransfer: DataTransfer
): Promise<{ files: File[]; relativePaths: string[] }> {
  const files: File[] = [];
  const relativePaths: string[] = [];

  const readEntry = async (entry: any, prefix: string): Promise<void> => {
    if (entry.isFile) {
      const f: File = await new Promise((res, rej) => entry.file(res, rej));
      files.push(f);
      relativePaths.push(prefix ? `${prefix}/${f.name}` : f.name);
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      const entries: any[] = [];
      while (true) {
        const batch: any[] = await new Promise((res, rej) => reader.readEntries(res, rej));
        if (!batch.length) break;
        entries.push(...batch);
      }
      const nextPrefix = prefix ? `${prefix}/${entry.name}` : entry.name;
      for (const child of entries) {
        await readEntry(child, nextPrefix);
      }
    }
  };

  const items = Array.from(dataTransfer.items || []);
  const entries = items
    .map((it) => (it as any).webkitGetAsEntry?.())
    .filter(Boolean);

  if (entries.length > 0 && entries.some((e: any) => e.isDirectory)) {
    for (const e of entries) {
      await readEntry(e, "");
    }
    return { files, relativePaths };
  }

  const plainFiles = Array.from(dataTransfer.files || []);
  return {
    files: plainFiles,
    relativePaths: plainFiles.map((f) => f.name),
  };
}

export default function BatchAnalysisPage() {
  const navigate = useNavigate();
  const [job, setJob] = useState<BatchJob | null>(null);
  const [jobId, setJobId] = useState<string>(() => sessionStorage.getItem("eumbra_last_job_id") || "");
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [exportNote, setExportNote] = useState("");
  const [expandedPairs, setExpandedPairs] = useState<Record<string, boolean>>({});
  const [correctedNote, setCorrectedNote] = useState<Record<string, string>>({});

  const handleSaveCorrected = async (row: PairResult) => {
    if (!job) return;
    const base = (row.model_path.split(/[\\/]/).pop() || "model").replace(/(\.(cif|mmcif|pdb|ent))?(\.gz)?$/i, "");
    const defaultName = `${base}_corrected.pdb`;
    try {
      const chosen = await nativeSaveFile(defaultName, ["PDB Structure (*.pdb)", "mmCIF Structure (*.cif)"]);
      if (chosen === null || chosen === "") return; // dialog cancelled
      if (chosen === undefined) {
        const res = await fetchCorrectedModel({ job_id: job.job_id, pair_id: row.pair_id, format: "pdb" });
        triggerBlobDownload(new Blob([res.data], { type: "chemical/x-pdb" }), res.filename);
        setCorrectedNote((p) => ({ ...p, [row.pair_id]: `Downloaded ${res.filename} (${res.description})` }));
      } else {
        const res = await fetchCorrectedModel({ job_id: job.job_id, pair_id: row.pair_id, output_path: chosen });
        setCorrectedNote((p) => ({ ...p, [row.pair_id]: `Saved ${res.path} (${res.description})` }));
      }
    } catch (err) {
      setCorrectedNote((p) => ({ ...p, [row.pair_id]: err instanceof Error ? `Error: ${err.message}` : "Error" }));
    }
  };
  const [sortKey, setSortKey] = useState<SortKey>("pdb_id");
  const [sortAsc, setSortAsc] = useState(true);
  const [sampleAvailable, setSampleAvailable] = useState(false);

  const zipInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const filesInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((h) => {
        if (active) setSampleAvailable(Boolean(h.sample_available));
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!jobId) return;
    let active = true;
    let timer: number | undefined;

    const poll = async () => {
      try {
        const data = await fetchJob(jobId);
        if (!active) return;
        setJob(data);
        if (data.status === "queued" || data.status === "running") {
          timer = window.setTimeout(poll, 500);
        } else {
          setBusy(false);
        }
      } catch (err) {
        if (!active) return;
        setBusy(false);
        setErrorMsg(err instanceof Error ? err.message : "Failed to fetch job status");
      }
    };

    poll();
    return () => {
      active = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId]);

  const launchJob = async (
    payload: Parameters<typeof startBatch>[0]
  ) => {
    setErrorMsg("");
    setExportNote("");
    setBusy(true);
    try {
      const res = await startBatch(payload);
      sessionStorage.setItem("eumbra_last_job_id", res.job_id);
      setJobId(res.job_id);
    } catch (err) {
      setBusy(false);
      setErrorMsg(err instanceof Error ? err.message : "Failed to start batch");
    }
  };

  const handleChooseZip = async () => {
    const picked = await nativeOpenFiles(["ZIP Archives (*.zip)"]);
    if (picked !== null) {
      if (picked.length > 0) {
        await launchJob({ source_type: "zip", path: picked[0] });
      }
      return;
    }
    zipInputRef.current?.click();
  };

  const handleChooseFolder = async () => {
    const picked = await nativeOpenFolder();
    if (picked !== null) {
      if (picked) {
        await launchJob({ source_type: "folder", path: picked });
      }
      return;
    }
    // Browser fallback if not in native window
    if (window.pywebview?.api) return;
    folderInputRef.current?.click();
  };

  const handleChooseTwoFiles = async () => {
    const picked = await nativeOpenFiles([
      "Structure Files (*.pdb;*.ent;*.cif;*.mmcif;*.pdb.gz;*.cif.gz;*.ent.gz)",
    ]);
    if (picked !== null) {
      if (picked.length >= 2) {
        await launchJob({ source_type: "files", paths: picked });
      } else if (picked.length === 1) {
        setErrorMsg("Please select at least 2 structure files (Native and Model).");
      }
      return;
    }
    filesInputRef.current?.click();
  };

  const handleUploadAndRun = async (files: File[], relPaths?: string[]) => {
    if (!files.length) return;
    setErrorMsg("");
    setBusy(true);
    try {
      const up = await uploadFiles(files, relPaths);
      await launchJob({ source_type: "upload", upload_id: up.upload_id });
    } catch (err) {
      setBusy(false);
      setErrorMsg(err instanceof Error ? err.message : "Upload failed");
    }
  };

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const { files, relativePaths } = await collectDroppedFiles(e.dataTransfer);
    await handleUploadAndRun(files, relativePaths);
  };

  const handleExport = async (kind: "xlsx" | "csv") => {
    if (!job) return;
    setExportNote("");
    const ext = kind === "xlsx" ? "xlsx" : "csv";
    const defaultName = `eumbra_${job.job_id}.${ext}`;
    const filters =
      kind === "xlsx" ? ["Excel Workbook (*.xlsx)"] : ["CSV Spreadsheet (*.csv)"];

    const chosenPath = await nativeSaveFile(defaultName, filters);
    try {
      if (chosenPath === undefined) {
        const blob = await exportDataAsBlob(kind, job.job_id);
        triggerBlobDownload(blob, defaultName);
        setExportNote(`Downloaded ${defaultName}`);
      } else if (chosenPath) {
        const res = await exportDataToPath(kind, job.job_id, chosenPath);
        setExportNote(`Saved clean ${ext.toUpperCase()} dataset to ${res.path}`);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Export failed");
    }
  };

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortAsc(!sortAsc);
    } else {
      setSortKey(key);
      setSortAsc(key === "pdb_id");
    }
  };

  const groupedResults = useMemo(() => {
    if (!job) return [];
    const groups = new Map<string, PairResult[]>();
    for (const r of job.results) {
      const arr = groups.get(r.category) || [];
      arr.push(r);
      groups.set(r.category, arr);
    }
    return Array.from(groups.entries()).map(([category, items]) => {
      const sorted = [...items].sort((a, b) => {
        const va = a[sortKey];
        const vb = b[sortKey];
        if (typeof va === "string" && typeof vb === "string") {
          return sortAsc ? va.localeCompare(vb) : vb.localeCompare(va);
        }
        const na = typeof va === "number" ? va : -Infinity;
        const nb = typeof vb === "number" ? vb : -Infinity;
        return sortAsc ? na - nb : nb - na;
      });
      const ok = sorted.filter((x) => x.status === "ok");
      const avg = (fn: (r: PairResult) => number | null) => {
        const vals = ok.map(fn).filter((v): v is number => v !== null);
        return vals.length ? vals.reduce((s, v) => s + v, 0) / vals.length : null;
      };
      return {
        category,
        items: sorted,
        avgPerChainTm: avg((r) => r.per_chain_tm_mean),
        avgComplexTm: avg((r) => r.complex_tm),
        avgPerChainRmsd: avg((r) => r.per_chain_rmsd_mean),
        avgComplexRmsd: avg((r) => r.complex_rmsd),
        avgNativeSasa: avg((r) => r.native_complex_sasa),
        avgIfaceSasa: avg((r) => r.native_interface_sasa),
      };
    });
  }, [job, sortKey, sortAsc]);

  const kpis = useMemo(() => {
    const ok = (job?.results || []).filter((r) => r.status === "ok");
    if (!ok.length) {
      return { count: 0, meanTm: null, meanRmsd: null, pctGood: null };
    }
    const tms = ok.map((r) => r.complex_tm).filter((v): v is number => v !== null);
    const rmsds = ok.map((r) => r.complex_rmsd).filter((v): v is number => v !== null);
    const meanTm = tms.reduce((a, b) => a + b, 0) / tms.length;
    const meanRmsd = rmsds.reduce((a, b) => a + b, 0) / rmsds.length;
    const pctGood = (tms.filter((v) => v > 0.5).length / tms.length) * 100;
    return { count: ok.length, meanTm, meanRmsd, pctGood };
  }, [job]);

  const progressPct = job && job.total > 0 ? Math.round((job.completed / job.total) * 100) : 0;

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#f2eae4]">
            Structural Benchmark &amp; Batch Analysis
          </h1>
          <p className="text-xs text-[#b0a195]">
            Smart Native/Model pairing, USalign Complex &amp; Per-Chain TM-score, BLOSUM62+Kabsch RMSD, and Shrake-Rupley SASA.
          </p>
        </div>
        {job && job.results.length > 0 && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => handleExport("xlsx")}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              <Download className="h-3.5 w-3.5" />
              Export Excel (.xlsx)
            </button>
            <button
              type="button"
              onClick={() => handleExport("csv")}
              className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3.5 py-2 text-xs font-semibold text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
            >
              <Download className="h-3.5 w-3.5" />
              Export CSV
            </button>
          </div>
        )}
      </header>

      {/* Input Panel */}
      <section
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
        className={`rounded-xl border-2 border-dashed p-5 transition ${
          dragOver
            ? "border-[#c68b59] bg-[#c68b59]/[0.14]"
            : "border-[#362b24] bg-[#161210]"
        }`}
      >
        <div className="flex flex-col items-center justify-between gap-4 md:flex-row">
          <div className="flex items-center gap-3.5">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#c68b59]/[0.18] text-[#c68b59]">
              <Upload className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-semibold text-[#f2eae4]">
                Drop a categorized ZIP archive, folder, or structure pair here
              </div>
              <div className="text-xs text-[#b0a195]">
                Supports .pdb, .ent, .cif, .mmcif, and .gz • Auto-matches PDB IDs &amp; AF/fold_ models case-insensitively
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleChooseZip}
              className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e] disabled:opacity-50"
            >
              <FileArchive className="h-3.5 w-3.5 text-amber-400" />
              Choose ZIP
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleChooseFolder}
              className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e] disabled:opacity-50"
            >
              <FolderOpen className="h-3.5 w-3.5 text-[#d9a06c]" />
              Choose Folder
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleChooseTwoFiles}
              className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e] disabled:opacity-50"
            >
              <Files className="h-3.5 w-3.5 text-emerald-400" />
              Choose 2 Files
            </button>
            {sampleAvailable && (
              <button
                type="button"
                disabled={busy}
                onClick={() => launchJob({ source_type: "sample" })}
                className="flex items-center gap-1.5 rounded-lg bg-[#8c5a32] px-3.5 py-2 text-xs font-semibold text-[#f2eae4] hover:bg-[#9e6639] disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Load Sample (Part III.zip)
              </button>
            )}
          </div>
        </div>

        {/* Hidden browser fallbacks */}
        <input
          ref={zipInputRef}
          type="file"
          accept=".zip"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) handleUploadAndRun([f]);
            e.target.value = "";
          }}
        />
        <input
          ref={folderInputRef}
          type="file"
          // @ts-expect-error webkitdirectory is non-standard
          webkitdirectory=""
          multiple
          className="hidden"
          onChange={(e) => {
            const list = Array.from(e.target.files || []);
            if (list.length) {
              handleUploadAndRun(
                list,
                list.map((f) => f.webkitRelativePath || f.name)
              );
            }
            e.target.value = "";
          }}
        />
        <input
          ref={filesInputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => {
            const list = Array.from(e.target.files || []);
            if (list.length >= 2) handleUploadAndRun(list);
            e.target.value = "";
          }}
        />
      </section>

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-[#b84a39]/60 bg-[#3a1814] px-4 py-3 text-xs text-[#f2eae4]">
          <AlertTriangle className="h-4 w-4 shrink-0 text-[#e06c58]" />
          <span>{errorMsg}</span>
        </div>
      )}

      {exportNote && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">
          {exportNote}
        </div>
      )}

      {/* Progress Bar */}
      {job && (job.status === "queued" || job.status === "running") && (
        <section className="rounded-xl border border-[#362b24] bg-[#161210] p-4 space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="flex items-center gap-2 font-medium text-[#f2eae4]">
              <Play className="h-3.5 w-3.5 animate-pulse text-[#c68b59]" />
              Analyzing {job.source_label} {job.current_item ? `• ${job.current_item}` : ""}
            </span>
            <span className="tabular-nums text-[#b0a195]">
              {job.completed} / {job.total} ({progressPct}%)
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-[#201a16]">
            <div
              className="h-full bg-gradient-to-r from-[#8c5a32] to-[#d9a06c] transition-all duration-300"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </section>
      )}

      {/* Unpaired notice */}
      {job && job.unpaired.length > 0 && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
          <span className="font-semibold">{job.unpaired.length} unpaired file(s):</span>{" "}
          {job.unpaired.slice(0, 6).join(", ")}
          {job.unpaired.length > 6 ? "..." : ""}
        </div>
      )}

      {/* KPI Cards */}
      {job && job.results.length > 0 && (
        <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <div className="rounded-xl border border-[#362b24] bg-[#161210] p-4">
            <div className="text-xs font-medium text-[#b0a195]">Complexes Analyzed</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-[#f2eae4]">
              {kpis.count}
              <span className="ml-1.5 text-xs font-normal text-[#b0a195]">/ {job.total}</span>
            </div>
          </div>
          <div className="rounded-xl border border-[#362b24] bg-[#161210] p-4">
            <div className="text-xs font-medium text-[#b0a195]">Mean Complex TM-Score</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-[#d9a06c]">
              {kpis.meanTm !== null ? kpis.meanTm.toFixed(3) : "—"}
            </div>
          </div>
          <div className="rounded-xl border border-[#362b24] bg-[#161210] p-4">
            <div
              className="text-xs font-medium text-[#b0a195]"
              title="Full-length Cα RMSD over every sequence-matched residue of the mapped chains, one optimal rigid fit (no outlier pruning; PyMOL align ... cycles=0). Flexible tails/domains raise it even when the core fits well."
            >
              Mean Complex RMSD (full-length)
            </div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-sky-400">
              {kpis.meanRmsd !== null ? `${kpis.meanRmsd.toFixed(2)} Å` : "—"}
            </div>
          </div>
          <div className="rounded-xl border border-[#362b24] bg-[#161210] p-4">
            <div className="text-xs font-medium text-[#b0a195]">Correct Topology (TM &gt; 0.5)</div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-emerald-400">
              {kpis.pctGood !== null ? `${kpis.pctGood.toFixed(1)}%` : "—"}
            </div>
          </div>
        </section>
      )}

      {/* Results Table */}
      {groupedResults.length > 0 && (
        <section className="overflow-hidden rounded-xl border border-[#362b24] bg-[#161210]">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#362b24] bg-[#120e0c] text-[#b0a195]">
                  <th className="w-8 px-3 py-3" />
                  {(
                    [
                      ["pdb_id", "PDB ID"],
                      ["chain_count", "Chains"],
                      ["per_chain_tm_mean", "Per-Chain TM"],
                      ["complex_tm", "Complex TM"],
                      ["per_chain_rmsd_mean", "Per-Chain RMSD (full)"],
                      ["complex_rmsd", "Complex RMSD (full)"],
                      ["native_complex_sasa", "Complex SASA (N/M)"],
                      ["native_interface_sasa", "Interface SASA"],
                    ] as Array<[SortKey, string]>
                  ).map(([key, label]) => (
                    <th key={key} className="px-3 py-3 font-semibold whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => toggleSort(key)}
                        className="inline-flex items-center gap-1 hover:text-[#f2eae4]"
                      >
                        {label}
                        <ArrowUpDown className="h-3 w-3 text-[#7c6d62]" />
                      </button>
                    </th>
                  ))}
                  <th className="px-3 py-3 font-semibold whitespace-nowrap">Chain Mapping</th>
                  <th className="px-3 py-3 font-semibold text-right">3D</th>
                </tr>
              </thead>
              <tbody>
                {groupedResults.map((group) => (
                  <Fragment key={group.category}>
                    <tr className="border-y border-[#362b24] bg-[#201a16]">
                      <td colSpan={11} className="px-4 py-2 text-xs font-bold uppercase tracking-wider text-[#d9a06c]">
                        {group.category} ({group.items.length})
                      </td>
                    </tr>
                    {group.items.map((row) => {
                      const isOpen = Boolean(expandedPairs[row.pair_id]);
                      const tmBadge =
                        row.complex_tm === null
                          ? "text-[#b0a195]"
                          : row.complex_tm >= 0.8
                            ? "text-emerald-400 font-semibold"
                            : row.complex_tm >= 0.5
                              ? "text-amber-300 font-semibold"
                              : "text-[#e06c58] font-semibold";
                      return (
                        <Fragment key={row.pair_id}>
                          <tr className="border-b border-[#29201b] hover:bg-[#2b231e]/70">
                            <td className="px-3 py-2.5">
                              {row.chains.length > 0 && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedPairs((prev) => ({
                                      ...prev,
                                      [row.pair_id]: !prev[row.pair_id],
                                    }))
                                  }
                                  className="text-[#b0a195] hover:text-[#f2eae4]"
                                >
                                  {isOpen ? (
                                    <ChevronDown className="h-4 w-4" />
                                  ) : (
                                    <ChevronRight className="h-4 w-4" />
                                  )}
                                </button>
                              )}
                            </td>
                            <td className="px-3 py-2.5 font-mono font-semibold text-[#f2eae4]">
                              <button
                                type="button"
                                onClick={() =>
                                  navigate(
                                    `/?job_id=${encodeURIComponent(job!.job_id)}&pair_id=${encodeURIComponent(row.pair_id)}`
                                  )
                                }
                                className="hover:text-[#d9a06c] hover:underline"
                              >
                                {row.pdb_id}
                              </button>
                            </td>
                            <td className="px-3 py-2.5 tabular-nums text-[#b0a195]">
                              {row.chain_count}
                            </td>
                            <td className="px-3 py-2.5 tabular-nums text-[#f2eae4]">
                              {row.status === "error" ? (
                                <span className="text-[#e06c58]">Error</span>
                              ) : (
                                <>
                                  <span className="font-medium">
                                    {row.per_chain_tm_mean?.toFixed(3) ?? "—"}
                                  </span>
                                  <span className="ml-1.5 text-[11px] text-[#b0a195]">
                                    ({row.per_chain_tm_list})
                                  </span>
                                </>
                              )}
                            </td>
                            <td className={`px-3 py-2.5 tabular-nums ${tmBadge}`}>
                              {row.complex_tm?.toFixed(3) ?? "—"}
                            </td>
                            <td className="px-3 py-2.5 tabular-nums text-[#f2eae4]">
                              {row.per_chain_rmsd_mean?.toFixed(2) ?? "—"} Å
                              <span className="ml-1.5 text-[11px] text-[#b0a195]">
                                ({row.per_chain_rmsd_list})
                              </span>
                            </td>
                            <td className="px-3 py-2.5 tabular-nums text-sky-300 font-medium">
                              {row.complex_rmsd !== null ? `${row.complex_rmsd.toFixed(2)} Å` : "—"}
                            </td>
                            <td className="px-3 py-2.5 tabular-nums text-[#b0a195]">
                              {row.native_complex_sasa !== null
                                ? `${Math.round(row.native_complex_sasa)} / ${Math.round(row.model_complex_sasa ?? 0)}`
                                : "—"}
                            </td>
                            <td className="px-3 py-2.5 tabular-nums text-[#b0a195]">
                              {row.native_interface_sasa !== null
                                ? `${row.native_interface_sasa.toFixed(0)} Å²`
                                : "—"}
                            </td>
                            <td className="px-3 py-2.5 font-mono text-[11px] text-[#b0a195]">
                              {row.status === "error" ? (
                                <span className="text-[#e06c58]">{row.error}</span>
                              ) : (
                                row.chain_mapping
                              )}
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              {row.status === "ok" && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    navigate(
                                      `/?job_id=${encodeURIComponent(job!.job_id)}&pair_id=${encodeURIComponent(row.pair_id)}`
                                    )
                                  }
                                  className="inline-flex items-center gap-1 rounded bg-[#201a16] px-2 py-1 text-[11px] font-medium text-[#d9a06c] hover:bg-[#8c5a32] hover:text-[#f2eae4]"
                                >
                                  <Box className="h-3 w-3" />
                                  View
                                </button>
                              )}
                            </td>
                          </tr>
                          {isOpen && (
                            <tr className="bg-[#0e0b0a]">
                              <td colSpan={11} className="px-8 py-3">
                                <div className="rounded-lg border border-[#362b24] bg-[#161210] p-3">
                                  <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-[#b0a195]">
                                    Per-Chain Breakdown ({row.pdb_id})
                                  </div>
                                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
                                    {row.chains.map((ch) => (
                                      <div
                                        key={`${ch.model_chain}-${ch.native_chain}`}
                                        className="flex items-center justify-between rounded border border-[#362b24] bg-[#201a16] px-3 py-1.5 text-xs tabular-nums"
                                      >
                                        <span className="font-mono font-semibold text-[#f2eae4]">
                                          {ch.model_chain} → {ch.native_chain}
                                          {ch.auto_paired && (
                                            <span className="ml-1.5 rounded bg-amber-500/20 px-1 py-0.5 text-[10px] text-amber-300">
                                              auto
                                            </span>
                                          )}
                                        </span>
                                        <span
                                          className="text-[#b0a195]"
                                          title={`Full RMSD: all ${ch.aligned_ca} sequence-matched Cα pairs of this chain pair after its own optimal rigid fit (no pruning; PyMOL align cycles=0). USalign core: only the residues USalign aligned structurally, and their RMSD. A large gap between the two means flexible tails, hinges or moved domains, not a mapping error.`}
                                        >
                                          TM <strong className="text-emerald-400">{ch.tm_score?.toFixed(3)}</strong>{" "}
                                          • Full RMSD <strong className="text-sky-300">{ch.rmsd?.toFixed(2)} Å</strong>
                                          {ch.tm_aligned_len ? (
                                            <span className="ml-1 text-[10px] text-[#8a7b70]">
                                              (USalign core {ch.tm_aligned_len} res @ {ch.tm_core_rmsd?.toFixed(2)} Å)
                                            </span>
                                          ) : null}
                                        </span>
                                      </div>
                                    ))}
                                  </div>
                                  {row.status === "ok" && (
                                    <div className="mt-3 flex flex-wrap items-start gap-3">
                                      {row.topology ? (
                                        <SubunitTopologyDiagram topology={row.topology} />
                                      ) : (
                                        <div className="text-[11px] text-[#7c6d62]">Topology schematic unavailable for this pair.</div>
                                      )}
                                      <div className="flex min-w-[220px] flex-col gap-1.5 text-[11px]">
                                        <div className="font-semibold uppercase tracking-wide text-[#b0a195]">Chain-ID Correction</div>
                                        <div className="text-[#7c6d62]">
                                          Mapping {row.chain_mapping || "—"}. Relabels the model&apos;s chains to the
                                          native IDs in one step (swaps handled atomically; coordinates and HETATMs unchanged).
                                        </div>
                                        <button
                                          type="button"
                                          data-testid={`save-corrected-${row.pair_id}`}
                                          onClick={() => void handleSaveCorrected(row)}
                                          className="inline-flex items-center justify-center gap-1 rounded border border-[#362b24] bg-[#201a16] px-2 py-1 font-medium text-[#f2eae4] hover:border-[#c68b59]"
                                        >
                                          Save Corrected Model (*_corrected.pdb)…
                                        </button>
                                        <button
                                          type="button"
                                          data-testid={`open-corrected-${row.pair_id}`}
                                          onClick={() =>
                                            navigate(
                                              `/?job_id=${encodeURIComponent(job!.job_id)}&pair_id=${encodeURIComponent(row.pair_id)}&corrected=1`
                                            )
                                          }
                                          className="inline-flex items-center justify-center gap-1 rounded bg-[#8c5a32] px-2 py-1 font-semibold text-[#f2eae4] hover:bg-[#9e6639]"
                                        >
                                          <Box className="h-3 w-3" />
                                          Open Corrected in Fovea 3D
                                        </button>
                                        {correctedNote[row.pair_id] && (
                                          <div className="text-[10px] text-emerald-300">{correctedNote[row.pair_id]}</div>
                                        )}
                                      </div>
                                    </div>
                                  )}
                                </div>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                    {/* Category Averages Row */}
                    <tr className="border-b border-[#362b24] bg-[#120e0c] text-[11px] font-semibold text-[#b0a195]">
                      <td />
                      <td className="px-3 py-2 text-[#7c6d62]">Category Average</td>
                      <td />
                      <td className="px-3 py-2 tabular-nums">
                        {group.avgPerChainTm !== null ? group.avgPerChainTm.toFixed(3) : "—"}
                      </td>
                      <td className="px-3 py-2 tabular-nums text-[#d9a06c]">
                        {group.avgComplexTm !== null ? group.avgComplexTm.toFixed(3) : "—"}
                      </td>
                      <td className="px-3 py-2 tabular-nums">
                        {group.avgPerChainRmsd !== null ? `${group.avgPerChainRmsd.toFixed(2)} Å` : "—"}
                      </td>
                      <td className="px-3 py-2 tabular-nums text-sky-300">
                        {group.avgComplexRmsd !== null ? `${group.avgComplexRmsd.toFixed(2)} Å` : "—"}
                      </td>
                      <td className="px-3 py-2 tabular-nums">
                        {group.avgNativeSasa !== null ? `${Math.round(group.avgNativeSasa)} Å²` : "—"}
                      </td>
                      <td className="px-3 py-2 tabular-nums">
                        {group.avgIfaceSasa !== null ? `${group.avgIfaceSasa.toFixed(0)} Å²` : "—"}
                      </td>
                      <td colSpan={2} />
                    </tr>
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {job && job.results.length > 0 && <ChartsPanel results={job.results} />}
    </div>
  );
}
