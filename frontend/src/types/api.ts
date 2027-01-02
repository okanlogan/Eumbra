export interface ToolStatus {
  id: string;
  display_name: string;
  phase: number;
  category: string;
  description: string;
  found: boolean;
  path: string;
  version: string;
  source: string;
  installable: boolean;
  coming_soon: boolean;
  status_note: string;
}

export interface AppConfig {
  tool_paths: Record<string, string>;
  worker_count: number;
}

export interface ChainResult {
  model_chain: string;
  native_chain: string;
  tm_score: number | null;
  rmsd: number | null;
  lddt?: number | null;
  aligned_ca: number;
  native_sasa: number | null;
  model_sasa: number | null;
  /** Added by Eumbra: USalign left this pair out of the complex alignment. */
  auto_paired: boolean;
  completed_by?: "" | "position" | "monomer_tm";
  /** Residues USalign aligned structurally for this chain pair, and their RMSD (Å). */
  tm_aligned_len?: number;
  tm_core_rmsd?: number | null;
  pruned_rmsd?: number | null;
  pruned_ca?: number;
}

export interface ChainRMSDResult {
  model_chain: string;
  native_chain: string;
  rmsd: number | null;
  lddt?: number | null;
  pruned_rmsd?: number | null;
  pruned_ca?: number;
  aligned_ca: number;
}

/** Coverage and counts behind a C-alpha lDDT (backend engines/lddt.py). Not pLDDT. */
export interface LddtDetail {
  status: "ok" | "no_protein" | "no_reference_pairs" | "no_matched_residues" | "failed";
  error?: string;
  /** Distances missing in the model count as not kept. */
  complex_lddt: number | null;
  /** Only distances present in both structures. Never the headline score. */
  comparable_lddt?: number | null;
  reference_residues?: number;
  model_residues?: number;
  matched_residues?: number;
  missing_residues?: number;
  unmapped_model_residues?: number;
  reference_pairs?: number;
  comparable_pairs?: number;
  missing_pairs?: number;
  conserved?: number[];
  thresholds?: number[];
  residue_coverage?: number | null;
  pair_coverage?: number | null;
  unmapped_native_chains?: string[];
  missing?: Array<{ chain: string; seq: number; icode: string; resn: string; status: "missing" | "no_model_ca" }>;
}

/** Where a chain map comes from. */
export interface ChainMapDetail {
  /** What the map optimises. The scores are not interchangeable. */
  objective: "rmsd" | "tm" | "tm_like";
  method: "only_assignment" | "branch_and_bound" | "heuristic" | "usalign";
  /** Proven global optimum of the objective. */
  optimal: boolean;
  engine?: string;
  residue_correspondence: string;
  chain_groups?: Array<{ native: string[]; model: string[] }>;
  unmapped_model_chains: string[];
  unmapped_native_chains: string[];
  substituted_pairs?: string;
  /** Pairs in which the residue numbers corrected the sequence alignment. */
  renumbered_pairs?: string;
  equivalent_count?: number;
  equivalent_rmsd_limit?: number;
  equivalent?: Array<{ mapping: string; rmsd: number }>;
}

export interface TmMapDetail {
  objective: "tm";
  method: "usalign";
  optimal: false;
  engine: string;
  residue_correspondence: string;
  completed_pairs: string;
  completed_by: string[];
  sequence_mismatch: string;
  rmsd_with_this_map: number | null;
  equivalent_to_rmsd_map: boolean | null;
}

export interface PairMapDetail {
  rmsd: ChainMapDetail;
  tm: TmMapDetail | null;
}

export interface PairResult {
  pair_id: string;
  category: string;
  pdb_id: string;
  native_path: string;
  model_path: string;
  status: "ok" | "error";
  error: string | null;
  warnings: string[];
  chain_count: number;
  complex_tm: number | null;
  per_chain_tm_mean: number | null;
  per_chain_tm_list: string;
  complex_rmsd: number | null;
  complex_pruned_rmsd?: number | null;
  complex_pruned_ca?: number;
  complex_aligned_ca?: number;
  per_chain_rmsd_mean: number | null;
  per_chain_rmsd_list: string;
  rmsd_engine: string;
  complex_lddt?: number | null;
  per_chain_lddt_mean?: number | null;
  per_chain_lddt_list?: string;
  lddt_detail?: LddtDetail | null;
  native_complex_sasa: number | null;
  model_complex_sasa: number | null;
  native_per_chain_sasa_mean: number | null;
  model_per_chain_sasa_mean: number | null;
  native_interface_sasa: number | null;
  model_interface_sasa: number | null;
  native_norm_interface_sasa: number | null;
  sasa_engine: string;
  chain_mapping: string;
  tm_chain_mapping?: string;
  rmsd_chain_mapping?: string;
  mappings_diverge?: boolean;
  mapping_detail?: PairMapDetail | null;
  chains: ChainResult[];
  rmsd_chains?: ChainRMSDResult[];
  elapsed_sec: number;
  topology?: SubunitTopology | null;
}

