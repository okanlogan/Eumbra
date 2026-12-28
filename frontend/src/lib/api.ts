import type {
  AppConfig,
  AtomRef,
  BatchDelta,
  BatchJob,
  BatchPreview,
  BenchmarkMetric,
  ChainMapDetail,
  ContactMapResponse,
  ConvertBatchResponse,
  ConvertTargetFormat,
  EditorSessionBrief,
  EditorSessionSummary,
  EumbraSessionPayload,
  EumbraSessionRestoreResponse,
  ExternalScriptResponse,
  InteractionKind,
  InteractionOptions,
  InteractionPair,
  InteractionSelection,
  RamachandranResponse,
  RecentSessionEntry,
  ResidueKey,
  ResidueProfilesResponse,
  SecondaryStructureResponse,
  ScriptPythonResponse,
  ScriptReadResponse,
  SuperposeResponse,
  ToolStatus,
} from "../types/api";

export class ApiError extends Error {
  constructor(readonly status: number, detail: string) {
    super(detail);
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.text();
      if (body) detail = body;
      const err = JSON.parse(body);
      if (err?.detail) detail = String(err.detail);
    } catch {
      // A plain-text error or unreadable response still has an HTTP status.
    }
    throw new ApiError(resp.status, detail);
  }
  return (await resp.json()) as T;
}

export async function fetchHealth(): Promise<{
  status: string;
  app: string;
  version: string;
  sample_available?: boolean;
  usalign_available?: boolean;
}> {
  return requestJson("/api/health");
}

export async function fetchCwd(): Promise<{ cwd: string }> {
  return requestJson("/api/cwd");
}

export async function fetchTools(): Promise<{ tools: ToolStatus[]; config: AppConfig }> {
  return requestJson("/api/tools");
}

