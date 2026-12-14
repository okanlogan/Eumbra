import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowUpDown,
  Box,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  FileArchive,
  Files,
  FolderOpen,
  ImageDown,
  Loader2,
  Play,
  RotateCcw,
  Search,
  Sparkles,
  Square,
  Upload,
} from "lucide-react";
import ChartsPanel from "../components/ChartsPanel";
import ExpandedPairDetail from "../components/ExpandedPairDetail";
import {
  cancelJob,
  exportDataAsBlob,
  exportDataToPath,
  exportTextReport,
  fetchCorrectedModel,
  fetchHealth,
  fetchJob,
  fetchTools,
  previewBatch,
  startBatch,
  uploadFiles,
} from "../lib/api";
import type { BatchSourcePayload } from "../lib/api";
import { nativeOpenFiles, nativeOpenFolder, nativeSaveFile, triggerBlobDownload } from "../lib/native";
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
import type { BatchJob, BatchPreview, BenchmarkMetric, MetricStats, PairResult } from "../types/api";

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

type StatusFilter = "all" | "ok" | "errors" | "warnings";

const METRIC_OPTIONS: { id: BenchmarkMetric; label: string; hint: string; locked?: boolean }[] = [
  { id: "tm", label: "TM-score", hint: "USalign complex + per-chain TM (needs the USalign binary)" },
  { id: "rmsd", label: "Kabsch RMSD", hint: "Float64 Cα RMSD; always computed (defines the chain mapping)", locked: true },
  { id: "lddt", label: "Cα-lDDT", hint: "Superposition-free local distance difference test" },
  { id: "sasa", label: "Interface ΔSASA", hint: "Shrake-Rupley complex, per-chain and buried interface area" },
];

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


function fmt(v: number | null | undefined, digits = 3, unit = ""): string {
  return v === null || v === undefined || Number.isNaN(v) ? "—" : `${v.toFixed(digits)}${unit}`;
}

function fmtDuration(sec: number | null | undefined): string {
  if (sec === null || sec === undefined) return "—";
  if (sec < 60) return `${Math.round(sec)} s`;
  const m = Math.floor(sec / 60);
  return `${m} min ${Math.round(sec - m * 60)} s`;
}