/** 2D chain-centroid schematic of Native vs Model after complex superposition (backend core/topology.py). */
export interface SubunitTopology {
  status: "topology_match" | "chain_ids_swapped" | "quaternary_mismatch";
  label: string;
  swaps: string;
  /** The model's own chain IDs fit as well as the map (symmetric complex). */
  symmetry_equivalent?: boolean;
  threshold: number;
  max_offset: number | null;
  complex_rmsd?: number;
  rmsd_limit?: number;
  min_separation: number;
  native_topology: Array<{ chain: string; x: number; y: number }>;
  model_topology: Array<{ chain: string; mapped_to: string | null; x: number; y: number; offset: number | null }>;
}

export type SequenceMode = "residues" | "chains";

export type BenchmarkMetric = "tm" | "rmsd" | "lddt" | "sasa";

export interface MetricStats {
  n: number;
  mean: number;
  median: number;
  std: number;
  min: number;
  max: number;
}

export interface BatchSummary {
  pairs: number;
  succeeded: number;
  failed: number;
  with_warnings: number;
  complex_tm: MetricStats | null;
  complex_rmsd: MetricStats | null;
  complex_lddt: MetricStats | null;
  interface_dsasa: MetricStats | null;
  by_category: Record<
    string,
    { pairs: number; ok: number; complex_tm: MetricStats | null; complex_rmsd: MetricStats | null; complex_lddt: MetricStats | null }
  >;
}

export interface BatchJob {
  job_id: string;
  source_label: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  total: number;
  completed: number;
  current_item: string;
  unpaired: string[];
  ignored: string[];
  results: PairResult[];
  summary?: BatchSummary;
  metrics?: BenchmarkMetric[];
  error: string | null;
  created_at: number;
  started_at?: number | null;
  finished_at: number | null;
  elapsed_sec?: number;
  eta_sec?: number | null;
}

/** Append-only updates. On completion result_order maps input order to log indices. */
export interface BatchDelta extends Omit<BatchJob, "ignored" | "unpaired"> {
  ignored?: string[];
  unpaired?: string[];
  result_start: number;
  next_cursor: number;
  result_order?: number[] | null;
}

export interface BatchPreviewPair {
  pair_id: string;
  category: string;
  pdb_id: string;
  native: string;
  model: string;
  native_path: string;
  model_path: string;
}

export interface BatchPreview {
  preview_id: string;
  source_label: string;
  pairs: BatchPreviewPair[];
  unpaired: string[];
  ignored: string[];
}

export interface SuperposeResponse {
  native_data: string;
  native_format: string;
  model_data: string;
  model_format: string;
  mode: "complex" | "chain";
  frame?: "tm" | "rmsd";
  tm_frame_available?: boolean;
  alignment_info: string;
  pdb_id: string;
  category: string;
  complex_tm: number | null;
  complex_rmsd: number | null;
  complex_pruned_rmsd?: number | null;
  chain_mapping: string;
  tm_chain_mapping?: string;
  rmsd_chain_mapping?: string;
  mappings_diverge?: boolean;
  mapping_detail?: PairMapDetail | null;
  topology_status?: SubunitTopology["status"] | null;
  chains: Array<{
    model_chain: string;
    native_chain: string;
    tm_score: number | null;
    rmsd: number | null;
  }>;
  rmsd_chains?: ChainRMSDResult[];
  native_session?: EditorSessionSummary;
  /** True when the native is returned in its original frame (only the model was transformed). */
  native_untransformed?: boolean;
  model_session?: EditorSessionSummary;
}

