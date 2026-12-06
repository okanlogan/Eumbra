/**
 * v0.3.1 frontend self-test (pure logic, runs under Node via esbuild; see backend/tests/test_v031_frontend.py
 * and `npm --prefix frontend test`).
 *
 * Covers: every console command (valid + invalid + case-insensitive forms), object-scoped chain coloring
 * target resolution, chain-copy naming & render-time occlusion, autocomplete, selection parsing edge
 * cases, camera math edge cases, non-destructive layer coloring, and 50-step undo/redo endurance with
 * backend sync diffs.
 */
import type {
  EditorSessionSummary,
  WorkbenchObject,
  WorkbenchRepLayer,
} from "../types/api";
import {
  computeCameraFitView,
  computeGeometricCenter,
  computeOrientQuaternion,
  interpolateView,
  normalizeQuat,
  slerpQuaternion,
  type View8,
} from "./cameraMath";
import { completeConsoleInput, CONSOLE_COMMAND_NAMES } from "./autocomplete";
import {
  COMMAND_HELP_LINES,
  COMMAND_TOPIC_HELP,
  parseCommand,
  splitCommandStatements,
  splitConsoleScriptLines,
  type ParsedCommand,
} from "./commands";
import {
  chainResidueKeys,
  freeObjectName,
  fullySelectedChains,
  nextChainSelection,
  normalizeSequenceMode,
} from "./chainSelection";
import {
  buildTopologyPublicationSvg,
  parsePaeJson,
  parsePlddtFromStructureText,
} from "./alphafoldMetrics";
import {
  describeChainMapping,
  remapDerivedChain,
  swapDraftChains,
  validateChainRenameDraft,
} from "./chainRename";
import { applyNonDestructiveColor } from "./layerStyling";
import { EMPTY_SUPERPOSE_STATE, formatPairLoadLog, summarizePairMetrics } from "./pairMetrics";
import { resolvePymolColor } from "./pymolColors";
import {
  chainCopyName,
  extractSingleChainTarget,
  occludedChainsFor,
  parseSelectionExpr,
  resolveObjectChainRef,
  resolveObjectPrefixExpr,
} from "./selection";
import {
  ANALYSIS_ACCEPT_ATTR,
  ARCHIVE_ACCEPT_ATTR,
  NATIVE_ANALYSIS_FILTERS,
  NATIVE_ARCHIVE_FILTERS,
  NATIVE_WORKBENCH_FILTERS,
  SUPPORTED_ARCHIVES_TEXT,
  SUPPORTED_BATCH_FORMATS_TEXT,
  WORKBENCH_ACCEPT_ATTR,
  filterBatchUploadFiles,
  isArchiveFilename,
  isSupportedAnalysisFilename,
  isSupportedWorkbenchFilename,
  stripGzSuffix,
  stripStructureSuffix,
} from "./structureFormats";
import {
  bumpRestoredVersions,
  createEmptyHistory,
  diffSessionsForBackendSync,
  MAX_WORKBENCH_HISTORY,
  popRedo,
  popUndo,
  pushHistory,
  type WorkbenchHistoryStacks,
  type WorkbenchSnapshot,
} from "./workbenchHistory";

const failures: string[] = [];
let checks = 0;

function check(cond: unknown, label: string): void {
  checks += 1;
  if (!cond) failures.push(label);
}

function parses(line: string, pred: (p: ParsedCommand) => boolean, label?: string): void {
  try {
    const p = parseCommand(line);
    check(pred(p), label || `parse '${line}' -> ${JSON.stringify(p)}`);
  } catch (err) {
    check(false, `${label || line}: threw ${(err as Error).message}`);
  }
}

function rejects(line: string, label?: string): void {
  checks += 1;
  try {
    const p = parseCommand(line);
    failures.push(`${label || line}: expected error, got ${JSON.stringify(p)}`);
  } catch {
    // expected
  }
}

// ---------------------------------------------------------------------------
// 1. Every console command: valid forms
// ---------------------------------------------------------------------------
function testCommandParsing(): void {
  parses("help", (p) => p.type === "help" && !p.topic);
  parses("HELP Color", (p) => p.type === "help" && p.topic === "color");
  parses("?", (p) => p.type === "help");
  parses("clear", (p) => p.type === "clear");
  parses("cls", (p) => p.type === "clear");
  parses("docs", (p) => p.type === "docs");
  parses("manual", (p) => p.type === "docs");
  parses("ls", (p) => p.type === "ls");
  parses("mol list", (p) => p.type === "ls");
  parses("reset", (p) => p.type === "reset");
  parses("reinitialize", (p) => p.type === "reinitialize");
  parses("reinit", (p) => p.type === "reinitialize");
  parses("undo", (p) => p.type === "undo");
  parses("redo", (p) => p.type === "redo");
  parses("rock", (p) => p.type === "rock");
  parses("get_view", (p) => p.type === "get_view");
  parses("split_chains", (p) => p.type === "split_chains" && !p.target);
  parses("split_chains 5FJV", (p) => p.type === "split_chains" && p.target === "5FJV");
  parses("load C:/data/5FJV.pdb", (p) => p.type === "load" && p.path === "C:/data/5FJV.pdb");
  parses('load "C:/my data/5FJV.cif"', (p) => p.type === "load" && p.path === "C:/my data/5FJV.cif");
  parses("fetch 5FJV", (p) => p.type === "fetch" && p.query === "5FJV");
  parses("turn y, 30", (p) => p.type === "turn" && p.axis === "y" && p.degrees === 30);
  parses("TURN X -45", (p) => p.type === "turn" && p.axis === "x" && p.degrees === -45);
  parses("move z, 2.5", (p) => p.type === "move" && p.axis === "z" && p.amount === 2.5);
  parses("clip slab, 12", (p) => p.type === "clip" && p.mode === "slab" && p.value === 12);
  parses(
    "set_view [1, 2, 3, -50, 0, 0, 0, 1]",
    (p) => p.type === "set_view" && p.values.length === 8 && p.values[3] === -50
  );
  parses("set_color bronze, [0.78, 0.55, 0.35]", (p) => p.type === "set_color" && p.name === "bronze");
  parses("set_color gold2, #ffcc00", (p) => p.type === "set_color" && p.rgb === "#ffcc00");
  parses("alias cbc2, util.cbc", (p) => p.type === "alias" && p.short === "cbc2" && p.expansion === "util.cbc");
  parses("alias", (p) => p.type === "alias" && !p.short);
  parses("run C:/s/setup.pml", (p) => p.type === "run_script" && p.path === "C:/s/setup.pml");
  parses("@C:/s/setup.pml", (p) => p.type === "run_script" && p.path === "C:/s/setup.pml");
  parses("source C:/s/a.tcl", (p) => p.type === "run_vmd");
  parses("vmd_run C:/s/a.tcl", (p) => p.type === "run_vmd");
  parses("pymol_run C:/s/a.pml", (p) => p.type === "run_pymol");
  parses("ramachandran", (p) => p.type === "open_plot" && p.tab === "ramachandran");
  parses("rama", (p) => p.type === "open_plot" && p.tab === "ramachandran");
  parses("contactmap 10", (p) => p.type === "open_plot" && p.tab === "contact_map" && p.cutoff === 10);
  parses("distmap", (p) => p.type === "open_plot" && p.tab === "contact_map" && p.cutoff === undefined);
  parses("profiles", (p) => p.type === "open_plot" && p.tab === "profiles");
  parses("plddt", (p) => p.type === "open_plot" && p.tab === "profiles");
  parses("remove solvent", (p) => p.type === "remove_op" && p.op === "remove_solvent");
  parses("remove Hydrogens", (p) => p.type === "remove_op" && p.op === "remove_hydrogens");
  parses("remove hetatm", (p) => p.type === "remove_op" && p.op === "remove_ligands");
  parses("remove resi 1-5", (p) => p.type === "remove_sel" && p.expr === "resi 1-5");
  parses("select pocket, chain A and resi 10-20", (p) => p.type === "select" && p.name === "pocket");
  parses("sele chain B", (p) => p.type === "select" && p.name === "sele" && p.expr === "chain B");
  parses("create copyA, chain A", (p) => p.type === "create" && p.name === "copyA" && p.expr === "chain A");
  parses("extract exA, chain A", (p) => p.type === "extract" && p.name === "exA" && p.expr === "chain A");
  parses("extract exA chain A", (p) => p.type === "extract" && p.name === "exA" && p.expr === "chain A");
  parses("show sticks, resi 10", (p) => p.type === "show" && p.rep === "stick");
  parses("hide surface", (p) => p.type === "hide" && p.rep === "surface" && p.expr === "all");
  parses("as cartoon, 5FJV", (p) => p.type === "as" && p.rep === "cartoon" && p.expr === "5FJV");
  parses("show_as spheres", (p) => p.type === "as" && p.rep === "sphere");
  parses("enable 5FJV", (p) => p.type === "enable" && p.target === "5FJV");
  parses("disable all", (p) => p.type === "disable" && p.target === "all");
  parses("delete 5FJV_chain_A", (p) => p.type === "delete" && p.target === "5FJV_chain_A");
  parses("del all", (p) => p.type === "delete" && p.target === "all");
  parses("label chain A, resi", (p) => p.type === "label" && p.prop === "resi");
  parses("label", (p) => p.type === "label" && p.expr === "sele");
  parses("unlabel", (p) => p.type === "unlabel");
  parses("count_atoms 5FJV", (p) => p.type === "count_atoms" && p.expr === "5FJV");
  parses("count_res", (p) => p.type === "count_residues");
  for (const [tok, preset] of [
    ["cartoon", "pymol"],
    ["secstruct", "vmd"],
    ["surface", "surface"],
    ["atoms", "atoms_vdw"],
    ["sticks", "licorice"],
    ["publication", "publication"],
    ["PUBLICATION", "publication"],
  ] as const) {
    parses(`preset ${tok}`, (p) => p.type === "preset" && p.preset === preset);
  }
  parses("png", (p) => p.type === "png" && !p.filename);
  parses("png shot.png", (p) => p.type === "png" && p.filename === "shot.png");
  parses("save", (p) => p.type === "save" && !p.path);
  parses("save C:/out/5FJV.cif", (p) => p.type === "save" && p.path === "C:/out/5FJV.cif");
  parses("save_session C:/w/a.eumbra", (p) => p.type === "save_session" && p.path === "C:/w/a.eumbra");
  parses("load_session C:/w/a.eumbra", (p) => p.type === "load_session");
  parses("open_session C:/w/a.eumbra", (p) => p.type === "load_session");
  parses("bg_color white", (p) => p.type === "bg_color" && p.color.startsWith("#"));
  parses("bg #101010", (p) => p.type === "bg_color" && p.color === "#101010");
  parses("measure sasa", (p) => p.type === "measure_sasa" && !p.expr);
  parses("measure sasa chain A", (p) => p.type === "measure_sasa" && p.expr === "chain A");
  parses("measure rmsd A B", (p) => p.type === "measure_rmsd" && p.objA === "A" && p.objB === "B");
  parses("measure dist resi 1, resi 2", (p) => p.type === "measure_dist" && p.exprA === "resi 1");
  parses("dist d1, resi 1, resi 2", (p) => p.type === "measure_dist" && p.name === "d1");
  parses("distance", (p) => p.type === "measure_dist" && !p.exprA);
  parses("align", (p) => p.type === "align" && !p.mobile);
  parses("fit model, native", (p) => p.type === "align" && p.mobile === "model" && p.target === "native");
  parses("rms a, b", (p) => p.type === "rms" && p.objA === "a");
  parses("rms_cur", (p) => p.type === "rms_cur");
  parses("center", (p) => p.type === "center" && !p.expr);
  parses("orient chain A", (p) => p.type === "orient" && p.expr === "chain A");
  parses("zoom 5FJV", (p) => p.type === "zoom" && p.expr === "5FJV");
  parses("util.cbc", (p) => p.type === "color" && p.colorMethod === "chain");
  parses("cnc", (p) => p.type === "color" && p.colorMethod === "element");
}