function localStats(values: (number | null | undefined)[]): MetricStats | null {
  const v = values.filter((x): x is number => typeof x === "number" && Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const mean = v.reduce((s, x) => s + x, 0) / v.length;
  const mid = Math.floor(v.length / 2);
  const median = v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
  const std = v.length > 1 ? Math.sqrt(v.reduce((s, x) => s + (x - mean) ** 2, 0) / (v.length - 1)) : 0;
  return { n: v.length, mean, median, std, min: v[0], max: v[v.length - 1] };
}

function StepBadge({ n, state }: { n: number; state: "todo" | "active" | "done" }) {
  const cls =
    state === "done"
      ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/40"
      : state === "active"
        ? "bg-[#c68b59]/25 text-[#f2eae4] border-[#c68b59]"
        : "bg-[#201a16] text-[#7c6d62] border-[#362b24]";
  return (
    <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-[11px] font-bold ${cls}`}>
      {state === "done" ? <CheckCircle2 className="h-3.5 w-3.5" /> : n}
    </span>
  );
}

function KpiCard({
  label,
  stats,
  digits,
  unit,
  tone,
  hint,
}: {
  label: string;
  stats: MetricStats | null | undefined;
  digits: number;
  unit?: string;
  tone: string;
  hint?: string;
}) {
  return (
    <div className="rounded-xl border border-[#362b24] bg-[#161210] p-3.5" title={hint}>
      <div className="text-[11px] font-medium uppercase tracking-wider text-[#8a7b70]">{label}</div>
      <div className={`mt-1 text-xl font-bold tabular-nums ${tone}`}>
        {stats ? fmt(stats.mean, digits, unit) : "—"}
        <span className="ml-1 text-[10px] font-normal text-[#7c6d62]">mean</span>
      </div>
      <div className="mt-0.5 text-[11px] tabular-nums text-[#b0a195]">
        {stats ? (
          <>
            median {fmt(stats.median, digits)} · σ {fmt(stats.std, digits)} · n={stats.n}
          </>
        ) : (
          "not computed"
        )}
      </div>
    </div>
  );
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
  const [sortKey, setSortKey] = useState<SortKey>("pdb_id");
  const [sortAsc, setSortAsc] = useState(true);
  const [sampleAvailable, setSampleAvailable] = useState(false);
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [scrollEdge, setScrollEdge] = useState<{ left: boolean; right: boolean }>({ left: false, right: false });

  // Step 1 / 2 state
  const [source, setSource] = useState<BatchSourcePayload | null>(null);
  const [preview, setPreview] = useState<BatchPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [usalignFound, setUsalignFound] = useState<boolean | null>(null);
  const [metrics, setMetrics] = useState<Set<BenchmarkMetric>>(new Set(["tm", "rmsd", "lddt", "sasa"]));
  const [showPerChain, setShowPerChain] = useState(true);

  // Step 3 table controls
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [categoryFilter, setCategoryFilter] = useState("all");

  const archiveInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const filesInputRef = useRef<HTMLInputElement | null>(null);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);
  const tableScrollRef = useRef<HTMLDivElement | null>(null);
  const chartsRef = useRef<HTMLDivElement | null>(null);

  const running = Boolean(job && (job.status === "queued" || job.status === "running"));

  const handleSaveCorrected = async (row: PairResult, objective: "rmsd" | "tm" = "rmsd") => {
    if (!job) return;
    const base = stripStructureSuffix(row.model_path || "model") || "model";
    const defaultName = `${base}_corrected.pdb`;
    try {
      const chosen = await nativeSaveFile(defaultName, ["PDB Structure (*.pdb)", "mmCIF Structure (*.cif)"]);
      if (chosen === null || chosen === "") return;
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

  const updateScrollEdge = useCallback(() => {
    const el = tableScrollRef.current;
    if (!el) return;
    const left = el.scrollLeft > 4;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    setScrollEdge((prev) => (prev.left === left && prev.right === right ? prev : { left, right }));
  }, []);

  useEffect(() => {
    if (!exportMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target as Node)) setExportMenuOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [exportMenuOpen]);

  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((h) => active && setSampleAvailable(Boolean(h.sample_available)))
      .catch(() => {});
    fetchTools()
      .then((t) => {
        if (!active) return;
        const found = Boolean(t.tools.find((x) => x.id === "usalign")?.found);
        setUsalignFound(found);
        if (!found) setMetrics((prev) => new Set([...prev].filter((m) => m !== "tm")));
      })
      .catch(() => setUsalignFound(null));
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
          timer = window.setTimeout(poll, 600);
        } else {
          setBusy(false);
        }
      } catch (err) {
        if (!active) return;
        setBusy(false);
        // A job from a previous app session no longer exists on the backend.
        sessionStorage.removeItem("eumbra_last_job_id");
        setJobId("");
        setErrorMsg(err instanceof Error ? err.message : "Failed to fetch job status");
      }
    };
    poll();
    return () => {
      active = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId]);

  /* ---------------- Step 1: dataset ---------------- */

  const loadPreview = async (payload: BatchSourcePayload) => {
    setErrorMsg("");
    setExportNote("");
    setPreview(null);
    setPreviewing(true);
    try {
      const pv = await previewBatch(payload);
      setSource(payload);
      setPreview(pv);
      if (!pv.pairs.length) {
        setErrorMsg(
          `No Native/Model pairs matched in ${pv.source_label} (${pv.unpaired.length} unpaired, ${pv.ignored.length} ignored). ` +
            "Name models like fold_<pdbid>_model_0.cif next to <PDBID>.pdb."
        );
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to read dataset");
    } finally {
      setPreviewing(false);
    }
  };

  const handleChooseArchive = async () => {
    const picked = await nativeOpenFiles(NATIVE_ARCHIVE_FILTERS);
    if (picked !== null) {
      if (picked.length > 0) await loadPreview({ source_type: "archive", path: picked[0] });
      return;
    }
    archiveInputRef.current?.click();
  };

  const handleChooseFolder = async () => {
    const picked = await nativeOpenFolder();
    if (picked !== null) {
      if (picked) await loadPreview({ source_type: "folder", path: picked });
      return;
    }
    if (window.pywebview?.api) return;
    folderInputRef.current?.click();
  };

  const handleChooseTwoFiles = async () => {
    const picked = await nativeOpenFiles(NATIVE_ANALYSIS_FILTERS);
    if (picked !== null) {
      if (picked.length >= 2) await loadPreview({ source_type: "files", paths: picked });
      else if (picked.length === 1) setErrorMsg("Please select at least 2 structure files (Native and Model).");
      return;
    }
    filesInputRef.current?.click();
  };

  const handleUpload = async (files: File[], relPaths?: string[]) => {
    if (!files.length) return;
    const check = filterBatchUploadFiles(files, relPaths);
    if (check.error) {
      setErrorMsg(check.error);
      return;
    }
    setErrorMsg("");
    setPreviewing(true);
    try {
      const up = await uploadFiles(check.validFiles, check.validPaths);
      await loadPreview({ source_type: "upload", upload_id: up.upload_id });
    } catch (err) {
      setPreviewing(false);
      setErrorMsg(err instanceof Error ? err.message : "Upload failed");
    }
  };

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (running) return;
    const { files, relativePaths } = await collectDroppedFiles(e.dataTransfer);
    await handleUpload(files, relativePaths);
  };

  /* ---------------- Step 2: run ---------------- */

  const toggleMetric = (m: BenchmarkMetric) =>
    setMetrics((prev) => {
      const next = new Set(prev);
      if (next.has(m)) next.delete(m);
      else next.add(m);
      next.add("rmsd");
      return next;
    });

  const runBenchmark = async () => {
    if (!preview || !preview.pairs.length) return;
    setErrorMsg("");
    setExportNote("");
    setBusy(true);
    setExpandedPairs({});
    const metricList = METRIC_OPTIONS.map((m) => m.id).filter((m) => metrics.has(m));
    try {
      let res;
      try {
        res = await startBatch({ preview_id: preview.preview_id, metrics: metricList });
      } catch (err) {
        // Preview ids are single-use / expire: re-read the same source once.
        if (!source) throw err;
        const pv = await previewBatch(source);
        setPreview(pv);
        res = await startBatch({ preview_id: pv.preview_id, metrics: metricList });
      }
      sessionStorage.setItem("eumbra_last_job_id", res.job_id);
      setJob(null);
      setJobId(res.job_id);
      setPreview(null); // the preview id has been consumed by the run
    } catch (err) {
      setBusy(false);
      setErrorMsg(err instanceof Error ? err.message : "Failed to start benchmark");
    }
  };

  const handleCancel = async () => {
    if (!job) return;
    try {
      await cancelJob(job.job_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Cancel failed");
    }
  };

  const startOver = () => {
    setJob(null);
    setJobId("");
    sessionStorage.removeItem("eumbra_last_job_id");
    setPreview(null);
    setSource(null);
    setErrorMsg("");
    setExportNote("");
    setQuery("");
    setStatusFilter("all");
    setCategoryFilter("all");
  };

  /* ---------------- Exports ---------------- */

  const handleExport = async (kind: "xlsx" | "csv") => {
    if (!job) return;
    setExportNote("");
    setExportMenuOpen(false);
    const defaultName = `eumbra_${job.job_id}.${kind}`;
    const filters = kind === "xlsx" ? ["Excel Workbook (*.xlsx)"] : ["CSV Spreadsheet (*.csv)"];
    const chosenPath = await nativeSaveFile(defaultName, filters);
    try {
      if (chosenPath === undefined) {
        triggerBlobDownload(await exportDataAsBlob(kind, job.job_id), defaultName);
        setExportNote(`Downloaded ${defaultName}`);
      } else if (chosenPath) {
        const res = await exportDataToPath(kind, job.job_id, chosenPath);
        setExportNote(`Saved ${kind.toUpperCase()} dataset to ${res.path}`);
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
        setExportNote(`Copied ${kind === "markdown" ? "Markdown" : "LaTeX"} summary table to clipboard.`);
        return;
      }
      const ext = kind === "markdown" ? "md" : "tex";
      const defaultName = `eumbra_${job.job_id}.${ext}`;
      const filters = kind === "markdown" ? ["Markdown Table (*.md)"] : ["LaTeX Table (*.tex)"];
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

  const scrollToCharts = () => {
    setExportMenuOpen(false);
    chartsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    setExportNote("Each plot below has SVG / PNG / PDF export buttons (3× resolution).");
  };

  /* ---------------- Table data ---------------- */

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortAsc(!sortAsc);
    else {
      setSortKey(key);
      setSortAsc(key === "pdb_id");
    }
  };

  const categories = useMemo(() => Array.from(new Set((job?.results || []).map((r) => r.category))), [job]);

  const filteredResults = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (job?.results || []).filter((r) => {
      if (categoryFilter !== "all" && r.category !== categoryFilter) return false;
      if (statusFilter === "ok" && r.status !== "ok") return false;
      if (statusFilter === "errors" && r.status !== "error") return false;
      if (statusFilter === "warnings" && !(r.status === "ok" && r.warnings.length > 0)) return false;
      if (!q) return true;
      const hay = `${r.pdb_id} ${r.category} ${r.native_path} ${r.model_path} ${r.rmsd_chain_mapping || ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [job, query, statusFilter, categoryFilter]);

  const groupedResults = useMemo(() => {
    const groups = new Map<string, PairResult[]>();
    for (const r of filteredResults) {
      const arr = groups.get(r.category) || [];
      arr.push(r);
      groups.set(r.category, arr);
    }
    return Array.from(groups.entries()).map(([category, items]) => {
      const sorted = [...items].sort((a, b) => {
        const va = a[sortKey];
        const vb = b[sortKey];
        if (typeof va === "string" && typeof vb === "string") return sortAsc ? va.localeCompare(vb) : vb.localeCompare(va);
        const na = typeof va === "number" ? va : sortAsc ? Infinity : -Infinity;
        const nb = typeof vb === "number" ? vb : sortAsc ? Infinity : -Infinity;
        return sortAsc ? na - nb : nb - na;
      });
      const ok = sorted.filter((x) => x.status === "ok");
      const avg = (fn: (r: PairResult) => number | null | undefined) => {
        const vals = ok.map(fn).filter((v): v is number => typeof v === "number");
        return vals.length ? vals.reduce((s, v) => s + v, 0) / vals.length : null;
      };
      return {
        category,
        items: sorted,
        avgPerChainTm: avg((r) => r.per_chain_tm_mean),
        avgComplexTm: avg((r) => r.complex_tm),
        avgComplexLddt: avg((r) => r.complex_lddt),
        avgPerChainRmsd: avg((r) => r.per_chain_rmsd_mean),
        avgComplexRmsd: avg((r) => r.complex_rmsd),
        avgNativeSasa: avg((r) => r.native_complex_sasa),
        avgIfaceSasa: avg((r) => r.native_interface_sasa),
        avgModelIfaceSasa: avg((r) => r.model_interface_sasa),
      };
    });
  }, [filteredResults, sortKey, sortAsc]);

  const summary = useMemo(() => {
    if (!job) return null;
    if (job.summary) return job.summary;
    const ok = job.results.filter((r) => r.status === "ok");
    return {
      pairs: job.results.length,
      succeeded: ok.length,
      failed: job.results.length - ok.length,
      with_warnings: ok.filter((r) => r.warnings.length).length,
      complex_tm: localStats(ok.map((r) => r.complex_tm)),
      complex_rmsd: localStats(ok.map((r) => r.complex_rmsd)),
      complex_lddt: localStats(ok.map((r) => r.complex_lddt)),
      interface_dsasa: localStats(
        ok.map((r) =>
          r.model_interface_sasa != null && r.native_interface_sasa != null ? r.model_interface_sasa - r.native_interface_sasa : null
        )
      ),
      by_category: {},
    };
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

  const step1State: "active" | "done" = preview?.pairs.length || job ? "done" : "active";
  const step2State: "todo" | "active" | "done" = job ? "done" : preview?.pairs.length ? "active" : "todo";
  const step3State: "todo" | "active" | "done" = job ? (running ? "active" : "done") : "todo";
  const card = "rounded-xl border border-[#362b24] bg-[#161210]";
  const btn =
    "flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3 py-2 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e] disabled:opacity-50";
  const previewCategories = useMemo(() => {
    const m = new Map<string, number>();
    for (const p of preview?.pairs || []) m.set(p.category, (m.get(p.category) || 0) + 1);
    return Array.from(m.entries());
  }, [preview]);

  const tmPctGood = useMemo(() => {
    const tms = (job?.results || []).filter((r) => r.status === "ok" && r.complex_tm != null).map((r) => r.complex_tm as number);
    return tms.length ? (tms.filter((v) => v > 0.5).length / tms.length) * 100 : null;
  }, [job]);

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#f2eae4]">Structural Benchmark &amp; Batch Analysis</h1>
          <p className="text-xs text-[#b0a195]">
            Native vs Model pairing · USalign TM-score · float64 Kabsch RMSD · Cα-lDDT · Shrake-Rupley interface ΔSASA
          </p>
        </div>
        <div className="flex items-center gap-2">
          {(job || preview) && !running && (
            <button type="button" onClick={startOver} className={btn} data-testid="benchmark-new-btn">
              <RotateCcw className="h-3.5 w-3.5" /> New benchmark
            </button>
          )}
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
                <div className="absolute right-0 z-30 mt-1.5 w-60 rounded-lg border border-[#362b24] bg-[#1b1512] py-1 text-xs shadow-2xl">
                  <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#7c6d62]">Data</div>
                  {(
                    [
                      ["Excel Workbook", ".xlsx", () => void handleExport("xlsx")],
                      ["CSV Table", ".csv", () => void handleExport("csv")],
                    ] as Array<[string, string, () => void]>
                  ).map(([label, tag, fn]) => (
                    <button key={label} type="button" onClick={fn} className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]">
                      <span>{label}</span>
                      <span className="font-mono text-[10px] text-emerald-400">{tag}</span>
                    </button>
                  ))}
                  <div className="my-1 border-t border-[#362b24]" />
                  <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#7c6d62]">Publication tables</div>
                  {(
                    [
                      ["Copy Markdown Table", "clipboard", () => void handleExportText("markdown", "copy")],
                      ["Save Markdown File", ".md", () => void handleExportText("markdown", "save")],
                      ["Copy LaTeX Table", "booktabs", () => void handleExportText("latex", "copy")],
                      ["Save LaTeX File", ".tex", () => void handleExportText("latex", "save")],
                    ] as Array<[string, string, () => void]>
                  ).map(([label, tag, fn]) => (
                    <button key={label} type="button" onClick={fn} className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]">
                      <span>{label}</span>
                      <span className="font-mono text-[10px] text-[#b0a195]">{tag}</span>
                    </button>
                  ))}
                  <div className="my-1 border-t border-[#362b24]" />
                  <button type="button" onClick={scrollToCharts} className="flex w-full items-center justify-between px-3 py-1.5 text-left text-[#f2eae4] hover:bg-[#2b231e]">
                    <span className="flex items-center gap-1.5">
                      <ImageDown className="h-3.5 w-3.5 text-[#d9a06c]" /> Plots
                    </span>
                    <span className="font-mono text-[10px] text-[#b0a195]">SVG / PNG / PDF</span>
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </header>

      {/* Stepper */}
      <ol className="flex flex-wrap items-center gap-3 text-xs" aria-label="Benchmark steps">
        {(
          [
            [1, "Dataset", step1State],
            [2, "Metrics & alignment", step2State],
            [3, "Results dashboard", step3State],
          ] as Array<[number, string, "todo" | "active" | "done"]>
        ).map(([n, label, state], i) => (
          <li key={n} className="flex items-center gap-2">
            <StepBadge n={n} state={state} />
            <span className={state === "todo" ? "text-[#7c6d62]" : "text-[#f2eae4]"}>{label}</span>
            {i < 2 && <span className="mx-1 h-px w-8 bg-[#362b24]" />}
          </li>
        ))}
      </ol>

      {/* Step 1: dataset */}
      {!job && (
        <section
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleDrop}
          className={`rounded-xl border-2 border-dashed p-5 transition ${
            dragOver ? "border-[#c68b59] bg-[#c68b59]/[0.14]" : "border-[#362b24] bg-[#161210]"
          }`}
          data-testid="benchmark-step-dataset"
        >
          <div className="flex flex-col items-center justify-between gap-4 md:flex-row">
            <div className="flex items-center gap-3.5">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#c68b59]/[0.18] text-[#c68b59]">
                {previewing ? <Loader2 className="h-5 w-5 animate-spin" /> : <Upload className="h-5 w-5" />}
              </div>
              <div>
                <div className="text-sm font-semibold text-[#f2eae4]">
                  {previewing ? "Reading dataset and matching pairs…" : "1 · Drop an archive, folder or Native/Model pair"}
                </div>
                <div className="text-xs text-[#b0a195]">
                  {SUPPORTED_BATCH_FORMATS_TEXT} • {SUPPORTED_ARCHIVES_TEXT} (nested archives OK) • fold_/AF models matched by PDB ID
                </div>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" disabled={previewing} onClick={handleChooseArchive} className={btn}>
                <FileArchive className="h-3.5 w-3.5 text-amber-400" /> Archive
              </button>
              <button type="button" disabled={previewing} onClick={handleChooseFolder} className={btn}>
                <FolderOpen className="h-3.5 w-3.5 text-[#d9a06c]" /> Folder
              </button>
              <button type="button" disabled={previewing} onClick={handleChooseTwoFiles} className={btn}>
                <Files className="h-3.5 w-3.5 text-emerald-400" /> Files
              </button>
              {sampleAvailable && (
                <button
                  type="button"
                  disabled={previewing}
                  onClick={() => void loadPreview({ source_type: "sample" })}
                  className="flex items-center gap-1.5 rounded-lg bg-[#8c5a32] px-3.5 py-2 text-xs font-semibold text-[#f2eae4] hover:bg-[#9e6639] disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5" /> Sample (Part III.zip)
                </button>
              )}
            </div>
          </div>

          {preview && (
            <div className="mt-4 space-y-3" data-testid="benchmark-preview">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-semibold text-[#f2eae4]">{preview.source_label}</span>
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-emerald-300">{preview.pairs.length} matched pairs</span>
                {preview.unpaired.length > 0 && (
                  <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-amber-300">{preview.unpaired.length} unpaired</span>
                )}
                {preview.ignored.length > 0 && (
                  <span className="rounded-full bg-[#362b24] px-2 py-0.5 text-[#b0a195]">{preview.ignored.length} ignored</span>
                )}
                {previewCategories.map(([cat, n]) => (
                  <span key={cat} className="rounded border border-[#362b24] px-1.5 py-0.5 text-[11px] text-[#d9a06c]">
                    {cat} · {n}
                  </span>
                ))}
              </div>
              {preview.pairs.length > 0 && (
                <div className="max-h-56 overflow-auto rounded-lg border border-[#362b24] bg-[#0e0b0a]">
                  <table className="w-full text-left text-[11px]">
                    <thead className="sticky top-0 bg-[#120e0c] text-[#8a7b70]">
                      <tr>
                        <th className="px-3 py-1.5">Category</th>
                        <th className="px-3 py-1.5">PDB ID</th>
                        <th className="px-3 py-1.5">Native</th>
                        <th className="px-3 py-1.5">Model</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.pairs.map((p) => (
                        <tr key={p.pair_id} className="border-t border-[#29201b]">
                          <td className="px-3 py-1 text-[#d9a06c]">{p.category}</td>
                          <td className="px-3 py-1 font-mono font-semibold text-[#f2eae4]">{p.pdb_id}</td>
                          <td className="px-3 py-1 font-mono text-[#b0a195]" title={p.native_path}>{p.native}</td>
                          <td className="px-3 py-1 font-mono text-[#b0a195]" title={p.model_path}>{p.model}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {(preview.unpaired.length > 0 || preview.ignored.length > 0) && (
                <details className="text-[11px] text-[#b0a195]">
                  <summary className="cursor-pointer text-amber-200">Files that will not be analysed</summary>
                  {preview.unpaired.length > 0 && (
                    <div className="mt-1">
                      <span className="text-amber-300">Unpaired:</span> {preview.unpaired.join(", ")}
                    </div>
                  )}
                  {preview.ignored.length > 0 && (
                    <div className="mt-0.5">
                      <span className="text-[#8a7b70]">Ignored (no coordinates / unsupported):</span> {preview.ignored.join(", ")}
                    </div>
                  )}
                </details>
              )}
            </div>
          )}

          <input
            ref={archiveInputRef}
            type="file"
            accept={ARCHIVE_ACCEPT_ATTR}
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleUpload([f]);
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
              if (list.length) void handleUpload(list, list.map((f) => f.webkitRelativePath || f.name));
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
              if (list.length > 0) void handleUpload(list);
              e.target.value = "";
            }}
          />
        </section>
      )}

      {/* Step 2: metrics */}
      {!job && preview && preview.pairs.length > 0 && (
        <section className={`${card} space-y-3 p-5 text-xs`} data-testid="benchmark-step-metrics">
          <div className="text-sm font-semibold text-[#f2eae4]">2 · Metrics &amp; alignment</div>
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2 lg:grid-cols-4">
            {METRIC_OPTIONS.map((m) => {
              const disabled = m.locked || (m.id === "tm" && usalignFound === false);
              const checked = m.locked || metrics.has(m.id);
              return (
                <label
                  key={m.id}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2.5 ${
                    checked && !disabled ? "border-[#c68b59]/70 bg-[#8c5a32]/15" : "border-[#362b24] bg-[#201a16]"
                  } ${disabled ? "cursor-default opacity-70" : ""}`}
                  title={m.hint}
                >
                  <input
                    type="checkbox"
                    className="mt-0.5 h-3.5 w-3.5 accent-[#c68b59]"
                    checked={checked && !(m.id === "tm" && usalignFound === false)}
                    disabled={disabled}
                    onChange={() => toggleMetric(m.id)}
                  />
                  <span>
                    <span className="block font-semibold text-[#f2eae4]">{m.label}</span>
                    <span className="block text-[11px] text-[#8a7b70]">
                      {m.id === "tm" && usalignFound === false ? "USalign not found — install it in Tool Manager" : m.hint}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
          <label className="flex items-center gap-2 text-[#d8cbc0]">
            <input type="checkbox" className="h-3.5 w-3.5 accent-[#c68b59]" checked={showPerChain} onChange={(e) => setShowPerChain(e.target.checked)} />
            Per-chain breakdown (per-chain lists and expandable chain rows)
          </label>
          <button
            type="button"
            onClick={() => void runBenchmark()}
            disabled={busy}
            data-testid="benchmark-run-btn"
            className="flex items-center gap-1.5 rounded-lg bg-[#8c5a32] px-4 py-2 font-semibold text-[#f2eae4] hover:bg-[#9e6639] disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> Run benchmark on {preview.pairs.length} pair{preview.pairs.length > 1 ? "s" : ""}
          </button>
        </section>
      )}

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-[#b84a39]/60 bg-[#3a1814] px-4 py-3 text-xs text-[#f2eae4]">
          <AlertTriangle className="h-4 w-4 shrink-0 text-[#e06c58]" />
          <span>{errorMsg}</span>
        </div>
      )}
      {exportNote && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">{exportNote}</div>
      )}

      {/* Step 3: progress + dashboard */}
      {job && running && (
        <section className={`${card} space-y-2 p-4`} data-testid="benchmark-progress">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="flex items-center gap-2 font-medium text-[#f2eae4]">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[#c68b59]" />
              Analysing {job.source_label}
              {job.current_item ? ` • last: ${job.current_item}` : ""}
            </span>
            <span className="flex items-center gap-3 tabular-nums text-[#b0a195]">
              <span>
                {job.completed} / {job.total} ({progressPct}%)
              </span>
              <span>elapsed {fmtDuration(job.elapsed_sec)}</span>
              <span>ETA {fmtDuration(job.eta_sec)}</span>
              <button type="button" onClick={() => void handleCancel()} className="flex items-center gap-1 rounded border border-[#b84a39]/60 px-2 py-0.5 text-[#e06c58] hover:bg-[#3a1814]">
                <Square className="h-3 w-3" /> Cancel
              </button>
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-[#201a16]">
            <div className="h-full bg-gradient-to-r from-[#8c5a32] to-[#d9a06c] transition-all duration-300" style={{ width: `${progressPct}%` }} />
          </div>
        </section>
      )}

      {job && (job.status === "cancelled" || job.status === "failed") && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
          {job.status === "cancelled"
            ? `Run cancelled after ${job.completed} of ${job.total} pairs; results below cover the analysed pairs.`
            : `Run failed: ${job.error || "unknown error"}`}
        </div>
      )}
      {job && job.unpaired.length > 0 && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
          <span className="font-semibold">{job.unpaired.length} unpaired file(s):</span> {job.unpaired.slice(0, 6).join(", ")}
          {job.unpaired.length > 6 ? "…" : ""}
        </div>
      )}

      {job && summary && job.results.length > 0 && (
        <section className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6" data-testid="benchmark-kpis">
          <div className={`${card} p-3.5`}>
            <div className="text-[11px] font-medium uppercase tracking-wider text-[#8a7b70]">Pairs</div>
            <div className="mt-1 text-xl font-bold tabular-nums text-[#f2eae4]">
              {summary.succeeded}
              <span className="ml-1 text-xs font-normal text-[#b0a195]">/ {job.total} ok</span>
            </div>
            <div className="mt-0.5 text-[11px] tabular-nums">
              <span className={summary.failed ? "text-[#e06c58]" : "text-[#b0a195]"}>{summary.failed} failed</span>
              <span className="text-[#7c6d62]"> · </span>
              <span className="text-amber-300">{summary.with_warnings} with notes</span>
            </div>
          </div>
          <KpiCard label="Complex TM-score" stats={summary.complex_tm} digits={3} tone="text-[#d9a06c]" />
          <KpiCard
            label="Complex RMSD"
            stats={summary.complex_rmsd}
            digits={2}
            unit=" Å"
            tone="text-sky-400"
            hint="Full-length Cα RMSD over every sequence-matched residue of the mapped chains after one optimal rigid fit (no outlier pruning)."
          />
          <KpiCard label="Complex Cα-lDDT" stats={summary.complex_lddt} digits={3} tone="text-teal-300" />
          <KpiCard
            label="Interface ΔSASA"
            stats={summary.interface_dsasa}
            digits={0}
            unit=" Å²"
            tone="text-violet-300"
            hint="Model − Native buried interface area (half-BSA). Negative = model buries less surface than the native."
          />
          <div className={`${card} p-3.5`}>
            <div className="text-[11px] font-medium uppercase tracking-wider text-[#8a7b70]">Correct topology</div>
            <div className="mt-1 text-xl font-bold tabular-nums text-emerald-400">{tmPctGood !== null ? `${tmPctGood.toFixed(1)}%` : "—"}</div>
            <div className="mt-0.5 text-[11px] text-[#b0a195]">{tmPctGood !== null ? "pairs with complex TM > 0.5" : "needs TM-score"}</div>
          </div>
        </section>
      )}

      {job && job.results.length > 0 && (
        <section className="flex flex-wrap items-center gap-2 text-xs" data-testid="benchmark-toolbar">
          <div className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#0e0b0a] px-2.5 py-1.5">
            <Search className="h-3.5 w-3.5 text-[#7c6d62]" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search PDB ID, category, file, chain…"
              className="w-56 bg-transparent text-[#f2eae4] placeholder:text-[#7c6d62] focus:outline-none"
              aria-label="Search results"
            />
          </div>
          {(["all", "ok", "errors", "warnings"] as StatusFilter[]).map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => setStatusFilter(f)}
              className={`rounded-lg px-2.5 py-1.5 capitalize ${statusFilter === f ? "bg-[#8c5a32] text-[#f2eae4]" : "border border-[#362b24] text-[#b0a195] hover:text-[#f2eae4]"}`}
            >
              {f === "ok" ? "Succeeded" : f}
            </button>
          ))}
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            aria-label="Filter by category"
            className="rounded-lg border border-[#362b24] bg-[#0e0b0a] px-2 py-1.5 text-[#f2eae4]"
          >
            <option value="all">All categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <label className="ml-1 flex items-center gap-1.5 text-[#b0a195]">
            <input type="checkbox" className="h-3.5 w-3.5 accent-[#c68b59]" checked={showPerChain} onChange={(e) => setShowPerChain(e.target.checked)} />
            Per-chain
          </label>
          <span className="ml-auto text-[11px] text-[#8a7b70]">
            {filteredResults.length} of {job.results.length} pairs
          </span>
        </section>
      )}

      {job && job.results.length > 0 && groupedResults.length === 0 && (
        <div className={`${card} px-4 py-6 text-center text-xs text-[#8a7b70]`}>No pairs match the current search / filters.</div>
      )}

      {groupedResults.length > 0 && (
        <section className="relative overflow-hidden rounded-xl border border-[#362b24] bg-[#161210]">
          {scrollEdge.left && (
            <div aria-hidden className="pointer-events-none absolute inset-y-0 left-[120px] z-20 w-5 bg-gradient-to-r from-[#0e0b0a]/75 to-transparent" />
          )}
          {scrollEdge.right && (
            <div
              aria-hidden
              title="Scroll horizontally to see remaining columns"
              className="pointer-events-none absolute inset-y-0 right-0 z-20 w-7 bg-gradient-to-l from-[#0e0b0a]/95 to-transparent"
            />
          )}
          <div ref={tableScrollRef} onScroll={updateScrollEdge} className="overflow-x-auto">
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
                      aria-sort={sortKey === key ? (sortAsc ? "ascending" : "descending") : "none"}
                      className={
                        key === "pdb_id"
                          ? "sticky left-8 z-10 min-w-[88px] border-r border-[#362b24]/70 bg-[#120e0c] px-2 py-2.5 font-semibold whitespace-nowrap"
                          : "px-2 py-2.5 font-semibold whitespace-nowrap"
                      }
                    >
                      <button type="button" onClick={() => toggleSort(key)} className={`inline-flex items-center gap-1 hover:text-[#f2eae4] ${sortKey === key ? "text-[#f2eae4]" : ""}`}>
                        {label}
                        <ArrowUpDown className={`h-3 w-3 ${sortKey === key ? "text-[#d9a06c]" : "text-[#7c6d62]"}`} />
                      </button>
                    </th>
                  ))}
                  <th className="px-2 py-2.5 font-semibold whitespace-nowrap">Chain Mapping</th>
                  <th className="px-2 py-2.5 text-right font-semibold whitespace-nowrap">3D</th>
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
                              {showPerChain && row.chains.length > 0 && (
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
                                  {showPerChain && row.per_chain_tm_list && (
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
                              {showPerChain && row.per_chain_rmsd_list && (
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
                          {isOpen && showPerChain && (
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

      {job && job.results.some((r) => r.status === "ok") && (
        <div ref={chartsRef}>
          <ChartsPanel results={job.results} />
        </div>
      )}
    </div>
  );
}