export type ConvertTargetFormat =
  | "pdb"
  | "cif"
  | "mmcif"
  | "bcif"
  | "xml"
  | "mol2"
  | "sdf"
  | "mol"
  | "pdbqt"
  | "pqr"
  | "gro"
  | "xyz";

export interface ConvertFileResult {
  source: string;
  output: string;
  outputs?: string[];
  status: "ok" | "error";
  warnings: string[];
  error: string | null;
  atoms?: number;
  records?: number;
  source_format?: string;
  target_format?: string;
}

export interface ConvertBatchResponse {
  total: number;
  succeeded: number;
  failed: number;
  with_warnings?: number;
  atoms_written?: number;
  target_format?: string;
  compressed?: boolean;
  output_dir: string;
  common_warnings?: { warning: string; count: number }[];
  results: ConvertFileResult[];
}

/* ---------------- Phase 2: Interactive 3D Workbench & Editor ---------------- */

export interface ResidueKey {
  chain: string;
  seq: number;
  icode: string;
  resn?: string;
  atoms?: string[];
}

export interface SecondaryStructureMethod {
  name: "mkdssp" | "eumbra_5state";
  /** "partial": mkdssp ran, but left residues with a complete backbone without an assignment */
  status: "pending" | "assigned" | "partial" | "fallback" | "failed" | "not_applicable";
  model_id?: string | null;
  version?: string | null;
  reason?: string;
  coverage?: { assigned: number; missing: number; incomplete_backbone: number };
  parameters?: Record<string, string | number | boolean>;
}

export interface SecondaryStructureResponse {
  ss_method: SecondaryStructureMethod;
  residues: Array<{ chain: string; seq: number; icode: string; ss: string }>;
}

export interface EditorResidue {
  seq: number;
  icode: string;
  resn: string;
  code: string;
  het: boolean;
  water: boolean;
  ss?: string;
}

export interface EditorChain {
  name: string;
  residues: EditorResidue[];
}

export interface EditorCounts {
  atoms: number;
  residues: number;
  waters: number;
  ligands: number;
  hydrogens: number;
}

export interface EditorSessionSummary {
  session_id: string;
  name: string;
  editable: boolean;
  edited: boolean;
  source_path: string;
  data: string;
  format: string;
  chains: EditorChain[];
  counts: EditorCounts;
  can_undo: boolean;
  can_redo: boolean;
  history: string[];
  warnings: string[];
  /** B-factor column classification (pLDDT confidence vs experimental thermal displacement). */
  bfactor?: BfactorInfo;
  ss_method?: SecondaryStructureMethod;
  atom_icodes?: Record<string, string>;
}

export interface BfactorInfo {
  kind: "plddt" | "experimental" | "unknown" | "none";
  min: number | null;
  max: number | null;
  mean: number | null;
  p05?: number | null;
  p95?: number | null;
  method: string;
}

export type RepMethod = "cartoon" | "stick" | "ball_stick" | "line" | "sphere" | "surface";
export type VisualPreset =
  | "pymol"
  | "vmd"
  | "surface"
  | "atoms_vdw"
  | "licorice"
  | "ligand"
  | "publication";
export type ColorMethod =
  | "chain"
  | "element"
  | "ss"
  | "ss_vmd"
  | "bfactor"
  | "bfactor_thermal"
  | "plddt"
  | "coulomb"
  | "rainbow"
  | "solid";
export type LabelMode = "none" | "residue" | "atom";
export type MouseMode = "rotate" | "pick" | "measure";
export type CustomLabelProp = "resn" | "resi" | "chain" | "name" | "resn_resi";

export interface CustomLabelRule {
  id: string;
  selection: string;
  prop: CustomLabelProp;
}

export interface WorkbenchRepLayer {
  id: string;
  selection: string;
  method: RepMethod;
  colorMethod: ColorMethod;
  solidColor: string;
  opacity: number;
  visible: boolean;
}

export interface WorkbenchObject {
  session: EditorSessionSummary;
  baseColor: string;
  paletteIndex: number;
  visible: boolean;
  labelMode: LabelMode;
  customLabels?: CustomLabelRule[];
  layers: WorkbenchRepLayer[];
  version: number; // increments when geometry/coordinates update
  /** Set on non-destructive chain copies (e.g. `5FJV_chain_A`). The parent keeps every atom;
   * while this copy is visible the viewer skips drawing that chain of the parent (render-time only). */
  derivedFrom?: DerivedChainLink;
}