export async function saveToolsConfig(
  payload: Partial<AppConfig>
): Promise<{ tools: ToolStatus[]; config: AppConfig }> {
  return requestJson("/api/tools/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function redetectTools(): Promise<{ tools: ToolStatus[]; config: AppConfig }> {
  return requestJson("/api/tools/redetect", { method: "POST" });
}

export async function installTool(toolId: string): Promise<{ tool: ToolStatus }> {
  return requestJson(`/api/tools/${encodeURIComponent(toolId)}/install`, { method: "POST" });
}

export async function uploadFiles(
  files: File[],
  relativePaths?: string[]
): Promise<{ upload_id: string; count: number; files: string[]; is_archive?: boolean; is_zip: boolean }> {
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  if (relativePaths && relativePaths.length === files.length) {
    fd.append("relative_paths", JSON.stringify(relativePaths));
  }
  return requestJson("/api/upload", { method: "POST", body: fd });
}

export interface BatchSourcePayload {
  source_type: "sample" | "archive" | "zip" | "folder" | "files" | "upload";
  path?: string;
  paths?: string[];
  upload_id?: string;
}

export async function startBatch(
  payload: Partial<BatchSourcePayload> & { preview_id?: string; metrics?: BenchmarkMetric[] }
): Promise<{ job_id: string; status: string; total: number; unpaired: string[]; ignored: string[] }> {
  return requestJson("/api/batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

/** Match Native/Model pairs without running the analysis (benchmark step 1). */
export async function previewBatch(payload: BatchSourcePayload): Promise<BatchPreview> {
  return requestJson("/api/batch/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function cancelJob(jobId: string): Promise<{ job_id: string; status: string; cancel_requested: boolean }> {
  return requestJson(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
}

export function fetchJob(jobId: string): Promise<BatchJob>;
export function fetchJob(jobId: string, since: number): Promise<BatchDelta>;
export function fetchJob(jobId: string, since?: number): Promise<BatchJob | BatchDelta> {
  const query = since === undefined ? "" : "?since=" + since;
  return requestJson(`/api/jobs/${encodeURIComponent(jobId)}${query}`);
}

/** Relabel the mobile's chain IDs to its partners in the target (undoable on the backend). `mapping` applies a known map. */
export async function editorApplyChainMapping(
  mobile_sid: string,
  target_sid: string,
  objective: "rmsd" | "tm" = "rmsd",
  mapping?: Record<string, string>
): Promise<{
  mobile: EditorSessionSummary;
  mapping_detail?: ChainMapDetail | null;
  mapping: Record<string, string>;
  changed: boolean;
  description: string;
  displaced: Record<string, string>;
  objective?: "rmsd" | "tm";
}> {
  return requestJson("/api/editor/apply-chain-mapping", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mobile_sid, target_sid, objective, mapping }),
  });
}

/** Batch pair: model with chain IDs relabelled to the optimal native mapping (optionally written to disk). */
export async function fetchCorrectedModel(payload: {
  job_id: string;
  pair_id: string;
  output_path?: string;
  format?: "pdb" | "cif";
  objective?: "rmsd" | "tm";
}): Promise<{
  name: string;
  filename: string;
  format: string;
  data: string;
  mapping: Record<string, string>;
  objective?: "rmsd" | "tm";
  description: string;
  displaced: Record<string, string>;
  path: string | null;
}> {
  return requestJson("/api/viewer/corrected-model", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function superposePair(payload: {
  job_id: string;
  pair_id: string;
  mode: "complex" | "chain";
  frame?: "tm" | "rmsd";
  model_chain?: string;
  native_chain?: string;
  open_sessions?: boolean;
}): Promise<SuperposeResponse> {
  return requestJson("/api/viewer/superpose", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchRemoteStructure(
  query: string,
  options?: {
    source?: "auto" | "rcsb" | "alphafold";
    assembly?: "assembly1" | "asymmetric";
    fmt?: "cif" | "pdb";
    includePae?: boolean;
  }
): Promise<{
  source: string;
  id: string;
  uniprot?: string;
  filename: string;
  format: string;
  assembly?: string;
  data: string;
  organism?: string;
  gene?: string;
  warnings?: string[];
  pae?: import("../types/api").PaeData | null;
  pae_warning?: string | null;
}> {
  const params = new URLSearchParams({ query });
  if (options?.source) params.set("source", options.source);
  if (options?.assembly) params.set("assembly", options.assembly);
  if (options?.fmt) params.set("fmt", options.fmt);
  if (options?.includePae !== undefined) params.set("include_pae", String(options.includePae));
  return requestJson(`/api/fetch?${params.toString()}`);
}

export async function convertFiles(payload: {
  paths: string[];
  target_format: ConvertTargetFormat;
  decompress_only: boolean;
  compress_output?: boolean;
  output_dir: string;
}): Promise<ConvertBatchResponse> {
  return requestJson("/api/convert", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function exportDataToPath(
  kind: "xlsx" | "csv",
  jobId: string,
  outputPath: string
): Promise<{ status: string; path: string }> {
  return requestJson(`/api/export/${kind}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ job_id: jobId, output_path: outputPath }),
  });
}

export async function exportDataAsBlob(kind: "xlsx" | "csv", jobId: string): Promise<Blob> {
  const resp = await fetch(`/api/export/${kind}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ job_id: jobId }),
  });
  if (!resp.ok) {
    throw new Error(`Export failed: HTTP ${resp.status}`);
  }
  return await resp.blob();
}

export async function exportTextReport(
  kind: "markdown" | "latex",
  jobId: string,
  outputPath?: string
): Promise<{ status: string; filename: string; path: string | null; content: string }> {
  return requestJson(`/api/export/${kind}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ job_id: jobId, output_path: outputPath || null }),
  });
}

export async function uploadPaeJson(
  file: File,
  sessionId?: string
): Promise<import("../types/api").PaeData> {
  const fd = new FormData();
  fd.append("file", file);
  if (sessionId) fd.append("session_id", sessionId);
  return requestJson("/api/analysis/pae", { method: "POST", body: fd });
}

export async function parsePaeText(
  data: string,
  sessionId?: string
): Promise<import("../types/api").PaeData> {
  return requestJson("/api/analysis/pae-text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ data, session_id: sessionId || null }),
  });
}

/** Per-residue C-alpha lDDT of a batch pair as CSV. */
export async function fetchPairLddtCsv(jobId: string, pairId: string): Promise<string> {
  const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/pairs/${encodeURIComponent(pairId)}/lddt?format=csv`);
  if (!resp.ok) throw new Error((await resp.json().catch(() => null))?.detail || `HTTP ${resp.status}`);
  return resp.text();
}

export async function fetchCaDeviation(payload: {
  native_sid: string;
  model_sid: string;
  fit?: boolean;
  chain_mapping?: Record<string, string>;
  objective?: "rmsd" | "tm";
}): Promise<import("../types/api").CaDeviationResponse> {
  return requestJson("/api/analysis/ca-deviation", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchPlddtSummary(
  sid: string
): Promise<import("../types/api").PlddtSummary | { available: false; residue_count: 0; mean_plddt: null; bins: null; scale: null }> {
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/plddt`);
}

export async function exportChartToPath(dataUrl: string, outputPath: string): Promise<void> {
  await requestJson("/api/export/chart", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ data_url: dataUrl, output_path: outputPath }),
  });
}

export async function exportChartsBundleToDir(
  items: Array<{ filename: string; data_url: string }>,
  outputDir: string
): Promise<{ status: string; output_dir: string; files: string[] }> {
  return requestJson("/api/export/charts-bundle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items, output_dir: outputDir }),
  });
}

export async function exportChartsBundleZipBlob(
  items: Array<{ filename: string; data_url: string }>,
  zipName: string
): Promise<Blob> {
  const resp = await fetch("/api/export/charts-bundle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items, output_dir: null, zip_name: zipName }),
  });
  if (!resp.ok) {
    throw new Error(`Export bundle failed: HTTP ${resp.status}`);
  }
  return await resp.blob();
}

/* ---------------- Phase 2: Editor API ---------------- */

export async function editorOpenPath(path: string, name?: string): Promise<EditorSessionSummary> {
  return requestJson("/api/editor/open", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, name }),
  });
}

export async function editorUploadFile(file: File): Promise<EditorSessionSummary> {
  const fd = new FormData();
  fd.append("file", file);
  return requestJson("/api/editor/upload", { method: "POST", body: fd });
}

export async function editorFromText(
  name: string,
  data: string,
  format: string
): Promise<EditorSessionSummary> {
  return requestJson("/api/editor/from-text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, data, format }),
  });
}

export async function editorDeleteSession(sid: string): Promise<void> {
  await requestJson(`/api/editor/${encodeURIComponent(sid)}`, { method: "DELETE" });
}

export async function editorClearAllSessions(): Promise<{ status: string; deleted: number }> {
  return requestJson("/api/editor/sessions", { method: "DELETE" });
}

export interface SyncSessionSnapshotPayload {
  session_id: string;
  name: string;
  editable: boolean;
  edited?: boolean;
  source_path?: string;
  format?: string;
  data?: string | null;
  warnings?: string[];
  history?: string[];
}

export async function editorSyncSessions(
  sessions: SyncSessionSnapshotPayload[]
): Promise<{ sessions: EditorSessionBrief[] }> {
  return requestJson("/api/editor/sync-sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sessions }),
  });
}

export async function fetchEditorSessions(): Promise<{ sessions: EditorSessionBrief[] }> {
  return requestJson("/api/editor/sessions");
}

export async function fetchEditorSession(sid: string): Promise<EditorSessionSummary> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}`);
}

export async function fetchSecondaryStructure(sid: string): Promise<SecondaryStructureResponse> {
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/secondary-structure`);
}

export async function editorApplyOp(
  sid: string,
  payload: {
    op:
      | "remove_solvent"
      | "remove_hydrogens"
      | "remove_ligands"
      | "keep_standard_aa"
      | "delete_chains"
      | "rename_chain"
      | "delete_residues"
      | "relabel_chains"
      | "alter_chain";
    chains?: string[];
    old?: string;
    new?: string;
    residues?: ResidueKey[];
    mapping?: Record<string, string>;
  }
): Promise<EditorSessionSummary & { op_info?: { atoms?: number; description?: string; displaced?: Record<string, string> } }> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/op`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function editorRenameChains(
  sid: string,
  mapping: Record<string, string>
): Promise<
  EditorSessionSummary & {
    op_info?: { mapping?: Record<string, string>; description?: string };
  }
> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/rename-chains`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mapping }),
  });
}

export async function editorCrop(
  sid: string,
  residues: ResidueKey[],
  name?: string
): Promise<EditorSessionSummary> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/crop`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ residues, name }),
  });
}

export async function editorExtract(
  sid: string,
  residues: ResidueKey[],
  name?: string
): Promise<{ extracted: EditorSessionSummary; source: EditorSessionSummary }> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/extract`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ residues, name }),
  });
}

export async function editorSplitChains(
  sid: string
): Promise<{ objects: EditorSessionSummary[] }> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/split-chains`, {
    method: "POST",
  });
}

