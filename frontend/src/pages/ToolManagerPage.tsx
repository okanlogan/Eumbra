import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  Download,
  FolderSearch,
  Loader2,
  RefreshCw,
  Wrench,
  XCircle,
} from "lucide-react";
import {
  fetchTools,
  installTool,
  redetectTools,
  saveToolsConfig,
} from "../lib/api";
import { nativeOpenFiles } from "../lib/native";
import type { AppConfig, ToolStatus } from "../types/api";
import { Badge, buttonClass, PageHeader, surfaceClass } from "../components/ui";

export default function ToolManagerPage() {
  const [tools, setTools] = useState<ToolStatus[]>([]);
  const [, setConfig] = useState<AppConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [installingId, setInstallingId] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const loadAll = async () => {
    setLoading(true);
    try {
      const data = await fetchTools();
      setTools(data.tools.filter((t) => t.id !== "usalign"));
      setConfig(data.config);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load tools");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleBrowsePath = async (toolId: string) => {
    const picked = await nativeOpenFiles(["Executables (*.exe;*.bat;*.sh;*.*)"]);
    if (picked === null) {
      const manual = window.prompt(`Enter full executable path for ${toolId}:`);
      if (manual === null) return;
      await updateToolPath(toolId, manual);
      return;
    }
    if (picked.length > 0) {
      await updateToolPath(toolId, picked[0]);
    }
  };

  const updateToolPath = async (toolId: string, path: string) => {
    setErrorMsg("");
    setMessage("");
    try {
      const res = await saveToolsConfig({ tool_paths: { [toolId]: path } });
      setTools(res.tools.filter((t) => t.id !== "usalign"));
      setConfig(res.config);
      setMessage(`Updated path for ${toolId}.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save path");
    }
  };

  const handleRedetect = async () => {
    setMessage("");
    const res = await redetectTools();
    setTools(res.tools.filter((t) => t.id !== "usalign"));
    setConfig(res.config);
    setMessage("Re-scanned system paths and bin/ folder.");
  };

  const handleInstall = async (toolId: string) => {
    setInstallingId(toolId);
    setErrorMsg("");
    setMessage("");
    try {
      const res = await installTool(toolId);
      setTools((prev) => prev.map((t) => (t.id === toolId ? res.tool : t)));
      setMessage(`${res.tool.display_name} installed to ${res.tool.path}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Installation failed");
    } finally {
      setInstallingId(null);
    }
  };

  const active = tools.filter((t) => !t.coming_soon);
  const upcoming = tools.filter((t) => t.coming_soon);
  const detected = active.filter((t) => t.found).length;

  const renderTool = (tool: ToolStatus) => (
    <div
      key={tool.id}
      data-testid={`tool-row-${tool.id}`}
      className={`grid grid-cols-[minmax(0,1.3fr)_minmax(0,1.6fr)_auto] items-center gap-4 px-4 py-3 transition-colors hover:bg-raised/60 ${
        tool.coming_soon ? "opacity-60" : ""
      }`}
    >
      <div className="flex min-w-0 items-start gap-3">
        <span
          className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-md)] ring-1 ring-inset ${
            tool.found ? "bg-ok/10 text-ok ring-ok/25" : "bg-well text-ink-3 ring-hairline"
          }`}
        >
          {tool.found ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
        </span>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[13px] font-medium text-ink">{tool.display_name}</span>
            {tool.found ? <Badge tone="ok">Detected</Badge> : <Badge>Missing</Badge>}
            {tool.coming_soon && <Badge tone="warn">Phase {tool.phase} • Soon</Badge>}
          </div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.06em] text-ink-3">{tool.category}</div>
          <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-ink-3" title={tool.description}>
            {tool.description}
          </p>
        </div>
      </div>

      <div className="min-w-0 space-y-1 rounded-[var(--radius-md)] bg-well px-2.5 py-2 text-[11px] shadow-[var(--shadow-inset)]">
        <div className="truncate font-mono text-ink-2" title={tool.path}>
          <span className="font-sans text-ink-3">Path </span>
          {tool.path || "—"}
        </div>
        <div className="truncate font-mono text-ink-3" title={tool.version}>
          <span className="font-sans">Version </span>
          {tool.version || "—"}
        </div>
      </div>

      <div className="flex shrink-0 items-center justify-end gap-1.5">
        {tool.path && tool.source === "config" && (
          <button type="button" onClick={() => updateToolPath(tool.id, "")} className={buttonClass("ghost", "sm")}>
            Clear
          </button>
        )}
        <button type="button" onClick={() => handleBrowsePath(tool.id)} className={buttonClass("secondary", "sm")}>
          <FolderSearch className="h-3.5 w-3.5 text-copper-hi" />
          Browse…
        </button>
        {tool.installable && (
          <button
            type="button"
            disabled={installingId === tool.id}
            onClick={() => handleInstall(tool.id)}
            className={buttonClass("primary", "sm")}
          >
            {installingId === tool.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
            {tool.found ? "Reinstall" : "Install"}
          </button>
        )}
      </div>
    </div>
  );

  return (
    <div className="mx-auto flex max-w-[1280px] flex-col gap-4 p-5">
      <PageHeader
        icon={<Wrench />}
        title="Modular Plugin & Tool Manager"
        subtitle="Auto-detects optional external binaries and stores custom executable paths in config.json."
        status={!loading ? <Badge tone={detected ? "ok" : "neutral"}>{detected} / {active.length} detected</Badge> : undefined}
        actions={
          <button type="button" onClick={handleRedetect} className={buttonClass("secondary", "md")}>
            <RefreshCw className="h-3.5 w-3.5" />
            Re-detect All
          </button>
        }
      />

      {/* Built-in calculation engines (no external binaries required) */}
      <section data-testid="builtin-engines" className={surfaceClass("panel", "p-4")}>
        <div className="mb-3 flex items-center gap-2">
          <Cpu className="h-3.5 w-3.5 text-copper" />
          <h2 className="text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-2">Built-in calculation engines</h2>
          <Badge tone="ok" dot className="ml-auto">Always active</Badge>
        </div>
        <div className="grid grid-cols-1 gap-3 text-xs md:grid-cols-2">
          <div className={surfaceClass("raised", "relative overflow-hidden px-4 py-3")}>
            <span aria-hidden className="absolute inset-y-3 left-0 w-[2px] rounded-full bg-copper" />
            <div className="font-medium text-ink">RMSD — Eumbra float64 Kabsch</div>
            <div className="mt-0.5 text-[11px] text-ink-3">
              Sequence-aligned Cα superposition in double precision. Always active; no PyMOL needed.
            </div>
          </div>
          <div className={surfaceClass("raised", "relative overflow-hidden px-4 py-3")}>
            <span aria-hidden className="absolute inset-y-3 left-0 w-[2px] rounded-full bg-copper" />
            <div className="font-medium text-ink">SASA — built-in Shrake-Rupley</div>
            <div className="mt-0.5 text-[11px] text-ink-3">
              Per-chain, complex and interface (half-BSA) SASA. Always active; no VMD needed.
            </div>
          </div>
        </div>
        <p className="mt-3 text-[11px] text-ink-3">
          PyMOL and VMD below are optional and only used to run your own scripts (pymol_run, source / vmd_run).
        </p>
      </section>

      {message && (
        <div className="rounded-[var(--radius-md)] bg-ok/10 px-4 py-2 text-xs text-ok ring-1 ring-inset ring-ok/30">{message}</div>
      )}
      {errorMsg && (
        <div className="rounded-[var(--radius-md)] bg-danger-wash px-4 py-2 text-xs text-ink ring-1 ring-inset ring-danger-line/60">
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-2 text-sm text-ink-2">
          <Loader2 className="h-4 w-4 animate-spin" /> Scanning tools…
        </div>
      ) : (
        <>
          <section className={surfaceClass("panel", "overflow-hidden")}>
            <div className="flex items-center gap-2 border-b border-hairline px-4 py-2.5">
              <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-2">External tools</span>
              <span className="font-mono text-[10px] text-ink-3">{active.length}</span>
            </div>
            <div className="divide-y divide-hairline-soft">{active.map(renderTool)}</div>
          </section>
          {upcoming.length > 0 && (
            <section className={surfaceClass("panel", "overflow-hidden")}>
              <div className="flex items-center gap-2 border-b border-hairline px-4 py-2.5">
                <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-3">Coming soon</span>
                <span className="font-mono text-[10px] text-ink-3">{upcoming.length}</span>
              </div>
              <div className="divide-y divide-hairline-soft">{upcoming.map(renderTool)}</div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