export interface DerivedChainLink {
  parentSid: string;
  parentName: string;
  chain: string;
}

export interface NamedSelection {
  name: string;
  expr: string;
  residues: ResidueKey[];
  visible: boolean;
}

/* ---------------- Phase 2.5: Plots & Script Execution ---------------- */

export type PlotTabKind = "ramachandran" | "contact_map" | "profiles";

export interface PaeChainBoundary {
  chain: string;
  start: number;
  end: number;
}

export interface PaeData {
  schema: "af2" | "af3" | "af2_sparse";
  length: number;
  display_dim: number;
  downsample_step: number;
  axis_indices: number[];
  matrix: number[][];
  mean_pae: number;
  max_pae: number;
  reported_max_pae?: number | null;
  chain_boundaries?: PaeChainBoundary[];
  length_mismatch_warning?: string | null;
}

export interface PlddtBinStats {
  count: number;
  pct: number;
  label: string;
  color: string;
}

export interface PlddtSummary {
  residue_count: number;
  mean_plddt: number;
  scale: "0-100" | "0-1";
  bins: {
    very_high: PlddtBinStats;
    confident: PlddtBinStats;
    low: PlddtBinStats;
    very_low: PlddtBinStats;
  };
}

export interface CaDeviationPoint {
  index: number;
  local_index: number;
  seq: number;
  icode: string;
  resn: string;
  model_seq: number;
  model_icode: string;
  model_resn: string;
  distance: number;
  /** Per-residue C-alpha lDDT, null without a reference distance. */
  lddt?: number | null;
}

export interface CaDeviationChain {
  model_chain: string;
  native_chain: string;
  residue_count: number;
  rmsd: number;
  mean_deviation: number;
  max_deviation: number;
  points: CaDeviationPoint[];
}

export interface CaDeviationResponse {
  native_name: string;
  model_name: string;
  fitted: boolean;
  rmsd: number;
  mean_deviation: number;
  max_deviation: number;
  total_residues: number;
  chain_mapping: Record<string, string>;
  lddt?: LddtDetail;
  chains: CaDeviationChain[];
}

export const RAMA_CLASSES = [
  "General", "Glycine", "Trans-Proline", "Cis-Proline", "Pre-Proline", "Isoleucine / Valine",
] as const;
export type RamaClass = (typeof RAMA_CLASSES)[number];

export interface RamachandranPoint {
  chain: string;
  seq: number;
  icode: string;
  resn: string;
  phi: number;
  psi: number;
  omega: number | null;
  altloc: string;
  score: number;
  type: RamaClass;
  region: "Favored" | "Allowed" | "Outlier";
}

export interface RamachandranReferenceMeta {
  dataset: string;
  version: string;
  source: string;
  license: string;
  attribution: string;
  interpolation: string;
  tables: Record<
    RamaClass,
    {
      filename: string;
      sha256: string;
      favored_threshold: number;
      allowed_threshold: number;
    }
  >;
}

export interface RamachandranResponse {
  session_id: string;
  name: string;
  reference?: RamachandranReferenceMeta;
  total_evaluated: number;
  skipped_count: number;
  skip_reasons: Record<string, number>;
  favored_count: number;
  allowed_count: number;
  outlier_count: number;
  favored_pct: number;
  allowed_pct: number;
  outlier_pct: number;
  outliers: RamachandranPoint[];
  points: RamachandranPoint[];
  grid_axes: number[];
  contours: Record<RamaClass, number[][]>;
  contour_thresholds: Record<RamaClass, { favored: number; allowed: number }>;
  histogram_bins: number[];
  histogram_counts: number[][];
  histogram_by_type: Record<RamaClass, number[][]>;
}

export interface ContactMapResidue {
  chain: string;
  seq: number;
  icode: string;
  resn: string;
}

export interface AtomRef {
  sid?: string;
  chain: string;
  seq: number;
  icode?: string;
  name: string;
  altloc?: string;
  xyz?: [number, number, number];
}

export type InteractionKind = "hbonds" | "clashes" | "saltbridges";

export interface InteractionAtom extends AtomRef {
  x: number;
  y: number;
  z: number;
  resname: string;
  /** Hydrogen placed by Reduce. It is not part of the structure. */
  added?: boolean;
}