// ---------------------------------------------------------------------------
// 2. Invalid / hostile arguments must throw (never crash or silently succeed)
// ---------------------------------------------------------------------------
function testInvalidCommands(): void {
  for (const bad of [
    "",
    "   ",
    "frobnicate",
    "load",
    "fetch",
    "turn",
    "turn w, 10",
    "turn x, abc",
    "move y",
    "clip",
    "clip wide, 3",
    "clip near, NaN",
    "set_view",
    "set_view [1,2,3]",
    "set_view [1,2,3,4,5,6,7,x]",
    "set_color nocomma",
    "set_color c, [1, 2]",
    "alias x",
    "run",
    "source",
    "pymol_run",
    "contactmap 1",
    "contactmap 99",
    "contactmap abc",
    "remove",
    "select",
    "select p,",
    "create",
    "create onlyname",
    "extract ,chain A",
    "show",
    "show blobs",
    "color",
    "color notacolour, chain A",
    "enable",
    "delete",
    "label chain A, weight",
    "preset",
    "preset neon",
    "load_session",
    "bg_color",
    "measure",
    "measure volume",
    "measure rmsd onlyone",
    "dist a b c",
    "align a, b, c",
    "rms a",
    "mol fly",
    "@",
  ]) {
    rejects(bad, `invalid '${bad}'`);
  }
}

// ---------------------------------------------------------------------------
// 3. color / colour scoping (object-scoped chain coloring)
// ---------------------------------------------------------------------------
const OBJS = [
  { sessionId: "s1", name: "5FJV" },
  { sessionId: "s2", name: "2I0F" },
  { sessionId: "s3", name: "5FJV_chain_A" },
];

function colorTarget(line: string, active = "s2") {
  const p = parseCommand(line);
  if (p.type !== "color") throw new Error(`not a color command: ${line}`);
  const r = resolveObjectPrefixExpr(p.expr, OBJS, active);
  return { p, r, chain: extractSingleChainTarget(r.innerExpr) };
}

