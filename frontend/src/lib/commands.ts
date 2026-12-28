/**
 * Structural command parser for the Eumbra > Fovea 3D console.
 */
import { DEFAULT_ROLL_DEG_PER_SEC, MAX_PLAYBACK_SECONDS, MIN_PLAYBACK_SECONDS } from "./movie";
import type {
  ColorMethod,
  CustomLabelProp,
  InteractionKind,
  InteractionOptions,
  RepMethod,
  VisualPreset,
} from "../types/api";
import { resolvePymolColor } from "./pymolColors";

export type ParsedCommand =
  | { type: "help"; topic?: string }
  | { type: "clear" }
  | { type: "docs" }
  | { type: "eumbra" }
  | { type: "easter_42" }
  | { type: "gpu" }
  | { type: "pwd" }
  | { type: "ls" }
  | { type: "load"; path: string }
  | { type: "fetch"; query: string }
  | { type: "remove_op"; op: "remove_solvent" | "remove_hydrogens" | "remove_ligands" }
  | { type: "remove_sel"; expr: string }
  | { type: "select"; name: string; expr: string }
  | { type: "create"; name: string; expr: string }
  | { type: "extract"; name: string; expr: string }
  | { type: "split_chains"; target?: string }
  | { type: "show"; rep: RepMethod | "waters" | "ligands"; expr: string }
  | { type: "hide"; rep: RepMethod | "waters" | "ligands"; expr: string }
  | { type: "as"; rep: RepMethod | "waters" | "ligands"; expr: string }
  | {
      type: "color";
      colorMethod: ColorMethod;
      solidColor?: string;
      expr: string;
      autoChainHighlight?: boolean;
    }
  | { type: "set_color"; name: string; rgb: [number, number, number] | string }
  | { type: "enable"; target: string }
  | { type: "disable"; target: string }
  | { type: "delete"; target: string }
  | { type: "reinitialize" }
  | { type: "label"; expr: string; prop: CustomLabelProp }
  | { type: "unlabel"; expr?: string }
  | { type: "count_atoms"; expr?: string }
  | { type: "count_residues"; expr?: string }
  | { type: "preset"; preset: VisualPreset }
  | { type: "png"; filename?: string }
  | { type: "save"; path?: string; selection?: string }
  | { type: "save_session"; path?: string }
  | { type: "load_session"; path: string }
  | { type: "bg_color"; color: string }
  | { type: "measure_sasa"; expr?: string }
  | { type: "measure_rmsd"; objA: string; objB: string }
  | { type: "measure_dist"; name?: string; exprA?: string; exprB?: string }
  | { type: "measure_geometry"; kind: "angle" | "dihedral"; name?: string; selections: string[]; queryOnly: boolean }
  | { type: "measure_inertia"; expr?: string; include_solvent?: boolean; include_hetero?: boolean }
  | { type: "interactions"; kind: InteractionKind; clear: boolean; selections: string[]; options: InteractionOptions }
  | { type: "align"; mobile?: string; target?: string }
  | { type: "rms"; objA?: string; objB?: string }
  | { type: "rms_cur"; objA?: string; objB?: string }
  | { type: "rms_chains"; mobile?: string; target?: string; objective?: "rmsd" | "tm" }
  | { type: "center"; expr?: string }
  | { type: "orient"; expr?: string }
  | { type: "zoom"; expr?: string }
  | { type: "turn"; axis: "x" | "y" | "z"; degrees: number }
  | { type: "move"; axis: "x" | "y" | "z"; amount: number }
  | { type: "rock" }
  | { type: "roll"; action: "toggle" | "stop"; axis: "x" | "y" | "z"; degPerSec: number }
  | { type: "movie"; action: "play" | "stop"; scenes: string[]; seconds?: number; loop?: boolean }
  | { type: "morph"; action: "start"; objA?: string; objB?: string; seconds?: number; loop?: boolean }
  | { type: "morph"; action: "play" | "pause" | "stop" }
  | { type: "morph"; action: "seek"; fraction: number }
  | { type: "spin_inertia"; mode?: "on" | "off" | "toggle" }
  | { type: "clip"; mode: "slab" | "near" | "far"; value: number }
  | { type: "get_view" }
  | { type: "set_view"; values: number[] }
  | { type: "set_opacity"; opacity: number; rep?: RepMethod; expr?: string }
  | { type: "scene"; action: "save" | "recall" | "list" | "delete" | "clear"; name?: string }
  | { type: "alias"; short?: string; expansion?: string }
  | { type: "run_script"; path: string }
  | { type: "run_vmd"; path: string }
  | { type: "run_pymol"; path: string }
  | { type: "open_plot"; tab: "ramachandran" | "contact_map" | "profiles"; cutoff?: number }
  | { type: "reset" }
  | { type: "alter"; expr: string; prop: "chain"; value: string }
  | { type: "match_chains"; mobile?: string; target?: string; objective?: "rmsd" | "tm" }
  | { type: "undo" }
  | { type: "redo" };

export const EUMBRA_EASTER_EGG_LINES: readonly string[] = [
  "Eumbra Fovea 3D — Where Kabsch rotations stay proper (det = +1) and Ramachandran outliers have nowhere to hide.",
  '  "In the shadow of atoms, every fold tells its story."',
];

export const EASTER_EGG_42_LINES: readonly string[] = [
  "42 — The Answer to the Ultimate Question of Life, Protein Folding, and Everything.",
  "  (Levinthal: a random conformational search would outlast the universe, yet real proteins fold in µs–s. Don't forget your towel — or your crystallographic waters.)",
];

export const COMMAND_HELP_LINES = [
  "Eumbra Command Console — Supported Commands (Tab to autocomplete, 'help <cmd>' for details):",
  "  load <path> | fetch <pdb/uniprot> | save [path[, sel]] | pwd | save_session [path] | load_session <path> | png [file] | docs",
  "  align / fit [mobile, target] | rms / rms_cur [obj1[/ch], obj2[/ch]] | rms_chains [mobile, target]",
  "  select [name,] <expr> | create / extract <new>, <sel> | split_chains [obj] | delete <obj|sel|all> | reinitialize",
  "  alter <sel>, chain='X' | match_chains [mobile, target[, rmsd|tm]] (relabel chains to optimal mapping)",
  "  show | hide | as <cartoon|sticks|surface|spheres|lines|ball_stick> [, <sel>]",
  "  color <scheme|color> [, <obj chain X|obj and sel|obj/X|sel>] | set_color <name>, [r,g,b] | util.cbc | util.cnc",
  "  label <sel> [, <resn|resi|chain|name>] | unlabel | remove solvent|hydrogens|hetatm|ligand|<sel>",
  "  orient [sel] | zoom [sel] | center [sel] | reset | undo | redo",
  "  turn / move <x|y|z>, <val> | rock | clip <slab|near|far>, <val> | get_view | set_view <arr>",
  "  dist [name,] <s1>, <s2> | measure sasa|rmsd|dist|angle|dihedral|com|rg|inertia [...] | count_atoms [sel]",
  "  angle / get_angle [name,] <s1>, <s2>, <s3> | dihedral (torsion) / get_dihedral [name,] <s1>, <s2>, <s3>, <s4>",
  "  hbonds | clashes | saltbridges [<sel1> [, <sel2>]] [options]  (append clear to remove that layer)",
  "  preset <cartoon|secstruct|surface|atoms|sticks|ligand|publication> | bg_color <color>",
  "  opacity / transparency <0..1|0..100%> [, <rep>] [, <obj>] | scene [save|restore|list|delete <name>]",
  "  @<file.pml> | run <file.pml|py> | source / vmd_run <file.tcl> | pymol_run <file>",
  "  ramachandran | contactmap [cutoff] | profiles (or bfactor) | gpu / sysinfo | alias <short>, <cmd> | clear",
  "  roll [x|y|z] [, <deg/s>] | movie [<scene1>, <scene2>...] | morph <obj1>, <obj2> | morph play|pause|stop|<0..100%>",
  "  rock | spin_inertia [on|off|toggle] (damped flick-to-spin after a fast left-drag release)",
];