/**
 * Origin of the hydrogen: present in the file (experimental or modelled), placed from heavy atoms,
 * position unknown, or residue chemistry unknown. Same codes as the backend and the CSV.
 */
export type HBondMethod = "explicit" | "calculated" | "candidate" | "unverified";

/**
 * How well the charges of a salt bridge are established: shown by the file, usual state at pH 7,
 * not decidable from the coordinates, or unknown ligand chemistry. Same codes as the backend and the CSV.
 */
export type ChargeState = "explicit" | "standard" | "ambiguous" | "unverified";
export type BridgeGeometry = "salt_bridge" | "n_o_bridge" | "ion_pair";

/** Heavy atoms only, or all atoms including hydrogens. */
export type ClashMethod = "heavy" | "all_atom";

/** What Reduce did, or that the hydrogens of the file were kept. */
export interface HydrogenTreatment {
  source: "reduce" | "file";
  existing: number;
  added: number;
  removed: number;
  flips_allowed: boolean;
  flipped: string[];
}

export interface InteractionPair {
  a: InteractionAtom;
  b: InteractionAtom;
  distance: number;
  angle?: number | null;
  /** H-bonds only: H···A distance in Å, for explicit or calculated hydrogens. */
  h_distance?: number | null;
  method?: HBondMethod;
  assumptions?: string[];
  category?: string;
  /** Salt bridges only: one row per pair of charged groups. `distance` is the shortest N···O distance. */
  centroid_distance?: number | null;
  atom_contacts?: number;
  geometry?: BridgeGeometry | null;
  state?: ChargeState;
  a_group?: string;
  b_group?: string;
  overlap?: number;
  severity?: "moderate" | "severe";
}

export interface InteractionSelection {
  sid?: string;
  atoms?: AtomRef[];
}

export interface InteractionOptions {
  cutoff?: number;
  angle?: number;
  overlap?: number;
  inter_chain?: boolean;
  exclude_14?: boolean;
  include_his?: boolean;
  h_distance?: number;
  acceptor_angle?: number;
  include_unverified?: boolean;
  method?: ClashMethod;
  hydrogens?: "rebuild" | "keep";
  flips?: boolean;
  nuclear?: boolean;
}

export interface InteractionSummary {
  count: number;
  inter_chain: number;
  intra_chain: number;
  min_distance: number | null;
  mean_distance: number | null;
  severe?: number;
  moderate?: number;
  max_overlap?: number | null;
  /** Clashes only. `clashscore` is set only if Probe ran, never for the built-in methods. */
  method?: ClashMethod;
  engine?: "built-in" | "probe";
  clashscore?: number | null;
  clashscore_clashes?: number;
  clashscore_atoms?: number;
  /** Clashes that Probe reports and cctbx loses: listed, not in the score. */
  clashscore_uncounted?: number;
  hydrogens?: HydrogenTreatment;
  tools?: Record<string, string>;
  nuclear?: boolean;
  /** Residue types without any hydrogen in an all-atom analysis: their contacts are incomplete. */
  without_hydrogens?: string[];
  treated_as_bonded?: number;
  unknown_radius?: number;
  unknown_elements?: string[];
  zero_occupancy?: number;
  hydrogens_ignored?: number;
  duplicate_atoms?: number;
  fallback_code?: string;
  fallback_message?: string;
  with_angle?: number;
  heavy_only?: number;
  explicit?: number;
  calculated?: number;
  candidate?: number;
  unverified?: number;
  /** H-bonds that rest on an assumption such as a histidine tautomer. */
  assumed?: number;
  categories?: Record<string, number>;
  /** Contacts left out because the residue chemistry (or, for salt bridges, a charge) is unknown. */
  unverified_hidden?: number;
  /** Salt bridges only. `count` is the number of charged-group pairs, `residue_pairs` of residue pairs. */
  his_hidden?: number;
  atom_contacts?: number;
  standard?: number;
  ambiguous?: number;
  salt_bridge?: number;
  n_o_bridge?: number;
  ion_pair?: number;
  residue_pairs?: number;
  his_pairs?: number;
  acidic_residues?: number;
  basic_residues?: number;
}