function testColorScoping(): void {
  const forms: Array<[string, string, string | null, string]> = [
    ["color green, 5FJV chain A", "s1", "A", "obj chain"],
    ["colour green, 5FJV and chain A", "s1", "A", "obj and chain"],
    ["color green, 5FJV/A", "s1", "A", "obj/chain"],
    ["color green, /5FJV//A", "s1", "A", "/obj//chain"],
    ["colour green, 5fjv Chain a", "s1", "a", "case-insensitive"],
    ["COLOUR Green, 5FJV CHAIN A", "s1", "A", "upper-case"],
    ["color green, chain A", "s2", "A", "active object default"],
    ["color green 5FJV chain A", "s1", "A", "no comma"],
    ["color green, (5FJV and chain A)", "s1", "A", "parenthesised"],
  ];
  for (const [line, sid, chain, label] of forms) {
    try {
      const { p, r, chain: ch } = colorTarget(line);
      check(p.type === "color" && p.colorMethod === "solid", `${label}: solid color`);
      check(p.type === "color" && p.solidColor === resolvePymolColor("green"), `${label}: green hex`);
      check(r.targetSid === sid, `${label}: target ${r.targetSid} != ${sid}`);
      check(ch === chain, `${label}: chain ${ch} != ${chain}`);
      if (sid !== "s2") check(r.objName === OBJS.find((o) => o.sessionId === sid)!.name, `${label}: objName`);
      else check(r.objName === undefined, `${label}: active default has no objName`);
    } catch (err) {
      check(false, `${label}: threw ${(err as Error).message}`);
    }
  }

  // Bare forms without a color name still target one chain (auto highlight color -> copy object)
  const bare: Array<[string, string, string]> = [
    ["colour chain A", "s2", "A"],
    ["color chain A", "s2", "A"],
    ["COLOUR Chain b", "s2", "b"],
    ["colour 5FJV chain A", "s1", "A"],
    ["color 5fjv Chain a", "s1", "a"],
    ["color 5FJV/A", "s1", "A"],
  ];
  for (const [line, sid, chain] of bare) {
    try {
      const { p, r, chain: ch } = colorTarget(line);
      check(p.type === "color" && p.autoChainHighlight === true, `${line}: auto chain highlight`);
      check(r.targetSid === sid && ch === chain, `${line}: -> ${r.targetSid}/${ch}, expected ${sid}/${chain}`);
    } catch (err) {
      check(false, `${line}: threw ${(err as Error).message}`);
    }
  }
  const scheme = parseCommand("color chain");
  check(scheme.type === "color" && scheme.colorMethod === "chain" && !scheme.autoChainHighlight, "bare 'color chain' is the scheme");

  // Longest object-name wins and copy objects are addressable directly
  const copy = colorTarget("color red, 5FJV_chain_A");
  check(copy.r.targetSid === "s3" && copy.r.innerExpr === "all", "copy object addressable by name");

  // Schemes stay schemes on scoped targets
  const sch = colorTarget("color bfactor, 5FJV chain B");
  check(sch.p.type === "color" && sch.p.colorMethod === "bfactor", "scheme on scoped chain");
  check(sch.r.targetSid === "s1" && sch.chain === "B", "scheme scoped to 5FJV chain B");

  // Plain expressions are not hijacked as object names
  const plain = resolveObjectPrefixExpr("resi 10-20", OBJS, "s2");
  check(plain.targetSid === "s2" && plain.innerExpr === "resi 10-20", "plain expr keeps active target");
  const notAnd = resolveObjectPrefixExpr("chain A and resi 5", OBJS, "s1");
  check(notAnd.targetSid === "s1" && notAnd.innerExpr === "chain A and resi 5", "chain-and expr untouched");
  const unknownObj = resolveObjectPrefixExpr("9XYZ chain A", OBJS, "s1");
  check(unknownObj.targetSid === "s1" && unknownObj.innerExpr === "9XYZ chain A", "unknown object not hijacked");

  // Multi-chain or residue-level expressions are not single-chain targets
  check(extractSingleChainTarget("chain A and resi 1-5") === null, "chain+resi is not single chain");
  check(extractSingleChainTarget("chain A or chain B") === null, "two chains is not single chain");
  check(extractSingleChainTarget("//C") === "C", "//C single chain");

  // Chain-copy naming + render-time occlusion
  check(chainCopyName("5FJV", "A") === "5FJV_chain_A", "chainCopyName");
  const objs = [
    { visible: true },
    { visible: true, derivedFrom: { parentSid: "s1", chain: "A" } },
    { visible: false, derivedFrom: { parentSid: "s1", chain: "B" } },
    { visible: true, derivedFrom: { parentSid: "s2", chain: "C" } },
    { visible: true, derivedFrom: { parentSid: "s1", chain: "A" } },
  ];
  check(JSON.stringify(occludedChainsFor("s1", objs)) === '["A"]', "only visible copies occlude (dedup)");
  check(occludedChainsFor("s1", [objs[0], objs[2]]).length === 0, "hidden copy never occludes");
  check(occludedChainsFor("s9", objs).length === 0, "unrelated parent not occluded");
}

// ---------------------------------------------------------------------------
// 4. Selection parsing edge cases
// ---------------------------------------------------------------------------
function testSelections(): void {
  const ok = (e: string) => {
    try {
      parseSelectionExpr(e, { namedSelections: {} });
      check(true, e);
    } catch (err) {
      check(false, `selection '${e}' threw ${(err as Error).message}`);
    }
  };
  const bad = (e: string) => {
    checks += 1;
    try {
      parseSelectionExpr(e, { namedSelections: {} });
      failures.push(`selection '${e}' should be rejected`);
    } catch {
      // expected
    }
  };
  for (const e of [
    "all",
    "chain A",
    "Chain a",
    "chain A+B",
    "resi 10-20",
    "resi 10",
    "resn ALA",
    "name CA",
    "chain A and resi 1-5",
    "not chain A",
    "(chain A or chain B) and not resi 1",
    "protein",
    "hetatm",
    "water",
  ]) {
    ok(e);
  }
  for (const e of ["chain", "resi", "resi abc", "(chain A", "chain A and", "zzz_unknown_kw 5"]) {
    bad(e);
  }
}

// ---------------------------------------------------------------------------
// 5. Autocomplete
// ---------------------------------------------------------------------------
function testAutocomplete(): void {
  const ctx = { objectNames: ["5FJV", "5FJV_chain_A", "2I0F"], selectionNames: ["pocket"], aliasNames: [] };
  const r1 = completeConsoleInput("col", 3, ctx);
  check(r1.nextInput.startsWith("colo"), `col -> ${r1.nextInput}`);
  const r2 = completeConsoleInput("color green, 5FJ", 16, ctx);
  check(r2.matches.includes("5FJV") && r2.matches.includes("5FJV_chain_A"), "object name completion");
  const r3 = completeConsoleInput("", 0, ctx);
  check(typeof r3.nextInput === "string", "empty input completion does not crash");
  const r4 = completeConsoleInput("zzzz", 4, ctx);
  check(r4.matches.length === 0 && r4.nextInput === "zzzz", "no-match leaves input untouched");
  const r5 = completeConsoleInput("color tv_", 9, ctx);
  check(r5.matches.length >= 2, "multi-match color names");
  // Every advertised command must parse or demand arguments (never 'Unknown command')
  for (const name of CONSOLE_COMMAND_NAMES) {
    try {
      parseCommand(name);
    } catch (err) {
      check(!/Unknown command/.test((err as Error).message), `autocomplete name '${name}' is not a command`);
    }
  }
  check(COMMAND_HELP_LINES.length > 5, "help lines exist");
  check(Object.keys(COMMAND_TOPIC_HELP).length > 10, "topic help exists");
  check(Boolean(COMMAND_TOPIC_HELP.color), "help color topic exists");
  check(
    JSON.stringify(splitCommandStatements("color red; zoom; echo 'a;b'")) ===
      JSON.stringify(["color red", "zoom", "echo 'a;b'"]),
    `splitCommandStatements -> ${JSON.stringify(splitCommandStatements("color red; zoom; echo 'a;b'"))}`
  );
}

// ---------------------------------------------------------------------------
// 6. Camera math edge cases
// ---------------------------------------------------------------------------
function finite(arr: ArrayLike<number>): boolean {
  for (let i = 0; i < arr.length; i += 1) if (!Number.isFinite(arr[i])) return false;
  return true;
}

function testCameraMath(): void {
  const single = [{ x: 1, y: 2, z: 3 }];
  check(JSON.stringify(computeGeometricCenter([])) === "[0,0,0]", "empty center");
  check(JSON.stringify(computeGeometricCenter(single)) === "[1,2,3]", "single-atom center");
  check(JSON.stringify(computeOrientQuaternion(single)) === "[0,0,0,1]", "single-atom orient is identity");
  check(JSON.stringify(computeOrientQuaternion([])) === "[0,0,0,1]", "empty orient is identity");
  const collinear = Array.from({ length: 10 }, (_, i) => ({ x: i, y: 2 * i, z: -i }));
  const qCol = computeOrientQuaternion(collinear);
  check(finite(qCol) && Math.abs(Math.hypot(...qCol) - 1) < 1e-6, `collinear orient finite unit: ${qCol}`);
  const coincident = Array.from({ length: 5 }, () => ({ x: 4, y: 4, z: 4 }));
  check(finite(computeOrientQuaternion(coincident)), "coincident atoms orient finite");
  const planar = [
    { x: 0, y: 0, z: 0 },
    { x: 10, y: 0, z: 0 },
    { x: 0, y: 3, z: 0 },
    { x: 10, y: 3, z: 0 },
  ];
  check(finite(computeOrientQuaternion(planar)), "planar orient finite");

  const emptyFit = computeCameraFitView([], [0, 0, 0, 1]);
  check(finite(emptyFit.view) && emptyFit.maxSpan === 50, "empty fit view");
  const oneFit = computeCameraFitView(single, [0, 0, 0, 1]);
  check(finite(oneFit.view) && oneFit.maxSpan >= 5, "single-atom fit view finite");
  const colFit = computeCameraFitView(collinear, qCol);
  check(finite(colFit.view), "collinear fit finite");
  const zeroQuatFit = computeCameraFitView(planar, [0, 0, 0, 0]);
  check(finite(zeroQuatFit.view), "zero quaternion normalized safely");

  const nq = normalizeQuat([0, 0, 0, 0]);
  check(finite(nq), "normalize zero quaternion finite");
  const s0 = slerpQuaternion([0, 0, 0, 1], [0, 1, 0, 0], 0);
  const s1 = slerpQuaternion([0, 0, 0, 1], [0, 1, 0, 0], 1);
  check(Math.abs(s0[3] - 1) < 1e-6 && Math.abs(Math.abs(s1[1]) - 1) < 1e-6, "slerp endpoints");
  const sOpp = slerpQuaternion([0, 0, 0, 1], [0, 0, 0, -1], 0.5);
  check(finite(sOpp), "slerp antipodal finite");
  const a: View8 = [0, 0, 0, -50, 0, 0, 0, 1];
  const b: View8 = [10, 0, 0, -80, 0, 1, 0, 0];
  check(JSON.stringify(interpolateView(a, b, 0)) === JSON.stringify(a), "interpolate t=0");
  const mid = interpolateView(a, b, 0.5);
  check(finite(mid) && Math.abs(mid[0] - 5) < 1e-6, "interpolate t=0.5");
}