const ANGLE_HELP = [
  "Usage: angle [[<name>,] <atom1>, <atom2>, <atom3>]  (get_angle prints only; bare angle activates pick mode)",
  "  Select one atom per argument. The second atom is the vertex. Example: angle /A/10/N, /A/10/CA, /A/10/C",
];
const DIHEDRAL_HELP = [
  "Usage: dihedral [[<name>,] <atom1>, <atom2>, <atom3>, <atom4>]  (alias: torsion; get_dihedral prints only)",
  "  Signed torsion about atoms 2 and 3 in degrees. Bare command activates pick mode. Example: dihedral /A/9/C, /A/10/N, /A/10/CA, /A/10/C",
];
const SALTBRIDGE_HELP = [
  "Usage: saltbridges [<sel1> [, <sel2>]] [cutoff=4.0] [include_his=off] [include_unverified=off] [inter_chain=off] | saltbridges clear",
  "  Alias: salt_bridges. Find oppositely charged groups with an N···O distance within the cutoff in Å. Each pair of groups is listed once.",
  "  Centroids of the charged atoms within 4 Å as well: salt bridge. Farther apart: N–O bridge.",
  "  Charges are the usual ones at pH 7 unless hydrogens or residue names in the file say otherwise.",
  "  Histidine of unknown protonation needs include_his=on. N-termini and unknown ligand groups need include_unverified=on.",
  "  Example: saltbridges chain A, chain B include_his=on",
];

const OPACITY_HELP = [
  "Usage: opacity <0..1|0..100%> [, <rep>] [, <obj>]  (transparency is 1 - opacity)",
  "  Adjust layer opacity on the active or named object. Example: opacity 0.4, surface | transparency 60%, cartoon",
];
const INERTIA_HELP = [
  "Usage: com [<sel>] [include_solvent=off] [include_hetero=off]  (aliases: centerofmass, rg, inertia)",
  "  Compute mass-weighted center of mass, radius of gyration (Rg), and principal moments/axes of inertia.",
];
const ROLL_HELP = [
  "Usage: roll [x|y|z] [, <degrees per second>] | roll stop",
  "  Rotate the view continuously (default: y, 30). Repeating the same command stops it.",
];
const MOVIE_HELP = [
  "Usage: movie [<scene1>, <scene2>, ...] [seconds=3] [loop=off] | movie stop",
  "  Fly the camera through saved scenes (all of them by default). Representations are not changed. A click stops it.",
];
const MORPH_HELP = [
  "Usage: morph <obj1>, <obj2> [seconds=4] [loop=off] | morph play|pause|stop | morph <0..1|0..100%>",
  "  Move between two conformations with matching chains and residue numbers. Domains turn as rigid units. Align first. Objects are not modified.",
];
const SCENE_HELP = [
  "Usage: scene [<name> | save <name> | restore <name> | list | delete <name> | clear]  (alias: view)",
  "  Also accepts PyMOL forms: scene <name>, store | scene <name>, recall | scene <name>, delete",
];