export interface MassPropertiesResult {
  atom_count: number;
  mass_weighted: boolean;
  unknown_mass_count: number;
  total_mass: number | null;
  center_of_mass: [number, number, number];
  centroid: [number, number, number];
  rg: number;
  inertia_tensor: [[number, number, number], [number, number, number], [number, number, number]];
  principal_moments: [number, number, number];
  principal_axes: [[number, number, number], [number, number, number], [number, number, number]];
  mass_unit: string;
  inertia_unit: string;
  include_solvent: boolean;
  include_hetero: boolean;
  excluded_solvent: number;
  excluded_hetero: number;
}

export interface ContactMapResponse {
  session_id: string;
  name: string;
  cutoff: number;
  atom: "CA" | "CB";
  chains: string[];
  chain_a: string;
  chain_b: string;
  symmetric: boolean;
  sparse: boolean;
  max_sparse_dist?: number;
  residues_x: ContactMapResidue[];
  residues_y: ContactMapResidue[];
  chain_boundaries: Array<{ index: number; chain: string }>;
  matrix: number[][] | null;
  contacts: Array<[number, number, number]> | null;
  contact_count: number;
}

export interface ResidueProfileItem {
  chain: string;
  seq: number;
  icode: string;
  resn: string;
  bfactor: number | null;
  raw_bfactor?: number | null;
  sasa: number | null;
  rsa: number | null;
  ss: "H" | "G" | "E" | "T" | "C" | string;
}

export interface ResidueProfileChainSpan {
  chain: string;
  start_index: number;
  end_index: number;
}

export interface ResidueProfilesResponse {
  session_id: string;
  name: string;
  bfactor_mode: "plddt" | "bfactor";
  chains: string[];
  chain_boundaries: ResidueProfileChainSpan[];
  residues: ResidueProfileItem[];
  ss_summary: {
    counts: Record<string, number>;
    pct: Record<string, number>;
  };
  ss_method?: SecondaryStructureMethod;
  mean_bfactor: number | null;
  mean_sasa: number | null;
  buried_count: number;
  exposed_count: number;
}

export interface EditorSessionBrief {
  session_id: string;
  name: string;
  editable: boolean;
  edited: boolean;
  chain_count: number;
  residue_count: number;
}

export interface ScriptReadResponse {
  path: string;
  script_dir: string;
  name: string;
  commands: string[];
}

export interface ScriptPythonResponse {
  status: "ok" | "error";
  returncode: number;
  stdout: string;
  stderr: string;
  elapsed_sec: number;
}

export interface ExternalScriptResponse {
  found: boolean;
  returncode: number;
  stdout: string;
  stderr: string;
  elapsed_sec: number;
}

export interface RecentSessionEntry {
  path: string;
  name: string;
  exists: boolean;
}

export interface NamedSceneObjectState {
  name?: string;
  visible: boolean;
  layers: WorkbenchRepLayer[];
}

export interface NamedScene {
  name: string;
  camera_view: number[];
  bg_color?: string;
  bg_explicit?: boolean;
  outline_mode?: boolean;
  active_preset?: VisualPreset;
  active_session_id?: string;
  objects?: Record<string, NamedSceneObjectState>;
}

export interface EumbraSessionPayload {
  magic?: string;
  schema_version: number;
  app_version?: string;
  saved_at?: string;
  active_session_id: string;
  active_preset: VisualPreset;
  bg_color: string;
  bg_explicit?: boolean;
  outline_mode: boolean;
  show_seq: boolean;
  /** SEQ strip display: residue letters or PyMOL-style chain identifiers (default "residues"). */
  sequence_mode?: SequenceMode;
  show_console: boolean;
  show_axes: boolean;
  mouse_mode: MouseMode;
  color_counter: number;
  camera_view: number[];
  custom_colors: Record<string, string>;
  aliases: Record<string, string>;
  console_history: string[];
  selections: Record<string, NamedSelection>;
  measurements: import("../lib/measurements").DistanceMeasurement[];
  scenes?: Record<string, NamedScene>;
  objects: Array<{
    session: EditorSessionSummary;
    baseColor: string;
    paletteIndex: number;
    visible: boolean;
    labelMode: LabelMode;
    customLabels?: CustomLabelRule[];
    layers: WorkbenchRepLayer[];
    version?: number;
    derivedFrom?: DerivedChainLink;
  }>;
}

export interface EumbraSessionRestoreResponse {
  status: string;
  path: string;
  filename?: string;
  session: EumbraSessionPayload;
  recent_sessions: RecentSessionEntry[];
}