// ---------------------------------------------------------------------------
// 7. Non-destructive coloring + 50-step undo/redo endurance with sync diffs
// ---------------------------------------------------------------------------
let idSeq = 0;
const nextId = () => `t${(idSeq += 1)}`;

function makeSession(sid: string, name: string, chains: string[], atomsPerChain = 8): EditorSessionSummary {
  return {
    session_id: sid,
    name,
    editable: true,
    edited: false,
    source_path: "",
    data: `DATA:${name}:${chains.join("")}`,
    format: "pdb",
    chains: chains.map((c) => ({
      name: c,
      residues: [
        { seq: 1, icode: "", resn: "ALA", code: "A", het: false, water: false },
        { seq: 2, icode: "", resn: "GLY", code: "G", het: false, water: false },
      ],
    })),
    counts: { atoms: chains.length * atomsPerChain, residues: chains.length * 2, waters: 0, ligands: 0, hydrogens: 0 },
    can_undo: false,
    can_redo: false,
    history: [],
    warnings: [],
  };
}

function makeObject(sess: EditorSessionSummary, color = "#26e626"): WorkbenchObject {
  const layer: WorkbenchRepLayer = {
    id: nextId(),
    selection: "all",
    method: "cartoon",
    colorMethod: "chain",
    solidColor: color,
    opacity: 1,
    visible: true,
  };
  return { session: sess, baseColor: color, paletteIndex: 0, visible: true, labelMode: "none", layers: [layer], version: 1 };
}

function snapOf(objects: WorkbenchObject[], active: string): WorkbenchSnapshot {
  return {
    objects,
    activeSessionId: active,
    selections: {},
    measurements: [],
    bgColor: "#0e0b0a",
    outlineMode: false,
    activePreset: "pymol",
    colorCounter: objects.length,
    cameraView: [0, 0, 0, -50, 0, 0, 0, 1],
  };
}

function stateKey(s: WorkbenchSnapshot): string {
  return JSON.stringify(
    s.objects.map((o) => ({
      sid: o.session.session_id,
      name: o.session.name,
      data: o.session.data,
      atoms: o.session.counts.atoms,
      vis: o.visible,
      base: o.baseColor,
      layers: o.layers.map((l) => [l.selection, l.method, l.colorMethod, l.solidColor, l.visible]),
      d: o.derivedFrom || null,
    }))
  ) + `|${s.activeSessionId}|${s.activePreset}`;
}