export const COMMAND_TOPIC_HELP: Record<string, string[]> = {
  angle: ANGLE_HELP,
  get_angle: ANGLE_HELP,
  dihedral: DIHEDRAL_HELP,
  get_dihedral: DIHEDRAL_HELP,
  torsion: DIHEDRAL_HELP,
  get_torsion: DIHEDRAL_HELP,
  opacity: OPACITY_HELP,
  transparency: OPACITY_HELP,
  roll: ROLL_HELP,
  movie: MOVIE_HELP,
  morph: MORPH_HELP,
  scene: SCENE_HELP,
  view: SCENE_HELP,
  com: INERTIA_HELP,
  centerofmass: INERTIA_HELP,
  rg: INERTIA_HELP,
  inertia: INERTIA_HELP,
  hbonds: [
    "Usage: hbonds [<sel1> [, <sel2>]] [cutoff=3.5] [angle=120] [h_distance=2.5] [acceptor_angle=90] [exclude_14=on] [include_unverified=off] [inter_chain=off] | hbonds clear",
    "  Find hydrogen bonds within the active object, within one selection or between two selections.",
    "  Hydrogens present in the file are used as they are (explicit H). Missing ones are calculated where heavy atoms fix them (marked calculated H).",
    "  Rotatable and water hydrogens give candidates without an angle, not confirmed bonds. Residues with unknown chemistry need include_unverified=on.",
    "  1–2, 1–3, and 1–4 bonded pairs are excluded by default (use exclude_14=off to include 1–4). Example: hbonds protein, ligand",
  ],
  clashes: [
    "Usage: clashes [<sel1> [, <sel2>]] [method=heavy|all_atom] [overlap=0.4] [exclude_14=on] [inter_chain=off] | clashes clear",
    "  Overlap in Å = sum of the van der Waals radii − distance. Atoms up to three bonds apart are excluded, up to four with a hydrogen.",
    "  method=heavy compares heavy atoms only and has no Clashscore. exclude_14=off includes pairs three bonds apart.",
    "  method=all_atom adds hydrogens with Reduce and runs Probe (Tool Manager). Only this gives a MolProbity Clashscore, always for the whole structure.",
    "  All-atom options: hydrogens=rebuild|keep, flips=off (Asn/Gln/His), nuclear=off (neutron structures: hydrogens=keep nuclear=on).",
    "  Example: clashes chain A, chain B overlap=0.6 | clashes method=all_atom",
  ],
  saltbridges: SALTBRIDGE_HELP,
  salt_bridges: SALTBRIDGE_HELP,
  docs: ["Usage: docs", "  Open Eumbra Command Reference PDF."],
  eumbra: ["Usage: eumbra", "  Print the Eumbra structural biology signature note."],
  "42": ["Usage: 42", "  Consult Deep Thought on protein folding, the universe, and everything."],
  gpu: [
    "Usage: gpu   (alias: sysinfo)",
    "  Display active WebGL GPU renderer, vendor, WebGL version, and hardware acceleration diagnostics.",
  ],
  sysinfo: [
    "Usage: sysinfo   (alias for 'gpu')",
    "  Display active WebGL GPU renderer, vendor, WebGL version, and hardware acceleration diagnostics.",
  ],
  spin_inertia: [
    "Usage: spin_inertia [on|off|toggle]   (alias: flick_spin)",
    "  Damped flick-to-spin: a fast left-drag release spins proportionally to flick speed and decelerates",
    "  smoothly to rest over ~2-4 s (any click stops immediately). Remembered across restarts.",
  ],
  pwd: [
    "Usage: pwd",
    "  Print the current working / default save directory used for relative 'save' and 'save_session' paths.",
  ],
  save: [
    "Usage: save [<filepath> [, <selection_or_object>]]",
    "  Export full structure or only matching atoms/residues of a selection (e.g. 'save lig.pdb, sele' or 'save lig.cif, ligand').",
    "  Supported export formats: .pdb, .ent, .cif, .mmcif, .pdb.gz, .cif.gz, .mmcif.gz.",
  ],
  load: ["Usage: load <path>", "  Example: load C:/structures/4L0P.pdb"],
  save_session: [
    "Usage: save_session [<path.eumbra>]",
    "  Save full Workbench session (all objects, layers, custom colors, measurements, camera & console history).",
  ],
  load_session: [
    "Usage: load_session <path.eumbra>",
    "  Restore all molecules, styles, and camera view from a saved .eumbra session file (alias: open_session).",
  ],
  fetch: ["Usage: fetch <4-char PDB ID or UniProt ID>", "  Example: fetch 2I0F   |   fetch P04637"],
  align: ["Usage: align [<mobile>, <target>]", "  Aligns mobile CA onto target CA in place (Undo supported). Also aliased as 'fit'."],
  fit: ["Usage: fit [<mobile>, <target>]", "  Example: fit fold_2i0f_af_model_0, 2I0F"],
  rms: [
    "Usage: rms [<obj1[/ch]>, <obj2[/ch]>]",
    "  Full-length CA RMSD after one RMSD-optimal fit over ALL sequence-matched pairs (= PyMOL align cycles=0),",
    "  plus PyMOL-style pruned RMSD (5 cycles, reject > 2x RMSD). Supports chain-scoped targets (e.g. 'rms 2F0A_model/A, 2F0A_native/A').",
  ],
  rms_chains: [
    "Usage: rms_chains [<mobile>, <target>[, rmsd|tm]]   (alias: per_chain_rms)",
    "  Prints every matched chain pair's independent Full-Length and PyMOL-style pruned CA RMSD plus the mean and complex summary",
    "  in one block without needing split_chains. Uses the chain map with the lowest RMSD (pass 'tm' for Eumbra's TM-like map, which is not USalign's).",
  ],
  per_chain_rms: [
    "Usage: per_chain_rms [<mobile>, <target>[, rmsd|tm]]   (alias for 'rms_chains')",
    "  Prints per-chain Full-Length and PyMOL-style pruned CA RMSDs plus the mean and complex summary.",
  ],
  alter: [
    "Usage: alter <sel>, chain='<new_id>'   (PyMOL-compatible; quotes ' or \" ; 1-4 letters/digits)",
    "  Whole chain selected -> renamed in place; partial selection -> residues move into that chain.",
    "  Examples: alter chain B, chain='Bnew' | alter sele, chain=\"Z\" | alter 5FJV and resi 1-20, chain='N'. Undo supported.",
  ],
  match_chains: [
    "Usage: match_chains [<mobile>, <target>[, rmsd|tm]]   (aliases: fix_chains, remap_chains)",
    "  Relabel the mobile's chain IDs to its optimal partners in the target in ONE atomic, undoable step:",
    "  swaps (A<->B) and cycles need no temporary IDs. Default: the map with the lowest complex RMSD, as in Batch.",
    "  Only chains of matching sequence are paired. 'tm' uses Eumbra's TM-like score, not USalign. Coordinates stay unchanged.",
  ],
  rms_cur: ["Usage: rms_cur [<obj1>, <obj2>]", "  Computes current (in-place, unaligned) CA RMSD between two objects."],
  orient: [
    "Usage: orient [<obj | sel>]",
    "  Aligns principal axes of visible/selected atoms via PCA (longest horizontal, 2nd vertical) with smooth tween.",
  ],
  zoom: [
    "Usage: zoom [<obj | sel>]",
    "  Preserves camera orientation and smoothly zooms to fit visible or selected atoms.",
  ],
  center: [
    "Usage: center [<obj | sel>]",
    "  Smoothly pans camera target to geometric center of visible/selected atoms without changing rotation or zoom.",
  ],
  reset: [
    "Usage: reset",
    "  Smoothly SLERPs camera back to the canonical front view framed to visible molecules.",
  ],
  undo: [
    "Usage: undo",
    "  Step backward through up to 50 unified workbench states (edits, representations, coloring, scenes).",
  ],
  redo: [
    "Usage: redo",
    "  Step forward through undone workbench states.",
  ],
  turn: ["Usage: turn <x|y|z>, <degrees>", "  Rotate camera around screen axis. Example: turn y, 45"],
  move: ["Usage: move <x|y|z>, <amount>", "  Translate camera view. Example: move x, 10   |   move z, 25"],
  rock: ["Usage: rock", "  Toggle gentle continuous 3D rotation rock on/off."],
  clip: ["Usage: clip <slab|near|far>, <value>", "  Adjust camera clipping slab or near/far plane. Example: clip slab, 40"],
  get_view: ["Usage: get_view", "  Print exact 8-number WebGL view state copyable into 'set_view [...]'."],
  set_view: ["Usage: set_view <[x, y, z, zoom, qx, qy, qz, qw]>", "  Restore exact camera view printed by 'get_view'."],
  set_color: ["Usage: set_color <name>, [r, g, b]", "  Define runtime color usable in 'color'. Supports 0-1 floats or 0-255 ints. Example: set_color bronze, [0.78, 0.55, 0.35]"],
  dist: ["Usage: dist [<name>,] <sel1>, <sel2>", "  Draw dashed Angstrom distance measurement. Example: dist d1, chain A and resi 10, chain B and resi 5"],
  distance: ["Usage: distance [<name>,] <sel1>, <sel2>", "  Alias for 'dist'."],
  create: ["Usage: create <new_name>, <sel>", "  Copy matching residues into a new editable object non-destructively. Example: create chainA, 2I0F and chain A"],
  extract: ["Usage: extract <new_name>, <sel>", "  Move matching residues into a new object (cuts atoms from source). Example: extract domA, resi 1-90"],
  split_chains: ["Usage: split_chains [obj]", "  Copy every chain of an object into separate <obj>_chain_<X> objects. Example: split_chains 2I0F"],
  delete: ["Usage: delete <all | * | object_name | selection_name>", "  Close an object, delete a named selection, or remove everything with 'delete all'."],
  reinitialize: ["Usage: reinitialize", "  Remove all loaded objects, reset camera/view/background, and clear the console log."],
  color: [
    "Usage: color <scheme|color_name|hex> [, <obj | obj chain X | obj and <sel> | obj/X | sel>]",
    "  Schemes: chain, element, ss, ss_5state, bfactor, plddt, coulomb, rainbow. Alias: colour. Object omitted = active object.",
    "  Coloring one chain creates/updates a copy object '<obj>_chain_<X>' (e.g. 'colour green, 5FJV chain A' -> 5FJV_chain_A).",
    "  The parent keeps every atom; hide or delete the copy and the parent shows that chain again. Only 'extract' removes atoms.",
  ],
  preset: [
    "Usage: preset <cartoon|secstruct|surface|atoms|sticks|ligand|publication>",
    "  Apply 1-click visual preset (e.g. 'preset ligand' for binding-pocket sticks + ligand ball-and-stick).",
  ],
  alias: ["Usage: alias <shortcut>, <command>", "  Define console shortcut (or run bare 'alias' to list shortcuts). Example: alias cbc, util.cbc"],
  run: ["Usage: run <script.pml | script.py>", "  Execute .pml macro line-by-line or run .py script in Eumbra's Python environment."],
  source: ["Usage: source <script.tcl>", "  Execute VMD TCL script via configured headless VMD ('vmd -dispdev text -e ...')."],
  vmd_run: ["Usage: vmd_run <script.tcl>", "  Run headless VMD TCL script and print stdout/stderr in console."],
  pymol_run: ["Usage: pymol_run <script.pml | script.py>", "  Pass script to external headless PyMOL ('pymol -ckq') when configured."],
  ramachandran: ["Usage: ramachandran", "  Open interactive Ramachandran (phi/psi) validation plot synced with 3D view."],
  contactmap: ["Usage: contactmap [cutoff_A]", "  Open interactive CA/CB distance & contact map window. Example: contactmap 8.0"],
  profiles: ["Usage: profiles  (alias: bfactor)", "  Open interactive B-Factor / pLDDT, SASA / RSA & 5-state SS plots."],
  bfactor: ["Usage: bfactor", "  Alias for 'profiles'."],
};

function stripOuterQuotes(raw: string): string {
  const t = raw.trim();
  if ((t.startsWith('"') && t.endsWith('"')) || (t.startsWith("'") && t.endsWith("'"))) {
    return t.slice(1, -1).trim();
  }
  return t;
}

/** Split `raw` on the first top-level comma outside single or double quotes. */
export function splitFirstCommaRespectingQuotes(raw: string): [string, string | undefined] {
  let inSq = false;
  let inDq = false;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (ch === "'" && !inDq) {
      inSq = !inSq;
    } else if (ch === '"' && !inSq) {
      inDq = !inDq;
    } else if (ch === "," && !inSq && !inDq) {
      return [raw.slice(0, i).trim(), raw.slice(i + 1).trim()];
    }
  }
  return [raw.trim(), undefined];
}

export const SUPPORTED_SAVE_FORMATS_TEXT =
  ".pdb, .ent, .cif, .mmcif, .pdb.gz, .cif.gz, .mmcif.gz";

const SAVE_ARCHIVE_GZIP_EXTS = [".tar.gz", ".tgz"];

/**
 * Infer coordinate export format (`"pdb"` or `"cif"`) from an output file path.
 * Throws a clear error listing supported export formats when an unsupported extension (e.g. `.mol2`) is requested.
 */
export function inferSaveFormat(filepath: string): { format: "pdb" | "cif"; isGz: boolean } {
  const trimmed = filepath.trim();
  const baseName = trimmed.split(/[\\/]/).pop() || trimmed;
  const lower = baseName.toLowerCase();
  for (const arch of SAVE_ARCHIVE_GZIP_EXTS) {
    if (lower.endsWith(arch)) {
      throw new Error(
        `Unsupported export format '${arch}'. Supported export formats: ${SUPPORTED_SAVE_FORMATS_TEXT}.`
      );
    }
  }
  const isGz = lower.endsWith(".gz");
  const inner = isGz ? baseName.slice(0, -3) : baseName;
  const dotIdx = inner.lastIndexOf(".");
  const ext = dotIdx > 0 ? inner.slice(dotIdx).toLowerCase() : "";
  const extLabel = ext ? `${ext}${isGz ? ".gz" : ""}` : isGz ? ".gz" : "";

  if (!ext) {
    if (isGz) {
      throw new Error(
        `Unsupported export format '${extLabel}'. Supported export formats: ${SUPPORTED_SAVE_FORMATS_TEXT}.`
      );
    }
    return { format: "pdb", isGz: false };
  }
  if (ext === ".cif" || ext === ".mmcif") {
    return { format: "cif", isGz };
  }
  if (ext === ".pdb" || ext === ".ent" || /^\.pdb[1-9]$/.test(ext)) {
    return { format: "pdb", isGz };
  }
  if (ext === ".eumbra") {
    throw new Error(
      `'.eumbra' is a full workspace session format — use 'save_session ${trimmed}' instead. Supported coordinate export formats: ${SUPPORTED_SAVE_FORMATS_TEXT}.`
    );
  }
  throw new Error(
    `Unsupported export format '${extLabel}'. Supported export formats: ${SUPPORTED_SAVE_FORMATS_TEXT}.`
  );
}