export async function editorUndo(sid: string): Promise<EditorSessionSummary> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/undo`, { method: "POST" });
}

export async function editorRedo(sid: string): Promise<EditorSessionSummary> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/redo`, { method: "POST" });
}

/** Batch pair of a `*_corrected` export: the backend notes its mismatch status in the file. */
export interface CorrectedPairRef {
  job_id: string;
  pair_id: string;
}

export async function editorSave(
  sid: string,
  path: string,
  format?: "pdb" | "cif",
  residues?: ResidueKey[],
  correctedPair?: CorrectedPairRef
): Promise<{ status: string; path: string; format: string; warnings: string[] }> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      path,
      format,
      ...(residues !== undefined ? { residues } : {}),
      ...(correctedPair ? { corrected_pair: correctedPair } : {}),
    }),
  });
}

export async function editorExportSelectionBlob(
  sid: string,
  payload: { filename?: string; format?: "pdb" | "cif"; residues?: ResidueKey[]; corrected_pair?: CorrectedPairRef }
): Promise<Blob> {
  const resp = await fetch(`/api/editor/${encodeURIComponent(sid)}/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    let detail = `Export failed: HTTP ${resp.status}`;
    try {
      const err = await resp.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // ignore json parse error
    }
    throw new Error(detail);
  }
  return await resp.blob();
}

export async function editorDownloadBlob(sid: string, format?: "pdb" | "cif"): Promise<Blob> {
  const qs = format ? `?format=${format}` : "";
  const resp = await fetch(`/api/editor/${encodeURIComponent(sid)}/download${qs}`);
  if (!resp.ok) {
    throw new Error(`Download failed: HTTP ${resp.status}`);
  }
  return await resp.blob();
}

export async function editorInterface(
  sid: string,
  cutoff = 4.5
): Promise<{ residues: Array<ResidueKey & { resn: string }> }> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/interface`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cutoff }),
  });
}