function testUndoRedoEndurance(): void {
  // Non-destructive color never changes session data/atoms
  const parent = makeObject(makeSession("p1", "5FJV", ["A", "B", "C", "D", "E"]));
  const colored = applyNonDestructiveColor(parent, "solid", "#00ff00", "chain A", nextId);
  check(colored.session === parent.session, "layer coloring keeps the same session object");
  check(colored.session.counts.atoms === 40, "layer coloring keeps 40 atoms");
  check(parent.layers.length === 1, "applyNonDestructiveColor does not mutate input");

  let cur = snapOf([parent], "p1");
  const initialKey = stateKey(cur);
  let stacks: WorkbenchHistoryStacks = createEmptyHistory();
  const keys: string[] = [initialKey];
  let copyCount = 0;
  const colors = ["#00ff00", "#ff0000", "#0000ff", "#ffff00", "#ff00ff"];

  const apply = (label: string, mutate: (objs: WorkbenchObject[]) => WorkbenchObject[], active?: string) => {
    stacks = pushHistory(stacks, label, cur);
    cur = { ...cur, objects: mutate(cur.objects.map((o) => ({ ...o, layers: o.layers.map((l) => ({ ...l })) }))) };
    if (active) cur = { ...cur, activeSessionId: active };
    keys.push(stateKey(cur));
  };

  for (let i = 0; i < 35; i += 1) {
    const chain = "ABCDE"[i % 5];
    const color = colors[i % colors.length];
    switch (i % 7) {
      case 0: {
        // colour <c>, 5FJV chain X -> create-or-update copy object
        const name = chainCopyName("5FJV", chain);
        apply(`color ${name}`, (objs) => {
          const existing = objs.find((o) => o.session.name === name);
          if (existing) {
            return objs.map((o) =>
              o === existing ? { ...applyNonDestructiveColor(o, "solid", color, "all", nextId), visible: true } : o
            );
          }
          copyCount += 1;
          const sess = makeSession(`c${copyCount}`, name, [chain]);
          return [...objs, { ...makeObject(sess, color), derivedFrom: { parentSid: "p1", parentName: "5FJV", chain } }];
        });
        break;
      }
      case 1:
        apply("chain layer color", (objs) =>
          objs.map((o) => (o.session.session_id === "p1" ? applyNonDestructiveColor(o, "solid", color, `chain ${chain}`, nextId) : o))
        );
        break;
      case 2:
        apply("toggle copy visibility", (objs) =>
          objs.map((o) => (o.derivedFrom ? { ...o, visible: !o.visible } : o))
        );
        break;
      case 3: {
        apply("create", (objs) => {
          copyCount += 1;
          return [...objs, makeObject(makeSession(`k${copyCount}`, `crop_${copyCount}`, [chain]))];
        });
        break;
      }
      case 4:
        apply("delete last non-parent", (objs) => {
          const idx = objs.map((o) => o.session.session_id !== "p1").lastIndexOf(true);
          return idx >= 0 ? objs.filter((_, j) => j !== idx) : objs;
        });
        break;
      case 5:
        apply(`extract ${chain}`, (objs) => {
          copyCount += 1;
          const p = objs.find((o) => o.session.session_id === "p1")!;
          const remaining = p.session.chains.filter((c) => c.name !== chain).map((c) => c.name);
          const src = { ...p, session: makeSession("p1", "5FJV", remaining.length ? remaining : ["A"]), version: p.version + 1 };
          return [
            ...objs.map((o) => (o.session.session_id === "p1" ? src : o)),
            makeObject(makeSession(`x${copyCount}`, `ex_${copyCount}`, [chain])),
          ];
        });
        break;
      default:
        apply("preset", (objs) => objs.map((o) => ({ ...o, layers: o.layers.map((l) => ({ ...l, method: l.method === "cartoon" ? "stick" : "cartoon" })) })));
        cur = { ...cur, activePreset: cur.activePreset === "pymol" ? "licorice" : "pymol" };
        keys[keys.length - 1] = stateKey(cur);
    }
  }
  check(stacks.undoStack.length === 35, `35 undo entries (got ${stacks.undoStack.length})`);

  // Undo all the way back, verifying every intermediate state and the backend sync diff
  for (let step = 35; step >= 1; step -= 1) {
    const before = cur;
    const res = popUndo(stacks, cur);
    if (!res) {
      check(false, `undo ${step} returned null`);
      return;
    }
    stacks = res.stacks;
    cur = res.restored;
    check(stateKey(cur) === keys[step - 1], `undo to step ${step - 1} state mismatch`);
    const diff = diffSessionsForBackendSync(before.objects, cur.objects);
    const sessionKey = (snap: WorkbenchSnapshot) =>
      JSON.stringify(snap.objects.map((o) => [o.session.session_id, o.session.name, o.session.data]));
    const sessionsChanged = sessionKey(before) !== sessionKey(cur);
    check(sessionsChanged === (diff !== null), `undo ${step}: sync diff presence must match session change`);
    if (sessionsChanged) {
      check(diff !== null, `undo ${step}: backend sync required but diff null`);
      if (diff) {
        check(
          JSON.stringify(diff.map((d) => d.session_id)) === JSON.stringify(cur.objects.map((o) => o.session.session_id)),
          `undo ${step}: sync payload must list exactly the restored sessions`
        );
      }
    }
  }
  check(stateKey(cur) === initialKey, "full undo returns to initial state");
  check(cur.objects.length === 1 && !cur.objects.some((o) => o.derivedFrom), "no orphaned copies after full undo");
  check(popUndo(stacks, cur) === null, "undo past start is a no-op");

  for (let step = 1; step <= 35; step += 1) {
    const res = popRedo(stacks, cur);
    if (!res) {
      check(false, `redo ${step} returned null`);
      return;
    }
    stacks = res.stacks;
    cur = res.restored;
    check(stateKey(cur) === keys[step], `redo to step ${step} state mismatch`);
  }
  check(popRedo(stacks, cur) === null, "redo past end is a no-op");

  // 50-entry cap
  let capped = createEmptyHistory();
  let s = snapOf([parent], "p1");
  for (let i = 0; i < 70; i += 1) {
    capped = pushHistory(capped, `op${i}`, s);
    s = { ...s, colorCounter: i + 1 };
  }
  check(capped.undoStack.length === MAX_WORKBENCH_HISTORY, "undo stack capped at 50");
  check(capped.undoStack[0].label === "op20", "oldest entries dropped first");
  check(capped.undoStack[0].snapshot.colorCounter === 20, "cap keeps the newest 50 snapshots");

  // Snapshots are deep copies (later mutation must not leak into history)
  const mutable = snapOf([makeObject(makeSession("m1", "M", ["A"]))], "m1");
  const h = pushHistory(createEmptyHistory(), "m", mutable);
  mutable.objects[0].layers[0].solidColor = "#123456";
  check(h.undoStack[0].snapshot.objects[0].layers[0].solidColor !== "#123456", "history snapshot is deep-cloned");
  const withLink = snapOf([{ ...makeObject(makeSession("m2", "M_chain_A", ["A"])), derivedFrom: { parentSid: "m1", parentName: "M", chain: "A" } }], "m2");
  const h2 = pushHistory(createEmptyHistory(), "link", withLink);
  check(h2.undoStack[0].snapshot.objects[0].derivedFrom?.chain === "A", "derivedFrom survives history");

  // Undo of a coordinate edit must hand the viewer a never-seen version (regression: align bumped
  // v -> v+1 and undo restored v then bumped to v+1 again, so stale aligned atoms stayed on screen).
  const before = { ...makeObject(makeSession("u1", "U", ["A"])), version: 4 };
  const afterAlign = { ...before, session: { ...before.session, data: "ALIGNED" }, version: 5 };
  const [undone] = bumpRestoredVersions([before], [afterAlign]);
  check(undone.version === 6 && undone.version !== afterAlign.version, `undo version ${undone.version} must be new`);
  const [redone] = bumpRestoredVersions([afterAlign], [undone]);
  check(redone.version === 7, `redo version ${redone.version} must be new`);
  const [same] = bumpRestoredVersions([before], [before]);
  check(same.version === 4, "unchanged data keeps its version (no needless reload)");

  // No backend call needed for style-only changes
  check(diffSessionsForBackendSync([parent], [colored]) === null, "style-only change needs no backend sync");
}

// ---------------------------------------------------------------------------
// 8. SEQ "Chains" mode, alter / match_chains parsing, session sequence_mode
// ---------------------------------------------------------------------------
function testChainsMode(): void {
  // alter parsing (PyMOL syntax, quotes, temp multi-character IDs)
  parses("alter sele, chain='Bnew'", (p) => p.type === "alter" && p.expr === "sele" && p.value === "Bnew");
  parses('alter chain A, chain="Z"', (p) => p.type === "alter" && p.expr === "chain A" && p.value === "Z");
  parses("ALTER 5FJV and resi 1-20 , chain = N", (p) => p.type === "alter" && p.expr === "5FJV and resi 1-20" && p.value === "N");
  parses("alter (chain A or chain B), chain='Q1'", (p) => p.type === "alter" && p.expr === "(chain A or chain B)" && p.value === "Q1");
  for (const bad of ["alter", "alter sele", "alter sele, resn='ALA'", "alter sele, chain='TOOLONG'", "alter sele, chain=''", "alter sele, chain='a b'"]) {
    rejects(bad, `invalid alter '${bad}'`);
  }
  parses("match_chains", (p) => p.type === "match_chains" && !p.mobile);
  parses("match_chains model, native", (p) => p.type === "match_chains" && p.mobile === "model" && p.target === "native");
  parses("fix_chains m n", (p) => p.type === "match_chains" && p.mobile === "m" && p.target === "n");
  rejects("remap_chains a, b, c");
  check(CONSOLE_COMMAND_NAMES.includes("alter") && CONSOLE_COMMAND_NAMES.includes("match_chains"), "autocomplete knows alter/match_chains");
  check(Boolean(COMMAND_TOPIC_HELP.alter) && Boolean(COMMAND_TOPIC_HELP.match_chains), "help topics for alter/match_chains");

  // Chain-token selection: click, Ctrl/Cmd toggle, Shift range (display order), Ctrl+Shift additive range
  const order = ["A", "B", "C", "D", "E"];
  let st = nextChainSelection([], "B", order, {}, null);
  check(JSON.stringify(st.selection) === '["B"]' && st.anchor === "B", "plain click selects one chain");
  st = nextChainSelection(st.selection, "D", order, { ctrl: true }, st.anchor);
  check(JSON.stringify(st.selection) === '["B","D"]', `ctrl adds: ${st.selection}`);
  st = nextChainSelection(st.selection, "B", order, { ctrl: true }, st.anchor);
  check(JSON.stringify(st.selection) === '["D"]', `ctrl toggles off: ${st.selection}`);
  st = nextChainSelection(["A"], "D", order, { shift: true }, "A");
  check(JSON.stringify(st.selection) === '["A","B","C","D"]' && st.anchor === "A", `shift range: ${st.selection}`);
  st = nextChainSelection(["E"], "B", order, { shift: true, ctrl: true }, "C");
  check(JSON.stringify(st.selection) === '["B","C","E"]', `ctrl+shift additive range: ${st.selection}`);
  st = nextChainSelection(["A"], "C", order, { shift: true }, null);
  check(JSON.stringify(st.selection) === '["C"]', "shift without anchor = plain click");

  const chains = [
    { name: "A", residues: [{ seq: 1, icode: "", resn: "ALA", code: "A", het: false, water: false }, { seq: 2, icode: "", resn: "GLY", code: "G", het: false, water: false }] },
    { name: "B", residues: [{ seq: 1, icode: "", resn: "SER", code: "S", het: false, water: false }, { seq: 100, icode: "A", resn: "LYS", code: "K", het: false, water: false }] },
    { name: "C", residues: [] },
  ];
  const keys = chainResidueKeys(chains, ["B"]);
  check(keys.length === 2 && keys.every((k) => k.chain === "B") && keys[1].icode === "A", "chain keys incl. insertion code");
  check(JSON.stringify(fullySelectedChains(chains, keys)) === '["B"]', "fully selected chain detected");
  check(fullySelectedChains(chains, keys.slice(0, 1)).length === 0, "partial chain is not a chain token selection");
  check(fullySelectedChains(chains, []).length === 0, "empty chains never count as selected");

  // Session persistence: missing/old/garbage values fall back to residues
  check(normalizeSequenceMode(undefined) === "residues", "old sessions default to residues");
  check(normalizeSequenceMode("chains") === "chains" && normalizeSequenceMode("CHAINS") === "chains", "chains persisted");
  check(normalizeSequenceMode("letters") === "residues" && normalizeSequenceMode(42) === "residues", "garbage -> residues");

  // Copy-chain object naming never collides
  check(freeObjectName("5FJV_chain_A", ["5FJV"]) === "5FJV_chain_A", "free name kept");
  check(freeObjectName("5FJV_chain_A", ["5fjv_chain_a", "5FJV_chain_A_2"]) === "5FJV_chain_A_3", "collision -> next suffix");
}