export function splitCommandStatements(rawInput: string): string[] {
  const parts: string[] = [];
  let cur = "";
  let inSq = false;
  let inDq = false;
  for (let i = 0; i < rawInput.length; i += 1) {
    const ch = rawInput[i];
    if (ch === "'" && !inDq) {
      inSq = !inSq;
      cur += ch;
    } else if (ch === '"' && !inSq) {
      inDq = !inDq;
      cur += ch;
    } else if (ch === ";" && !inSq && !inDq) {
      const trimmed = cur.trim();
      if (trimmed && !trimmed.startsWith("#")) parts.push(trimmed);
      cur = "";
    } else {
      cur += ch;
    }
  }
  const trimmed = cur.trim();
  if (trimmed && !trimmed.startsWith("#")) parts.push(trimmed);
  return parts;
}

/**
 * Split multi-line console paste / script text into sequential commands: ignores blank lines and
 * `#` comment lines while preserving `#hex` colors inside commands and quote-aware `;` separators.
 */
export function splitConsoleScriptLines(rawText: string): string[] {
  const out: string[] = [];
  for (const line of rawText.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    for (const stmt of splitCommandStatements(trimmed)) {
      out.push(stmt);
    }
  }
  return out;
}

function normalizeRep(raw: string): RepMethod | "waters" | "ligands" | null {
  const k = raw.trim().toLowerCase();
  if (k === "cartoon" || k === "cartoons" || k === "ribbon" || k === "newcartoon") return "cartoon";
  if (k === "stick" || k === "sticks" || k === "licorice") return "stick";
  if (k === "ball_stick" || k === "ball+stick" || k === "ballandstick" || k === "cpk") {
    return "ball_stick";
  }
  if (k === "line" || k === "lines") return "line";
  if (k === "sphere" || k === "spheres" || k === "vdw") return "sphere";
  if (k === "surface" || k === "surf" || k === "msms") return "surface";
  if (k === "water" || k === "waters" || k === "solvent") return "waters";
  if (k === "ligand" || k === "ligands" || k === "hetatm") return "ligands";
  return null;
}

function splitTopCommaOrSpace(rest: string): string[] {
  if (rest.includes(",")) {
    return rest
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }
  return rest.split(/\s+/).filter(Boolean);
}

/** Measurement names are single words, so an atom expression such as `/A/10/N` is never taken for one. */
const MEASUREMENT_NAME = /^[\p{L}\p{N}_.-]+$/u;

function parseGeometryCommand(kind: "angle" | "dihedral", rest: string, queryOnly: boolean): ParsedCommand {
  const needed = kind === "angle" ? 3 : 4;
  if (!rest) {
    if (queryOnly) throw new Error(COMMAND_TOPIC_HELP[kind][0]);
    return { type: "measure_geometry", kind, selections: [], queryOnly: false };
  }
  if (rest.includes(",")) {
    const parts = rest.split(",").map((s) => s.trim());
    if (parts.some((s) => !s)) throw new Error(COMMAND_TOPIC_HELP[kind][0]);
    if (parts.length === needed) {
      return { type: "measure_geometry", kind, selections: parts, queryOnly };
    }
    if (!queryOnly && parts.length === needed + 1) {
      if (!MEASUREMENT_NAME.test(parts[0])) {
        throw new Error(
          `${kind === "angle" ? "Angle" : "Dihedral"} needs exactly ${needed} atoms, got ${parts.length}. ` +
            `'${parts[0]}' is not a valid measurement name (use letters, digits, '_', '.' or '-').`
        );
      }
      return { type: "measure_geometry", kind, name: parts[0], selections: parts.slice(1), queryOnly: false };
    }
    throw new Error(COMMAND_TOPIC_HELP[kind][0]);
  }
  const sp = rest.split(/\s+/).filter(Boolean);
  if (sp.length === needed) {
    return { type: "measure_geometry", kind, selections: sp, queryOnly };
  }
  throw new Error(COMMAND_TOPIC_HELP[kind][0]);
}

function extractPlaybackOptions(rest: string): { body: string; seconds?: number; loop?: boolean } {
  const opts: { seconds?: number; loop?: boolean } = {};
  const body = rest
    .replace(/(^|[\s,])(seconds|loop)\s*=\s*([^\s,]*)/gi, (_m, _sep, rawKey: string, raw: string) => {
      const key = rawKey.toLowerCase() as "seconds" | "loop";
      if (opts[key] !== undefined) throw new Error(`Repeated option '${key}'`);
      if (key === "loop") {
        if (!/^(on|off|true|false|1|0)$/i.test(raw)) throw new Error("Use loop=on or loop=off");
        opts.loop = /^(on|true|1)$/i.test(raw);
      } else {
        const n = Number(raw);
        if (!raw || !(n >= MIN_PLAYBACK_SECONDS && n <= MAX_PLAYBACK_SECONDS)) {
          throw new Error(`seconds must be between ${MIN_PLAYBACK_SECONDS} and ${MAX_PLAYBACK_SECONDS}`);
        }
        opts.seconds = n;
      }
      return " ";
    })
    .trim()
    .replace(/,$/, "")
    .trim();
  return { body, ...opts };
}

function parsePlaybackCommand(cmd: "roll" | "movie" | "morph", rest: string): ParsedCommand {
  const stop = /^(stop|off)$/i.test(rest.trim());
  if (cmd === "roll") {
    if (stop) return { type: "roll", action: "stop", axis: "y", degPerSec: 0 };
    const args = splitTopCommaOrSpace(rest);
    const axis = /^[xyz]$/i.test(args[0] || "") ? (args.shift()!.toLowerCase() as "x" | "y" | "z") : "y";
    const degPerSec = args.length ? Number(args.shift()) : DEFAULT_ROLL_DEG_PER_SEC;
    if (args.length || !degPerSec || !(Math.abs(degPerSec) <= 720)) throw new Error(ROLL_HELP[0]);
    return { type: "roll", action: "toggle", axis, degPerSec };
  }
  if (stop) {
    return cmd === "movie" ? { type: "movie", action: "stop", scenes: [] } : { type: "morph", action: "stop" };
  }
  const { body, ...options } = extractPlaybackOptions(rest);
  if (cmd === "movie") {
    const scenes = body.replace(/^play(?=\s|$)/i, "").split(",").map((s) => s.trim()).filter(Boolean);
    if (scenes.length === 1) throw new Error("Name at least two scenes, or none to use all of them.");
    return { type: "movie", action: "play", scenes, ...options };
  }
  if (/^(play|pause)$/i.test(body)) {
    return { type: "morph", action: body.toLowerCase() as "play" | "pause" };
  }
  const num = /^(\d*\.?\d+)(%?)$/.exec(body);
  if (num) {
    const fraction = Number(num[1]) / (num[2] ? 100 : 1);
    if (fraction > 1) throw new Error("Morph position must be 0..1 or 0..100%");
    return { type: "morph", action: "seek", fraction };
  }
  const objs = body ? splitTopCommaOrSpace(body) : [];
  if (objs.length !== 0 && objs.length !== 2) throw new Error(MORPH_HELP[0]);
  return { type: "morph", action: "start", objA: objs[0], objB: objs[1], ...options };
}