export async function editorSasa(
  sid: string,
  residues?: ResidueKey[]
): Promise<{ complex: number; per_chain: Record<string, number>; interface: number }> {
  return requestJson(`/api/editor/${encodeURIComponent(sid)}/sasa`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ residues }),
  });
}

/** PyMOL `align`-equivalent outlier-rejected RMSD returned alongside the full-length value. */
export interface PrunedRmsdInfo {
  pruned_rmsd?: number;
  pruned_ca?: number;
  pruned_cycles?: number;
}

/** Console wording shared by rms / align / measure rmsd: always say which RMSD is which. */
export function describeRmsd(rmsd: number, nCa: number, info: PrunedRmsdInfo): string {
  const full = `full-length Cα RMSD = ${rmsd.toFixed(3)} Å (${nCa} Cα, all sequence-matched pairs)`;
  if (info.pruned_rmsd === undefined || info.pruned_ca === undefined) return full;
  const pct = nCa > 0 ? Math.round((100 * info.pruned_ca) / nCa) : 0;
  return `${full} | PyMOL-style pruned = ${info.pruned_rmsd.toFixed(3)} Å (${info.pruned_ca}/${nCa} Cα kept, ${pct}%)`;
}

export async function editorRmsd(
  sid_a: string,
  sid_b: string,
  opts?: { chain_a?: string; chain_b?: string; objective?: "rmsd" | "tm" }
): Promise<{ rmsd: number; aligned_ca: number; chain_pairs: string[]; objective?: string } & PrunedRmsdInfo> {
  return requestJson("/api/editor/rmsd", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      sid_a,
      sid_b,
      chain_a: opts?.chain_a ?? null,
      chain_b: opts?.chain_b ?? null,
      objective: opts?.objective ?? "rmsd",
    }),
  });
}

export async function editorRmsdChains(
  sid_a: string,
  sid_b: string,
  objective: "rmsd" | "tm" = "rmsd"
): Promise<{
  objective: "rmsd" | "tm";
  mapping_detail?: ChainMapDetail;
  complex_rmsd: number;
  complex_aligned_ca: number;
  complex_pruned_rmsd: number;
  complex_pruned_ca: number;
  complex_pruned_cycles: number;
  mean_rmsd: number;
  mean_pruned_rmsd: number;
  chain_pairs: string[];
  chains: Array<{
    model_chain: string;
    native_chain: string;
    rmsd: number;
    aligned_ca: number;
    pruned_rmsd: number;
    pruned_ca: number;
    pruned_cycles: number;
  }>;
}> {
  return requestJson("/api/editor/rmsd-chains", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sid_a, sid_b, objective }),
  });
}

export async function editorAlign(
  mobile_sid: string,
  target_sid: string
): Promise<{
  mobile: EditorSessionSummary;
  rmsd: number;
  aligned_ca_count: number;
  chain_pairs: string[];
} & PrunedRmsdInfo> {
  return requestJson("/api/editor/align", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mobile_sid, target_sid }),
  });
}

export async function downloadCommandPdfBlob(): Promise<Blob> {
  const resp = await fetch("/api/help/commands-pdf");
  if (!resp.ok) {
    throw new Error(`Failed to fetch Command Reference PDF: HTTP ${resp.status}`);
  }
  return await resp.blob();
}