function testMultiLinePasteAndChainRms(): void {
  // Multi-line console script splitting: skips blanks & # comment lines, keeps #hex colors & quote-aware ;
  const pasted = [
    "# Setup scene",
    "",
    "  color #FF5500, 2F0A_model and chain A ; show cartoon, 2F0A_model",
    'select lbl, "a;b" # trailing text stays with statement',
    "# another comment",
    "rms 2F0A_model/A, 2F0A_native/A",
    "rms_chains 2F0A_model, 2F0A_native",
    "per_chain_rms 2F0A_model, 2F0A_native, tm",
  ].join("\r\n");
  const stmts = splitConsoleScriptLines(pasted);
  check(
    stmts.length === 6 &&
      stmts[0] === "color #FF5500, 2F0A_model and chain A" &&
      stmts[1] === "show cartoon, 2F0A_model" &&
      stmts[2] === 'select lbl, "a;b" # trailing text stays with statement' &&
      stmts[3] === "rms 2F0A_model/A, 2F0A_native/A" &&
      stmts[4] === "rms_chains 2F0A_model, 2F0A_native" &&
      stmts[5] === "per_chain_rms 2F0A_model, 2F0A_native, tm",
    `splitConsoleScriptLines failed: ${JSON.stringify(stmts)}`
  );

  // Parsing rms_chains / per_chain_rms / match_chains objective / chain-scoped rms
  parses("rms_chains", (p) => p.type === "rms_chains" && !p.mobile && !p.objective);
  parses("rms_chains tm", (p) => p.type === "rms_chains" && !p.mobile && p.objective === "tm");
  parses(
    "rms_chains 2F0A_model, 2F0A_native",
    (p) => p.type === "rms_chains" && p.mobile === "2F0A_model" && p.target === "2F0A_native"
  );
  parses(
    "per_chain_rms 2F0A_model, 2F0A_native, rmsd",
    (p) => p.type === "rms_chains" && p.mobile === "2F0A_model" && p.objective === "rmsd"
  );
  parses(
    "match_chains 2F0A_model, 2F0A_native, rmsd",
    (p) => p.type === "match_chains" && p.mobile === "2F0A_model" && p.objective === "rmsd"
  );
  parses(
    "match_chains tm",
    (p) => p.type === "match_chains" && !p.mobile && p.objective === "tm"
  );
  parses(
    "rms 2F0A_model/A, 2F0A_native/A",
    (p) => p.type === "rms" && p.objA === "2F0A_model/A" && p.objB === "2F0A_native/A"
  );
  parses(
    "rms_cur 2F0A_model chain B, 2F0A_native chain D",
    (p) => p.type === "rms_cur" && p.objA === "2F0A_model chain B" && p.objB === "2F0A_native chain D"
  );
  rejects("rms_chains foo");

  // resolveObjectChainRef across whole objects & chain-scoped syntax
  const objs = [
    { sessionId: "s1", name: "2F0A_model" },
    { sessionId: "s2", name: "2F0A_native" },
  ];
  const r0 = resolveObjectChainRef("2F0A_model", objs);
  check(r0?.sessionId === "s1" && !r0.chain, "whole object ref");
  const r1 = resolveObjectChainRef("2F0A_model/A", objs);
  check(r1?.sessionId === "s1" && r1.chain === "A", "slash chain ref");
  const r2 = resolveObjectChainRef("/2F0A_model//C", objs);
  check(r2?.sessionId === "s1" && r2.chain === "C", "triple-slash chain ref");
  const r3 = resolveObjectChainRef("2F0A_model and chain B", objs);
  check(r3?.sessionId === "s1" && r3.chain === "B", "and-chain ref");
  const r4 = resolveObjectChainRef("2F0A_native chain D", objs);
  check(r4?.sessionId === "s2" && r4.chain === "D", "space-chain ref");
  check(resolveObjectChainRef("unknown_obj/A", objs) === null, "unknown object returns null");
  let threwSub = false;
  try {
    resolveObjectChainRef("2F0A_model and resi 10", objs);
  } catch {
    threwSub = true;
  }
  check(threwSub, "non-chain residue selection rejects in resolveObjectChainRef");

  check(CONSOLE_COMMAND_NAMES.includes("rms_chains"), "autocomplete includes rms_chains");
  check(CONSOLE_COMMAND_NAMES.includes("per_chain_rms"), "autocomplete includes per_chain_rms");
  check(Boolean(COMMAND_TOPIC_HELP.rms_chains), "help topic includes rms_chains");
}

function testPairMetricsAndPasteStorm(): void {
  // Both TM and RMSD are always summarised together.
  const sup = {
    pdb_id: "2F0A",
    category: "Homo4Mers",
    complex_tm: 0.8123,
    complex_rmsd: 3.214,
    complex_pruned_rmsd: 1.1,
    chains: [
      { model_chain: "A", native_chain: "B", tm_score: 0.9, rmsd: 1.0 },
      { model_chain: "B", native_chain: "A", tm_score: 0.7, rmsd: 3.0 },
    ],
    rmsd_chains: [
      { model_chain: "A", native_chain: "A", rmsd: 2.0, pruned_rmsd: 1.0 },
      { model_chain: "B", native_chain: "B", rmsd: 4.0, pruned_rmsd: 2.0 },
    ],
  };
  const m = summarizePairMetrics(sup);
  check(m.complexTm === 0.8123 && m.complexRmsd === 3.214, "pair metrics keep complex TM + RMSD");
  check(Math.abs((m.perChainTmMean ?? 0) - 0.8) < 1e-9, "per-chain TM mean");
  check(Math.abs((m.perChainRmsdMean ?? 0) - 3.0) < 1e-9, "per-chain RMSD mean prefers RMSD-optimal chains");
  check(Math.abs((m.perChainPrunedMean ?? 0) - 1.5) < 1e-9, "per-chain pruned mean");
  const log = formatPairLoadLog(m, "tm", "complex", true);
  check(/TM 0\.812/.test(log) && /RMSD 3\.21 Å/.test(log), `load log shows TM and RMSD: ${log}`);
  check(/pruned 1\.10 Å/.test(log) && /per-chain RMSD 3\.00 Å/.test(log), "load log has pruned + per-chain RMSD");
  check(/maps differ/.test(log), "load log flags diverging maps");
  check(/RMSD \(Kabsch\)/.test(formatPairLoadLog(m, "rmsd", "complex", false)), "load log names RMSD frame");
  const empty = summarizePairMetrics({ chains: [], complex_tm: null, complex_rmsd: Number.NaN });
  check(empty.complexTm === null && empty.complexRmsd === null && empty.perChainRmsdMean === null, "missing metrics -> null");
  check(/TM — • RMSD —/.test(formatPairLoadLog(empty, "tm", "complex", false)), "missing metrics render as dashes");
  check(EMPTY_SUPERPOSE_STATE.active === false && EMPTY_SUPERPOSE_STATE.metrics === null, "empty superpose state");

  // Oversized hostile paste: 64 lines, invalid commands mixed in; parse must never throw out of the splitter.
  const lines: string[] = [];
  for (let i = 0; i < 64; i++) {
    if (i % 8 === 0) lines.push(`# comment ${i}`);
    else if (i % 8 === 1) lines.push("");
    else if (i % 8 === 2) lines.push(`bogus_cmd_${i} ;;; ???`);
    else if (i % 8 === 3) lines.push(`color #ff00${(i % 10).toString()}0, chain A; show sticks, resi ${i}`);
    else if (i % 8 === 4) lines.push(`alter chain A, chain='TOOLONG'`);
    else if (i % 8 === 5) lines.push(`select s${i}, resi ${i}-${i + 5}`);
    else if (i % 8 === 6) lines.push(`rms_chains m${i}, n${i}`);
    else lines.push("../../etc/passwd");
  }
  const stmts = splitConsoleScriptLines(lines.join(String.fromCharCode(13, 10)));
  check(stmts.length === 8 * 8, `paste storm statements = ${stmts.length}`);
  check(!stmts.some((x) => x.startsWith("#") || x === ""), "comments/blank lines skipped");
  check(stmts.includes("color #ff0030, chain A"), "#hex color kept intact by the splitter");
  let ok = 0;
  let rejected = 0;
  for (const st of stmts) {
    try {
      parseCommand(st);
      ok++;
    } catch {
      rejected++;
    }
  }
  check(ok + rejected === stmts.length && rejected >= 24, `paste storm: ${ok} parsed, ${rejected} rejected cleanly`);
}

