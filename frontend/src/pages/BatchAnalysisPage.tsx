import { Fragment, memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Readout } from "../components/Readout";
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
  previewBatch,
  startBatch,
  uploadFiles,
} from "../lib/api";
import type { BatchSourcePayload } from "../lib/api";
import { isExpiredPreview, pollingRetryMs } from "../lib/batchRecovery";
import { mergeBatchDelta } from "../lib/batchPolling";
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
  { id: "tm", label: "TM-score", hint: "Built-in USalign complex + per-chain TM-score" },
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
      ? "bg-ok/10 text-ok border-ok/30"
      : state === "active"
        ? "bg-copper/25 text-ink border-copper"
        : "bg-raised text-ink-3 border-line";
  return (
    <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-[11px] font-medium ${cls}`}>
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
    <div className="rounded-lg border border-line bg-panel p-4" title={hint}>
      <div className="text-[11px] font-medium text-ink-3">{label}</div>
      <div className={`mt-1 text-xl font-medium tabular-nums ${tone}`}>
        <Readout value={stats ? fmt(stats.mean, digits, unit) : "—"} />
        <span className="ml-1 text-[10px] font-normal text-ink-3">mean</span>
      </div>
      <div className="mt-0.5 text-[11px] tabular-nums text-ink-2">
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

const BatchResultRow = memo(function BatchResultRow({
  jobId, row, isOpen, showPerChain, note, setExpandedPairs, handleSaveCorrected,
}: {
  jobId: string;
  row: PairResult;
  isOpen: boolean;
  showPerChain: boolean;
  note?: string;
  setExpandedPairs: React.Dispatch<React.SetStateAction<Record<string, boolean>>>;
  handleSaveCorrected: (row: PairResult, objective: "rmsd" | "tm") => Promise<void>;
}) {
  const navigate = useNavigate();
  const tmMap = row.tm_chain_mapping || row.chain_mapping;
  const rmsdMap = row.rmsd_chain_mapping || row.chain_mapping;
  const diverged = Boolean(row.mappings_diverge && rmsdMap && tmMap && rmsdMap !== tmMap);
  const tmBadge =
    row.complex_tm === null
      ? "text-ink-2"
      : row.complex_tm >= 0.8
        ? "text-ok font-medium"
        : row.complex_tm >= 0.5
          ? "text-warn font-medium"
          : "text-danger font-medium";
  return (
    <>
      <tr className="group border-b border-line-soft hover:bg-lift/70">
        <td className="sticky left-0 z-10 w-8 min-w-[32px] bg-panel px-2 py-2 group-hover:bg-lift">
          {showPerChain && row.chains.length > 0 && (
            <button
              type="button"
              onClick={() =>
                setExpandedPairs((prev) => ({
                  ...prev,
                  [row.pair_id]: !prev[row.pair_id],
                }))
              }
              className="text-ink-2 hover:text-ink"
            >
              {isOpen ? (
                <ChevronDown className="h-4 w-4" />
              ) : (
                <ChevronRight className="h-4 w-4" />
              )}
            </button>
          )}
        </td>
        <td className="sticky left-8 z-10 min-w-[88px] whitespace-nowrap border-r border-line/70 bg-panel px-2 py-2 font-mono font-medium text-ink group-hover:bg-lift">
          <button
            type="button"
            onClick={() =>
              navigate(
                `/?job_id=${encodeURIComponent(jobId)}&pair_id=${encodeURIComponent(row.pair_id)}&pdb_id=${encodeURIComponent(row.pdb_id)}`
              )
            }
            className="hover:text-copper-hi hover:underline"
          >
            {row.pdb_id}
          </button>
        </td>
        <td className="px-2 py-2 whitespace-nowrap tabular-nums text-ink-2">
          {row.chain_count}
        </td>
        <td className="px-2 py-2 tabular-nums text-ink">
          {row.status === "error" ? (
            <span className="text-danger">Error</span>
          ) : (
            <>
              <div className="whitespace-nowrap font-medium">
                {row.per_chain_tm_mean?.toFixed(3) ?? "—"}
              </div>
              {showPerChain && row.per_chain_tm_list && (
                <div
                  className="max-w-[150px] truncate text-[10px] text-ink-3"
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
          className="px-2 py-2 whitespace-nowrap tabular-nums font-medium text-teal-300"
          title={row.per_chain_lddt_list ? `Per-chain lDDT: ${row.per_chain_lddt_list}` : "Cα-lDDT"}
        >
          {row.complex_lddt != null ? row.complex_lddt.toFixed(3) : "—"}
        </td>
        <td className="px-2 py-2 tabular-nums text-ink">
          <div className="whitespace-nowrap font-medium">
            {row.per_chain_rmsd_mean != null ? `${row.per_chain_rmsd_mean.toFixed(2)} Å` : "—"}
          </div>
          {showPerChain && row.per_chain_rmsd_list && (
            <div
              className="max-w-[150px] truncate text-[10px] text-ink-3"
              title={row.per_chain_rmsd_list}
            >
              {row.per_chain_rmsd_list}
            </div>
          )}
        </td>
        <td className="px-2 py-2 whitespace-nowrap tabular-nums text-sky-300 font-medium">
          {row.complex_rmsd !== null ? `${row.complex_rmsd.toFixed(2)} Å` : "—"}
        </td>
        <td className="px-2 py-2 whitespace-nowrap tabular-nums text-ink-2">
          {row.native_complex_sasa !== null
            ? `${Math.round(row.native_complex_sasa)} / ${Math.round(row.model_complex_sasa ?? 0)}`
            : "—"}
        </td>
        <td
          className="px-2 py-2 whitespace-nowrap tabular-nums text-ink-2"
          title="Interface buried surface area ΔSASA = (Σ SASA_chain − SASA_complex) / 2 for Native / Model"
        >
          {row.native_interface_sasa !== null
            ? `${Math.round(row.native_interface_sasa)} / ${Math.round(row.model_interface_sasa ?? 0)} Å²`
            : "—"}
        </td>
        <td
          className="max-w-[180px] truncate px-2 py-2 font-mono text-[11px] text-ink-2"
          title={row.status === "error" ? row.error || "" : diverged ? `TM: ${tmMap} | RMSD: ${rmsdMap}` : tmMap}
        >
          {row.status === "error" ? (
            <span className="text-danger">{row.error}</span>
          ) : diverged ? (
            <div
              className="space-y-0.5 leading-tight"
              title="Quaternary mismatch: USalign's TM-maximizing chain permutation differs from the RMSD-minimizing permutation."
            >
              <div className="truncate">
                <span className="text-emerald-400 font-medium">TM:</span> {tmMap}
              </div>
              <div className="truncate">
                <span className="text-sky-300 font-medium">RMSD:</span> {rmsdMap}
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
                  `/?job_id=${encodeURIComponent(jobId)}&pair_id=${encodeURIComponent(row.pair_id)}&pdb_id=${encodeURIComponent(row.pdb_id)}`
                )
              }
              className="inline-flex items-center gap-1 rounded bg-raised px-2 py-1 text-[11px] font-medium text-copper-hi hover:bg-copper-lo hover:text-ink"
            >
              <Box className="h-3 w-3" />
              View
            </button>
          )}
        </td>
      </tr>
      {isOpen && showPerChain && (
        <tr className="bg-canvas">
          <td colSpan={12} className="px-4 py-3">
            <ExpandedPairDetail
              row={row}
              tmMap={tmMap}
              rmsdMap={rmsdMap}
              diverged={diverged}
              note={note}
              onSaveCorrected={() => void handleSaveCorrected(row, "rmsd")}
              onOpenCorrected={() =>
                navigate(
                  `/?job_id=${encodeURIComponent(jobId)}&pair_id=${encodeURIComponent(row.pair_id)}&pdb_id=${encodeURIComponent(row.pdb_id)}&corrected=1`
                )
              }
            />
          </td>
        </tr>
      )}
    </>
  );
});

const BatchCharts = memo(ChartsPanel);

export default function BatchAnalysisPage() {
  const [job, setJob] = useState<BatchJob | null>(null);
  const [jobId, setJobId] = useState<string>(() => sessionStorage.getItem("eumbra_last_job_id") || "");
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [pollNotice, setPollNotice] = useState("");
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

  const handleSaveCorrected = useCallback(async (row: PairResult, objective: "rmsd" | "tm" = "rmsd") => {
    if (!jobId) return;
    const base = stripStructureSuffix(row.model_path || "model") || "model";
    const defaultName = `${base}_corrected.pdb`;
    try {
      const chosen = await nativeSaveFile(defaultName, ["PDB Structure (*.pdb)", "mmCIF Structure (*.cif)"]);
      if (chosen === null || chosen === "") return;
      if (chosen === undefined) {
        const res = await fetchCorrectedModel({ job_id: jobId, pair_id: row.pair_id, format: "pdb", objective });
        triggerBlobDownload(new Blob([res.data], { type: "chemical/x-pdb" }), res.filename);
        setCorrectedNote((p) => ({ ...p, [row.pair_id]: `Downloaded ${res.filename} (${res.description})` }));
      } else {
        const res = await fetchCorrectedModel({ job_id: jobId, pair_id: row.pair_id, output_path: chosen, objective });
        setCorrectedNote((p) => ({ ...p, [row.pair_id]: `Saved ${res.path} (${res.description})` }));
      }
    } catch (err) {
      setCorrectedNote((p) => ({ ...p, [row.pair_id]: err instanceof Error ? `Error: ${err.message}` : "Error" }));
    }
  }, [jobId]);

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
      .then((h) => {
        if (!active) return;
        setSampleAvailable(Boolean(h.sample_available));
        const found = h.usalign_available !== false;
        setUsalignFound(found);
        if (!found) setMetrics((prev) => new Set([...prev].filter((m) => m !== "tm")));
      })
      .catch(() => setUsalignFound(null));
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setPollNotice("");
    if (!jobId) return;
    let active = true;
    let failures = 0;
    // Local to this effect so a reconnect or a different job always starts at zero.
    let snapshot: BatchJob | null = null;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const delta = await fetchJob(jobId, snapshot?.results.length ?? 0);
        if (!active) return;
        snapshot = delta.job_id === jobId ? mergeBatchDelta(snapshot, delta) : null;
        if (!snapshot) throw new Error("Inconsistent batch update. Refreshing results.");
        failures = 0;
        setPollNotice("");
        setJob(snapshot);
        if (snapshot.status === "queued" || snapshot.status === "running") {
          timer = window.setTimeout(poll, 600);
        } else {
          setBusy(false);
        }
      } catch (err) {
        if (!active) return;
        const delay = pollingRetryMs(err, failures++);
        if (delay !== null) {
          setPollNotice(`Job status unavailable. Retrying in ${(delay / 1000).toFixed(1)} s…`);
          timer = window.setTimeout(poll, delay);
          return;
        }
        setBusy(false);
        setJob(null);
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
        if (!source || !isExpiredPreview(err)) throw err;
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

  const categories = useMemo(() => Array.from(new Set((job?.results || []).map((r) => r.category))), [job?.results]);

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
  }, [job?.results, query, statusFilter, categoryFilter]);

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

  // Elapsed/ETA updates do not need to walk the table or create row elements.
  const tableRows = useMemo(() => groupedResults.map((group) => (
    <Fragment key={group.category}>
      <tr className="border-y border-line bg-raised">
        <td colSpan={12} className="px-3 py-2 text-xs font-medium text-copper-hi">
          {group.category} ({group.items.length})
        </td>
      </tr>
      {group.items.map(row => (
        <BatchResultRow
          key={row.pair_id}
          jobId={jobId}
          row={row}
          isOpen={Boolean(expandedPairs[row.pair_id])}
          showPerChain={showPerChain}
          note={correctedNote[row.pair_id]}
          setExpandedPairs={setExpandedPairs}
          handleSaveCorrected={handleSaveCorrected}
        />
      ))}
      {/* Category Averages Row */}
      <tr className="border-b border-line bg-well text-[11px] font-medium text-ink-2">
        <td className="sticky left-0 z-10 w-8 min-w-[32px] bg-well px-2 py-2" />
        <td className="sticky left-8 z-10 whitespace-nowrap border-r border-line/70 bg-well px-2 py-2 text-ink-3">
          Category Average
        </td>
        <td className="px-2 py-2" />
        <td className="px-2 py-2 whitespace-nowrap tabular-nums">
          {group.avgPerChainTm !== null ? group.avgPerChainTm.toFixed(3) : "—"}
        </td>
        <td className="px-2 py-2 whitespace-nowrap tabular-nums text-copper-hi">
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
  )), [groupedResults, jobId, expandedPairs, showPerChain, correctedNote, handleSaveCorrected]);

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
  }, [job?.results, job?.summary]);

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
  const card = "rounded-lg border border-line bg-panel";
  const btn =
    "flex items-center gap-1.5 rounded-lg border border-line bg-raised px-3 py-2 text-xs font-medium text-ink hover:border-copper hover:bg-lift disabled:opacity-50";
  const previewCategories = useMemo(() => {
    const m = new Map<string, number>();
    for (const p of preview?.pairs || []) m.set(p.category, (m.get(p.category) || 0) + 1);
    return Array.from(m.entries());
  }, [preview]);

  const tmPctGood = useMemo(() => {
    const tms = (job?.results || []).filter((r) => r.status === "ok" && r.complex_tm != null).map((r) => r.complex_tm as number);
    return tms.length ? (tms.filter((v) => v > 0.5).length / tms.length) * 100 : null;
  }, [job?.results]);

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-medium tracking-tight text-ink">Structural Benchmark &amp; Batch Analysis</h1>
          <p className="text-xs text-ink-2">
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
                className="flex items-center gap-1.5 rounded-md border border-line bg-raised px-3.5 py-2 text-xs font-medium text-ink transition-colors hover:bg-lift"
              >
                <Download className="h-3.5 w-3.5" />
                Export
                <ChevronDown className="h-3.5 w-3.5" />
              </button>
              {exportMenuOpen && (
                <div className="absolute right-0 z-30 mt-1.5 w-60 rounded-lg border border-line bg-panel py-1 text-xs shadow-lg shadow-black/40">
                  <div className="px-3 py-1 text-[10px] font-medium text-ink-3">Data</div>
                  {(
                    [
                      ["Excel Workbook", ".xlsx", () => void handleExport("xlsx")],
                      ["CSV Table", ".csv", () => void handleExport("csv")],
                    ] as Array<[string, string, () => void]>
                  ).map(([label, tag, fn]) => (
                    <button key={label} type="button" onClick={fn} className="flex w-full items-center justify-between px-3 py-1.5 text-left text-ink hover:bg-lift">
                      <span>{label}</span>
                      <span className="font-mono text-[10px] text-ink-3">{tag}</span>
                    </button>
                  ))}
                  <div className="my-1 border-t border-line" />
                  <div className="px-3 py-1 text-[10px] font-medium text-ink-3">Publication tables</div>
                  {(
                    [
                      ["Copy Markdown Table", "clipboard", () => void handleExportText("markdown", "copy")],
                      ["Save Markdown File", ".md", () => void handleExportText("markdown", "save")],
                      ["Copy LaTeX Table", "booktabs", () => void handleExportText("latex", "copy")],
                      ["Save LaTeX File", ".tex", () => void handleExportText("latex", "save")],
                    ] as Array<[string, string, () => void]>
                  ).map(([label, tag, fn]) => (
                    <button key={label} type="button" onClick={fn} className="flex w-full items-center justify-between px-3 py-1.5 text-left text-ink hover:bg-lift">
                      <span>{label}</span>
                      <span className="font-mono text-[10px] text-ink-2">{tag}</span>
                    </button>
                  ))}
                  <div className="my-1 border-t border-line" />
                  <button type="button" onClick={scrollToCharts} className="flex w-full items-center justify-between px-3 py-1.5 text-left text-ink hover:bg-lift">
                    <span className="flex items-center gap-1.5">
                      <ImageDown className="h-3.5 w-3.5 text-copper-hi" /> Plots
                    </span>
                    <span className="font-mono text-[10px] text-ink-2">SVG / PNG / PDF</span>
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
            <span className={state === "todo" ? "text-ink-3" : "text-ink"}>{label}</span>
            {i < 2 && <span className="mx-1 h-px w-8 bg-line" />}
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
          className={`rounded-lg border-2 border-dashed p-5 transition ${
            dragOver ? "border-copper bg-copper/[0.14]" : "border-line bg-panel"
          }`}
          data-testid="benchmark-step-dataset"
        >
          <div className="flex flex-col items-center justify-between gap-4 md:flex-row">
            <div className="flex items-center gap-3.5">
              <div className="flex h-11 w-11 items-center justify-center rounded-lg bg-copper/[0.18] text-copper">
                {previewing ? <Loader2 className="h-5 w-5 animate-spin" /> : <Upload className="h-5 w-5" />}
              </div>
              <div>
                <div className="text-sm font-medium text-ink">
                  {previewing ? "Reading dataset and matching pairs…" : "1 · Drop an archive, folder or Native/Model pair"}
                </div>
                <div className="text-xs text-ink-2">
                  {SUPPORTED_BATCH_FORMATS_TEXT} • {SUPPORTED_ARCHIVES_TEXT} (nested archives OK) • fold_/AF models matched by PDB ID
                </div>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" disabled={previewing} onClick={handleChooseArchive} className={btn}>
                <FileArchive className="h-3.5 w-3.5 text-ink-3" /> Archive
              </button>
              <button type="button" disabled={previewing} onClick={handleChooseFolder} className={btn}>
                <FolderOpen className="h-3.5 w-3.5 text-copper-hi" /> Folder
              </button>
              <button type="button" disabled={previewing} onClick={handleChooseTwoFiles} className={btn}>
                <Files className="h-3.5 w-3.5 text-ink-3" /> Files
              </button>
              {sampleAvailable && (
                <button
                  type="button"
                  disabled={previewing}
                  onClick={() => void loadPreview({ source_type: "sample" })}
                  className="flex items-center gap-1.5 rounded-lg bg-copper-lo px-3.5 py-2 text-xs font-medium text-ink hover:bg-copper-md disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5" /> Sample (Part III.zip)
                </button>
              )}
            </div>
          </div>

          {preview && (
            <div className="mt-4 space-y-3" data-testid="benchmark-preview">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-medium text-ink">{preview.source_label}</span>
                <span className="rounded-full bg-ok/10 px-2 py-0.5 text-ok">{preview.pairs.length} matched pairs</span>
                {preview.unpaired.length > 0 && (
                  <span className="rounded-full bg-warn/10 px-2 py-0.5 text-warn">{preview.unpaired.length} unpaired</span>
                )}
                {preview.ignored.length > 0 && (
                  <span className="rounded-full bg-line px-2 py-0.5 text-ink-2">{preview.ignored.length} ignored</span>
                )}
                {previewCategories.map(([cat, n]) => (
                  <span key={cat} className="rounded border border-line px-1.5 py-0.5 text-[11px] text-copper-hi">
                    {cat} · {n}
                  </span>
                ))}
              </div>
              {preview.pairs.length > 0 && (
                <div className="max-h-56 overflow-auto rounded-lg border border-line bg-canvas">
                  <table className="w-full text-left text-[11px]">
                    <thead className="sticky top-0 bg-well text-ink-3">
                      <tr>
                        <th className="px-3 py-1.5">Category</th>
                        <th className="px-3 py-1.5">PDB ID</th>
                        <th className="px-3 py-1.5">Native</th>
                        <th className="px-3 py-1.5">Model</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.pairs.map((p) => (
                        <tr key={p.pair_id} className="border-t border-line-soft">
                          <td className="px-3 py-1 text-copper-hi">{p.category}</td>
                          <td className="px-3 py-1 font-mono font-medium text-ink">{p.pdb_id}</td>
                          <td className="px-3 py-1 font-mono text-ink-2" title={p.native_path}>{p.native}</td>
                          <td className="px-3 py-1 font-mono text-ink-2" title={p.model_path}>{p.model}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {(preview.unpaired.length > 0 || preview.ignored.length > 0) && (
                <details className="text-[11px] text-ink-2">
                  <summary className="cursor-pointer text-warn">Files that will not be analysed</summary>
                  {preview.unpaired.length > 0 && (
                    <div className="mt-1">
                      <span className="text-warn">Unpaired:</span> {preview.unpaired.join(", ")}
                    </div>
                  )}
                  {preview.ignored.length > 0 && (
                    <div className="mt-0.5">
                      <span className="text-ink-3">Ignored (no coordinates / unsupported):</span> {preview.ignored.join(", ")}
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
          <div className="text-sm font-medium text-ink">2 · Metrics &amp; alignment</div>
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2 lg:grid-cols-4">
            {METRIC_OPTIONS.map((m) => {
              const disabled = m.locked || (m.id === "tm" && usalignFound === false);
              const checked = m.locked || metrics.has(m.id);
              return (
                <label
                  key={m.id}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2.5 ${
                    checked && !disabled ? "border-copper/70 bg-copper-lo/15" : "border-line bg-raised"
                  } ${disabled ? "cursor-default opacity-70" : ""}`}
                  title={m.hint}
                >
                  <input
                    type="checkbox"
                    className="mt-0.5 h-3.5 w-3.5 accent-copper"
                    checked={checked && !(m.id === "tm" && usalignFound === false)}
                    disabled={disabled}
                    onChange={() => toggleMetric(m.id)}
                  />
                  <span>
                    <span className="block font-medium text-ink">{m.label}</span>
                    <span className="block text-[11px] text-ink-3">
                      {m.id === "tm" && usalignFound === false ? "Bundled USalign binary unavailable" : m.hint}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
          <label className="flex items-center gap-2 text-ink">
            <input type="checkbox" className="h-3.5 w-3.5 accent-copper" checked={showPerChain} onChange={(e) => setShowPerChain(e.target.checked)} />
            Per-chain breakdown (per-chain lists and expandable chain rows)
          </label>
          <button
            type="button"
            onClick={() => void runBenchmark()}
            disabled={busy}
            data-testid="benchmark-run-btn"
            className="flex items-center gap-1.5 rounded-lg bg-copper-lo px-4 py-2 font-medium text-ink hover:bg-copper-md disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> Run benchmark on {preview.pairs.length} pair{preview.pairs.length > 1 ? "s" : ""}
          </button>
        </section>
      )}

      {pollNotice && <p role="status" className="text-xs text-warn">{pollNotice}</p>}
      {errorMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-danger-line/60 bg-danger-wash px-4 py-3 text-xs text-ink">
          <AlertTriangle className="h-4 w-4 shrink-0 text-danger" />
          <span>{errorMsg}</span>
        </div>
      )}
      {exportNote && (
        <div className="rounded-lg border border-ok/30 bg-ok/10 px-4 py-2.5 text-xs text-ok">{exportNote}</div>
      )}

      {/* Step 3: progress + dashboard */}
      {job && running && (
        <section className={`${card} space-y-2 p-4`} data-testid="benchmark-progress">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="flex items-center gap-2 font-medium text-ink">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-copper" />
              Analysing {job.source_label}
              {job.current_item ? ` • last: ${job.current_item}` : ""}
            </span>
            <span className="flex items-center gap-3 tabular-nums text-ink-2">
              <span>
                {job.completed} / {job.total} ({progressPct}%)
              </span>
              <span>elapsed {fmtDuration(job.elapsed_sec)}</span>
              <span>ETA {fmtDuration(job.eta_sec)}</span>
              <button type="button" onClick={() => void handleCancel()} className="flex items-center gap-1 rounded border border-danger-line/60 px-2 py-0.5 text-danger hover:bg-danger-wash">
                <Square className="h-3 w-3" /> Cancel
              </button>
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-sm bg-raised">
            <div className="h-full w-full origin-left bg-copper transition-transform duration-300 ease-out" style={{ transform: `scaleX(${progressPct / 100})` }} />
          </div>
        </section>
      )}

      {job && (job.status === "cancelled" || job.status === "failed") && (
        <div className="rounded-lg border border-warn/30 bg-warn/10 px-4 py-2.5 text-xs text-warn">
          {job.status === "cancelled"
            ? `Run cancelled after ${job.completed} of ${job.total} pairs; results below cover the analysed pairs.`
            : `Run failed: ${job.error || "unknown error"}`}
        </div>
      )}
      {job && job.unpaired.length > 0 && (
        <div className="rounded-lg border border-warn/30 bg-warn/10 px-4 py-2.5 text-xs text-warn">
          <span className="font-medium">{job.unpaired.length} unpaired file(s):</span> {job.unpaired.slice(0, 6).join(", ")}
          {job.unpaired.length > 6 ? "…" : ""}
        </div>
      )}

      {job && summary && job.results.length > 0 && (
        <section className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6" data-testid="benchmark-kpis">
          <div className={`${card} p-4`}>
            <div className="text-[11px] font-medium text-ink-3">Pairs</div>
            <div className="mt-1 text-xl font-medium tabular-nums text-ink">
              {summary.succeeded}
              <span className="ml-1 text-xs font-normal text-ink-2">/ {job.total} ok</span>
            </div>
            <div className="mt-0.5 text-[11px] tabular-nums">
              <span className={summary.failed ? "text-danger" : "text-ink-2"}>{summary.failed} failed</span>
              <span className="text-ink-3"> · </span>
              <span className="text-warn">{summary.with_warnings} with notes</span>
            </div>
          </div>
          <KpiCard label="Complex TM-score" stats={summary.complex_tm} digits={3} tone="text-copper-hi" />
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
          <div className={`${card} p-4`}>
            <div className="text-[11px] font-medium text-ink-3">Correct topology</div>
            <div className="mt-1 text-xl font-medium tabular-nums text-ok">{tmPctGood !== null ? `${tmPctGood.toFixed(1)}%` : "—"}</div>
            <div className="mt-0.5 text-[11px] text-ink-2">{tmPctGood !== null ? "pairs with complex TM > 0.5" : "needs TM-score"}</div>
          </div>
        </section>
      )}

      {job && job.results.length > 0 && (
        <section className="flex flex-wrap items-center gap-2 text-xs" data-testid="benchmark-toolbar">
          <div className="flex items-center gap-1.5 rounded-lg border border-line bg-canvas px-2.5 py-1.5">
            <Search className="h-3.5 w-3.5 text-ink-3" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search PDB ID, category, file, chain…"
              className="w-56 bg-transparent text-ink placeholder:text-ink-3 focus:outline-none"
              aria-label="Search results"
            />
          </div>
          {(["all", "ok", "errors", "warnings"] as StatusFilter[]).map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => setStatusFilter(f)}
              className={`rounded-lg px-2.5 py-1.5 capitalize ${statusFilter === f ? "bg-copper-lo text-ink" : "border border-line text-ink-2 hover:text-ink"}`}
            >
              {f === "ok" ? "Succeeded" : f}
            </button>
          ))}
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            aria-label="Filter by category"
            className="rounded-lg border border-line bg-canvas px-2 py-1.5 text-ink"
          >
            <option value="all">All categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <label className="ml-1 flex items-center gap-1.5 text-ink-2">
            <input type="checkbox" className="h-3.5 w-3.5 accent-copper" checked={showPerChain} onChange={(e) => setShowPerChain(e.target.checked)} />
            Per-chain
          </label>
          <span className="ml-auto text-[11px] text-ink-3">
            {filteredResults.length} of {job.results.length} pairs
          </span>
        </section>
      )}

      {job && job.results.length > 0 && groupedResults.length === 0 && (
        <div className={`${card} px-4 py-6 text-center text-xs text-ink-3`}>No pairs match the current search / filters.</div>
      )}

      {groupedResults.length > 0 && (
        <section className="relative overflow-hidden rounded-lg border border-line bg-panel">
          {scrollEdge.left && (
            <div aria-hidden className="pointer-events-none absolute inset-y-0 left-[120px] z-20 w-5 bg-gradient-to-r from-canvas/75 to-transparent" />
          )}
          {scrollEdge.right && (
            <div
              aria-hidden
              title="Scroll horizontally to see remaining columns"
              className="pointer-events-none absolute inset-y-0 right-0 z-20 w-7 bg-gradient-to-l from-canvas/95 to-transparent"
            />
          )}
          <div ref={tableScrollRef} onScroll={updateScrollEdge} className="overflow-x-auto">
            <table className="min-w-max w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-line bg-well text-ink-2">
                  <th className="sticky left-0 z-10 w-8 min-w-[32px] bg-well px-2 py-2.5" />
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
                          ? "sticky left-8 z-10 min-w-[88px] border-r border-line/70 bg-well px-2 py-2.5 font-medium whitespace-nowrap"
                          : "px-2 py-2.5 font-medium whitespace-nowrap"
                      }
                    >
                      <button type="button" onClick={() => toggleSort(key)} className={`inline-flex items-center gap-1 hover:text-ink ${sortKey === key ? "text-ink" : ""}`}>
                        {label}
                        <ArrowUpDown className={`h-3 w-3 ${sortKey === key ? "text-copper-hi" : "text-ink-3"}`} />
                      </button>
                    </th>
                  ))}
                  <th className="px-2 py-2.5 font-medium whitespace-nowrap">Chain Mapping</th>
                  <th className="px-2 py-2.5 text-right font-medium whitespace-nowrap">3D</th>
                </tr>
              </thead>
              <tbody>
                {tableRows}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {job && job.results.some((r) => r.status === "ok") && (
        <div ref={chartsRef}>
          <BatchCharts results={job.results} />
        </div>
      )}
    </div>
  );
}