function parseInertiaCommand(rest: string): ParsedCommand {
  const normalized = rest.trim().replace(/\s*=\s*/g, "=").replace(/\s*,\s*/g, ",");
  const firstOption = normalized.search(/(?:^|[\s,])(?=[\w-]+=)/);
  const rawSel = (firstOption < 0 ? normalized : normalized.slice(0, firstOption)).trim();
  let include_solvent: boolean | undefined;
  let include_hetero: boolean | undefined;
  const seen = new Set<string>();
  if (firstOption >= 0) {
    const args = normalized.slice(firstOption).replace(/^[\s,]/, "");
    for (const arg of args.split(/,|\s+/)) {
      if (!arg) continue;
      const m = /^(\w+)=([^=]+)$/.exec(arg.toLowerCase());
      if (!m) throw new Error(INERTIA_HELP[0]);
      const [, key, raw] = m;
      if (seen.has(key)) throw new Error(`Repeated option '${key}'`);
      seen.add(key);
      if (key !== "include_solvent" && key !== "include_hetero") {
        throw new Error(`Unsupported option '${key}'. ${INERTIA_HELP[0]}`);
      }
      if (!/^(on|off|true|false|1|0)$/.test(raw)) throw new Error(`Use ${key}=on or ${key}=off`);
      const flag = /^(on|true|1)$/.test(raw);
      if (key === "include_solvent") include_solvent = flag;
      else include_hetero = flag;
    }
  }
  return {
    type: "measure_inertia",
    expr: rawSel || undefined,
    ...(include_solvent !== undefined ? { include_solvent } : {}),
    ...(include_hetero !== undefined ? { include_hetero } : {}),
  };
}

function parseInteractionCommand(kind: InteractionKind, rest: string): ParsedCommand {
  const options: InteractionOptions = {};
  if (rest.toLowerCase() === "clear") {
    return { type: "interactions", kind, clear: true, selections: [], options };
  }

  // Selections can contain spaces. Only a trailing series of key=value arguments is optional.
  const normalized = rest.replace(/\s*=\s*/g, "=").replace(/\s*,\s*/g, ",");
  const firstOption = normalized.search(/(?:^|[\s,])(?=[\w-]+=)/);
  const rawSelections = firstOption < 0 ? normalized : normalized.slice(0, firstOption).trim();
  const selections = rawSelections ? rawSelections.split(",").map((s) => s.trim()) : [];
  if (
    normalized.startsWith(",") ||
    selections.length > 2 ||
    selections.some((s) => !s || /^clear(?:\s|$)/i.test(s) || s.includes("="))
  ) {
    throw new Error(COMMAND_TOPIC_HELP[kind][0]);
  }
  if (firstOption >= 0) {
    const args = normalized.slice(firstOption).replace(/^[\s,]/, "");
    for (const arg of args.split(/,|\s+/)) {
      const match = /^(\w+)=([^=]+)$/.exec(arg.toLowerCase());
      if (!match) throw new Error(COMMAND_TOPIC_HELP[kind][0]);
      const [, key, raw] = match;
      if (key in options) throw new Error(`Repeated option '${key}'`);
      if (
        key === "inter_chain" ||
        (key === "exclude_14" && (kind === "clashes" || kind === "hbonds")) ||
        (key === "include_unverified" && kind !== "clashes") ||
        (key === "include_his" && kind === "saltbridges") ||
        ((key === "flips" || key === "nuclear") && kind === "clashes")
      ) {
        if (!/^(on|off|true|false|1|0)$/.test(raw)) throw new Error(`Use ${key}=on or ${key}=off`);
        options[key] = /^(on|true|1)$/.test(raw);
      } else if (key === "method" && kind === "clashes") {
        if (raw !== "heavy" && raw !== "all_atom") throw new Error("Use method=heavy or method=all_atom");
        options.method = raw;
      } else if (key === "hydrogens" && kind === "clashes") {
        if (raw !== "rebuild" && raw !== "keep") throw new Error("Use hydrogens=rebuild or hydrogens=keep");
        options.hydrogens = raw;
      } else if (
        (key === "cutoff" && kind !== "clashes") ||
        ((key === "angle" || key === "acceptor_angle" || key === "h_distance") && kind === "hbonds") ||
        (key === "overlap" && kind === "clashes")
      ) {
        const value = Number(raw);
        if (
          !Number.isFinite(value) || value < 0 ||
          ((key === "cutoff" || key === "h_distance") && value === 0) ||
          ((key === "angle" || key === "acceptor_angle") && value > 180)
        ) {
          throw new Error(`Invalid ${key} '${raw}'. ${COMMAND_TOPIC_HELP[kind][0]}`);
        }
        options[key] = value;
      } else {
        throw new Error(`Unsupported ${kind} option '${key}'`);
      }
    }
  }
  if (options.method !== "all_atom" && (options.hydrogens || options.flips || options.nuclear)) {
    throw new Error("hydrogens, flips and nuclear need method=all_atom");
  }
  return { type: "interactions", kind, clear: false, selections, options };
}