function testRcsbStructureFormats(): void {
  for (const name of [
    "4hhb.pdb",
    "4HHB.PDB1",
    "4hhb.pdb9",
    "4hhb.pdb12",
    "4hhb.ent",
    "4hhb-assembly1.cif",
    "4hhb.mmcif",
    "4hhb.bcif",
    "4hhb.xml",
    "4hhb.pdb.gz",
    "4hhb.ENT.GZ",
    "4hhb.PDB1.GZ",
    "4hhb-assembly1.cif.gz",
    "4hhb.mmcif.gz",
    "4hhb.BCIF.gz",
    "4hhb.xml.gz",
  ]) {
    check(isSupportedAnalysisFilename(name), `analysis supports ${name}`);
    check(isSupportedWorkbenchFilename(name), `workbench supports ${name}`);
  }
  for (const nonCoord of ["1abc.fasta", "1abc.fasta.gz", "1abc.pdf", "1abc.mtz", "notes.txt"]) {
    check(!isSupportedAnalysisFilename(nonCoord), `analysis rejects ${nonCoord}`);
    check(!isSupportedWorkbenchFilename(nonCoord), `workbench rejects ${nonCoord}`);
  }
  check(isSupportedWorkbenchFilename("lig.sdf.gz") && isSupportedWorkbenchFilename("work.eumbra"), "workbench extra formats");
  check(stripStructureSuffix("C:/data/1abc-assembly1.CIF.gz") === "1abc-assembly1", "stripStructureSuffix assembly gz");
  check(stripStructureSuffix("4HHB.pdb1.gz") === "4HHB", "stripStructureSuffix pdb1.gz");

  for (const ext of [".pdb1", ".pdb9", ".cif", ".mmcif", ".bcif", ".xml", ".pdb1.gz", ".bcif.gz", ".xml.gz", ".gz"]) {
    check(ANALYSIS_ACCEPT_ATTR.includes(ext), `ANALYSIS_ACCEPT_ATTR includes ${ext}`);
    check(WORKBENCH_ACCEPT_ATTR.includes(ext), `WORKBENCH_ACCEPT_ATTR includes ${ext}`);
  }
  check(WORKBENCH_ACCEPT_ATTR.includes(".eumbra") && WORKBENCH_ACCEPT_ATTR.includes(".sdf"), "WORKBENCH_ACCEPT_ATTR extra");

  const pywebviewFilterRe = /^[\w ]+\(\*(?:\.(?:\w+|\*))+(?:;\*(?:\.(?:\w+|\*))+)*\)$/;
  for (const f of [...NATIVE_ANALYSIS_FILTERS, ...NATIVE_WORKBENCH_FILTERS, ...NATIVE_ARCHIVE_FILTERS]) {
    check(pywebviewFilterRe.test(f), `pywebview valid filter: ${f.slice(0, 48)}`);
  }

  // Compound archive priority: .tar.gz must NOT be treated as a single .gz structure file
  for (const archName of [
    "MBG428_OLVN.tar.gz",
    "dataset.TGZ",
    "bundle.tar.bz2",
    "bundle.tbz2",
    "bundle.tar.xz",
    "bundle.txz",
    "bundle.tar",
    "bundle.ZIP",
    "bundle.7z",
    "bundle.rar",
  ]) {
    check(isArchiveFilename(archName), `isArchiveFilename accepts ${archName}`);
    check(stripGzSuffix(archName).isGz === false, `stripGzSuffix preserves archive ${archName}`);
    check(!isSupportedAnalysisFilename(archName), `archive not treated as single analysis file: ${archName}`);
    check(!isSupportedWorkbenchFilename(archName), `archive not treated as workbench file: ${archName}`);
    const singleArch = filterBatchUploadFiles([{ name: archName }]);
    check(
      singleArch.error === null && singleArch.validFiles.length === 1,
      `single archive accepted by batch filter: ${archName}`
    );
    check(
      SUPPORTED_ARCHIVES_TEXT.includes(archName.split(".").pop()!.toLowerCase()) ||
        archName.toLowerCase().endsWith(".tar.gz"),
      `SUPPORTED_ARCHIVES_TEXT lists format for ${archName}`
    );
  }
  for (const archExt of [".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz", ".tar", ".zip", ".7z", ".rar"]) {
    check(ARCHIVE_ACCEPT_ATTR.includes(archExt), `ARCHIVE_ACCEPT_ATTR includes ${archExt}`);
  }
  check(
    stripGzSuffix("8wwe.pdb1.gz").isGz === true && stripGzSuffix("8wwe.pdb1.gz").inner === "8wwe.pdb1",
    "stripGzSuffix still strips single structure .gz"
  );

  // Batch upload & dropzone validator guarantees (using shared filterBatchUploadFiles)
  check(
    SUPPORTED_BATCH_FORMATS_TEXT ===
      "Supports .pdb, .pdb1–.pdb9, .ent, .cif, .mmcif, .bcif, .xml, and .gz",
    "batch formats subtitle matches spec"
  );
  const pairOk = filterBatchUploadFiles([
    { name: "8wwe.pdb1" },
    { name: "fold_8wwe_af_model_0.cif" },
  ]);
  check(
    pairOk.error === null && pairOk.validFiles.length === 2 && pairOk.ignoredNames.length === 0,
    "8wwe.pdb1 + fold_8wwe_af_model_0.cif accepted with 0 ignored"
  );
  const folderWithJunk = filterBatchUploadFiles(
    [{ name: ".DS_Store" }, { name: "8wwe.pdb1.gz" }, { name: "fold_8wwe_af_model_0.cif.gz" }],
    ["Homo4Mers/.DS_Store", "Homo4Mers/8wwe.pdb1.gz", "Homo4Mers/fold_8wwe_af_model_0.cif.gz"]
  );
  check(
    folderWithJunk.error === null &&
      folderWithJunk.validFiles.length === 2 &&
      folderWithJunk.ignoredNames.length === 0,
    "folder with OS dotfile filters cleanly without ignoring structures"
  );
  const singleZip = filterBatchUploadFiles([{ name: "dataset.zip" }]);
  check(singleZip.error === null && singleZip.validFiles.length === 1, "single ZIP accepted");
  const badPair = filterBatchUploadFiles([{ name: "1abc.fasta" }, { name: "1abc.pdf" }]);
  check(
    Boolean(badPair.error && badPair.error.includes("3D atomic coordinates")),
    "non-coordinate files rejected clearly"
  );
  const singleStruct = filterBatchUploadFiles([{ name: "8wwe.pdb1" }]);
  check(
    Boolean(singleStruct.error && singleStruct.error.includes("at least 2 structure files")),
    "single non-zip structure prompts for pair"
  );
}