export async function saveCommandPdfToPath(
  outputPath: string
): Promise<{ status: string; path: string; bytes: number }> {
  return requestJson("/api/help/save-commands-pdf", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ output_path: outputPath }),
  });
}

/* ---------------- Phase 2.5: RMS_CUR, Plots & Scripts API ---------------- */

export async function editorRmsCur(
  sid_a: string,
  sid_b: string,
  opts?: { chain_a?: string; chain_b?: string; objective?: "rmsd" | "tm" }
): Promise<{ rmsd: number; aligned_ca: number; chain_pairs: string[]; objective?: string }> {
  return requestJson("/api/editor/rms-cur", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      sid_a,
      sid_b,
      chain_a: opts?.chain_a ?? null,
      chain_b: opts?.chain_b ?? null,
      objective: opts?.objective ?? "rmsd",
    }),
  });
}

export async function fetchRamachandran(sid: string): Promise<RamachandranResponse> {
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/ramachandran`);
}

export async function measureGeometry(
  sid: string,
  kind: "angle" | "dihedral",
  atoms: AtomRef[]
): Promise<{ value: number; points: Array<{ x: number; y: number; z: number; label: string }> }> {
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/${kind}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ atoms }),
  });
}

export async function analyzeInteractions(
  sid: string,
  kind: InteractionKind,
  body: InteractionOptions & { sel1?: InteractionSelection; sel2?: InteractionSelection }
): Promise<{ pairs: InteractionPair[]; summary?: import("../types/api").InteractionSummary }> {
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/${kind}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function fetchMassProperties(
  sid: string,
  body: { sel?: InteractionSelection; include_solvent?: boolean; include_hetero?: boolean }
): Promise<import("../types/api").MassPropertiesResult> {
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/inertia`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function fetchContactMap(
  sid: string,
  params: { cutoff?: number; atom?: "CA" | "CB"; chainA?: string; chainB?: string } = {}
): Promise<ContactMapResponse> {
  const qs = new URLSearchParams();
  if (params.cutoff !== undefined) qs.set("cutoff", String(params.cutoff));
  if (params.atom) qs.set("atom", params.atom);
  if (params.chainA) qs.set("chain_a", params.chainA);
  if (params.chainB) qs.set("chain_b", params.chainB);
  const tail = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/contact-map${tail}`);
}

export async function fetchResidueProfiles(sid: string): Promise<ResidueProfilesResponse> {
  return requestJson(`/api/analysis/${encodeURIComponent(sid)}/profiles`);
}

export async function readPmlScript(path: string): Promise<ScriptReadResponse> {
  return requestJson("/api/scripts/read", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
}

export async function runPythonScript(
  path: string,
  activeSid?: string
): Promise<ScriptPythonResponse> {
  return requestJson("/api/scripts/run-python", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, active_sid: activeSid || null }),
  });
}

export async function runVmdScript(path: string): Promise<ExternalScriptResponse> {
  return requestJson("/api/scripts/run-vmd", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
}

export async function runPymolScript(path: string): Promise<ExternalScriptResponse> {
  return requestJson("/api/scripts/run-pymol", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
}

/** `.eumbra` path the desktop app was launched with (file association); consumed on first call. */
export async function takeLaunchSessionFile(): Promise<{ path: string | null }> {
  return requestJson("/api/sessions/launch-file", { method: "POST" });
}

export async function fetchRecentSessions(): Promise<{ recent_sessions: RecentSessionEntry[] }> {
  return requestJson("/api/sessions/recent");
}

export async function saveWorkbenchSession(
  path: string,
  session: EumbraSessionPayload,
  compress = true
): Promise<{ status: string; path: string; bytes: number; recent_sessions: RecentSessionEntry[] }> {
  return requestJson("/api/sessions/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, session, compress }),
  });
}

export async function exportWorkbenchSessionBlob(
  session: EumbraSessionPayload,
  compress = true
): Promise<Blob> {
  const resp = await fetch("/api/sessions/export-bytes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session, compress }),
  });
  if (!resp.ok) {
    let detail = `Session export failed: HTTP ${resp.status}`;
    try {
      const err = await resp.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // ignore json parse error
    }
    throw new Error(detail);
  }
  return await resp.blob();
}

export async function openWorkbenchSession(path: string): Promise<EumbraSessionRestoreResponse> {
  return requestJson("/api/sessions/open", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
}

export async function uploadWorkbenchSession(file: File): Promise<EumbraSessionRestoreResponse> {
  const form = new FormData();
  form.append("file", file);
  return requestJson("/api/sessions/upload", {
    method: "POST",
    body: form,
  });
}
