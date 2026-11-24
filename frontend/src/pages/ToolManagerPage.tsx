import { useEffect, useState } from "react";
import {
  CheckCircle2,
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

export default function ToolManagerPage() {
  const [tools, setTools] = useState<ToolStatus[]>([]);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [installingId, setInstallingId] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const loadAll = async () => {
    setLoading(true);
    try {
      const data = await fetchTools();
      setTools(data.tools);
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
      setTools(res.tools);
      setConfig(res.config);
      setMessage(`Updated path for ${toolId}.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save path");
    }
  };

  const handleToggle = async (field: "use_pymol_rmsd" | "use_vmd_sasa", val: boolean) => {
    try {
      const res = await saveToolsConfig({ [field]: val });
      setTools(res.tools);
      setConfig(res.config);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save toggle");
    }
  };

  const handleRedetect = async () => {
    setMessage("");
    const res = await redetectTools();
    setTools(res.tools);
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

  const pymolFound = Boolean(tools.find((t) => t.id === "pymol")?.found);
  const vmdFound = Boolean(tools.find((t) => t.id === "vmd")?.found);

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#f2eae4] flex items-center gap-2">
            <Wrench className="h-5 w-5 text-[#c68b59]" />
            Modular Plugin &amp; Tool Manager
          </h1>
          <p className="text-xs text-[#b0a195]">
            Auto-detects installed binaries, stores custom paths in config.json, and installs lightweight tools into bin/.
          </p>
        </div>
        <button
          type="button"
          onClick={handleRedetect}
          className="flex items-center gap-1.5 rounded-lg border border-[#362b24] bg-[#201a16] px-3.5 py-2 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Re-detect All
        </button>
      </header>

      {/* Engine Settings Toggles */}
      {config && (
        <section className="rounded-xl border border-[#362b24] bg-[#161210] p-4">
          <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#b0a195]">
            Optional Local Engine Overrides
          </h2>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 text-xs">
            <label className="flex items-center justify-between rounded-lg border border-[#362b24] bg-[#201a16] px-4 py-3">
              <div>
                <div className="font-semibold text-[#f2eae4]">Use local PyMOL for RMSD (pymol -ckq)</div>
                <div className="text-[#b0a195]">
                  {pymolFound ? "PyMOL detected and ready" : "Disabled — PyMOL not detected (Biopython active)"}
                </div>
              </div>
              <input
                type="checkbox"
                disabled={!pymolFound}
                checked={config.use_pymol_rmsd}
                onChange={(e) => handleToggle("use_pymol_rmsd", e.target.checked)}
                className="h-4 w-4 accent-[#c68b59] disabled:opacity-40"
              />
            </label>

            <label className="flex items-center justify-between rounded-lg border border-[#362b24] bg-[#201a16] px-4 py-3">
              <div>
                <div className="font-semibold text-[#f2eae4]">Use local VMD for SASA (vmd -dispdev text)</div>
                <div className="text-[#b0a195]">
                  {vmdFound ? "VMD detected and ready" : "Disabled — VMD not detected (Biopython ShrakeRupley active)"}
                </div>
              </div>
              <input
                type="checkbox"
                disabled={!vmdFound}
                checked={config.use_vmd_sasa}
                onChange={(e) => handleToggle("use_vmd_sasa", e.target.checked)}
                className="h-4 w-4 accent-[#c68b59] disabled:opacity-40"
              />
            </label>
          </div>
        </section>
      )}

      {message && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200">
          {message}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-[#b84a39]/60 bg-[#3a1814] px-4 py-2.5 text-xs text-[#f2eae4]">
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-2 text-sm text-[#b0a195]">
          <Loader2 className="h-4 w-4 animate-spin" /> Scanning tools...
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {tools.map((tool) => (
            <div
              key={tool.id}
              className="flex flex-col justify-between rounded-xl border border-[#362b24] bg-[#161210] p-4"
            >
              <div className="space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-bold text-[#f2eae4]">{tool.display_name}</div>
                    <div className="text-[11px] text-[#b0a195]">{tool.category}</div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {tool.coming_soon && (
                      <span className="rounded bg-[#201a16] px-2 py-0.5 text-[10px] font-semibold uppercase text-amber-300">
                        Phase {tool.phase} • Soon
                      </span>
                    )}
                    {tool.found ? (
                      <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" /> Detected
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded bg-[#201a16] px-2 py-0.5 text-[11px] font-medium text-[#b0a195]">
                        <XCircle className="h-3 w-3" /> Missing
                      </span>
                    )}
                  </div>
                </div>

                <p className="text-xs text-[#b0a195] leading-relaxed">{tool.description}</p>

                <div className="rounded-lg border border-[#29201b] bg-[#0e0b0a] p-2.5 text-[11px] space-y-1">
                  <div className="truncate font-mono text-[#f2eae4]" title={tool.path}>
                    <span className="text-[#7c6d62]">Path: </span>
                    {tool.path || "—"}
                  </div>
                  <div className="truncate text-[#b0a195]" title={tool.version}>
                    <span className="text-[#7c6d62]">Version: </span>
                    {tool.version || "—"}
                  </div>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-2 pt-2 border-t border-[#29201b]">
                <button
                  type="button"
                  onClick={() => handleBrowsePath(tool.id)}
                  className="flex items-center gap-1 rounded-lg border border-[#362b24] bg-[#201a16] px-2.5 py-1.5 text-xs font-medium text-[#f2eae4] hover:border-[#c68b59] hover:bg-[#2b231e]"
                >
                  <FolderSearch className="h-3.5 w-3.5 text-[#d9a06c]" />
                  Browse...
                </button>
                {tool.path && tool.source === "config" && (
                  <button
                    type="button"
                    onClick={() => updateToolPath(tool.id, "")}
                    className="rounded-lg border border-[#362b24] px-2.5 py-1.5 text-xs text-[#b0a195] hover:text-[#f2eae4]"
                  >
                    Clear
                  </button>
                )}
                {tool.installable && (
                  <button
                    type="button"
                    disabled={installingId === tool.id}
                    onClick={() => handleInstall(tool.id)}
                    className="ml-auto flex items-center gap-1 rounded-lg bg-[#8c5a32] px-2.5 py-1.5 text-xs font-semibold text-[#f2eae4] hover:bg-[#9e6639] disabled:opacity-50"
                  >
                    {installingId === tool.id ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Download className="h-3.5 w-3.5" />
                    )}
                    {tool.found ? "Reinstall" : "Install"}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