function testPhase1MetricsHelpers(): void {
  // 1. pLDDT summary from PDB text (including fractional 0-1 vs 0-100 scale)
  const pdbSample = [
    "ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 95.00           C",
    "ATOM      2  CA  GLY A   2       4.000   5.000   6.000  1.00 78.00           C",
    "ATOM      3  CA  SER A   3       7.000   8.000   9.000  1.00 62.00           C",
    "ATOM      4  CA  VAL A   4      10.000  11.000  12.000  1.00 35.00           C",
  ].join("\n");
  const plddt = parsePlddtFromStructureText(pdbSample, "pdb");
  check(plddt.residue_count === 4, "parsePlddt reads 4 CA residues");
  check(Math.abs(plddt.mean_plddt - 67.5) < 0.1, `parsePlddt mean 67.5 (got ${plddt.mean_plddt})`);
  check(plddt.bins.very_high.count === 1 && plddt.bins.very_low.count === 1, "parsePlddt bins counts");

  const unitPdb = [
    "ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00  0.94           C",
    "ATOM      2  CA  GLY A   2       4.000   5.000   6.000  1.00  0.40           C",
  ].join("\n");
  const unitRes = parsePlddtFromStructureText(unitPdb, "pdb");
  check(unitRes.scale === "0-1" && Math.abs(unitRes.mean_plddt - 67.0) < 0.2, "parsePlddt unit scale");

  // 2. PAE JSON parsing (AF2 list, AF3 object with chain boundaries, sparse triplet, errors)
  const af2 = parsePaeJson(JSON.stringify([{ predicted_aligned_error: [[0, 2], [2, 0]], max_predicted_aligned_error: 31.75 }]), 2);
  check(af2.schema === "af2" && af2.length === 2 && af2.mean_pae === 1 && af2.length_mismatch_warning === null, "PAE AF2 valid");

  const af3 = parsePaeJson(JSON.stringify({ pae: [[0, 1, 8], [1, 0, 7], [8, 7, 0]], token_chain_ids: ["A", "A", "B"] }), 5);
  check(af3.schema === "af3" && af3.chain_boundaries?.length === 2, "PAE AF3 chain boundaries");
  check(Boolean(af3.length_mismatch_warning?.includes("5")), "PAE length mismatch warning");

  const sparse = parsePaeJson(
    JSON.stringify({ residue1: [1, 1, 2, 2], residue2: [1, 2, 1, 2], distance: [0.5, 4.5, 4.5, 0.5] })
  );
  check(sparse.schema === "af2_sparse" && sparse.length === 2 && sparse.mean_pae === 2.5, "PAE sparse triplet");

  for (const [label, badJson] of [
    ["empty", ""],
    ["non-square", JSON.stringify({ pae: [[0, 1], [1]] })],
    ["nan-like", '{"pae": [[0, "NaN"], [1, 0]]}'],
    ["wrong-keys", JSON.stringify({ hello: "world" })],
  ]) {
    let threw = false;
    try {
      parsePaeJson(badJson);
    } catch {
      threw = true;
    }
    check(threw, `PAE rejects invalid payload (${label})`);
  }

  // 3. Topology publication SVG generation (including XML escaping)
  const svg = buildTopologyPublicationSvg(
    {
      status: "chain_ids_swapped",
      label: "Swapped Chains",
      swaps: "A->B; B->A",
      threshold: 5.0,
      max_offset: 1.2,
      min_separation: 0.4,
      native_topology: [
        { chain: "A", x: -0.5, y: 0 },
        { chain: "B", x: 0.5, y: 0 },
      ],
      model_topology: [
        { chain: "B", mapped_to: "A", x: -0.5, y: 0, offset: 0.2 },
        { chain: "A", mapped_to: "B", x: 0.5, y: 0, offset: 0.3 },
      ],
    },
    "8WWE & test"
  );
  check(svg.startsWith("<svg ") && svg.includes("8WWE &amp; test") && svg.includes("NATIVE"), "buildTopologyPublicationSvg valid & escaped");
}

function testChainRename(): void {
  const chains3 = ["A", "B", "C"];
  const swapDraft = { A: "B", B: "A", C: "C" };
  const swapRes = validateChainRenameDraft(chains3, swapDraft);
  check(swapRes.ok && swapRes.changed, "2-way swap draft is valid and changed");
  check(
    describeChainMapping(swapRes.mapping) === "A<->B",
    `describeChainMapping swap: got ${describeChainMapping(swapRes.mapping)}`
  );

  const cycleRes = validateChainRenameDraft(chains3, { A: "B", B: "C", C: "A" });
  check(cycleRes.ok && cycleRes.changed, "3-way cycle draft is valid");
  check(
    describeChainMapping(cycleRes.mapping) === "A->B->C->A",
    `describeChainMapping cycle: got ${describeChainMapping(cycleRes.mapping)}`
  );

  const dupRes = validateChainRenameDraft(chains3, { A: "B", B: "B", C: "C" });
  check(
    !dupRes.ok && Boolean(dupRes.errors.A) && Boolean(dupRes.errors.B) && !dupRes.errors.C,
    "duplicate target ID marks both colliding rows"
  );

  const emptyRes = validateChainRenameDraft(chains3, { A: " ", B: "B", C: "C" });
  check(!emptyRes.ok && Boolean(emptyRes.errors.A), "empty chain ID rejected");

  const badCharRes = validateChainRenameDraft(chains3, { A: "@", B: "B", C: "C" });
  check(!badCharRes.ok && Boolean(badCharRes.errors.A), "invalid char '@' rejected");

  // Unchanged multi-char chain ID (e.g. from biological assembly B1) stays valid
  const unchangedMulti = validateChainRenameDraft(["A", "B1"], { A: "X", B1: "B1" });
  check(
    unchangedMulti.ok && unchangedMulti.mapping.A === "X" && !unchangedMulti.mapping.B1,
    "unchanged multi-char ID B1 remains valid"
  );

  const noopRes = validateChainRenameDraft(chains3, { A: "A", B: "B", C: "C" });
  check(noopRes.ok && !noopRes.changed, "unchanged draft reports changed=false");

  const once = swapDraftChains({ A: "A", B: "B", C: "C" }, chains3, "A", "B");
  const twice = swapDraftChains(once, chains3, "A", "B");
  check(once.A === "B" && once.B === "A" && twice.A === "A" && twice.B === "B", "swap twice returns identity");

  check(remapDerivedChain("A", { A: "B", B: "A" }) === "B", "remapDerivedChain maps renamed child");
  check(remapDerivedChain("C", { A: "B", B: "A" }) === "C", "remapDerivedChain keeps unmapped child");
  check(
    describeChainMapping({ A: "X" }) === "A->X",
    "describeChainMapping formats single rename"
  );
}

export function runV031SelfTest(): string {
  failures.length = 0;
  checks = 0;
  const sections: Array<[string, () => void]> = [
    ["commands", testCommandParsing],
    ["invalid", testInvalidCommands],
    ["color-scoping", testColorScoping],
    ["selections", testSelections],
    ["autocomplete", testAutocomplete],
    ["camera", testCameraMath],
    ["undo-redo", testUndoRedoEndurance],
    ["chains-mode", testChainsMode],
    ["multiline-chain-rms", testMultiLinePasteAndChainRms],
    ["pair-metrics-paste-storm", testPairMetricsAndPasteStorm],
    ["rcsb-formats", testRcsbStructureFormats],
    ["phase1-metrics-helpers", testPhase1MetricsHelpers],
    ["chain-rename", testChainRename],
  ];
  for (const [name, fn] of sections) {
    try {
      fn();
    } catch (err) {
      failures.push(`[${name}] crashed: ${(err as Error).stack || err}`);
    }
  }
  if (failures.length > 0) {
    throw new Error(`v031SelfTest: ${failures.length}/${checks} checks failed:\n - ${failures.join("\n - ")}`);
  }
  return `v031SelfTest: all ${checks} checks passed`;
}