export function parseCommand(rawInput: string): ParsedCommand {
  const line = rawInput.trim();
  if (!line) throw new Error("Empty command");

  // Support '@path/to/script.pml' shorthand
  if (line.startsWith("@")) {
    const p = stripOuterQuotes(line.slice(1));
    if (!p) throw new Error("Usage: @<path/to/script.pml>");
    return { type: "run_script", path: p };
  }

  const parts = line.split(/\s+/);
  const cmd = parts[0].toLowerCase();
  const rest = line.slice(parts[0].length).trim();

  if (cmd === "help" || cmd === "?") {
    return { type: "help", topic: rest ? rest.toLowerCase() : undefined };
  }
  if (cmd === "clear" || cmd === "cls") return { type: "clear" };
  if (cmd === "docs" || cmd === "manual") return { type: "docs" };
  if (cmd === "ls" || cmd === "list") return { type: "ls" };
  if (cmd === "mol") {
    if (!rest || rest.toLowerCase() === "list") return { type: "ls" };
    throw new Error("Usage: mol list");
  }
  if (cmd === "reset") return { type: "reset" };
  if (cmd === "reinitialize" || cmd === "reinit") return { type: "reinitialize" };
  if (cmd === "split_chains" || cmd === "splitchains") {
    return { type: "split_chains", target: rest ? rest.trim() : undefined };
  }
  if (cmd === "undo") return { type: "undo" };
  if (cmd === "redo") return { type: "redo" };
  if (cmd === "rock") return { type: "rock" };
  if (cmd === "roll" || cmd === "movie" || cmd === "morph") return parsePlaybackCommand(cmd, rest);
  if (cmd === "get_view") return { type: "get_view" };
  if (cmd === "eumbra") return { type: "eumbra" };
  if (cmd === "42") return { type: "easter_42" };
  if (cmd === "gpu" || cmd === "sysinfo") return { type: "gpu" };
  if (cmd === "pwd") {
    if (rest) throw new Error("Usage: pwd");
    return { type: "pwd" };
  }
  if (cmd === "spin_inertia" || cmd === "flick_spin") {
    const arg = stripOuterQuotes(rest).toLowerCase();
    if (!arg) return { type: "spin_inertia" };
    if (["on", "1", "true", "yes"].includes(arg)) return { type: "spin_inertia", mode: "on" };
    if (["off", "0", "false", "no"].includes(arg)) return { type: "spin_inertia", mode: "off" };
    if (arg === "toggle") return { type: "spin_inertia", mode: "toggle" };
    throw new Error("Usage: spin_inertia [on|off|toggle]");
  }

  if (cmd === "load") {
    const p = stripOuterQuotes(rest);
    if (!p) throw new Error("Usage: load <path/to/structure>");
    return { type: "load", path: p };
  }

  if (cmd === "fetch") {
    if (!rest) throw new Error("Usage: fetch <4-letter PDB ID or UniProt ID>");
    return { type: "fetch", query: rest };
  }

  if (cmd === "turn" || cmd === "move") {
    const args = splitTopCommaOrSpace(rest);
    if (args.length < 2) {
      throw new Error(`Usage: ${cmd} <x|y|z>, <${cmd === "turn" ? "degrees" : "amount"}>`);
    }
    const axis = args[0].toLowerCase();
    if (axis !== "x" && axis !== "y" && axis !== "z") {
      throw new Error(`Axis must be x, y, or z (got '${args[0]}')`);
    }
    const num = Number(args[1]);
    if (!Number.isFinite(num)) {
      throw new Error(`Invalid numeric value '${args[1]}'`);
    }
    return cmd === "turn"
      ? { type: "turn", axis, degrees: num }
      : { type: "move", axis, amount: num };
  }

  if (cmd === "clip") {
    const args = splitTopCommaOrSpace(rest);
    if (args.length < 2) {
      throw new Error("Usage: clip <slab|near|far>, <value>");
    }
    const mode = args[0].toLowerCase();
    if (mode !== "slab" && mode !== "near" && mode !== "far") {
      throw new Error(`Clip mode must be slab, near, or far (got '${args[0]}')`);
    }
    const val = Number(args[1]);
    if (!Number.isFinite(val)) {
      throw new Error(`Invalid clip distance '${args[1]}'`);
    }
    return { type: "clip", mode, value: val };
  }

  if (cmd === "set_view") {
    if (!rest) throw new Error("Usage: set_view [x, y, z, zoom, qx, qy, qz, qw]");
    const cleaned = rest.replace(/^[\(\[]+/, "").replace(/[\)\]]+$/, "");
    const nums = cleaned
      .split(/[,\s]+/)
      .map((s) => s.trim())
      .filter(Boolean)
      .map(Number);
    if (nums.length < 8 || nums.some((n) => !Number.isFinite(n))) {
      throw new Error("set_view requires 8 or 10 finite numbers");
    }
    return { type: "set_view", values: nums };
  }

  if (cmd === "opacity" || cmd === "transparency") {
    const isTrans = cmd === "transparency";
    const usage = OPACITY_HELP[0];
    if (!rest) throw new Error(usage);
    const parts = rest.split(",").map((s) => s.trim());
    if (parts.length > 3 || parts.some((s) => !s)) throw new Error(usage);
    const rawVal = parts[0];
    let val: number;
    if (/^(?:\d+(?:\.\d+)?|\.\d+)%$/.test(rawVal)) {
      const pct = Number(rawVal.slice(0, -1));
      if (!Number.isFinite(pct) || pct < 0 || pct > 100) throw new Error(usage);
      val = pct / 100;
    } else if (/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(rawVal)) {
      val = Number(rawVal);
      if (!Number.isFinite(val) || val < 0 || val > 1) throw new Error(usage);
    } else {
      throw new Error(usage);
    }
    const opacity = Math.round((isTrans ? 1 - val : val) * 1000) / 1000;
    let rep: RepMethod | undefined;
    let expr: string | undefined;
    if (parts.length === 2) {
      const norm = normalizeRep(parts[1]);
      if (norm && norm !== "waters" && norm !== "ligands") rep = norm;
      else expr = parts[1];
    } else if (parts.length === 3) {
      const norm = normalizeRep(parts[1]);
      if (!norm || norm === "waters" || norm === "ligands") {
        throw new Error(`Unknown representation '${parts[1]}'. Use cartoon, stick, ball_stick, line, sphere, or surface.`);
      }
      rep = norm;
      expr = parts[2];
    }
    return { type: "set_opacity", opacity, rep, expr };
  }

  if (cmd === "scene" || cmd === "view") {
    const trimmed = rest.trim();
    if (!trimmed || trimmed.toLowerCase() === "list") {
      return { type: "scene", action: "list" };
    }
    if (trimmed.toLowerCase() === "clear") {
      return { type: "scene", action: "clear" };
    }
    if (trimmed.includes(",")) {
      const comma = trimmed.split(",").map((s) => s.trim());
      if (comma.length !== 2 || !comma[0] || !comma[1]) throw new Error(SCENE_HELP[0]);
      const [name, actRaw] = comma;
      const act = actRaw.toLowerCase();
      if (name === "*" && act === "clear") return { type: "scene", action: "clear" };
      if (name === "__proto__" || name === "prototype") throw new Error(`Invalid scene name '${name}'.`);
      if (act === "store" || act === "save") return { type: "scene", action: "save", name };
      if (act === "recall" || act === "restore" || act === "load") return { type: "scene", action: "recall", name };
      if (act === "delete" || act === "remove" || act === "clear") return { type: "scene", action: "delete", name };
      throw new Error(SCENE_HELP[0]);
    }
    const toks = trimmed.split(/\s+/);
    const sub = toks[0].toLowerCase();
    const tail = trimmed.slice(toks[0].length).trim();
    if (sub === "save" || sub === "store") {
      if (!tail) throw new Error(SCENE_HELP[0]);
      if (tail === "__proto__" || tail === "prototype") throw new Error(`Invalid scene name '${tail}'.`);
      return { type: "scene", action: "save", name: tail };
    }
    if (sub === "restore" || sub === "recall" || sub === "load") {
      if (!tail) throw new Error(SCENE_HELP[0]);
      return { type: "scene", action: "recall", name: tail };
    }
    if (sub === "delete" || sub === "remove") {
      if (!tail) throw new Error(SCENE_HELP[0]);
      return { type: "scene", action: "delete", name: tail };
    }
    return { type: "scene", action: "recall", name: trimmed };
  }

  if (cmd === "set_color") {
    const commaIdx = rest.indexOf(",");
    if (commaIdx === -1) {
      throw new Error("Usage: set_color <name>, [r, g, b]");
    }
    const name = rest.slice(0, commaIdx).trim();
    const spec = rest.slice(commaIdx + 1).trim();
    if (!name || !spec) throw new Error("Usage: set_color <name>, [r, g, b]");
    if (spec.startsWith("#")) {
      return { type: "set_color", name, rgb: spec };
    }
    const inner = spec.replace(/^[\[\(]+/, "").replace(/[\]\)]+$/, "");
    const nums = inner
      .split(/[,\s]+/)
      .map((s) => s.trim())
      .filter(Boolean)
      .map(Number);
    if (nums.length !== 3 || nums.some((n) => !Number.isFinite(n))) {
      throw new Error("set_color RGB must have 3 numbers, e.g. [0.9, 0.2, 0.3] or #hex");
    }
    return { type: "set_color", name, rgb: [nums[0], nums[1], nums[2]] };
  }

  if (cmd === "alias") {
    if (!rest) return { type: "alias" };
    const commaIdx = rest.indexOf(",");
    if (commaIdx !== -1) {
      const short = rest.slice(0, commaIdx).trim().toLowerCase();
      const expansion = rest.slice(commaIdx + 1).trim();
      if (!short || !expansion) throw new Error("Usage: alias <short>, <command>");
      return { type: "alias", short, expansion };
    }
    const sp = rest.split(/\s+/);
    if (sp.length < 2) throw new Error("Usage: alias <short>, <command>");
    return { type: "alias", short: sp[0].toLowerCase(), expansion: rest.slice(sp[0].length).trim() };
  }

  if (cmd === "run") {
    const p = stripOuterQuotes(rest);
    if (!p) throw new Error("Usage: run <path/to/script.pml | script.py>");
    return { type: "run_script", path: p };
  }

  if (cmd === "source" || cmd === "vmd_run") {
    const p = stripOuterQuotes(rest);
    if (!p) throw new Error(`Usage: ${cmd} <path/to/script.tcl>`);
    return { type: "run_vmd", path: p };
  }

  if (cmd === "pymol_run") {
    const p = stripOuterQuotes(rest);
    if (!p) throw new Error("Usage: pymol_run <path/to/script.pml | script.py>");
    return { type: "run_pymol", path: p };
  }

  if (cmd === "ramachandran" || cmd === "rama") {
    return { type: "open_plot", tab: "ramachandran" };
  }

  if (cmd === "contactmap" || cmd === "contact_map" || cmd === "distmap") {
    let cutoff: number | undefined;
    if (rest) {
      const parsedCut = Number(rest.split(/\s+/)[0]);
      if (!Number.isFinite(parsedCut) || parsedCut < 2 || parsedCut > 30) {
        throw new Error("Usage: contactmap [cutoff_A between 2 and 30]");
      }
      cutoff = parsedCut;
    }
    return { type: "open_plot", tab: "contact_map", cutoff };
  }

  if (cmd === "profiles" || cmd === "profile" || cmd === "bfactor" || cmd === "plddt") {
    return { type: "open_plot", tab: "profiles" };
  }

  if (cmd === "remove") {
    const lowRest = rest.toLowerCase();
    if (lowRest === "solvent" || lowRest === "waters" || lowRest === "water" || lowRest === "hoh") {
      return { type: "remove_op", op: "remove_solvent" };
    }
    if (lowRest === "hydrogens" || lowRest === "hydrogen" || lowRest === "h.") {
      return { type: "remove_op", op: "remove_hydrogens" };
    }
    if (lowRest === "hetatm" || lowRest === "ligand" || lowRest === "ligands") {
      return { type: "remove_op", op: "remove_ligands" };
    }
    if (!rest) throw new Error("Usage: remove <solvent|hydrogens|hetatm|selection>");
    return { type: "remove_sel", expr: rest };
  }

  if (cmd === "select" || cmd === "sele") {
    if (!rest) throw new Error("Usage: select [name,] <selection expression>");
    const commaIdx = rest.indexOf(",");
    if (commaIdx !== -1) {
      const name = rest.slice(0, commaIdx).trim() || "sele";
      const expr = rest.slice(commaIdx + 1).trim();
      if (!expr) throw new Error("Missing selection expression after ','");
      return { type: "select", name, expr };
    }
    return { type: "select", name: "sele", expr: rest };
  }

  if (cmd === "extract" || cmd === "create") {
    const opType: "create" | "extract" = cmd === "create" ? "create" : "extract";
    if (!rest) throw new Error(`Usage: ${cmd} <new_name>, <selection>`);
    const commaIdx = rest.indexOf(",");
    if (commaIdx !== -1) {
      const name = rest.slice(0, commaIdx).trim();
      const expr = rest.slice(commaIdx + 1).trim();
      if (!name || !expr) throw new Error(`Usage: ${cmd} <new_name>, <selection>`);
      return { type: opType, name, expr };
    }
    const sub = rest.split(/\s+/);
    if (sub.length < 2) throw new Error(`Usage: ${cmd} <new_name>, <selection>`);
    return { type: opType, name: sub[0], expr: sub.slice(1).join(" ") };
  }

  if (cmd === "show" || cmd === "hide" || cmd === "as" || cmd === "show_as") {
    const cmdType = cmd === "as" || cmd === "show_as" ? "as" : cmd;
    if (!rest) throw new Error(`Usage: ${cmdType} <rep> [, <selection>]`);
    const commaIdx = rest.indexOf(",");
    let repToken = "";
    let expr = "all";
    if (commaIdx !== -1) {
      repToken = rest.slice(0, commaIdx).trim();
      expr = rest.slice(commaIdx + 1).trim() || "all";
    } else {
      const sub = rest.split(/\s+/);
      repToken = sub[0];
      expr = sub.slice(1).join(" ").trim() || "all";
    }
    const rep = normalizeRep(repToken);
    if (!rep) {
      throw new Error(
        `Unknown representation '${repToken}'. Expected cartoon, sticks, surface, spheres, lines, waters, or ligands.`
      );
    }
    return { type: cmdType, rep, expr };
  }

  if (cmd === "util.cbc" || cmd === "cbc") {
    return { type: "color", colorMethod: "chain", expr: rest || "all" };
  }

  if (cmd === "util.cnc" || cmd === "cnc") {
    return { type: "color", colorMethod: "element", expr: rest || "all" };
  }

  if (cmd === "color" || cmd === "colour") {
    if (!rest) {
      throw new Error("Usage: color <chain|element|ss|ss_5state|bfactor|plddt|coulomb|rainbow|color> [, <sel>]");
    }
    const KNOWN_SCHEMES = new Set([
      "chain",
      "chains",
      "cbc",
      "element",
      "elem",
      "chonps",
      "atomic",
      "jmol",
      "ss",
      "secstruct",
      "ss_5state",
      "secstruct5",
      "5state",
      "ss_vmd",
      "vmd_ss",
      "vmd",
      "bfactor",
      "b",
      "bfactor_thermal",
      "thermal",
      "plddt",
      "coulomb",
      "coulombic",
      "esp",
      "rainbow",
      "spectrum",
      "chainbow",
    ]);
    const commaIdx = rest.indexOf(",");
    let colTok = "";
    let expr = "all";
    if (commaIdx !== -1) {
      colTok = rest.slice(0, commaIdx).trim().toLowerCase();
      expr = rest.slice(commaIdx + 1).trim() || "all";
    } else {
      const sub = rest.split(/\s+/);
      colTok = sub[0].toLowerCase();
      if (
        /^chains?\s+[A-Za-z0-9]{1,4}$/i.test(rest) ||
        (!KNOWN_SCHEMES.has(colTok) &&
          !resolvePymolColor(colTok) &&
          (/\bchains?\s+[A-Za-z0-9]{1,4}$/i.test(rest) ||
            /^\/?[^/\s]+\/+[A-Za-z0-9]{1,4}$/.test(rest)))
      ) {
        return { type: "color", colorMethod: "solid", expr: rest, autoChainHighlight: true };
      }
      expr = sub.slice(1).join(" ").trim() || "all";
    }
    if (colTok === "chain" || colTok === "chains" || colTok === "cbc") {
      return { type: "color", colorMethod: "chain", expr };
    }
    if (
      colTok === "element" ||
      colTok === "elem" ||
      colTok === "chonps" ||
      colTok === "atomic" ||
      colTok === "jmol"
    ) {
      return { type: "color", colorMethod: "element", expr };
    }
    if (colTok === "ss" || colTok === "secstruct") return { type: "color", colorMethod: "ss", expr };
    if (
      colTok === "ss_5state" ||
      colTok === "secstruct5" ||
      colTok === "5state" ||
      colTok === "ss_vmd" ||
      colTok === "vmd_ss" ||
      colTok === "vmd"
    ) {
      return { type: "color", colorMethod: "ss_vmd", expr };
    }
    if (colTok === "bfactor" || colTok === "b") return { type: "color", colorMethod: "bfactor", expr };
    if (colTok === "bfactor_thermal" || colTok === "thermal") {
      return { type: "color", colorMethod: "bfactor_thermal", expr };
    }
    if (colTok === "plddt") return { type: "color", colorMethod: "plddt", expr };
    if (colTok === "coulomb" || colTok === "coulombic" || colTok === "esp") {
      return { type: "color", colorMethod: "coulomb", expr };
    }
    if (colTok === "rainbow" || colTok === "spectrum" || colTok === "chainbow") {
      return { type: "color", colorMethod: "rainbow", expr };
    }

    const hex = resolvePymolColor(colTok);
    if (!hex) throw new Error(`Unknown color or scheme '${colTok}'`);
    return { type: "color", colorMethod: "solid", solidColor: hex, expr };
  }

  if (cmd === "enable" || cmd === "disable") {
    if (!rest) throw new Error(`Usage: ${cmd} <object_name | all | selection>`);
    return { type: cmd, target: rest };
  }

  if (cmd === "delete" || cmd === "del") {
    if (!rest) throw new Error("Usage: delete <all | object_name | selection_name>");
    return { type: "delete", target: rest };
  }

  if (cmd === "label") {
    const parseProp = (rawProp: string): CustomLabelProp => {
      const p = rawProp.trim().toLowerCase();
      if (!p || p === "resn_resi" || p === "resn+resi") return "resn_resi";
      if (p === "resn" || p === "resname") return "resn";
      if (p === "resi" || p === "resid" || p === "resseq") return "resi";
      if (p === "chain" || p === "chains") return "chain";
      if (p === "name" || p === "atom") return "name";
      throw new Error(`Unknown label field '${rawProp}'. Use resn, resi, chain, or name.`);
    };
    if (!rest) return { type: "label", expr: "sele", prop: "resn_resi" };
    const commaIdx = rest.indexOf(",");
    if (commaIdx !== -1) {
      const expr = rest.slice(0, commaIdx).trim() || "all";
      const prop = parseProp(rest.slice(commaIdx + 1));
      return { type: "label", expr, prop };
    }
    const low = rest.toLowerCase();
    if (["resn", "resi", "resid", "chain", "name", "atom", "resn_resi"].includes(low)) {
      return { type: "label", expr: "all", prop: parseProp(low) };
    }
    return { type: "label", expr: rest, prop: "resn_resi" };
  }

  if (cmd === "unlabel") {
    return { type: "unlabel", expr: rest || undefined };
  }

  if (cmd === "count_atoms") {
    return { type: "count_atoms", expr: rest || undefined };
  }

  if (cmd === "count_residues" || cmd === "count_res") {
    return { type: "count_residues", expr: rest || undefined };
  }

  if (cmd === "preset") {
    const k = rest.toLowerCase();
    const map: Record<string, VisualPreset> = {
      cartoon: "pymol",
      default: "pymol",
      pymol: "pymol",
      secstruct: "vmd",
      ss: "vmd",
      secondary: "vmd",
      vmd: "vmd",
      newcartoon: "vmd",
      surface: "surface",
      ses: "surface",
      atoms: "atoms_vdw",
      atoms_vdw: "atoms_vdw",
      vdw: "atoms_vdw",
      spheres: "atoms_vdw",
      sticks: "licorice",
      stick: "licorice",
      licorice: "licorice",
      ligand: "ligand",
      ligands: "ligand",
      ligand_site: "ligand",
      binding_site: "ligand",
      pocket: "ligand",
      publication: "publication",
      pub: "publication",
    };
    const matched = map[k];
    if (!matched) {
      throw new Error("Usage: preset <cartoon|secstruct|surface|atoms|sticks|ligand|publication>");
    }
    return { type: "preset", preset: matched };
  }

  if (cmd === "png") {
    return { type: "png", filename: rest || undefined };
  }

  if (cmd === "save") {
    if (!rest) return { type: "save" };
    const [rawPath, rawSel] = splitFirstCommaRespectingQuotes(rest);
    const cleanPath = stripOuterQuotes(rawPath);
    if (!cleanPath) {
      throw new Error("Usage: save [<filepath> [, <selection_or_object>]]");
    }
    if (rawSel !== undefined) {
      const cleanSel = stripOuterQuotes(rawSel);
      if (!cleanSel) {
        throw new Error("Usage: save <filepath> [, <selection_or_object>]");
      }
      return { type: "save", path: cleanPath, selection: cleanSel };
    }
    return { type: "save", path: cleanPath };
  }

  if (cmd === "save_session") {
    return { type: "save_session", path: rest ? stripOuterQuotes(rest) : undefined };
  }

  if (cmd === "load_session" || cmd === "open_session") {
    const p = stripOuterQuotes(rest);
    if (!p) throw new Error(`Usage: ${cmd} <path/to/workspace.eumbra>`);
    return { type: "load_session", path: p };
  }

  if (cmd === "bg_color" || cmd === "bg") {
    if (!rest) throw new Error("Usage: bg_color <black|white|#hex>");
    return { type: "bg_color", color: resolvePymolColor(rest) || rest };
  }

  if (
    cmd === "angle" ||
    cmd === "get_angle" ||
    cmd === "dihedral" ||
    cmd === "get_dihedral" ||
    cmd === "torsion" ||
    cmd === "get_torsion"
  ) {
    const kind = cmd.endsWith("angle") ? "angle" : "dihedral";
    return parseGeometryCommand(kind, rest, cmd.startsWith("get_"));
  }

  if (cmd === "com" || cmd === "centerofmass" || cmd === "rg" || cmd === "inertia") {
    return parseInertiaCommand(rest);
  }

  if (cmd === "hbonds" || cmd === "clashes" || cmd === "saltbridges" || cmd === "salt_bridges") {
    return parseInteractionCommand(cmd === "salt_bridges" ? "saltbridges" : cmd, rest);
  }

  if (cmd === "dist" || cmd === "distance") {
    if (!rest) return { type: "measure_dist" };
    const commaParts = rest.split(",").map((s) => s.trim()).filter(Boolean);
    if (commaParts.length >= 3) {
      return { type: "measure_dist", name: commaParts[0], exprA: commaParts[1], exprB: commaParts[2] };
    }
    if (commaParts.length === 2) {
      return { type: "measure_dist", exprA: commaParts[0], exprB: commaParts[1] };
    }
    const sp = rest.split(/\s+/).filter(Boolean);
    if (sp.length === 2) {
      return { type: "measure_dist", exprA: sp[0], exprB: sp[1] };
    }
    throw new Error("Usage: dist [<name>,] <sel1>, <sel2>");
  }

  if (cmd === "measure") {
    if (parts.length < 2) {
      throw new Error("Usage: measure sasa [sel] | measure rmsd <obj1> <obj2> | measure dist|angle|dihedral [...]");
    }
    const sub = parts[1].toLowerCase();
    const tail = line.slice(line.toLowerCase().indexOf(sub) + sub.length).trim();
    if (sub === "sasa") {
      return { type: "measure_sasa", expr: tail || undefined };
    }
    if (sub === "rmsd") {
      const args = splitTopCommaOrSpace(tail);
      if (args.length !== 2) throw new Error("Usage: measure rmsd <obj1> <obj2>");
      return { type: "measure_rmsd", objA: args[0], objB: args[1] };
    }
    if (sub === "dist" || sub === "distance") {
      if (!tail) return { type: "measure_dist" };
      const commaParts = tail.split(",").map((s) => s.trim()).filter(Boolean);
      if (commaParts.length >= 3) {
        return { type: "measure_dist", name: commaParts[0], exprA: commaParts[1], exprB: commaParts[2] };
      }
      if (commaParts.length === 2) {
        return { type: "measure_dist", exprA: commaParts[0], exprB: commaParts[1] };
      }
      const args = tail.split(/\s+/).filter(Boolean);
      if (args.length === 2) {
        return { type: "measure_dist", exprA: args[0], exprB: args[1] };
      }
      throw new Error("Usage: measure dist [<sel1>, <sel2>]");
    }
    if (sub === "angle") {
      return parseGeometryCommand("angle", tail, false);
    }
    if (sub === "dihedral" || sub === "torsion") {
      return parseGeometryCommand("dihedral", tail, false);
    }
    if (sub === "com" || sub === "centerofmass" || sub === "rg" || sub === "inertia") {
      return parseInertiaCommand(tail);
    }
    throw new Error(`Unknown measure target '${sub}'. Use 'sasa', 'rmsd', 'dist', 'angle', 'dihedral', 'com', 'rg', or 'inertia'.`);
  }

  if (cmd === "alter") {
    const m = /^(.+?)\s*,\s*([A-Za-z_]+)\s*=\s*(.+)$/.exec(rest);
    if (!m) throw new Error("Usage: alter <sel>, chain='<new_id>'");
    const expr = m[1].trim();
    const prop = m[2].trim().toLowerCase();
    if (prop !== "chain") {
      throw new Error(`alter: only chain='...' is supported (got '${m[2].trim()}')`);
    }
    const value = stripOuterQuotes(m[3].trim());
    if (!/^[A-Za-z0-9]{1,4}$/.test(value)) {
      throw new Error(`alter: invalid chain ID '${value}' (use 1-4 letters/digits)`);
    }
    return { type: "alter", expr, prop: "chain", value };
  }

  if (cmd === "match_chains" || cmd === "fix_chains" || cmd === "remap_chains") {
    if (!rest) return { type: "match_chains" };
    const args = splitTopCommaOrSpace(rest);
    if (args.length === 1) {
      const objTok = args[0].toLowerCase();
      if (objTok === "rmsd" || objTok === "tm") {
        return { type: "match_chains", objective: objTok };
      }
      throw new Error(`Usage: ${cmd} [<mobile>, <target>[, rmsd|tm]]`);
    }
    if (args.length === 2) {
      return { type: "match_chains", mobile: args[0], target: args[1] };
    }
    if (args.length === 3) {
      const objTok = args[2].toLowerCase();
      if (objTok === "rmsd" || objTok === "tm") {
        return { type: "match_chains", mobile: args[0], target: args[1], objective: objTok };
      }
    }
    throw new Error(`Usage: ${cmd} [<mobile>, <target>[, rmsd|tm]]`);
  }

  if (cmd === "rms_chains" || cmd === "per_chain_rms") {
    if (!rest) return { type: "rms_chains" };
    const args = splitTopCommaOrSpace(rest);
    if (args.length === 1) {
      const objTok = args[0].toLowerCase();
      if (objTok === "rmsd" || objTok === "tm") {
        return { type: "rms_chains", objective: objTok };
      }
      throw new Error(`Usage: ${cmd} [<mobile>, <target>[, rmsd|tm]]`);
    }
    if (args.length === 2) {
      return { type: "rms_chains", mobile: args[0], target: args[1] };
    }
    if (args.length === 3) {
      const objTok = args[2].toLowerCase();
      if (objTok === "rmsd" || objTok === "tm") {
        return { type: "rms_chains", mobile: args[0], target: args[1], objective: objTok };
      }
    }
    throw new Error(`Usage: ${cmd} [<mobile>, <target>[, rmsd|tm]]`);
  }

  if (cmd === "align" || cmd === "fit") {
    if (!rest) return { type: "align" };
    const args = splitTopCommaOrSpace(rest);
    if (args.length !== 2) {
      throw new Error(`Usage: ${cmd} <mobile>, <target> (or bare '${cmd}' with 2 objects)`);
    }
    return { type: "align", mobile: args[0], target: args[1] };
  }

  if (cmd === "rms" || cmd === "rms_cur") {
    if (!rest) return { type: cmd };
    const args = splitTopCommaOrSpace(rest);
    if (args.length !== 2) {
      throw new Error(`Usage: ${cmd} <obj1[/ch]>, <obj2[/ch]>`);
    }
    return { type: cmd, objA: args[0], objB: args[1] };
  }

  if (cmd === "center") {
    return { type: "center", expr: rest || undefined };
  }

  if (cmd === "orient") {
    return { type: "orient", expr: rest || undefined };
  }

  if (cmd === "zoom") {
    return { type: "zoom", expr: rest || undefined };
  }

  throw new Error(`Unknown command '${cmd}'. Type 'help' for available commands.`);
}
