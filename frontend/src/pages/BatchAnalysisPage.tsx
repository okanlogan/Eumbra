import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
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
import ExpandedPairDetail from "../components/ExpandedPairDetail";
import {
  exportDataAsBlob,
  exportDataToPath,
  exportTextReport,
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
import {
  ANALYSIS_ACCEPT_ATTR,
  ARCHIVE_ACCEPT_ATTR,
  NATIVE_ANALYSIS_FILTERS,
  NATIVE_ARCHIVE_FILTERS,
  SUPPORTED_ARCHIVES_TEXT,
  SUPPORTED_BATCH_FORMATS_TEXT,
  filterBatchUploadFiles,
  stripStructureSuffix,
} from "../lib/structureFormats";
import type { BatchJob, PairResult } from "../types/api";

type SortKey =
  | "pdb_id"
  | "chain_count"
  | "per_chain_tm_mean"
  | "complex_tm"
  | "complex_lddt"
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

  const handleSaveCorrected = async (row: PairResult, objective: "rmsd" | "tm" = "rmsd") => {
    if (!job) return;
    const base = stripStructureSuffix(row.model_path || "model") || "model";
    const defaultName = `${base}_corrected.pdb`;
    try {
      const chosen = await nativeSaveFile(defaultName, ["PDB Structure (*.pdb)", "mmCIF Structure (*.cif)"]);
      if (chosen === null || chosen === "") return; // dialog cancelled
      if (chosen === undefined) {
        const res = await fetchCorrectedModel({ job_id: job.job_id, pair_id: row.pair_id, format: "pdb", objective });
        triggerBlobDownload(new Blob([res.data], { type: "chemical/x-pdb" }), res.filename);
        setCorrectedNote((p) => ({ ...p, [row.pair_id]: `Downloaded ${res.filename} (${res.description})` }));
      } else {
        const res = await fetchCorrectedModel({ job_id: job.job_id, pair_id: row.pair_id, output_path: chosen, objective });
        setCorrectedNote((p) => ({ ...p, [row.pair_id]: `Saved ${res.path} (${res.description})` }));
      }
    } catch (err) {
      setCorrectedNote((p) => ({ ...p, [row.pair_id]: err instanceof Error ? `Error: ${err.message}` : "Error" }));
    }
  };
  const [sortKey, setSortKey] = useState<SortKey>("pdb_id");
  const [sortAsc, setSortAsc] = useState(true);
  const [sampleAvailable, setSampleAvailable] = useState(false);
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [scrollEdge, setScrollEdge] = useState<{ left: boolean; right: boolean }>({
    left: false,
    right: false,
  });

  const archiveInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const filesInputRef = useRef<HTMLInputElement | null>(null);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);
  const tableScrollRef = useRef<HTMLDivElement | null>(null);

  const updateScrollEdge = useCallback(() => {
    const el = tableScrollRef.current;
    if (!el) return;
    const left = el.scrollLeft > 4;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    setScrollEdge((prev) =>
      prev.left === left && prev.right === right ? prev : { left, right }
    );
  }, []);

  useEffect(() => {
    if (!exportMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) {
        setExportMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [exportMenuOpen]);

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

  const handleChooseArchive = async () => {
    const picked = await nativeOpenFiles(NATIVE_ARCHIVE_FILTERS);
    if (picked !== null) {
      if (picked.length > 0) {
        await launchJob({ source_type: "archive", path: picked[0] });
      }
      return;
    }
    archiveInputRef.current?.click();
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
    const picked = await nativeOpenFiles(NATIVE_ANALYSIS_FILTERS);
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
    const check = filterBatchUploadFiles(files, relPaths);
    if (check.error) {
      setErrorMsg(check.error);
      return;
    }
    setErrorMsg("");
    setBusy(true);
    try {
      const up = await uploadFiles(check.validFiles, check.validPaths);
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
    setExportMenuOpen(false);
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

  const handleExportText = async (kind: "markdown" | "latex", action: "copy" | "save") => {
    if (!job) return;
    setExportNote("");
    setExportMenuOpen(false);
    try {
      if (action === "copy") {
        const res = await exportTextReport(kind, job.job_id);
        await navigator.clipboard.writeText(res.content);
        setExportNote(
          `Copied ${kind === "markdown" ? "Markdown" : "LaTeX"} summary table to clipboard.`
        );
        return;
      }
      const ext = kind === "markdown" ? "md" : "tex";
      const defaultName = `eumbra_${job.job_id}.${ext}`;
      const filters =
        kind === "markdown" ? ["Markdown Table (*.md)"] : ["LaTeX Table (*.tex)"];
      const chosenPath = await nativeSaveFile(defaultName, filters);
      if (chosenPath === undefined) {
        const res = await exportTextReport(kind, job.job_id);
        triggerBlobDownload(new Blob([res.content], { type: "text/plain;charset=utf-8" }), defaultName);
        setExportNote(`Downloaded ${defaultName}`);
      } else if (chosenPath) {
        const res = await exportTextReport(kind, job.job_id, chosenPath);
        setExportNote(`Saved ${kind === "markdown" ? "Markdown" : "LaTeX"} report to ${res.path}`);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Report export failed");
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
        avgComplexLddt: avg((r) => r.complex_lddt ?? null),
        avgPerChainRmsd: avg((r) => r.per_chain_rmsd_mean),
        avgComplexRmsd: avg((r) => r.complex_rmsd),
        avgNativeSasa: avg((r) => r.native_complex_sasa),
        avgIfaceSasa: avg((r) => r.native_interface_sasa),
        avgModelIfaceSasa: avg((r) => r.model_interface_sasa),
      };
    });
  }, [job, sortKey, sortAsc]);

  const kpis = useMemo(() => {
    const ok = (job?.results || []).filter((r) => r.status === "ok");
    if (!ok.length) {
      return { count: 0, meanTm: null, meanLddt: null, meanRmsd: null, pctGood: null };
    }
    const tms = ok.map((r) => r.complex_tm).filter((v): v is number => v !== null);
    const lddts = ok.map((r) => r.complex_lddt).filter((v): v is number => v != null);
    const rmsds = ok.map((r) => r.complex_rmsd).filter((v): v is number => v !== null);
    const meanTm = tms.reduce((a, b) => a + b, 0) / tms.length;
    const meanLddt = lddts.length ? lddts.reduce((a, b) => a + b, 0) / lddts.length : null;
    const meanRmsd = rmsds.reduce((a, b) => a + b, 0) / rmsds.length;
    const pctGood = (tms.filter((v) => v > 0.5).length / tms.length) * 100;
    return { count: ok.length, meanTm, meanLddt, meanRmsd, pctGood };
  }, [job]);

  const progressPct = job && job.total > 0 ? Math.round((job.completed / job.total) * 100) : 0;

  useEffect(() => {
    updateScrollEdge();
    const el = tableScrollRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(updateScrollEdge);
    ro.observe(el);
    return () => ro.disconnect();
  }, [groupedResults.length, updateScrollEdge]);

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#f2eae4]">
            Structural Benchmark &amp; Batch Analysis
          </h1>
          <p className="text-xs text-[#b0a195]">
            Smart Native/Model pairing, USalign Complex &amp; Per-Chain TM-score, decoupled Float64 RMSD-optimal Kabsch alignment, and Shrake-Rupley SASA.
          </p>
        </div>
        {job && job.results.length > 0 && (
          <div className="relative" ref={exportMenuRef}>
            <button
              type="button"
              data-testid="batch-export-btn"
              onClick={() => setExportMenuOpen((v) => !v)}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              <Download className="h-3.5 w-3.5" />
              Export
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
            {exportMenuOpen && (
              <div className="absolute right-0 z-30 mt-1.5 w-56 rounded-lg border border-[#362b24] bg-[#1b1512] py-1 text-xs shadow-2xl">
                <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#7c6d62]">
                  Spreadsheets
                </div>
                <button
                  type="button"
                  onClick={() => void handleExport("xlsx")}
                  className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]"
                >
                  <span>Excel Workbook</span>
                  <span className="font-mono text-[10px] text-emerald-400">.xlsx</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport("csv")}
                  className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]"
                >
                  <span>CSV Table</span>
                  <span className="font-mono text-[10px] text-[#b0a195]">.csv</span>
                </button>
                <div className="my-1 border-t border-[#362b24]" />
                <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#7c6d62]">
                  Publication Tables
                </div>
                <button
                  type="button"
                  onClick={() => void handleExportText("markdown", "copy")}
                  className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]"
                >
                  <span>Copy Markdown Table</span>
                  <span className="font-mono text-[10px] text-[#b0a195]">clipboard</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleExportText("markdown", "save")}
                  className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]"
                >
                  <span>Save Markdown File</span>
                  <span className="font-mono text-[10px] text-[#b0a195]">.md</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleExportText("latex", "copy")}
                  className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]"
                >
                  <span>Copy LaTeX Table</span>
                  <span className="font-mono text-[10px] text-[#b0a195]">booktabs</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleExportText("latex", "save")}
                  className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]"
                >
                  <span>Save LaTeX File</span>
                  <span className="font-mono text-[10px] text-[#b0a195]">.tex</span>
                </button>
              </div>
            )}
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
                Drop a categorized archive, folder, or structure pair here
              </div>
              <div className="text-xs text-[#b0a195]">
                {SUPPORTED_BATCH_FORMATS_TEXT} • {SUPPORTED_ARCHIVES_TEXT} • Auto-matches PDB IDs &amp; AF/fold_ models case-insensitively
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleChooseArchive}
              className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e] disabled:opacity-50"
            >
              <FileArchive className="h-3.5 w-3.5 text-amber-400" />
              Choose Archive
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
          ref={archiveInputRef}
          type="file"
          accept={ARCHIVE_ACCEPT_ATTR}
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
          accept={ANALYSIS_ACCEPT_ATTR}
          multiple
          className="hidden"
          onChange={(e) => {
            const list = Array.from(e.target.files || []);
            if (list.length > 0) handleUploadAndRun(list);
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
            <div className="text-xs font-medium text-[#b0a195]">Mean Complex TM / lDDT</div>
            <div className="mt-1 flex items-baseline gap-2 text-2xl font-bold tabular-nums text-[#d9a06c]">
              <span>{kpis.meanTm !== null ? kpis.meanTm.toFixed(3) : "—"}</span>
              {kpis.meanLddt !== null && (
                <span className="text-sm font-semibold text-teal-300">
                  / {kpis.meanLddt.toFixed(3)}
                </span>
              )}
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
        <section className="relative overflow-hidden rounded-xl border border-[#362b24] bg-[#161210]">
          {scrollEdge.left && (
            <div
              aria-hidden
              className="pointer-events-none absolute inset-y-0 left-[120px] z-20 w-5 bg-gradient-to-r from-[#0e0b0a]/75 to-transparent"
            />
          )}
          {scrollEdge.right && (
            <div
              aria-hidden
              title="Scroll horizontally to see remaining columns"
              className="pointer-events-none absolute inset-y-0 right-0 z-20 w-7 bg-gradient-to-l from-[#0e0b0a]/95 to-transparent"
            />
          )}
          <div
            ref={tableScrollRef}
            onScroll={updateScrollEdge}
            className="overflow-x-auto"
          >
            <table className="min-w-max w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[#362b24] bg-[#120e0c] text-[#b0a195]">
                  <th className="sticky left-0 z-10 w-8 min-w-[32px] bg-[#120e0c] px-2 py-2.5" />
                  {(
                    [
                      ["pdb_id", "PDB ID"],
                      ["chain_count", "Chains"],
                      ["per_chain_tm_mean", "Per-Chain TM"],
                      ["complex_tm", "Complex TM"],
                      ["complex_lddt", "Complex lDDT"],
                      ["per_chain_rmsd_mean", "Per-Chain RMSD"],
                      ["complex_rmsd", "Complex RMSD"],
                      ["native_complex_sasa", "Complex SASA"],
                      ["native_interface_sasa", "ΔSASA (N/M)"],
                    ] as Array<[SortKey, string]>
                  ).map(([key, label]) => (
                    <th
                      key={key}
                      className={
                        key === "pdb_id"
                          ? "sticky left-8 z-10 min-w-[88px] border-r border-[#362b24]/70 bg-[#120e0c] px-2 py-2.5 font-semibold whitespace-nowrap"
                          : "px-2 py-2.5 font-semibold whitespace-nowrap"
                      }
                    >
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
                  <th className="px-2 py-2.5 font-semibold whitespace-nowrap">Chain Mapping</th>
                  <th className="px-2 py-2.5 font-semibold whitespace-nowrap text-right">3D</th>
                </tr>
              </thead>
              <tbody>
                {groupedResults.map((group) => (
                  <Fragment key={group.category}>
                    <tr className="border-y border-[#362b24] bg-[#201a16]">
                      <td colSpan={12} className="px-3 py-2 text-xs font-bold uppercase tracking-wider text-[#d9a06c]">
                        {group.category} ({group.items.length})
                      </td>
                    </tr>
                    {group.items.map((row) => {
                      const isOpen = Boolean(expandedPairs[row.pair_id]);
                      const tmMap = row.tm_chain_mapping || row.chain_mapping;
                      const rmsdMap = row.rmsd_chain_mapping || row.chain_mapping;
                      const diverged = Boolean(row.mappings_diverge && rmsdMap && tmMap && rmsdMap !== tmMap);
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
                          <tr className="group border-b border-[#29201b] hover:bg-[#2b231e]/70">
                            <td className="sticky left-0 z-10 w-8 min-w-[32px] bg-[#161210] px-2 py-2 group-hover:bg-[#2b231e]">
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
                            <td className="sticky left-8 z-10 min-w-[88px] whitespace-nowrap border-r border-[#362b24]/70 bg-[#161210] px-2 py-2 font-mono font-semibold text-[#f2eae4] group-hover:bg-[#2b231e]">
                              <button
                                type="button"
                                onClick={() =>
                                  navigate(
                                    `/?job_id=${encodeURIComponent(job!.job_id)}&pair_id=${encodeURIComponent(row.pair_id)}&pdb_id=${encodeURIComponent(row.pdb_id)}`
                                  )
                                }
                                className="hover:text-[#d9a06c] hover:underline"
                              >
                                {row.pdb_id}
                              </button>
                            </td>
                            <td className="px-2 py-2 whitespace-nowrap tabular-nums text-[#b0a195]">
                              {row.chain_count}
                            </td>
                            <td className="px-2 py-2 tabular-nums text-[#f2eae4]">
                              {row.status === "error" ? (
                                <span className="text-[#e06c58]">Error</span>
                              ) : (
                                <>
                                  <div className="whitespace-nowrap font-medium">
                                    {row.per_chain_tm_mean?.toFixed(3) ?? "—"}
                                  </div>
                                  {row.per_chain_tm_list && (
                                    <div
                                      className="max-w-[150px] truncate text-[10px] text-[#7c6d62]"
                                      title={row.per_chain_tm_list}
                                    >
                                      {row.per_chain_tm_list}
                                    </div>
                                  )}
                                </>
                              )}
                            </td>
                            <td className={`px-2 py-2 whitespace-nowrap tabular-nums ${tmBadge}`}>
                              {row.complex_tm?.toFixed(3) ?? "—"}
                            </td>
                            <td
                              className="px-2 py-2 whitespace-nowrap tabular-nums font-semibold text-teal-300"
                              title={row.per_chain_lddt_list ? `Per-chain lDDT: ${row.per_chain_lddt_list}` : "Cα-lDDT"}
                            >
                              {row.complex_lddt != null ? row.complex_lddt.toFixed(3) : "—"}
                            </td>
                            <td className="px-2 py-2 tabular-nums text-[#f2eae4]">
                              <div className="whitespace-nowrap font-medium">
                                {row.per_chain_rmsd_mean != null ? `${row.per_chain_rmsd_mean.toFixed(2)} Å` : "—"}
                              </div>
                              {row.per_chain_rmsd_list && (
                                <div
                                  className="max-w-[150px] truncate text-[10px] text-[#7c6d62]"
                                  title={row.per_chain_rmsd_list}
                                >
                                  {row.per_chain_rmsd_list}
                                </div>
                              )}
                            </td>
                            <td className="px-2 py-2 whitespace-nowrap tabular-nums text-sky-300 font-medium">
                              {row.complex_rmsd !== null ? `${row.complex_rmsd.toFixed(2)} Å` : "—"}
                            </td>
                            <td className="px-2 py-2 whitespace-nowrap tabular-nums text-[#b0a195]">
                              {row.native_complex_sasa !== null
                                ? `${Math.round(row.native_complex_sasa)} / ${Math.round(row.model_complex_sasa ?? 0)}`
                                : "—"}
                            </td>
                            <td
                              className="px-2 py-2 whitespace-nowrap tabular-nums text-[#b0a195]"
                              title="Interface buried surface area ΔSASA = (Σ SASA_chain − SASA_complex) / 2 for Native / Model"
                            >
                              {row.native_interface_sasa !== null
                                ? `${Math.round(row.native_interface_sasa)} / ${Math.round(row.model_interface_sasa ?? 0)} Å²`
                                : "—"}
                            </td>
                            <td
                              className="max-w-[180px] truncate px-2 py-2 font-mono text-[11px] text-[#b0a195]"
                              title={row.status === "error" ? row.error || "" : diverged ? `TM: ${tmMap} | RMSD: ${rmsdMap}` : tmMap}
                            >
                              {row.status === "error" ? (
                                <span className="text-[#e06c58]">{row.error}</span>
                              ) : diverged ? (
                                <div
                                  className="space-y-0.5 leading-tight"
                                  title="Quaternary mismatch: USalign's TM-maximizing chain permutation differs from the RMSD-minimizing permutation."
                                >
                                  <div className="truncate">
                                    <span className="text-emerald-400 font-semibold">TM:</span> {tmMap}
                                  </div>
                                  <div className="truncate">
                                    <span className="text-sky-300 font-semibold">RMSD:</span> {rmsdMap}
                                  </div>
                                </div>
                              ) : (
                                tmMap
                              )}
                            </td>
                            <td className="px-2 py-2 whitespace-nowrap text-right">
                              {row.status === "ok" && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    navigate(
                                      `/?job_id=${encodeURIComponent(job!.job_id)}&pair_id=${encodeURIComponent(row.pair_id)}&pdb_id=${encodeURIComponent(row.pdb_id)}`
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
                              <td colSpan={12} className="px-4 py-3">
                                <ExpandedPairDetail
                                  row={row}
                                  tmMap={tmMap}
                                  rmsdMap={rmsdMap}
                                  diverged={diverged}
                                  note={correctedNote[row.pair_id]}
                                  onSaveCorrected={() => void handleSaveCorrected(row, "rmsd")}
                                  onOpenCorrected={() =>
                                    navigate(
                                      `/?job_id=${encodeURIComponent(job!.job_id)}&pair_id=${encodeURIComponent(row.pair_id)}&pdb_id=${encodeURIComponent(row.pdb_id)}&corrected=1`
                                    )
                                  }
                                />
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                    {/* Category Averages Row */}
                    <tr className="border-b border-[#362b24] bg-[#120e0c] text-[11px] font-semibold text-[#b0a195]">
                      <td className="sticky left-0 z-10 w-8 min-w-[32px] bg-[#120e0c] px-2 py-2" />
                      <td className="sticky left-8 z-10 whitespace-nowrap border-r border-[#362b24]/70 bg-[#120e0c] px-2 py-2 text-[#7c6d62]">
                        Category Average
                      </td>
                      <td className="px-2 py-2" />
                      <td className="px-2 py-2 whitespace-nowrap tabular-nums">
                        {group.avgPerChainTm !== null ? group.avgPerChainTm.toFixed(3) : "—"}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap tabular-nums text-[#d9a06c]">
                        {group.avgComplexTm !== null ? group.avgComplexTm.toFixed(3) : "—"}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap tabular-nums text-teal-300">
                        {group.avgComplexLddt !== null ? group.avgComplexLddt.toFixed(3) : "—"}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap tabular-nums">
                        {group.avgPerChainRmsd !== null ? `${group.avgPerChainRmsd.toFixed(2)} Å` : "—"}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap tabular-nums text-sky-300">
                        {group.avgComplexRmsd !== null ? `${group.avgComplexRmsd.toFixed(2)} Å` : "—"}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap tabular-nums">
                        {group.avgNativeSasa !== null ? `${Math.round(group.avgNativeSasa)} Å²` : "—"}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap tabular-nums">
                        {group.avgIfaceSasa !== null
                          ? `${Math.round(group.avgIfaceSasa)} / ${Math.round(group.avgModelIfaceSasa ?? 0)} Å²`
                          : "—"}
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
