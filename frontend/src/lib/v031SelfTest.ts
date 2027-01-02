/**
 * v0.3.1 frontend self-test (pure logic, runs under Node via esbuild; see backend/tests/test_v031_frontend.py
 * and `npm --prefix frontend test`).
 *
 * Covers: every console command (valid + invalid + case-insensitive forms), object-scoped chain coloring
 * target resolution, chain-copy naming & render-time occlusion, autocomplete, selection parsing edge
 * cases, camera math edge cases, non-destructive layer coloring, and 50-step undo/redo endurance with
 * backend sync diffs.
 */
import { CONSOLE_OPACITY } from "./consoleOpacity";
import { clampConsoleFontSize, consoleLineHeight, CONSOLE_FONT_MAX, CONSOLE_FONT_MIN } from "./consoleFontSize";
import { PLOT_CHROME, themePlotValue } from "./plotChrome";
import { isLightTheme, parseTheme, THEME_OPTIONS } from "./theme";
import { isLightBackground, isLightViewerBackground, themedViewerBackground } from "./viewerBackground";
import type {
  EditorSessionSummary,
  NamedSelection,
  WorkbenchObject,
  WorkbenchRepLayer,
} from "../types/api";
import {
  axisAngleToQuat,
  computeCameraFitView,
  computeFlickSpinVelocity,
  computeGeometricCenter,
  computeOrientQuaternion,
  computeWheelZoomFactor,
  DEFAULT_FLICK_MAX_SPEED_RAD_S,
  estimateDampedSpinDurationSec,
  interpolateView,
  normalizeQuat,
  projectOrientationAxes,
  resolveTargetCameraView,
  rotatePointByQuat,
  slerpQuaternion,
  stepDampedSpin,
  stepSpinView,
  type Quat4,
  type View8,
} from "./cameraMath";
import { completeConsoleInput, CONSOLE_COMMAND_NAMES } from "./autocomplete";
import { cameraMotionAngle, matchMorphAtoms, morphElapsed, morphFraction, nextTourLeg } from "./movie";
import { applyMorphFrame, buildMorphPlan, fitRigid } from "./morph";
import { atomLabel, clashBasis, clashCaveats, createMassRequestTracker, formatInteractionSummary, formatMassPropertiesSummary, hbondBasis, bridgeBasis, interactionCsv, isTentative, isTentativeHBond, INTERACTION_LIMIT, selectInteractionLines, type InteractionLine } from "./interactions";
import { BFACTOR_ROYGB_GRADIENT, resolveActiveLegends, roygbHex } from "./colorLegend";
import { applyCoulombToLayers, computeCoulombPotentials, coulombColor, hasPqrChargesInText, parsePqrAtoms } from "./coulomb";
import { applySceneToObjects, getScene, isValidSceneName, removeScene, setScene } from "./scenes";
import { atomOpacityStyle } from "./viewerStyle";
import { measurementLabel, measurementObjectIds } from "./measurements";
import "./batchRecoverySelfTest";
import "./plotsStabilitySelfTest";
import "./ligandStabilitySelfTest";
import {
  applyPickToSelection,
  applySeqDragRange,
  clampMenuPosition,
  isRenderInertSele,
  MANUAL_SELE_EXPR,
  PICK_SELE_EXPR,
  SELE_CA_DOT_RADIUS,
  SELE_DOT_COLOR,
  SELE_DOT_COLOR_LIGHT_BG,
  SELE_DOT_RADIUS,
  seleDotColorFor,
  selectionsRenderEquivalent,
  selectionTextReferencesSele,
  toggleResidueInSelection,
} from "./pickHighlight";
import {
  COMMAND_HELP_LINES,
  COMMAND_TOPIC_HELP,
  EASTER_EGG_42_LINES,
  EUMBRA_EASTER_EGG_LINES,
  inferSaveFormat,
  parseCommand,
  splitCommandStatements,
  splitConsoleScriptLines,
  type ParsedCommand,
} from "./commands";
import {
  clampDockedConsoleHeight,
  createInitialConsoleDockState,
  DEFAULT_DOCKED_CONSOLE_HEIGHT,
  detachConsole,
  dockConsole,
  exceedsDragThreshold,
  MAX_DOCKED_CONSOLE_HEIGHT,
  MIN_DOCKED_CONSOLE_HEIGHT,
  parseStoredConsoleFlag,
  setConsoleOnTopPref,
} from "./consoleDock";
import {
  appendConsoleLogEntry,
  CONSOLE_LOG_LIMIT,
  CONSOLE_SYNC_CHANNEL,
  createInitialConsoleMirrorState,
  isConsoleSyncMessage,
  reduceConsoleMirrorState,
} from "./consoleSync";
import { superposeObjectsStoredHeight, superposeObjectsVisualHeight } from "./panelLayout";
import { classifyGpuRenderer, findViewerGlContext, readGpuInfo } from "./gpuInfo";
import {
  chainResidueKeys,
  deduplicateChains,
  freeObjectName,
  fullySelectedChains,
  nextChainSelection,
  normalizeSequenceMode,
} from "./chainSelection";
import {
  buildTopologyPublicationSvg,
  canTogglePlddt,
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
import { CORRECTION_SCOPE, correctionNotice } from "./correctionNotice";
import { mapCertainty, mapDetails, mapsEquivalent, pairMap } from "./chainMap";
import { formatLddtLog, lddtCoverage, lddtDetails, lddtIncomplete, lddtUnavailable } from "./lddt";
import { resolvePymolColor } from "./pymolColors";
import {
  chainCopyName,
  extractSaveResidueFiltersFromAtoms,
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
import { residueProfileCsv, secondaryStructureMethodLabel, secondaryStructureMethodNote, secondaryStructureNeedsAttention } from "./secondaryStructure";
import {
  bumpRestoredVersions,
  cloneSnapshot,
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
    ["ligand", "ligand"],
    ["ligand_site", "ligand"],
    ["pocket", "ligand"],
    ["publication", "publication"],
    ["PUBLICATION", "publication"],
  ] as const) {
    parses(`preset ${tok}`, (p) => p.type === "preset" && p.preset === preset);
  }
  parses("pwd", (p) => p.type === "pwd");
  parses("PWD", (p) => p.type === "pwd");
  parses("png", (p) => p.type === "png" && !p.filename);
  parses("png shot.png", (p) => p.type === "png" && p.filename === "shot.png");
  parses("save", (p) => p.type === "save" && !p.path && !p.selection);
  parses("save C:/out/5FJV.cif", (p) => p.type === "save" && p.path === "C:/out/5FJV.cif" && !p.selection);
  parses(
    "save 6PYU_ligand_v2.mol2, sele",
    (p) => p.type === "save" && p.path === "6PYU_ligand_v2.mol2" && p.selection === "sele"
  );
  parses(
    'save "C:/dir, 1/6PYU_ligand.pdb", chain A and ligand',
    (p) =>
      p.type === "save" &&
      p.path === "C:/dir, 1/6PYU_ligand.pdb" &&
      p.selection === "chain A and ligand"
  );
  parses(
    "save 'C:/my out/lig.mmcif', organic",
    (p) => p.type === "save" && p.path === "C:/my out/lig.mmcif" && p.selection === "organic"
  );
  check(inferSaveFormat("6PYU_lig.pdb").format === "pdb", "inferSaveFormat .pdb");
  check(inferSaveFormat("6PYU_lig.ent").format === "pdb", "inferSaveFormat .ent");
  check(inferSaveFormat("6PYU_lig.cif").format === "cif", "inferSaveFormat .cif");
  check(inferSaveFormat("6PYU_lig.mmcif").format === "cif", "inferSaveFormat .mmcif");
  check(
    inferSaveFormat("6PYU_lig.cif.gz").format === "cif" && inferSaveFormat("6PYU_lig.cif.gz").isGz,
    "inferSaveFormat .cif.gz"
  );
  for (const badSavePath of ["6PYU_ligand_v2.mol2", "out.sdf", "out.pdbqt", "out.gro", "out.xyz", "out.tar.gz"]) {
    let errMsg = "";
    try {
      inferSaveFormat(badSavePath);
    } catch (err) {
      errMsg = (err as Error).message;
    }
    check(
      errMsg.includes("Unsupported export format") && errMsg.includes(".pdb") && errMsg.includes(".cif"),
      `inferSaveFormat rejects ${badSavePath} with supported format list -> ${errMsg}`
    );
  }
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
    "pwd extra_arg",
    "save , sele",
    "save out.pdb,",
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
    "ligand",
    "ligands",
    "organic",
    "water",
    "solvent",
    "byres (protein within 4.5 of ligand)",
  ]) {
    ok(e);
  }
  const ligSpec = parseSelectionExpr("ligand", { namedSelections: {} });
  const orgSpec = parseSelectionExpr("organic", { namedSelections: {} });
  check(
    ligSpec.hetflag === true &&
      Array.isArray(ligSpec.not?.resn) &&
      ligSpec.not.resn.includes("HOH") &&
      JSON.stringify(ligSpec) === JSON.stringify(orgSpec),
    "ligand and organic map to non-water hetatm residues"
  );
  const allModelAtoms = [
    { chain: "A", resi: 1, icode: "", resn: "ALA", atom: "N" },
    { chain: "A", resi: 1, icode: "", resn: "ALA", atom: "CA" },
    { chain: "A", resi: 401, icode: "", resn: "ATP", atom: "C1" },
    { chain: "A", resi: 401, icode: "", resn: "ATP", atom: "O1" },
  ];
  const fullLigSave = extractSaveResidueFiltersFromAtoms(
    allModelAtoms.filter((a) => a.resn === "ATP"),
    allModelAtoms
  );
  check(
    fullLigSave.length === 1 &&
      fullLigSave[0].seq === 401 &&
      fullLigSave[0].resn === "ATP" &&
      fullLigSave[0].atoms === undefined,
    "extractSaveResidueFiltersFromAtoms omits atoms list when full residue matches"
  );
  const partialCaSave = extractSaveResidueFiltersFromAtoms(
    [allModelAtoms[1]],
    allModelAtoms
  );
  check(
    partialCaSave.length === 1 &&
      JSON.stringify(partialCaSave[0].atoms) === '["CA"]',
    "extractSaveResidueFiltersFromAtoms preserves atom subset for partial-residue selection"
  );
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
  check(CONSOLE_COMMAND_NAMES.includes("pwd"), "autocomplete includes pwd");
  check(Boolean(COMMAND_TOPIC_HELP.pwd) && Boolean(COMMAND_TOPIC_HELP.save), "help topics for pwd and save exist");
  const pwdComp = completeConsoleInput("pw", 2, ctx);
  check(pwdComp.nextInput === "pwd ", `pw -> '${pwdComp.nextInput}'`);
  const selLigComp = completeConsoleInput("select lig", 10, ctx);
  check(selLigComp.matches.includes("ligand"), "select lig autocompletes ligand");
  const saveSelComp = completeConsoleInput("save out.pdb, po", 16, ctx);
  check(saveSelComp.nextInput === "save out.pdb, pocket", `save selection completion -> '${saveSelComp.nextInput}'`);
  const presetLigComp = completeConsoleInput("preset lig", 10, ctx);
  check(presetLigComp.nextInput === "preset ligand", `preset lig -> '${presetLigComp.nextInput}'`);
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
  const easter = parseCommand("eumbra");
  check(easter.type === "eumbra", "parseCommand('eumbra') returns eumbra easter egg");
  check(EUMBRA_EASTER_EGG_LINES.length >= 1, "EUMBRA_EASTER_EGG_LINES has at least 1 line");
  const easter42 = parseCommand("42");
  check(easter42.type === "easter_42", "parseCommand('42') returns easter_42");
  check(EASTER_EGG_42_LINES.length >= 1, "EASTER_EGG_42_LINES has at least 1 line");
  check(Boolean(COMMAND_TOPIC_HELP["42"]), "help 42 topic exists");
  check(
    Array.isArray(COMMAND_TOPIC_HELP.eumbra) && COMMAND_TOPIC_HELP.eumbra.length >= 1,
    "help eumbra topic exists"
  );
  const eumComplete = completeConsoleInput("eum", 3, ctx);
  check(
    eumComplete.nextInput.startsWith("eumbra") || eumComplete.matches.includes("eumbra"),
    `eum -> ${eumComplete.nextInput}`
  );
  const easterUpper = parseCommand("  EUMBRA  ");
  check(easterUpper.type === "eumbra", `parseCommand('  EUMBRA  ') -> ${easterUpper.type}`);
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

  // Chain-token selection: Ctrl-free toggle by default (matching SEQ: Residues), plus Shift range
  const order = ["A", "B", "C", "D", "E"];
  let st = nextChainSelection([], "B", order, {}, null);
  check(JSON.stringify(st.selection) === '["B"]' && st.anchor === "B", "plain click selects chain B");
  st = nextChainSelection(st.selection, "D", order, {}, st.anchor);
  check(JSON.stringify(st.selection) === '["B","D"]', `plain click adds chain D without Ctrl: ${st.selection}`);
  st = nextChainSelection(st.selection, "B", order, {}, st.anchor);
  check(JSON.stringify(st.selection) === '["D"]', `plain click on already-selected chain B toggles it off: ${st.selection}`);
  st = nextChainSelection(st.selection, "D", order, {}, st.anchor);
  check(st.selection.length === 0, "clicking last selected chain toggles selection empty");
  st = nextChainSelection(["A"], "D", order, { shift: true }, "A");
  check(JSON.stringify(st.selection) === '["A","B","C","D"]' && st.anchor === "A", `shift range: ${st.selection}`);
  st = nextChainSelection(["E"], "B", order, { shift: true }, "C");
  check(JSON.stringify(st.selection) === '["B","C","E"]', `shift additive range preserves existing chains: ${st.selection}`);
  st = nextChainSelection(["A"], "C", order, { shift: true }, null);
  check(JSON.stringify(st.selection) === '["A","C"]', "shift without anchor acts as toggle");

  // 6PYU-style duplicate chain IDs (polymer A, B followed by HETATM/solvent A, B) deduplicate cleanly
  const dupChains6PYU = [
    { name: "A", residues: [{ seq: 1, icode: "", resn: "ALA", code: "A", het: false, water: false }] },
    { name: "B", residues: [{ seq: 1, icode: "", resn: "VAL", code: "V", het: false, water: false }] },
    { name: "A", residues: [{ seq: 401, icode: "", resn: "LIG", code: "X", het: true, water: false }] },
    { name: "B", residues: [{ seq: 501, icode: "", resn: "HOH", code: "O", het: true, water: true }] },
  ];
  const dedup6PYU = deduplicateChains(dupChains6PYU);
  check(
    dedup6PYU.length === 2 &&
      dedup6PYU[0].name === "A" &&
      dedup6PYU[1].name === "B" &&
      dedup6PYU[0].residues.length === 2 &&
      dedup6PYU[1].residues.length === 2,
    `deduplicateChains merges A,B,A,B into unique A,B -> ${JSON.stringify(dedup6PYU)}`
  );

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

  // "Corrected" models: labels only. A real mismatch and merely differing maps are separate warnings.
  check(/chain IDs/.test(CORRECTION_SCOPE) && /No subunit is moved or swapped/.test(CORRECTION_SCOPE), "correction scope");
  check(correctionNotice("topology_match", false) === null, "matching pair needs no correction warning");
  check(correctionNotice("chain_ids_swapped", false) === null, "pure ID swap is fully fixed by relabelling");
  const mism = correctionNotice("quaternary_mismatch", false);
  check(mism?.level === "danger" && /Complex TM/.test(mism.text) && !/maps differ/.test(mism.text), "mismatch warning");
  check(Boolean(mism?.text.includes("chain conformation")), "the status does not prove that only the arrangement differs");
  const both = correctionNotice("quaternary_mismatch", true);
  check(both?.level === "danger" && /RMSD map/.test(both.text), "mismatch + diverging maps names the map in use");
  const maps = correctionNotice("topology_match", true);
  check(maps?.level === "warn" && !/quaternary mismatch/i.test(maps.title), "equivalent symmetric maps are not a mismatch");
  check(correctionNotice(undefined, false) === null, "no topology, no claim");

  // Chain maps: method and certainty are stated, and symmetric twins are not called an error.
  const rm = {
    objective: "rmsd" as const, method: "branch_and_bound" as const, optimal: true, residue_correspondence: "BLOSUM62 global alignment",
    unmapped_model_chains: ["E"], unmapped_native_chains: [], equivalent_count: 3, equivalent_rmsd_limit: 0.1,
  };
  const tmMapOf = (same: boolean | null) => ({
    objective: "tm" as const, method: "usalign" as const, optimal: false as const, engine: "USalign -mm 1 -ter 1", residue_correspondence: "USalign structural alignment",
    completed_pairs: "A->A;D->D", completed_by: ["position"], sequence_mismatch: "", rmsd_with_this_map: 33.709, equivalent_to_rmsd_map: same,
  });
  check(/proven$/.test(mapCertainty(rm)) && /not proven/.test(mapCertainty({ ...rm, method: "heuristic", optimal: false })), "optimum or heuristic is stated");
  check(/not USalign/.test(mapCertainty({ ...rm, objective: "tm_like", method: "heuristic", optimal: false })), "TM-like map is not called USalign's");
  const about = mapDetails({ rmsd: rm, tm: tmMapOf(false) });
  check(/3 more maps within 0\.1 Å/.test(about) && /without a partner: E/.test(about) && /A->A;D->D added by Eumbra by position/.test(about) && /33\.71 Å/.test(about), about);
  check(/numbers corrected the alignment: A->A/.test(mapDetails({ rmsd: { ...rm, renumbered_pairs: "A->A" }, tm: null })), "corrected residue pairs are named");
  check(mapDetails(null) === "" && mapsEquivalent({ rmsd: rm, tm: null }) === null, "no TM map, no claim");
  check(correctionNotice("topology_match", true, true) === null, "symmetry-equivalent maps need no warning");
  check(/different arrangements/.test(correctionNotice("topology_match", true, false)?.text || ""), "different maps are explained");
  check(!/maps also differ/.test(correctionNotice("quaternary_mismatch", true, true)?.text || ""), "mismatch with equivalent maps");
  check(/follow the TM map/.test(correctionNotice("quaternary_mismatch", true, false, "TM")?.text || ""), "source of the chain IDs");
  check(/symmetry-equivalent/.test(formatPairLoadLog(m, "tm", "complex", true, true)), "load log names equivalent maps");
  const both2 = { chains: [{ model_chain: "A", native_chain: "A", tm_score: 1, rmsd: 1 }], rmsd_chains: [{ model_chain: "A", native_chain: "B", rmsd: 1, aligned_ca: 9 }] };
  check(pairMap(both2, "tm").A === "A" && pairMap(both2, "rmsd").A === "B" && pairMap({ chains: both2.chains }, "rmsd").A === "A", "map per frame");

  // C-alpha lDDT: coverage is always next to the score, and an undefined score is never shown as a number.
  const ld = {
    status: "ok" as const, complex_lddt: 0.45003, comparable_lddt: 0.82867, reference_residues: 76, model_residues: 58, matched_residues: 58,
    missing_residues: 18, unmapped_model_residues: 0, reference_pairs: 1416, comparable_pairs: 769, missing_pairs: 647,
    conserved: [391, 626, 763, 769], thresholds: [0.5, 1, 2, 4], residue_coverage: 58 / 76, pair_coverage: 769 / 1416, unmapped_native_chains: ["B"],
  };
  check(formatLddtLog(ld) === "Cα-lDDT 0.450 · coverage: residues 76.3% · pairs 54.3% · 18 native residues missing in the model", formatLddtLog(ld));
  check(lddtIncomplete(ld) && /Comparable distances only: 0\.829/.test(lddtDetails(ld)) && /1,416/.test(lddtDetails(ld)) && /partner: B/.test(lddtDetails(ld)), "lDDT counts");
  check(lddtCoverage({ ...ld, pair_coverage: 0.99999, residue_coverage: 1 }) === "residues 100.0% · pairs 99.9%", "100% only if complete");
  const none = { ...ld, status: "no_reference_pairs" as const, complex_lddt: null, pair_coverage: null };
  check(/closer than 15 Å/.test(lddtUnavailable(none) || "") && /not available/.test(formatLddtLog(none)) && !/0\.000/.test(formatLddtLog(none)), "undefined lDDT states the reason");
  check(lddtUnavailable(null) === null && lddtCoverage(null) === "—" && lddtDetails(undefined) === "", "no lDDT requested");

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

  // pLDDT overlay button: verified values only, but an active palette can always be switched off.
  const withKind = (kind: "plddt" | "experimental" | "unknown" | "none", editable = true) => ({
    editable,
    bfactor: { kind, min: 17.5, max: 98, mean: 34, method: "" },
  });
  check(canTogglePlddt(withKind("plddt"), false), "pLDDT toggle enabled for verified pLDDT");
  for (const kind of ["experimental", "unknown", "none"] as const) {
    check(!canTogglePlddt(withKind(kind), false), `pLDDT toggle disabled for ${kind} B-factors`);
    check(canTogglePlddt(withKind(kind), true), `active pLDDT palette can be switched off for ${kind}`);
  }
  check(!canTogglePlddt({ editable: true }, false), "pLDDT toggle disabled without B-factor info");
  check(!canTogglePlddt(withKind("plddt", false), true), "pLDDT toggle disabled for view-only objects");
  check(!canTogglePlddt(null, false), "pLDDT toggle disabled without an active object");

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
    ["negative", JSON.stringify({ pae: [[-1]] })],
    ["invalid maximum", JSON.stringify({ pae: [[1]], max_predicted_aligned_error: false })],
    ["null", JSON.stringify({ pae: [[null]] })],
    ["duplicate", JSON.stringify({ residue1:[1,1,1,2], residue2:[1,1,2,2], distance:[0,1,2,0] })],
    ["fractional", JSON.stringify({ residue1:[1,1,2,2], residue2:[1,1.5,1,2], distance:[0,1,2,0] })],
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

function testConsoleDockAndSync(): void {
  check(CONSOLE_SYNC_CHANNEL === "eumbra-console-sync", "console sync channel name");
  const s0 = createInitialConsoleDockState(195, false, false);
  check(!s0.detached && s0.dockedHeight === 195 && !s0.onTop, "initial console dock state");
  check(
    clampDockedConsoleHeight(20) === MIN_DOCKED_CONSOLE_HEIGHT &&
      clampDockedConsoleHeight(999) === MAX_DOCKED_CONSOLE_HEIGHT &&
      clampDockedConsoleHeight(Number.NaN) === DEFAULT_DOCKED_CONSOLE_HEIGHT,
    "clampDockedConsoleHeight bounds & NaN safety"
  );
  const s1 = detachConsole(s0, 215);
  check(s1.detached && s1.dockedHeight === 215, "detachConsole records current dockedHeight");
  const sPinned = setConsoleOnTopPref(s1, true);
  check(sPinned.onTop === true, "setConsoleOnTopPref toggles onTop");
  const s2 = dockConsole(sPinned);
  check(!s2.detached && s2.dockedHeight === 215 && s2.onTop === true, "dockConsole preserves dockedHeight and onTop");
  check(parseStoredConsoleFlag("1") && parseStoredConsoleFlag("true"), "parseStoredConsoleFlag accepts 1/true");
  check(
    !parseStoredConsoleFlag(null) && !parseStoredConsoleFlag("0") && !parseStoredConsoleFlag("yes"),
    "parseStoredConsoleFlag rejects null/0/garbage"
  );
  check(!exceedsDragThreshold(0, 0) && !exceedsDragThreshold(2, -2), "sub-threshold pointer travel is a click");
  check(exceedsDragThreshold(3, 0) && exceedsDragThreshold(0, -5), "3px+ pointer travel starts a splitter drag");

  // Validate all Pop-out <-> Main BroadcastChannel message schemas
  const validMsgs: unknown[] = [
    { type: "console:ready" },
    { type: "console:exec", command: "select ligand", commandHistory: ["select ligand"] },
    { type: "console:clear" },
    { type: "console:dock" },
    { type: "console:closed" },
    {
      type: "console:state",
      logs: [{ id: 1, kind: "info", text: "Ready" }],
      commandHistory: ["pwd"],
      objectNames: ["6PYU"],
      selectionNames: ["sele"],
      aliasNames: ["cbc"],
    },
    { type: "console:log", entry: { id: 2, kind: "ok", text: "C:/work" } },
    { type: "console:close" },
  ];
  for (const m of validMsgs) {
    check(isConsoleSyncMessage(m), `isConsoleSyncMessage accepts ${JSON.stringify(m)}`);
  }
  for (const bad of [
    null,
    "console:ready",
    [],
    { type: "console:unknown" },
    { type: "console:exec", command: 123 },
    { type: "console:log", entry: { id: "x", kind: "ok", text: "hi" } },
    { type: "console:log", entry: { id: 1, kind: "bogus", text: "hi" } },
    { type: "console:state", logs: [], commandHistory: "bad", objectNames: [], selectionNames: [], aliasNames: [] },
  ]) {
    check(!isConsoleSyncMessage(bad), `isConsoleSyncMessage rejects ${JSON.stringify(bad)}`);
  }

  // Mirror reducer: snapshot -> incremental log append -> dedup -> clear -> close
  let mirror = createInitialConsoleMirrorState();
  mirror = reduceConsoleMirrorState(mirror, {
    type: "console:state",
    logs: [{ id: 1, kind: "info", text: "boot" }],
    commandHistory: ["fetch 6PYU"],
    objectNames: ["6PYU"],
    selectionNames: ["sele"],
    aliasNames: ["lig"],
  });
  check(
    mirror.logs.length === 1 &&
      mirror.objectNames[0] === "6PYU" &&
      mirror.selectionNames[0] === "sele" &&
      mirror.commandHistory[0] === "fetch 6PYU",
    "console:state initializes pop-out mirror"
  );
  mirror = reduceConsoleMirrorState(mirror, {
    type: "console:log",
    entry: { id: 2, kind: "ok", text: "Saved 6PYU_lig.pdb" },
  });
  mirror = reduceConsoleMirrorState(mirror, {
    type: "console:log",
    entry: { id: 2, kind: "ok", text: "Saved 6PYU_lig.pdb" },
  });
  check(mirror.logs.length === 2, "console:log appends incrementally and deduplicates by id");

  let manyLogs = mirror.logs;
  for (let i = 3; i <= CONSOLE_LOG_LIMIT + 15; i += 1) {
    manyLogs = appendConsoleLogEntry(manyLogs, { id: i, kind: "info", text: `line ${i}` });
  }
  check(
    manyLogs.length === CONSOLE_LOG_LIMIT && manyLogs[0].id === 16,
    `appendConsoleLogEntry caps log buffer at ${CONSOLE_LOG_LIMIT}`
  );

  mirror = reduceConsoleMirrorState(mirror, { type: "console:clear" });
  check(mirror.logs.length === 0, "console:clear empties pop-out logs");
  mirror = reduceConsoleMirrorState(mirror, { type: "console:close" });
  check(mirror.shouldClose === true, "console:close marks pop-out for shutdown");
}

function testSuperposeObjectsSplitter(): void {
  // Visible <-> stored Objects height must round-trip so the splitter handle tracks the cursor.
  for (const vh of [500, 700, 900, 1080, 1440]) {
    const lo = 120;
    const hi = 500;
    const vLo = superposeObjectsVisualHeight(lo, vh);
    const vHi = superposeObjectsVisualHeight(hi, vh);
    let prevStored = -Infinity;
    let ok = true;
    for (let v = vLo; v <= vHi; v++) {
      const stored = superposeObjectsStoredHeight(v, vh, lo, hi);
      if (stored < lo || stored > hi || superposeObjectsVisualHeight(stored, vh) !== v || stored < prevStored) {
        ok = false;
        check(false, `superpose objects inverse vh=${vh} v=${v} -> stored=${stored}`);
        break;
      }
      prevStored = stored;
    }
    if (ok) check(true, `superpose objects visual/stored round-trip vh=${vh}`);
  }
  check(superposeObjectsVisualHeight(220, 900) === 348, "superpose bonus adds 128px below the cap");
  check(superposeObjectsVisualHeight(450, 900) === 495, "superpose height capped at 55% viewport");
}

function testVmdAxesFlickAndGpuCommand(): void {
  // 1) gpu / sysinfo command parsing & autocomplete
  check(parseCommand("gpu").type === "gpu", "parseCommand('gpu') -> gpu");
  check(parseCommand("SYSINFO").type === "gpu", "parseCommand('SYSINFO') -> gpu");
  check(Boolean(COMMAND_TOPIC_HELP.gpu) && Boolean(COMMAND_TOPIC_HELP.sysinfo), "help topics for gpu & sysinfo exist");
  check(CONSOLE_COMMAND_NAMES.includes("gpu") && CONSOLE_COMMAND_NAMES.includes("sysinfo"), "autocomplete includes gpu & sysinfo");

  // 1b) GPU renderer classification (ANGLE strings as reported by WebView2 / Chromium / Safari)
  const gpuCases: Array<[string, string]> = [
    ["ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Laptop GPU Direct3D11 vs_5_0 ps_5_0, D3D11)", "discrete"],
    ["ANGLE (AMD, AMD Radeon RX 6600 Direct3D11 vs_5_0 ps_5_0, D3D11)", "discrete"],
    ["ANGLE (Intel, Intel(R) Arc(TM) A770 Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)", "discrete"],
    ["ANGLE (Intel, Intel(R) Arc(TM) B580 Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)", "discrete"],
    ["ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0, D3D11)", "integrated"],
    ["ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)", "integrated"],
    ["ANGLE (Intel, Intel(R) Arc(TM) 140V GPU (16GB) Direct3D11 vs_5_0 ps_5_0, D3D11)", "integrated"],
    ["ANGLE (Intel, Intel(R) Arc(TM) Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)", "integrated"],
    ["ANGLE (AMD, AMD Radeon 780M Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)", "integrated"],
    ["ANGLE (AMD, AMD Radeon(TM) Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)", "integrated"],
    ["Apple M2 Pro", "integrated"],
    ["ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero)), SwiftShader driver)", "software"],
    ["ANGLE (Microsoft, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0, D3D11)", "software"],
    ["llvmpipe (LLVM 15.0.7, 256 bits)", "software"],
    ["", "unknown"],
    ["Some Future GPU 9000", "unknown"],
  ];
  for (const [name, want] of gpuCases) {
    const got = classifyGpuRenderer(name);
    check(got === want, `classifyGpuRenderer(${JSON.stringify(name)}) -> ${got} (want ${want})`);
  }

  // readGpuInfo against a fake WebGL1 context; findViewerGlContext falls back to the canvas.
  const fakeGl = {
    RENDERER: 1,
    VENDOR: 2,
    VERSION: 3,
    SHADING_LANGUAGE_VERSION: 4,
    MAX_TEXTURE_SIZE: 5,
    getExtension: (n: string) => (n === "WEBGL_debug_renderer_info" ? { UNMASKED_RENDERER_WEBGL: 10, UNMASKED_VENDOR_WEBGL: 11 } : null),
    getParameter: (p: number) =>
      ({ 1: "WebKit WebGL", 2: "WebKit", 3: "WebGL 1.0", 4: "WebGL GLSL ES 1.0", 5: 16384, 10: "ANGLE (NVIDIA, NVIDIA GeForce GTX 1650)", 11: "Google Inc. (NVIDIA)" } as Record<number, unknown>)[p],
  };
  const fromCanvas = findViewerGlContext({ getCanvas: () => ({ getContext: (k: string) => (k === "webgl" ? fakeGl : null) }) });
  check(fromCanvas === (fakeGl as any), "findViewerGlContext falls back to canvas.getContext('webgl')");
  check(findViewerGlContext({ renderer: { context: fakeGl } }) === (fakeGl as any), "findViewerGlContext prefers renderer.context");
  check(findViewerGlContext(null) === null && findViewerGlContext({}) === null, "findViewerGlContext(null/{}) -> null");
  const info = readGpuInfo(fakeGl as any);
  check(
    info !== null &&
      info.hardwareHint === "discrete" &&
      info.contextType === "WebGL1" &&
      info.maxTextureSize === 16384 &&
      info.unmaskedVendor === "Google Inc. (NVIDIA)",
    `readGpuInfo(fake) -> ${JSON.stringify(info)}`
  );
  check(readGpuInfo(null) === null, "readGpuInfo(null) -> null");

  // 1c) spin_inertia command
  check(parseCommand("spin_inertia").type === "spin_inertia", "spin_inertia without arg parses");
  const spinOff = parseCommand("spin_inertia off");
  check(spinOff.type === "spin_inertia" && spinOff.mode === "off", "spin_inertia off");
  const spinOn = parseCommand("FLICK_SPIN on");
  check(spinOn.type === "spin_inertia" && spinOn.mode === "on", "flick_spin alias on");
  const spinToggle = parseCommand("spin_inertia toggle");
  check(spinToggle.type === "spin_inertia" && spinToggle.mode === "toggle", "spin_inertia toggle");
  let spinBadThrew = false;
  try {
    parseCommand("spin_inertia maybe");
  } catch {
    spinBadThrew = true;
  }
  check(spinBadThrew, "spin_inertia with bad arg throws usage");
  check(CONSOLE_COMMAND_NAMES.includes("spin_inertia") && Boolean(COMMAND_TOPIC_HELP.spin_inertia), "spin_inertia autocomplete + help");

  // 2) Orientation axes painter's algorithm depth ordering
  const canonAxes = projectOrientationAxes([0, 0, 0, 1]);
  check(canonAxes.length === 3 && canonAxes[2].id === "z" && Math.abs(canonAxes[2].vec[2] - 1) < 1e-6, "canonical triad puts +z closest to viewer");
  const yaw90 = axisAngleToQuat([0, 1, 0], Math.PI / 2); // +z -> +x, +x -> -z (behind)
  const rotAxes = projectOrientationAxes(yaw90);
  check(
    rotAxes[0].vec[2] <= rotAxes[1].vec[2] && rotAxes[1].vec[2] <= rotAxes[2].vec[2],
    "projectOrientationAxes sorts back-to-front by z"
  );
  check(rotAxes[0].id === "x" && rotAxes[0].vec[2] < -0.99, "90-deg Y rotation pushes +x behind origin");

  // 3) Proportional damped flick-to-spin velocity detection & exponential friction (~2-4s stop)
  const q0: Quat4 = [0, 0, 0, 1];
  const qGentle = axisAngleToQuat([0, 1, 0], 0.16); // 0.16 rad in 80ms = 2.0 rad/s
  const qFast = axisAngleToQuat([0, 1, 0], 0.32); // 0.32 rad in 80ms = 4.0 rad/s
  const gentleSpin = computeFlickSpinVelocity(
    [
      { t: 1000, q: q0 },
      { t: 1040, q: axisAngleToQuat([0, 1, 0], 0.08) },
      { t: 1080, q: qGentle },
    ],
    1095
  );
  const fastSpin = computeFlickSpinVelocity(
    [
      { t: 1000, q: q0 },
      { t: 1040, q: axisAngleToQuat([0, 1, 0], 0.16) },
      { t: 1080, q: qFast },
    ],
    1095
  );
  check(
    gentleSpin !== null &&
      fastSpin !== null &&
      Math.abs(fastSpin.axis[1] - 1) < 1e-4 &&
      Math.abs(fastSpin.speedRadPerSec - 4.0) < 0.05 &&
      Math.abs(fastSpin.speedRadPerSec / gentleSpin.speedRadPerSec - 2.0) < 0.05,
    `flick initial angular velocity scales proportionally to pointer flick speed -> gentle=${gentleSpin?.speedRadPerSec}, fast=${fastSpin?.speedRadPerSec}`
  );

  // Slow drag stays below threshold -> no spin
  const slowSpin = computeFlickSpinVelocity(
    [
      { t: 1000, q: q0 },
      { t: 1100, q: axisAngleToQuat([0, 1, 0], 0.05) }, // 0.5 rad/s < 0.9
    ],
    1110
  );
  check(slowSpin === null, "slow drag does not trigger flick-to-spin");

  // Fast drag followed by pause before release -> no spin
  const pausedSpin = computeFlickSpinVelocity(
    [
      { t: 1000, q: q0 },
      { t: 1060, q: qFast },
    ],
    1250
  );
  check(pausedSpin === null, "paused release after fast drag does not trigger flick-to-spin");

  // Wild flick is clamped to max speed
  const wildSpin = computeFlickSpinVelocity(
    [
      { t: 1000, q: q0 },
      { t: 1020, q: axisAngleToQuat([1, 0, 0], 1.2) }, // 60 rad/s
    ],
    1025
  );
  check(
    wildSpin !== null &&
      Math.abs(wildSpin.speedRadPerSec - DEFAULT_FLICK_MAX_SPEED_RAD_S) < 1e-6,
    `wild flick speed is clamped at ${DEFAULT_FLICK_MAX_SPEED_RAD_S} rad/s`
  );

  // Exponential damping stops naturally over ~2-4 seconds across flick speeds and is frame-rate independent
  for (const w0 of [1.0, 3.5, 8.0, DEFAULT_FLICK_MAX_SPEED_RAD_S]) {
    const tStop = estimateDampedSpinDurationSec(w0);
    check(tStop >= 2.0 && tStop <= 4.1, `damped spin stop duration for w0=${w0} is ~2-4s (got ${tStop.toFixed(2)}s)`);
  }

  let simView60: View8 = [1, 2, 3, -40, 0, 0, 0, 1];
  let simSpeed60 = 4.0;
  let elapsed60 = 0;
  let prevSpeed = simSpeed60;
  let monotonicDecay = true;
  while (elapsed60 < 10) {
    const step = stepDampedSpin(simView60, [0, 1, 0], simSpeed60, 1 / 60);
    elapsed60 += 1 / 60;
    simView60 = step.view;
    if (step.nextSpeedRadPerSec >= prevSpeed) monotonicDecay = false;
    prevSpeed = step.nextSpeedRadPerSec;
    simSpeed60 = step.nextSpeedRadPerSec;
    if (step.stopped) break;
  }
  check(monotonicDecay, "stepDampedSpin decelerates monotonically every frame");
  check(
    simSpeed60 === 0 && elapsed60 >= 2.0 && elapsed60 <= 4.1,
    `60fps damped spin stops naturally in ~2-4s (stopped at ${elapsed60.toFixed(2)}s)`
  );

  // Frame-rate independence: 4x substeps over 1.0s match 60fps over 1.0s
  let viewA: View8 = [0, 0, 0, -50, 0, 0, 0, 1];
  let spA = 5.0;
  for (let i = 0; i < 60; i += 1) {
    const r = stepDampedSpin(viewA, [0, 0, 1], spA, 1 / 60);
    viewA = r.view;
    spA = r.nextSpeedRadPerSec;
  }
  let viewB: View8 = [0, 0, 0, -50, 0, 0, 0, 1];
  let spB = 5.0;
  for (let i = 0; i < 240; i += 1) {
    const r = stepDampedSpin(viewB, [0, 0, 1], spB, 1 / 240);
    viewB = r.view;
    spB = r.nextSpeedRadPerSec;
  }
  const quatDot = Math.abs(
    viewA[4] * viewB[4] + viewA[5] * viewB[5] + viewA[6] * viewB[6] + viewA[7] * viewB[7]
  );
  check(
    Math.abs(spA - spB) < 1e-9 && Math.abs(1 - quatDot) < 1e-7,
    "stepDampedSpin is frame-rate independent (60 Hz vs 240 Hz)"
  );

  // stepSpinView advances quaternion cleanly and preserves unit norm & translation
  const v0: View8 = [1, 2, 3, -40, 0, 0, 0, 1];
  const v1 = stepSpinView(v0, [0, 1, 0], Math.PI, 0.5); // 90 deg around Y
  const qNorm = Math.hypot(v1[4], v1[5], v1[6], v1[7]);
  check(
    v1[0] === 1 && v1[1] === 2 && v1[2] === 3 && v1[3] === -40 && Math.abs(qNorm - 1) < 1e-6,
    "stepSpinView preserves translation and unit quaternion"
  );
  check(Math.abs(v1[5] - Math.SQRT1_2) < 1e-4 && Math.abs(v1[7] - Math.SQRT1_2) < 1e-4, "stepSpinView rotates 90 deg around Y");

  // 4) Mouse wheel zoom direction: scroll UP (deltaY < 0) -> zoom IN (>1), scroll DOWN (deltaY > 0) -> zoom OUT (<1)
  const zoomIn = computeWheelZoomFactor(-100, 0);
  const zoomOut = computeWheelZoomFactor(100, 0);
  check(zoomIn > 1.05 && zoomIn < 1.35, `scroll up (deltaY < 0) zooms IN -> ${zoomIn.toFixed(4)}`);
  check(zoomOut < 0.95 && zoomOut > 0.7, `scroll down (deltaY > 0) zooms OUT -> ${zoomOut.toFixed(4)}`);
  check(Math.abs(zoomIn * zoomOut - 1) < 1e-9, "equal up/down wheel notches are exact multiplicative inverses");
  check(computeWheelZoomFactor(-3, 1) > 1 && computeWheelZoomFactor(3, 1) < 1, "DOM_DELTA_LINE wheel mode respects direction");
  check(computeWheelZoomFactor(0) === 1 && computeWheelZoomFactor(Number.NaN) === 1, "zero/NaN wheel delta is a no-op");
  check(
    Number.isFinite(computeWheelZoomFactor(-5000)) && computeWheelZoomFactor(-5000) < 2,
    "extreme wheel delta is smoothly clamped without singularity"
  );
}

function testPickHighlightHelpers(): void {
  const inside = clampMenuPosition(100, 120, 212, 296, 1920, 1080);
  check(inside.x === 100 && inside.y === 120, "context menu opens exactly at the cursor when it fits");
  const edge = clampMenuPosition(1900, 1060, 212, 296, 1920, 1080);
  check(edge.x === 1920 - 212 - 4 && edge.y === 1080 - 296 - 4, "context menu is shifted inside near the bottom-right edge");
  const tiny = clampMenuPosition(-50, -50, 212, 296, 100, 100);
  check(tiny.x === 4 && tiny.y === 4, "context menu never goes above/left of the viewport");
}

function testPickSelection(): void {
  const r = (chain: string, seq: number, icode = "") => ({ chain, seq, icode });
  const userSele: NamedSelection = { name: "sele", expr: "seq", residues: [r("A", 1), r("A", 2)], visible: true };

  // PyMOL-style direct toggle: clicking an unselected residue adds it without needing Ctrl.
  const added = applyPickToSelection(userSele, r("A", 3), true);
  check(
    added.sele.residues.length === 3 && added.sele.expr === "seq" && !added.removed,
    `direct pick adds to (sele) keeping expr -> ${JSON.stringify(added.sele)}`
  );
  check(userSele.residues.length === 2, "applyPickToSelection never mutates the previous (sele)");

  // Clicking a residue already in (sele) removes only that residue (icode-aware).
  const removed = applyPickToSelection(added.sele, r("A", 2), true);
  check(
    removed.removed && removed.sele.residues.length === 2 && !removed.sele.residues.some((x) => x.seq === 2),
    `direct pick toggles residue out -> ${JSON.stringify(removed.sele)}`
  );
  const withIcode = applyPickToSelection(
    { name: "sele", expr: PICK_SELE_EXPR, residues: [r("A", 52, "A")], visible: true },
    r("A", 52),
    true
  );
  check(!withIcode.removed && withIcode.sele.residues.length === 2, "pick toggle distinguishes insertion codes (52 vs 52A)");

  // Removing the last residue empties (sele) and clears expr.
  const single = applyPickToSelection(undefined, r("A", 9), true);
  check(single.sele.residues.length === 1 && single.sele.expr === PICK_SELE_EXPR, "pick on empty (sele) starts a pick selection");
  const emptied = applyPickToSelection(single.sele, r("A", 9), true);
  check(emptied.removed && emptied.sele.residues.length === 0 && emptied.sele.expr === "", "toggling the last residue empties (sele)");

  // A console (sele) such as `chain A` no longer matches its expression once a pick edits it.
  const consoleSele: NamedSelection = { name: "sele", expr: "chain A", residues: [r("A", 1), r("A", 2)], visible: true };
  const consoleAdd = applyPickToSelection(consoleSele, r("B", 7), true);
  check(consoleAdd.sele.expr === MANUAL_SELE_EXPR, `pick add on console (sele) drops stale expr -> ${consoleAdd.sele.expr}`);
  const consoleRemove = applyPickToSelection(consoleSele, r("A", 2), true);
  check(
    consoleRemove.removed && consoleRemove.sele.expr === MANUAL_SELE_EXPR && !isRenderInertSele(consoleRemove.sele),
    `pick remove on console (sele) keeps a visible manual (sele) -> ${consoleRemove.sele.expr}`
  );
  const pickAdd = applyPickToSelection(single.sele, r("A", 11), true);
  check(pickAdd.sele.expr === PICK_SELE_EXPR, "pick add on a pick (sele) keeps the pick marker");

  // (sele) dots: amber on dark backgrounds, darker amber on light backgrounds.
  check(SELE_DOT_COLOR === "#fbbf24" && seleDotColorFor(false) === "#fbbf24", "(sele) dots are bright gold on dark bg");
  check(SELE_DOT_COLOR_LIGHT_BG === "#d97706" && seleDotColorFor(true) === "#d97706", "(sele) dots are dark amber on light bg");

  // Clicking on another object starts a fresh (sele) instead of mixing objects.
  const other = applyPickToSelection(userSele, r("C", 4), false);
  check(
    !other.removed && other.sele.residues.length === 1 && other.sele.expr === PICK_SELE_EXPR,
    "pick on another object starts a new (sele)"
  );

  // PyMOL-style SEQ strip toggle without Ctrl: ABCDEF -> click E -> ABCDF -> click M -> ABCDFM.
  const seqABCDEF = [1, 2, 3, 4, 5, 6].map((n) => r("A", n)); // A=1, B=2, C=3, D=4, E=5, F=6
  const afterClickE = toggleResidueInSelection(seqABCDEF, r("A", 5));
  check(
    afterClickE.removed &&
      afterClickE.residues.map((x) => x.seq).join(",") === "1,2,3,4,6",
    `SEQ toggle removes E leaving ABCDF -> ${afterClickE.residues.map((x) => x.seq).join(",")}`
  );
  const afterClickM = toggleResidueInSelection(afterClickE.residues, r("A", 13));
  check(
    !afterClickM.removed &&
      afterClickM.residues.map((x) => x.seq).join(",") === "1,2,3,4,6,13",
    `SEQ toggle adds M keeping ABCDF -> ${afterClickM.residues.map((x) => x.seq).join(",")}`
  );
  // SEQ drag range: additive drag preserves existing selection; subtractive drag removes only the dragged span.
  const dragAdded = applySeqDragRange(afterClickM.residues, [r("A", 8), r("A", 9), r("A", 10)], "add");
  check(
    dragAdded.map((x) => x.seq).join(",") === "1,2,3,4,6,13,8,9,10",
    "SEQ additive drag appends dragged range without clearing existing selection"
  );
  const dragRemoved = applySeqDragRange(seqABCDEF, [r("A", 3), r("A", 4), r("A", 5)], "remove");
  check(
    dragRemoved.map((x) => x.seq).join(",") === "1,2,6",
    "SEQ subtractive drag removes only the dragged span"
  );

  // (sele) dots are large enough to stay visible on cartoon ribbons and helices.
  check(SELE_DOT_RADIUS >= 0.24 && SELE_DOT_RADIUS <= 0.26, `SELE_DOT_RADIUS is visible on cartoon (${SELE_DOT_RADIUS}A)`);
  check(
    SELE_CA_DOT_RADIUS >= 0.42 && SELE_CA_DOT_RADIUS <= 0.46,
    `SELE_CA_DOT_RADIUS stands out of ribbons/helices (${SELE_CA_DOT_RADIUS}A)`
  );
  check(SELE_CA_DOT_RADIUS > SELE_DOT_RADIUS, "Cα dot is larger than side-chain dots");

  // Render-inert detection: only an empty (sele) is inert; any pick, even a single residue, draws gold dots.
  check(isRenderInertSele(undefined) && isRenderInertSele({ ...userSele, residues: [] }), "empty (sele) is render-inert");
  check(!isRenderInertSele(single.sele), "single-residue pick (sele) draws gold dots (no wireframe sphere)");
  check(!isRenderInertSele(userSele), "user (sele) draws gold dots");
  const twoPick = applyPickToSelection(single.sele, r("A", 10), true);
  check(!isRenderInertSele(twoPick.sele), "multi-residue pick (sele) draws gold dots");

  const other1: NamedSelection = { name: "site", expr: "resi 5", residues: [r("A", 5)], visible: true };
  const emptySele: NamedSelection = { name: "sele", expr: "", residues: [], visible: true };
  const base = { site: other1, sele: emptySele };
  check(
    selectionsRenderEquivalent(base, { site: other1, sele: { ...emptySele } }, false),
    "empty -> empty (sele) change is render-equivalent"
  );
  check(!selectionsRenderEquivalent(base, { site: other1, sele: single.sele }, false), "empty -> single pick re-renders dots");
  const singleOther: NamedSelection = { name: "sele", expr: PICK_SELE_EXPR, residues: [r("B", 8)], visible: true };
  check(
    !selectionsRenderEquivalent({ site: other1, sele: single.sele }, { site: other1, sele: singleOther }, false),
    "single pick -> another single pick re-renders dots"
  );
  check(
    !selectionsRenderEquivalent({ site: other1, sele: single.sele }, { site: other1, sele: emptySele }, false),
    "single pick -> empty removes dots"
  );
  check(!selectionsRenderEquivalent(base, { site: other1, sele: { ...emptySele } }, true), "a layer referencing sele forces a re-render");
  check(
    !selectionsRenderEquivalent(base, { site: { ...other1, visible: false }, sele: emptySele }, false),
    "changing another named selection re-renders"
  );
  check(!selectionsRenderEquivalent(base, { sele: emptySele }, false), "deleting a named selection re-renders");

  check(
    selectionTextReferencesSele("sele") &&
      selectionTextReferencesSele("SELE and chain A") &&
      selectionTextReferencesSele("byres (sele)") &&
      selectionTextReferencesSele("not sele"),
    "selectionTextReferencesSele finds (sele) references"
  );
  check(
    !selectionTextReferencesSele("all") &&
      !selectionTextReferencesSele("my_sele") &&
      !selectionTextReferencesSele("selection1") &&
      !selectionTextReferencesSele(undefined),
    "selectionTextReferencesSele ignores look-alike names"
  );
}

function testInteractionCommands(): void {
  for (const cmd of ["angle", "get_angle", "dihedral", "get_dihedral", "torsion", "get_torsion"]) {
    const kind = cmd.endsWith("angle") ? "angle" : "dihedral";
    const args = ["chain A and resi 9 and name C", "/A/10/N", "/A/10/CA"];
    if (kind === "dihedral") args.push("/A/10/C");
    parses(`${cmd.toUpperCase()} ${args.join(", ")}`, (p) =>
      p.type === "measure_geometry" && p.kind === kind && p.queryOnly === cmd.startsWith("get_") &&
      p.selections.join(",") === args.join(","));
  }
  // dist-compatible geometry forms: bare pick mode, named prefix, space-separated, and `measure <subcmd>`.
  parses("angle", (p) => p.type === "measure_geometry" && p.kind === "angle" && !p.queryOnly && !p.selections.length);
  parses("dihedral", (p) => p.type === "measure_geometry" && p.kind === "dihedral" && !p.queryOnly && !p.selections.length);
  parses("torsion", (p) => p.type === "measure_geometry" && p.kind === "dihedral" && !p.queryOnly && !p.selections.length);
  parses("measure angle", (p) => p.type === "measure_geometry" && p.kind === "angle" && !p.selections.length);
  parses("measure torsion phi1, /A/9/C, /A/10/N, /A/10/CA, /A/10/C", (p) =>
    p.type === "measure_geometry" && p.kind === "dihedral" && p.name === "phi1" && p.selections.length === 4);
  parses("angle a1, /A/10/N, /A/10/CA, /A/10/C", (p) =>
    p.type === "measure_geometry" && p.kind === "angle" && p.name === "a1" && p.selections[0] === "/A/10/N");
  parses("angle /A/10/N /A/10/CA /A/10/C", (p) =>
    p.type === "measure_geometry" && p.kind === "angle" && !p.name && p.selections.length === 3);
  parses("torsion /A/9/C /A/10/N /A/10/CA /A/10/C", (p) =>
    p.type === "measure_geometry" && p.kind === "dihedral" && !p.name && p.selections.length === 4);
  // An extra atom must never be taken for the measurement name.
  const four = "/A/9/C, /A/10/N, /A/10/CA, /A/10/C";
  for (const bad of [
    `angle ${four}`, `measure angle ${four}`, `dihedral ${four}, /A/11/N`, `torsion ${four}, /A/11/N`,
    "angle chain A and resi 9, a, b, c", "angle (a), a, b, c", "angle 5FJV/A/9/C, a, b, c", "angle a1, a, b, c, d",
  ]) rejects(bad);
  let nameError = "";
  try { parseCommand(`angle ${four}`); } catch (err) { nameError = (err as Error).message; }
  check(nameError.includes("exactly 3 atoms") && nameError.includes("/A/9/C"), `extra atom error names the cause (got ${nameError})`);
  for (const name of ["a1", "phi_10", "A-10.phi", "1", "açı1"]) {
    parses(`dihedral ${name}, ${four}`, (p) =>
      p.type === "measure_geometry" && p.kind === "dihedral" && p.name === name && p.selections.join(", ") === four);
  }
  for (const cmd of ["hbonds", "clashes", "saltbridges", "salt_bridges"]) {
    const expectedKind = cmd === "salt_bridges" ? "saltbridges" : cmd;
    parses(cmd, (p) => p.type === "interactions" && p.kind === expectedKind && !p.clear && !p.selections.length);
    parses(cmd + " CLEAR", (p) => p.type === "interactions" && p.kind === expectedKind && p.clear);
  }
  parses("HBONDS protein, ligand cutoff=3.2 angle=135 exclude_14=off inter_chain=ON", (p) =>
    p.type === "interactions" && p.selections.join("/") === "protein/ligand" &&
    p.options.cutoff === 3.2 && p.options.angle === 135 && p.options.exclude_14 === false && p.options.inter_chain === true);
  parses("hbonds protein, ligand h_distance=2.3 acceptor_angle=0 include_unverified=on", (p) =>
    p.type === "interactions" && p.options.h_distance === 2.3 && p.options.acceptor_angle === 0 &&
    p.options.include_unverified === true);
  parses("clashes 5FJV chain A, overlap = .6, exclude_14=1", (p) =>
    p.type === "interactions" && p.selections[0] === "5FJV chain A" &&
    p.options.overlap === 0.6 && p.options.exclude_14 === true);
  parses("clashes method=all_atom hydrogens=keep nuclear=on", (p) =>
    p.type === "interactions" && p.options.method === "all_atom" && p.options.hydrogens === "keep" && p.options.nuclear === true);
  parses("saltbridges include_his=true cutoff=4", (p) =>
    p.type === "interactions" && !p.selections.length && p.options.include_his === true && p.options.cutoff === 4);
  parses("saltbridges chain A include_unverified=on", (p) =>
    p.type === "interactions" && p.selections[0] === "chain A" && p.options.include_unverified === true);
  check(parseSelectionExpr("protein").hetflag === false && parseSelectionExpr("ligand").hetflag === true,
    "protein/ligand scope uses complementary hetflag selectors");
  for (const bad of [
    "angle a,b", "get_angle", "get_angle a,,c", "get_angle a,b,c,d",
    "dihedral a,b,c", "get_dihedral", "get_dihedral a,b,c,d,e", "get_torsion",
    "hbonds cutoff=NaN", "hbonds cutoff=Infinity", "hbonds angle=181", "hbonds angle=-1",
    "hbonds h_distance=0", "hbonds acceptor_angle=181", "hbonds include_unverified=maybe",
    "saltbridges include_unverified=maybe", "clashes include_unverified=on", "clashes h_distance=2", "hbonds chain A,,chain B", "hbonds clear cutoff=3", "hbonds unknown=2", "hbonds cutoff=0",
    "clashes method=probe", "hbonds method=heavy", "clashes nuclear=on", "clashes method=heavy hydrogens=keep", "clashes hydrogens=add",
    "clashes overlap=-.4", "clashes cutoff=3.5", "clashes overlap=.4 overlap=.6",
    "saltbridges a,b,c", "saltbridges include_his=maybe", "saltbridges cutoff=",
  ]) rejects(bad);
  const ctx = { objectNames: ["obj"], selectionNames: ["pocket"] };
  for (const cmd of ["angle", "get_angle", "dihedral", "get_dihedral", "torsion", "get_torsion", "hbonds", "clashes", "saltbridges", "salt_bridges"]) {
    check(Boolean(COMMAND_TOPIC_HELP[cmd]) && CONSOLE_COMMAND_NAMES.includes(cmd), `${cmd} help + completion`);
    const prefix = cmd + " chain A, poc";
    check(completeConsoleInput(prefix, prefix.length, ctx).matches.includes("pocket"), `${cmd} selection completion`);
  }
  check(completeConsoleInput("hbonds cut", 10, ctx).nextInput === "hbonds cutoff=", "interaction option completion");
  check(completeConsoleInput("measure an", 10, ctx).matches.includes("angle"), "measure angle completion");
  check(completeConsoleInput("measure tor", 11, ctx).matches.includes("torsion"), "measure torsion completion");
  check(completeConsoleInput("salt_bridges include_h", 22, ctx).nextInput === "salt_bridges include_his=", "salt_bridges option completion");
  check(formatInteractionSummary("saltbridges", []) === "Salt bridges · 0 pairs", "empty saltbridges summary");
  const sbPair = {
    a: { sid: "s1", chain: "A", seq: 1, resname: "ASP", name: "OD1", x: 0, y: 0, z: 0 },
    b: { sid: "s1", chain: "B", seq: 2, resname: "HIS", name: "NE2", x: 0, y: 3, z: 0 },
    distance: 3.0,
  };
  const sbText = formatInteractionSummary("saltbridges", [sbPair]);
  check(sbText.startsWith("Salt bridges · 1 group pair, 1 residue pair, 1 atom contact (") && sbText.includes("1 inter-chain") && sbText.includes("1 HIS") && sbText.includes("min 3.00 Å"),
    `saltbridges summary format (got ${sbText})`);
  const bidentate = [sbPair, { ...sbPair, a: { ...sbPair.a, name: "OD2" } }, { ...sbPair, b: { ...sbPair.b, icode: "A" } }];
  check(formatInteractionSummary("saltbridges", bidentate).startsWith("Salt bridges · 3 group pairs, 2 residue pairs, 3 atom contacts ("),
    "saltbridges summary counts unique residue pairs without a server summary");
  check(formatInteractionSummary("saltbridges", bidentate, {
    count: 18, residue_pairs: 18, atom_contacts: 33, inter_chain: 3, intra_chain: 15, min_distance: 2.382, mean_distance: 3.224,
    his_pairs: 0, explicit: 0, standard: 17, ambiguous: 1, unverified: 0, salt_bridge: 9, n_o_bridge: 9, ion_pair: 0,
    his_hidden: 2, unverified_hidden: 1,
  }) === "Salt bridges · 18 group pairs, 18 residue pairs, 33 atom contacts (3 inter-chain, 15 intra-chain; 9 salt bridges; " +
    "9 N–O bridges; charges: 17 standard, 1 ambiguous; min 2.38 Å, mean 3.22 Å)" +
    " · 2 contacts with uncertain histidine charge not listed (include_his=on)" +
    " · 1 contact with uncertain terminal or ligand charge not listed (include_unverified=on)",
    "saltbridges summary uses the server counts and reports hidden contacts");
  const bridge = {
    ...sbPair, centroid_distance: 3.456789, atom_contacts: 2, geometry: "salt_bridge" as const, state: "ambiguous" as const,
    a_group: "carboxylate", b_group: "imidazolium", assumptions: ["his_protonation"],
  };
  check(isTentative({ kind: "saltbridges", pair: bridge }) && !isTentative({ kind: "saltbridges", pair: { ...bridge, state: "standard" } }) &&
    !isTentative({ kind: "clashes", pair: bridge }), "only uncertain bridges are drawn as tentative");
  check(bridgeBasis(bridge).startsWith("Not a confirmed bridge") && bridgeBasis(bridge).includes("histidine protonation") &&
    bridgeBasis(sbPair) === "", "bridge tooltip states the uncertainty");
  const [sbHeader, sbRow] = interactionCsv("saltbridges", [bridge]).split("\r\n");
  check(sbHeader.startsWith("acidic_session,acidic_atom,basic_session,basic_atom,distance_A,centroid_distance_A,") &&
    sbHeader.split(",").length === sbRow.split(",").length &&
    sbRow.endsWith("3,3.456789,salt_bridge,ambiguous,2,carboxylate,imidazolium,his_protonation"),
    `saltbridges CSV keeps full precision, class and state (got ${sbRow})`);
  check(formatInteractionSummary("hbonds", [sbPair]).startsWith("H-bonds · 1 pair ("), "other summaries keep plain pair counts");
  const hbPair = (method: "explicit" | "calculated" | "candidate" | "unverified") => ({ ...sbPair, method, assumptions: [] });
  check(formatInteractionSummary("hbonds", [hbPair("explicit"), hbPair("calculated"), hbPair("candidate")])
    .includes("1 explicit H; 1 calculated H; 1 candidate"), "hbonds summary separates explicit, calculated and candidate rows");
  check(formatInteractionSummary("hbonds", [], {
    count: 0, inter_chain: 0, intra_chain: 0, min_distance: null, mean_distance: null, unverified_hidden: 2,
  }) === "H-bonds · 0 pairs · 2 contacts with unknown residue chemistry not listed (include_unverified=on)",
    "hidden contacts are reported even when no pair is listed");
  const basis = hbondBasis({ ...hbPair("calculated"), assumptions: ["his_tautomer", "direction"] });
  check(basis.includes("not present in the file") && basis.endsWith("Depends on: histidine protonation, either atom may donate"),
    `hbond basis names its assumptions (got ${basis})`);
  check(hbondBasis(hbPair("explicit")).includes("may be modelled"), "hydrogens in the file are not presented as experimental");
  check((["candidate", "unverified"] as const).every((m) => isTentativeHBond(hbPair(m)) && hbondBasis(hbPair(m)).startsWith("Not a confirmed bond")) &&
    !isTentativeHBond(hbPair("explicit")) && !isTentativeHBond(hbPair("calculated")), "tentative H-bonds are kept apart");
  check((["explicit", "calculated", "candidate", "unverified"] as const).every((m) =>
    interactionCsv("hbonds", [hbPair(m)]).includes(`,${m},`)), "CSV uses the backend method codes");
  const clText = formatInteractionSummary("clashes", [{ ...sbPair, overlap: 0.75, severity: "severe" }]);
  check(clText.includes("1 severe, 0 moderate") && clText.includes("max overlap 0.75 Å"),
    `clashes summary format (got ${clText})`);

  // Per-representation opacity/transparency console parsing
  parses("opacity 0.5", (p) => p.type === "set_opacity" && p.opacity === 0.5 && !p.rep && !p.expr);
  parses("opacity 40%, surface", (p) => p.type === "set_opacity" && p.opacity === 0.4 && p.rep === "surface");
  parses("transparency 0.7, cartoon, 5FJV", (p) =>
    p.type === "set_opacity" && p.opacity === 0.3 && p.rep === "cartoon" && p.expr === "5FJV");
  parses("transparency 25%", (p) => p.type === "set_opacity" && p.opacity === 0.75);
  for (const bad of [
    "opacity", "opacity -0.1", "opacity 1.5", "opacity 120%", "transparency NaN",
    "opacity 0.5, bogus, 5FJV", "opacity +0.5", "opacity 50 %", "opacity 0x1",
    "opacity 1e-2", "opacity .", "opacity 1.", "opacity %",
  ]) {
    rejects(bad);
  }
  parses("opacity .5", (p) => p.type === "set_opacity" && p.opacity === 0.5);
  parses("opacity .5%", (p) => p.type === "set_opacity" && p.opacity === 0.005);

  // Named scenes/views console parsing + autocomplete
  parses("scene", (p) => p.type === "scene" && p.action === "list");
  parses("view list", (p) => p.type === "scene" && p.action === "list");
  parses("scene save overview", (p) => p.type === "scene" && p.action === "save" && p.name === "overview");
  parses("scene pocket, store", (p) => p.type === "scene" && p.action === "save" && p.name === "pocket");
  parses("scene pocket", (p) => p.type === "scene" && p.action === "recall" && p.name === "pocket");
  parses("scene pocket, recall", (p) => p.type === "scene" && p.action === "recall" && p.name === "pocket");
  parses("view restore overview", (p) => p.type === "scene" && p.action === "recall" && p.name === "overview");
  parses("scene delete pocket", (p) => p.type === "scene" && p.action === "delete" && p.name === "pocket");
  parses("scene pocket, delete", (p) => p.type === "scene" && p.action === "delete" && p.name === "pocket");
  parses("scene *, clear", (p) => p.type === "scene" && p.action === "clear");
  for (const bad of ["scene save", "scene delete", "scene a, b, c", "scene a, bogus", "scene save __proto__", "scene prototype, store"]) rejects(bad);
  check(completeConsoleInput("opacity 0.5, sur", 16, ctx).matches.includes("surface"), "opacity rep completion");
  check(completeConsoleInput("scene sa", 8, ctx).matches.includes("save"), "scene subcommand completion");

  // Snapshot history preserves and deep-clones named scenes
  const origSceneSnap: WorkbenchSnapshot = {
    objects: [],
    activeSessionId: "",
    selections: {},
    measurements: [],
    bgColor: "#000000",
    outlineMode: false,
    activePreset: "pymol",
    colorCounter: 0,
    scenes: {
      overview: {
        name: "overview",
        camera_view: [0, 0, 0, -50, 0, 0, 0, 1],
        objects: { s1: { visible: true, layers: [{ id: "l1", selection: "all", method: "cartoon", colorMethod: "chain", solidColor: "#0f0", opacity: 0.5, visible: true }] } },
      },
    },
  };
  let scStacks = pushHistory(createEmptyHistory(), "Save scene", origSceneSnap);
  origSceneSnap.scenes!.overview.camera_view[0] = 999;
  origSceneSnap.scenes!.overview.objects!.s1.layers[0].opacity = 1;
  const undoneSc = popUndo(scStacks, { ...origSceneSnap, scenes: {} });
  check(
    undoneSc?.restored.scenes?.overview.camera_view[0] === 0 &&
      undoneSc?.restored.scenes?.overview.objects?.s1.layers[0].opacity === 0.5,
    "undo snapshot deep-clones named scenes"
  );

  // Unified global color legend resolver
  const expBf = { kind: "experimental" as const, min: 10, max: 80, mean: 35, p05: 15, p95: 70, method: "X-RAY" };
  const legends = resolveActiveLegends(
    [
      { visible: true, colorMethod: "rainbow" },
      { visible: true, colorMethod: "bfactor" },
      { visible: true, colorMethod: "bfactor_thermal" },
      { visible: true, colorMethod: "plddt" },
      { visible: false, colorMethod: "solid" },
    ],
    expBf,
    true
  );
  check(legends.join(",") === "plddt,bfactor_thermal,bfactor,rainbow", `legend stack order (got ${legends.join(",")})`);
  check(resolveActiveLegends([{ visible: false, colorMethod: "rainbow" }], expBf, false).length === 0, "hidden layers emit no legend");
  // ROYGB matches 3Dmol.js endpoints and midpoint (red -> green -> blue)
  check(roygbHex(0) === "#ff0000" && roygbHex(0.5) === "#00ff00" && roygbHex(1) === "#0000ff", "roygbHex matches 3Dmol");
  check(BFACTOR_ROYGB_GRADIENT.includes("#00ff00") && BFACTOR_ROYGB_GRADIENT.includes("#00ffff"), "BFACTOR_ROYGB_GRADIENT includes green/cyan");

  // 0% atom opacity pairs hidden: true
  check(atomOpacityStyle(0).hidden === true && atomOpacityStyle(0).opacity === 0, "0% opacity sets hidden=true");
  check(atomOpacityStyle(0.2).hidden === false && atomOpacityStyle(1).hidden === false, "non-zero opacity sets hidden=false");

  // Prototype-safe scene storage (constructor, toString, __proto__)
  check(!isValidSceneName("__proto__") && !isValidSceneName("prototype") && isValidSceneName("constructor") && isValidSceneName("toString"), "scene name validation");
  const emptyScenes = {};
  check(getScene(emptyScenes, "constructor") === undefined && getScene(emptyScenes, "toString") === undefined, "getScene ignores Object.prototype");
  const ctorScene = { name: "constructor", camera_view: [1, 2, 3, -10, 0, 0, 0, 1] };
  const withCtor = setScene(emptyScenes, "constructor", ctorScene);
  check(getScene(withCtor, "constructor")?.camera_view[0] === 1, "setScene stores constructor safely");
  check(getScene(removeScene(withCtor, "constructor"), "constructor") === undefined, "removeScene deletes constructor safely");

  // Scene restore: exact ID, reloaded name fallback, extra/copy hidden, missing reported
  const liveReloaded = makeObject(makeSession("new-1", "5FJV", ["A"]));
  const liveExtra = makeObject(makeSession("copy-1", "5FJV_chain_A", ["A"]));
  const resScene = applySceneToObjects(
    [liveReloaded, liveExtra],
    {
      "old-1": { name: "5FJV", visible: true, layers: [{ ...liveReloaded.layers[0], opacity: 0.35 }] },
      "gone-1": { name: "4L0P", visible: true, layers: [] },
    },
    "old-1"
  );
  check(resScene.resolvedActiveSid === "new-1", "scene restore remaps active_session_id for reloaded object");
  check(resScene.objects[0].layers[0].opacity === 0.35 && resScene.objects[0].visible === true, "scene restore applies layers by name fallback");
  check(resScene.objects[1].visible === false && resScene.hiddenExtra === 1, "scene restore hides extra/copy object");
  check(resScene.missing.length === 1 && resScene.missing[0] === "4L0P", "scene restore reports missing object");

  // bgExplicit preserved in undo/redo snapshot
  const bgSnap: WorkbenchSnapshot = { ...origSceneSnap, bgColor: "#000000", bgExplicit: false };
  const bgUndo = popUndo(pushHistory(createEmptyHistory(), "bg", bgSnap), { ...bgSnap, bgExplicit: true, bgColor: "#ffffff" });
  check(bgUndo?.restored.bgExplicit === false, "undo preserves bgExplicit=false");

  // Coulombic ESP (PQR parsing, potential sign/recompute, color mapping, surface scoping, CLI)
  const pqrText = [
    "ATOM 1 OD1 ASP A 1 0.0 0.0 0.0 -0.80 1.52",
    "ATOM 2 NZ LYS A 2 20.0 0.0 0.0 +1.00 1.55",
  ].join("\n");
  check(hasPqrChargesInText(pqrText, "pqr") && !hasPqrChargesInText(pqrText, "pdb"), "hasPqrChargesInText checks PQR");
  const pqrAtoms = parsePqrAtoms(pqrText);
  check(pqrAtoms.length === 2 && pqrAtoms[0].charge === -0.8 && pqrAtoms[1].charge === 1.0, "parsePqrAtoms reads charges");
  const esp = computeCoulombPotentials(pqrAtoms);
  check(esp.hasCharges && esp.potentials[0] < 0 && esp.potentials[1] > 0, "Coulomb potentials have expected signs");
  check(coulombColor(-10) === "#e02424" && coulombColor(0) === "#ffffff" && coulombColor(10) === "#1d4ed8", "coulombColor endpoints");
  check(
    !resolveActiveLegends([{ visible: true, method: "cartoon", colorMethod: "coulomb" }], undefined, false).includes("coulomb"),
    "coulomb legend omitted on non-surface layer"
  );
  check(
    resolveActiveLegends([{ visible: true, method: "surface", colorMethod: "coulomb" }], undefined, false).includes("coulomb"),
    "coulomb legend shown on surface layer"
  );
  parses("color coulomb", (p) => p.type === "color" && p.colorMethod === "coulomb");
  parses("colour esp, 5FJV", (p) => p.type === "color" && p.colorMethod === "coulomb" && p.expr === "5FJV");

  // Glued HETATM10000 serials and first-model scoping in PQR parsing
  const gluedPqr = "HETATM10000 O HOH A 1 0.0 0.0 0.0 -0.834 1.768\n";
  check(hasPqrChargesInText(gluedPqr, "pqr"), "hasPqrChargesInText handles HETATM10000");
  const gluedAtoms = parsePqrAtoms(gluedPqr);
  check(gluedAtoms.length === 1 && gluedAtoms[0].serial === 10000 && gluedAtoms[0].charge === -0.834, "parsePqrAtoms handles HETATM10000");

  const multiModelPqr = [
    "MODEL 1",
    "ATOM 1 OD1 ASP A 1 0.0 0.0 0.0 0.00 1.52",
    "ENDMDL",
    "MODEL 2",
    "ATOM 1 OD1 ASP A 1 0.0 0.0 0.0 -0.80 1.52",
    "ENDMDL",
  ].join("\n");
  check(!hasPqrChargesInText(multiModelPqr, "pqr"), "hasPqrChargesInText ignores MODEL 2");
  check(parsePqrAtoms(multiModelPqr).length === 1 && parsePqrAtoms(multiModelPqr)[0].charge === 0, "parsePqrAtoms stops at ENDMDL");

  // Selection/chain scoping and preserving hidden surfaces in applyCoulombToLayers
  let cSeq = 0;
  const baseLayers = [
    { id: "c1", selection: "protein", method: "cartoon", colorMethod: "chain", opacity: 1, visible: true },
    { id: "s_hidden", selection: "hetatm", method: "surface", colorMethod: "element", opacity: 1, visible: false },
    { id: "s_vis", selection: "all", method: "surface", colorMethod: "chain", opacity: 1, visible: true },
  ];
  const allColored = applyCoulombToLayers(baseLayers, "all", "#0f0", () => `n${++cSeq}`);
  check(allColored[1].visible === false && allColored[1].colorMethod === "element", "color coulomb keeps hidden surface hidden");
  check(allColored[2].colorMethod === "coulomb", "color coulomb updates visible surface");
  const chainColored = applyCoulombToLayers(baseLayers, "chain A", "#0f0", () => `n${++cSeq}`);
  check(chainColored[1].visible === false && chainColored[2].colorMethod === "chain", "color coulomb, chain A leaves unrelated surfaces untouched");
  check(chainColored.length === 4 && chainColored[3].selection === "chain A" && chainColored[3].method === "surface" && chainColored[3].colorMethod === "coulomb", "color coulomb, chain A adds scoped surface layer");

  // CoM / Rg / Inertia commands, autocomplete, and summary formatter
  for (const cmd of ["com", "centerofmass", "rg", "inertia", "measure com", "measure rg", "measure inertia"]) {
    parses(cmd, (p) => p.type === "measure_inertia" && !p.expr && p.include_solvent === undefined && p.include_hetero === undefined);
  }
  parses("com chain A include_solvent=on include_hetero=1", (p) =>
    p.type === "measure_inertia" && p.expr === "chain A" && p.include_solvent === true && p.include_hetero === true);
  parses("measure rg 5FJV and chain B, include_hetero=off", (p) =>
    p.type === "measure_inertia" && p.expr === "5FJV and chain B" && p.include_hetero === false);
  for (const bad of ["com include_solvent=maybe", "rg bogus=1", "inertia include_hetero=on include_hetero=off"]) {
    rejects(bad);
  }
  check(completeConsoleInput("measure in", 10, ctx).matches.includes("inertia"), "measure inertia completion");
  check(completeConsoleInput("com include_s", 13, ctx).nextInput === "com include_solvent=", "com option completion");
  const mpSummary = formatMassPropertiesSummary({
    atom_count: 100,
    mass_weighted: true,
    unknown_mass_count: 0,
    total_mass: 1200.5,
    center_of_mass: [1.23, -2.34, 3.45],
    centroid: [1.23, -2.34, 3.45],
    rg: 14.56,
    inertia_tensor: [[1, 0, 0], [0, 2, 0], [0, 0, 3]],
    principal_moments: [100, 200, 300],
    principal_axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    mass_unit: "Da",
    inertia_unit: "Da·Å²",
    include_solvent: false,
    include_hetero: false,
    excluded_solvent: 12,
    excluded_hetero: 0,
  }, "4L0P");
  check(mpSummary.includes("4L0P:") && mpSummary.includes("CoM (1.23, -2.34, 3.45)") && mpSummary.includes("Rg 14.56 Å") && mpSummary.includes("excluded 12 solvent"), `mass props summary (got ${mpSummary})`);
}

function testMassRequestTracker(): void {
  const t = createMassRequestTracker();
  const first = t.start("s1");
  check(t.isBusy && t.isCurrent(first), "mass request starts busy");
  const second = t.start("s1");
  check(!t.isCurrent(first) && !t.finish(first) && t.isBusy, "superseded request cannot publish or clear busy");
  check(t.isCurrent(second) && t.finish(second) && !t.isBusy, "latest request publishes and clears busy");
  check(!t.finish(second), "finishing twice is inert");
  const third = t.start("s1");
  check(!t.cancelIfInvalid((id) => id === "other") && t.isCurrent(third), "unrelated object change keeps the request");
  check(t.cancelIfInvalid((id) => id === "s1") && !t.isBusy && !t.isCurrent(third), "changed structure cancels the request");
  const fourth = t.start("s2");
  check(t.cancelAll() && !t.isCurrent(fourth) && !t.cancelAll(), "reset cancels everything once");
}

function testTargetCamera(): void {
  const view = (z: number) => [0, 0, 0, z, 0, 0, 0, 1];
  check(resolveTargetCameraView(view(1), view(2), view(3))?.[3] === 1, "queued restore wins");
  check(resolveTargetCameraView(null, view(2), view(3))?.[3] === 2, "save mid-animation stores the end point");
  check(resolveTargetCameraView(null, null, view(3))?.[3] === 3, "camera at rest stores the live view");
  check(resolveTargetCameraView(null, null, []) === undefined && resolveTargetCameraView(null, undefined, undefined) === undefined, "viewer not ready");
  const source = view(4);
  const saved = resolveTargetCameraView(source, null, null)!;
  saved[3] = 9;
  check(source[3] === 4, "saved camera is a copy");
}

function testMovieAndMorph(): void {
  const near = (a: number, b: number) => Math.abs(a - b) < 1e-9;
  parses("roll", (p) => p.type === "roll" && p.action === "toggle" && p.axis === "y" && p.degPerSec === 30);
  parses("roll x, -45", (p) => p.type === "roll" && p.axis === "x" && p.degPerSec === -45);
  parses("roll stop", (p) => p.type === "roll" && p.action === "stop");
  parses("movie", (p) => p.type === "movie" && p.action === "play" && p.scenes.length === 0);
  parses("movie open state, closed, seconds=1.5 loop=on", (p) =>
    p.type === "movie" && p.action === "play" && p.scenes.join("|") === "open state|closed" && p.seconds === 1.5 && p.loop === true);
  parses("movie play a, b", (p) => p.type === "movie" && p.scenes.join("|") === "a|b");
  parses("movie stop", (p) => p.type === "movie" && p.action === "stop");
  parses("morph", (p) => p.type === "morph" && p.action === "start" && !p.objA);
  parses("morph 1AKE, 4AKE loop=on seconds=6", (p) =>
    p.type === "morph" && p.action === "start" && p.objA === "1AKE" && p.objB === "4AKE" && p.loop === true && p.seconds === 6);
  parses("morph 25%", (p) => p.type === "morph" && p.action === "seek" && p.fraction === 0.25);
  parses("morph pause", (p) => p.type === "morph" && p.action === "pause");
  for (const bad of ["roll w", "roll y 0", "roll y 9999", "roll y 1 2", "movie only", "movie a, b seconds=0",
    "movie a, b seconds=1e999", "movie a, b loop=maybe", "morph a", "morph a, b, c", "morph 150%", "morph a, b loop=on loop=off"]) {
    rejects(bad);
  }

  const rock = { kind: "rock", axis: "y" } as const;
  check(cameraMotionAngle(rock, 0) === 0 && Math.abs(cameraMotionAngle(rock, 7.3)) <= 12, "rock stays within its amplitude");
  check(near(cameraMotionAngle({ kind: "roll", axis: "x", degPerSec: -30 }, 2), -60), "roll angle");
  check(nextTourLeg(0, 3, false) === 1 && nextTourLeg(2, 3, false) === null && nextTourLeg(2, 3, true) === 0, "tour order");

  check(morphFraction(0, 4, false).t === 0 && morphFraction(4, 4, false).t === 1 && morphFraction(4, 4, false).done, "morph plays once");
  check(morphFraction(6, 4, true).t === 0.5 && morphFraction(8, 4, true).t === 0 && !morphFraction(400, 4, true).done, "looping morph goes back and forth");
  for (const t of [0, 0.1, 0.5, 0.83, 1]) {
    check(near(morphFraction(morphElapsed(t, 3), 3, false).t, t), `resume from scrubbed ${t}`);
  }

  const residue = (chain: string, resi: number, resn: string, names: string[], x: number) =>
    names.map((atom, i) => ({ chain, resi, resn, atom, x: x + i, y: 0, z: 0 }));
  const first = [...residue("A", 1, "ALA", ["N", "CA", "CB"], 0), ...residue("A", 2, "SER", ["CA", "CB", "OG"], 10),
    ...residue("A", 9, "HOH", ["O"], 50), ...residue("A", 3, "GLY", ["CA"], 20)];
  // Other order, other chain name, a mutation, a duplicate atom and a missing residue.
  const second = [...residue("B", 2, "CYS", ["CB", "CA", "OG"], 10), ...residue("B", 1, "ALA", ["CB", "CA", "N", "CA"], 0),
    ...residue("B", 9, "HOH", ["O"], 50)];
  const m = matchMorphAtoms(first, second);
  const named = m.pairs.map(([i, j]) => `${first[i].resi}${first[i].atom}:${second[j].resi}${second[j].atom}`).join(" ");
  check(named === "1N:1N 1CA:1CA 1CB:1CB 2CA:2CA 2CB:2CB", `morph atom pairing (got ${named})`);
  check(m.tracePairs === 2 && near(m.traceRmsd, Math.sqrt(0.5)), "morph trace RMSD");
  const shifted = matchMorphAtoms(first, first.map((a) => ({ ...a, z: 3 })));
  check(near(shifted.traceRmsd, 3), "morph trace RMSD is unfitted");
  check(matchMorphAtoms(first, [...second, ...residue("C", 1, "ALA", ["CA"], 0)]).pairs.length === 0, "ambiguous chains are not guessed");
  check(matchMorphAtoms([], []).pairs.length === 0, "empty morph");
}

function testSideChainMorph(): void {
  type P = [number, number, number];
  const rad = Math.PI / 180;
  const sub = (a: P, b: P): P => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const dist = (a: P, b: P) => Math.hypot(...sub(a, b));
  const unit = (v: P): P => v.map((x) => x / Math.hypot(...v)) as P;
  const cross = (a: P, b: P): P => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a: P, b: P) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  /** Point bonded to c with the given length, angle b-c-x and torsion a-b-c-x. */
  const place = (a: P, b: P, c: P, length: number, angle: number, torsion: number): P => {
    const bc = unit(sub(c, b));
    const n = unit(cross(sub(b, a), bc));
    const m = cross(n, bc);
    const [x, y, z] = [-Math.cos(angle * rad), Math.sin(angle * rad) * Math.cos(torsion * rad), Math.sin(angle * rad) * Math.sin(torsion * rad)];
    return [0, 1, 2].map((k) => c[k] + length * (x * bc[k] + y * m[k] + z * n[k])) as P;
  };
  const torsion = (a: P, b: P, c: P, d: P) => {
    const [u, v, w] = [sub(b, a), sub(c, b), sub(d, c)];
    return Math.atan2(Math.hypot(...v) * dot(u, cross(v, w)), dot(cross(u, v), cross(v, w))) / rad;
  };
  type Residue = { resn: string; xyz: Record<string, P>; altLoc?: string };
  const backbone = (): Record<string, P> => {
    const [N, CA, C]: P[] = [[-1.46, 0, 0], [0, 0, 0], [0.55, 1.42, 0]];
    return { N, CA, C, O: [1.77, 1.6, 0], CB: place(C, N, CA, 1.53, 110, -122) };
  };
  const leu = (chi1: number, chi2: number): Residue => {
    const x = backbone();
    x.CG = place(x.N, x.CA, x.CB, 1.53, 116, chi1);
    x.CD1 = place(x.CA, x.CB, x.CG, 1.52, 110, chi2);
    x.CD2 = place(x.CA, x.CB, x.CG, 1.52, 110, chi2 + 122);
    return { resn: "LEU", xyz: x };
  };
  const phe = (chi1: number, chi2: number): Residue => {
    const x = backbone();
    x.CG = place(x.N, x.CA, x.CB, 1.5, 114, chi1);
    x.CD1 = place(x.CA, x.CB, x.CG, 1.39, 120, chi2);
    x.CD2 = place(x.CA, x.CB, x.CG, 1.39, 120, chi2 + 180);
    x.CE1 = place(x.CB, x.CG, x.CD1, 1.39, 120, 180);
    x.CE2 = place(x.CB, x.CG, x.CD2, 1.39, 120, 180);
    x.CZ = place(x.CG, x.CD1, x.CE1, 1.39, 120, 0);
    return { resn: "PHE", xyz: x };
  };
  const run = (start: Residue, end: Residue, skip: string[] = [], move: (p: P) => P = (p) => p) => {
    const names = Object.keys(start.xyz).filter((k) => end.xyz[k] && !skip.includes(k));
    const from = names.map((k) => start.xyz[k]);
    const to = names.map((k) => move(end.xyz[k]));
    const plan = buildMorphPlan(
      names.map((atom) => ({ chain: "A", resi: 1, resn: start.resn, atom, altLoc: start.altLoc, x: 0, y: 0, z: 0 })),
      Float64Array.from(from.flat()), Float64Array.from(to.flat()));
    const at = (t: number) => {
      const out = names.map(() => ({ x: NaN, y: NaN, z: NaN }));
      applyMorphFrame(out, plan, t);
      return Object.fromEntries(names.map((k, i) => [k, [out[i].x, out[i].y, out[i].z] as P]));
    };
    const exact = [[0, from], [1, to]].every(([t, want]) =>
      names.every((k, i) => (at(t as number)[k]).every((v, c) => v === (want as P[])[i][c])));
    const near1 = at(1 - 1e-9);
    const near0 = at(1e-9);
    const continuous = names.every((k, i) => dist(near1[k], to[i]) < 1e-5 && dist(near0[k], from[i]) < 1e-5);
    const linear = (t: number) => names.every((k, i) =>
      dist(at(t)[k], from[i].map((v, c) => v + t * (to[i][c] - v)) as P) < 1e-9);
    return { at, plan, exact, continuous, linear };
  };
  const stretch = (xyz: Record<string, P>, ref: Record<string, P>, bonds: string) =>
    Math.max(...bonds.split(" ").map((b) => b.split("-")).map(([i, j]) => Math.abs(dist(xyz[i], xyz[j]) - dist(ref[i], ref[j]))));
  const ts = [0.1, 0.25, 0.5, 0.75, 0.9];

  const rotamer = run(leu(-65, 175), leu(60, 60));
  const leuBonds = "CA-CB CB-CG CG-CD1 CG-CD2 CA-CG CB-CD1 CB-CD2 CD1-CD2";
  check(rotamer.plan.sideChains.length === 1 && rotamer.exact && rotamer.continuous, "rotamer change: ends exact and continuous");
  check(ts.every((t) => stretch(rotamer.at(t), leu(-65, 175).xyz, leuBonds) < 1e-6), "rotamer change keeps bond lengths and angles");
  const mid = rotamer.at(0.5);
  check(Math.abs(torsion(mid.N, mid.CA, mid.CB, mid.CG) + 2.5) < 1e-6, "chi1 is half way at the midpoint");
  const wrapped = run(leu(170, 60), leu(-170, 60)).at(0.5);
  check(Math.abs(Math.abs(torsion(wrapped.N, wrapped.CA, wrapped.CB, wrapped.CG)) - 180) < 1e-6, "torsions take the short way round");

  const ring = run(phe(-60, 90), phe(180, 20));
  const ringBonds = "CB-CG CG-CD1 CG-CD2 CD1-CE1 CD2-CE2 CE1-CZ CE2-CZ CG-CZ CD1-CE2";
  check(ring.plan.sideChains.length === 1 && ring.exact && ring.continuous, "aromatic side chain turns");
  check(ts.every((t) => stretch(ring.at(t), phe(-60, 90).xyz, ringBonds) < 1e-6), "aromatic ring stays rigid");

  // Equivalent atoms named the other way round: the short turn is taken and the end picture is exact.
  const swapNames = (r: Residue, pairs: string[][]): Residue => {
    const xyz = { ...r.xyz };
    for (const [i, j] of pairs) if (xyz[i]) [xyz[i], xyz[j]] = [xyz[j], xyz[i]];
    return { ...r, xyz };
  };
  const ringPairs = [["CD1", "CD2"], ["CE1", "CE2"], ["HD1", "HD2"]];
  const acid = (resn: "ASP" | "GLU", chi: number): Residue => {
    const x = backbone();
    x.CG = place(x.N, x.CA, x.CB, 1.52, 113, -65);
    const [a, b, c, o] = resn === "ASP" ? ["CA", "CB", "CG", "OD"] : ["CB", "CG", "CD", "OE"];
    if (resn === "GLU") x.CD = place(x.CA, x.CB, x.CG, 1.52, 113, 175);
    x[`${o}1`] = place(x[a], x[b], x[c], 1.25, 118, chi);
    x[`${o}2`] = place(x[a], x[b], x[c], 1.25, 118, chi + 180);
    return { resn, xyz: x };
  };
  const withH = (r: Residue): Residue => ({ ...r, xyz: { ...r.xyz,
    HD1: place(r.xyz.CB, r.xyz.CG, r.xyz.CD1, 0.95, 120, 0), HD2: place(r.xyz.CB, r.xyz.CG, r.xyz.CD2, 0.95, 120, 0) } });
  const spin = (r: ReturnType<typeof run>, axis: string[], lead: string) => {
    const chi = (t: number) => { const p = r.at(t); return torsion(p[axis[0]], p[axis[1]], p[axis[2]], p[lead]); };
    let total = 0;
    for (let k = 1; k <= 20; k += 1) { const d = chi(k / 20) - chi((k - 1) / 20); total += Math.abs(d - 360 * Math.round(d / 360)); }
    return total;
  };
  const flips: Array<[string, Residue, Residue, string[][], string[], string]> = [
    ["PHE", phe(-60, 85), phe(-60, 95), ringPairs, ["CA", "CB", "CG"], "CD1"],
    ["TYR", { ...phe(-60, 85), resn: "TYR" }, { ...phe(-60, 95), resn: "TYR" }, ringPairs, ["CA", "CB", "CG"], "CD1"],
    ["PHE with hydrogens", withH(phe(-60, 85)), withH(phe(-60, 95)), ringPairs, ["CA", "CB", "CG"], "CD1"],
    ["ASP", acid("ASP", -10), acid("ASP", 0), [["OD1", "OD2"]], ["CA", "CB", "CG"], "OD1"],
    ["GLU", acid("GLU", -10), acid("GLU", 0), [["OE1", "OE2"]], ["CB", "CG", "CD"], "OE1"],
  ];
  for (const [label, start, end, pairs, axis, lead] of flips) {
    const plain = run(start, end);
    const flipped = run(start, swapNames(end, pairs));
    check(Math.abs(spin(plain, axis, lead) - 10) < 1e-6 && Math.abs(spin(flipped, axis, lead) - 10) < 1e-6,
      `${label}: swapped names turn 10 degrees, not 170 (got ${spin(flipped, axis, lead).toFixed(1)})`);
    const last = flipped.at(1);
    check(Object.keys(end.xyz).every((k) => dist(last[k], end.xyz[k]) === 0), `${label}: the end shows the second structure exactly`);
    check(Object.keys(start.xyz).every((k) => dist(flipped.at(0)[k], start.xyz[k]) === 0), `${label}: the start is exact`);
    check(Object.keys(end.xyz).every((k) => dist(flipped.at(1 - 1e-9)[k], last[k]) < 1e-5), `${label}: no jump at the end`);
    check(flipped.plan.sideChains.length === 1, `${label}: still turns about its bonds`);
  }
  const beyond = run(phe(-60, 0), phe(-60, 100));
  check(Math.abs(spin(beyond, ["CA", "CB", "CG"], "CD1") - 80) < 1e-6, "a turn of 100 degrees becomes 80 the other way");
  const leuTurn = run(leu(-65, 0), leu(-65, 170));
  check(leuTurn.exact && Math.abs(spin(leuTurn, ["CA", "CB", "CG"], "CD1") - 170) < 1e-6, "LEU methyls are not interchangeable");
  const proton = (r: Residue): Residue => ({ ...r, xyz: { ...r.xyz, HD2: place(r.xyz.CB, r.xyz.CG, r.xyz.OD2, 0.97, 110, 0) } });
  const acidH = run(proton(acid("ASP", 0)), proton(acid("ASP", 170)));
  check(acidH.exact && Math.abs(spin(acidH, ["CA", "CB", "CG"], "OD1") - 170) < 1e-6, "a protonated acid keeps its oxygens apart");
  const halfRing = run(phe(-60, 0), phe(-60, 170), ["CE2"]);
  check(halfRing.exact, "an incomplete ring is not re-paired");
  const alt = run({ ...phe(-60, 85), altLoc: "A" }, swapNames(phe(-60, 95), ringPairs));
  check(alt.plan.sideChains.length === 0 && stretch(alt.at(0.5), phe(-60, 85).xyz, ringBonds) < 0.02, "a linear ring no longer collapses through a flip");
  const caller = Float64Array.from(Object.values(swapNames(phe(-60, 95), ringPairs).xyz).flat());
  const copy = caller.slice();
  buildMorphPlan(Object.keys(phe(0, 0).xyz).map((atom) => ({ chain: "A", resi: 1, resn: "PHE", atom, x: 0, y: 0, z: 0 })),
    Float64Array.from(Object.values(phe(-60, 85).xyz).flat()), caller);
  check(caller.every((v, i) => v === copy[i]), "the caller's coordinates are not modified");

  // Everything that cannot be rebuilt reliably moves exactly as before.
  const turned = run(leu(-65, 175), leu(60, 60), [], ([x, y, z]) => [-y + 20, x, z + 3]);
  check(turned.plan.sideChains.length === 1 && turned.exact && turned.continuous, "side chain follows a turning backbone");
  const falls = (label: string, r: ReturnType<typeof run>) =>
    check(r.plan.sideChains.length === 0 && r.exact && ts.every(r.linear), `${label} stays linear`);
  // A single residue has no trace body, so its fallback is plain linear motion in space.
  falls("missing CB", run(leu(-65, 175), leu(60, 60), ["CB"]));
  falls("missing CG", run(leu(-65, 175), leu(60, 60), ["CG"]));
  falls("missing backbone N", run(leu(-65, 175), leu(60, 60), ["N"]));
  falls("alternate location", run({ ...leu(-65, 175), altLoc: "A" }, leu(60, 60)));
  check(run({ ...leu(-65, 175), altLoc: " " }, leu(60, 60)).plan.sideChains.length === 1, "a blank altLoc is not an alternate location");
  const pro = (pucker: number): Residue => {
    const x = backbone();
    x.CD = [-1.9, -1.2, -0.75];
    x.CG = [-0.85, -2 + pucker, -1.5];
    x.CB = [0.3, -1.1, -1.05];
    return { resn: "PRO", xyz: x };
  };
  falls("proline ring", run(pro(0), pro(0.4)));
  const broken = phe(180, 20);
  broken.xyz.CZ = [9, 9, 9];
  falls("ring bonded in one structure only", run(phe(-60, 90), broken));
  // Disulfide: both partners stay linear so the bond between them cannot open.
  const cys = (dx: number, chi: number) => {
    const x = backbone();
    x.SG = place(x.N, x.CA, x.CB, 1.81, 114, chi);
    return Object.entries(x).map(([atom, p]) => ({ atom, p: [p[0] + dx, p[1], p[2]] as P }));
  };
  const sg = cys(0, -60).find((a) => a.atom === "SG")!.p;
  const pair = (chi: number, partner: P) => [
    ...cys(0, chi).map((a) => ({ ...a, resi: 1 })),
    ...cys(30, -60).map((a) => ({ ...a, resi: 2, p: a.atom === "SG" ? partner : a.p })),
  ];
  const linkedPair = pair(-60, [sg[0], sg[1], sg[2] - 2.03]);
  const coords = (v: Array<{ p: P }>) => Float64Array.from(v.flatMap((a) => a.p));
  const cystine = buildMorphPlan(
    linkedPair.map((a) => ({ chain: "A", resi: a.resi, resn: "CYS", atom: a.atom, x: 0, y: 0, z: 0 })),
    coords(linkedPair), coords(linkedPair));
  check(cystine.sideChains.length === 0, "disulfide-linked side chains stay linear");
}

function testRigidMorph(): void {
  type P = [number, number, number];
  type A = { chain: string; resi: number; resn: string; atom: string };
  const turn = (p: P, axis: P, deg: number, about: P = [0, 0, 0], shift: P = [0, 0, 0]): P => {
    const q = axisAngleToQuat(axis, (deg * Math.PI) / 180);
    const r = rotatePointByQuat({ x: p[0] - about[0], y: p[1] - about[1], z: p[2] - about[2] }, q);
    return [r[0] + about[0] + shift[0], r[1] + about[1] + shift[1], r[2] + about[2] + shift[2]];
  };
  const dist = (a: P, b: P) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  const flat = (v: P[]) => Float64Array.from(v.flat());
  const frame = (atoms: A[], from: P[], to: P[], t: number) => {
    const out = from.map(() => ({ x: 0, y: 0, z: 0 }));
    const plan = buildMorphPlan(atoms.map((a) => ({ ...a, x: 0, y: 0, z: 0 })), flat(from), flat(to));
    applyMorphFrame(out, plan, t);
    return { plan, at: out.map((o): P => [o.x, o.y, o.z]) };
  };
  /** Largest change of any distance between atoms of the same group. */
  const strain = (from: P[], now: P[], same: (i: number, j: number) => boolean) => {
    let worst = 0;
    for (let i = 0; i < from.length; i += 1) {
      for (let j = 0; j < i; j += 1) if (same(i, j)) worst = Math.max(worst, Math.abs(dist(from[i], from[j]) - dist(now[i], now[j])));
    }
    return worst;
  };
  const helix = (chain: string, n: number, origin: P = [0, 0, 0]) => ({
    atoms: Array.from({ length: n }, (_, i): A => ({ chain, resi: i + 1, resn: "ALA", atom: "CA" })),
    xyz: Array.from({ length: n }, (_, i): P => [
      origin[0] + 2.3 * Math.cos(i * 1.745) + 4 * Math.sin(i / 7), origin[1] + 2.3 * Math.sin(i * 1.745), origin[2] + 1.5 * i]),
  });

  // A whole-body turn: linear interpolation would collapse it onto the axis at the midpoint.
  const one = helix("A", 60);
  for (const deg of [30, 120, 179]) {
    const to = one.xyz.map((p) => turn(p, [1, 2, 3], deg, [5, 5, 5], [30, -10, 4]));
    for (const t of [0.25, 0.5, 0.9]) {
      const { at, plan } = frame(one.atoms, one.xyz, to, t);
      check(plan.bodies.length === 1 && strain(one.xyz, at, () => true) < 1e-9, `rigid turn of ${deg} keeps every distance at ${t}`);
    }
  }
  const half = frame(one.atoms, one.xyz, one.xyz.map((p) => turn(p, [0, 0, 1], 80)), 0.5).at;
  check(Math.abs(strain(half, one.xyz.map((p) => turn(p, [0, 0, 1], 40)), () => true)) < 1e-9, "half way is half the angle");

  // Hinge: 60 residues stay, 40 turn by 70 degrees about the residue between them.
  const two = helix("A", 100);
  const hinge = two.xyz[60];
  const bent = two.xyz.map((p, i) => (i < 60 ? p : turn(p, [1, 0, 0], 70, hinge)));
  const mid = frame(two.atoms, two.xyz, bent, 0.5);
  check(mid.plan.bodies.length === 2, `two domains (got ${mid.plan.bodies.length})`);
  const drift = Math.max(...two.xyz.slice(0, 55).map((p, i) => dist(p, mid.at[i])));
  check(drift < 0.01, `the static domain does not move (got ${drift})`);
  check(strain(two.xyz, mid.at, (i, j) => Math.min(i, j) >= 65) < 0.01, "the moving domain stays rigid");
  check(strain(two.xyz, mid.at, (i, j) => Math.abs(i - j) === 1) < 0.3, "the chain stays connected at the hinge");

  // Separate chains: each is rigid, a static one stays put and a ligand follows its chain.
  const b = helix("B", 40, [25, 0, 0]);
  const ligand: P[] = [[27, 4, 20], [28.4, 4, 20], [29.1, 5.2, 20], [28.4, 6.4, 20.5]];
  const atoms = [...one.atoms, ...b.atoms, ...ligand.map((_, i): A => ({ chain: "L", resi: 900, resn: "LIG", atom: `C${i}` }))];
  const start = [...one.xyz, ...b.xyz, ...ligand];
  const end = start.map((p, i) => (i < 60 ? p : turn(p, [0, 1, 0], 100, [25, 0, 30], [10, 0, 0])));
  const complex = frame(atoms, start, end, 0.5);
  check(Math.max(...one.xyz.map((p, i) => dist(p, complex.at[i]))) < 1e-9, "static chain stays put");
  check(strain(start, complex.at, (i, j) => Math.min(i, j) >= 60) < 1e-9, "moving chain keeps its ligand rigidly attached");

  // Exact ends, including unrelated per-atom noise, and no NaN in between.
  const noisy = bent.map((p, i): P => [p[0] + Math.sin(i * 7), p[1] + Math.cos(i * 3), p[2]]);
  check(strain(noisy, frame(two.atoms, two.xyz, noisy, 1).at, () => true) === 0 && dist(noisy[7], frame(two.atoms, two.xyz, noisy, 1).at[7]) === 0, "end is exact");
  check(dist(two.xyz[7], frame(two.atoms, two.xyz, noisy, 0).at[7]) === 0, "start is exact");
  const almost = frame(two.atoms, two.xyz, noisy, 1 - 1e-9).at;
  check(Math.max(...noisy.map((p, i) => dist(p, almost[i]))) < 1e-5, "frames approach the end continuously");

  // Undetermined rotations fall back to linear motion.
  const line = [0, 1, 2, 3, 4].map((i): P => [i, 0, 0]);
  const lineEnd = line.map((p): P => [0, p[0], 6]);
  const ids = [0, 1, 2, 3, 4];
  check(fitRigid(flat(line), flat(lineEnd), ids) === null, "collinear atoms give no rotation");
  check(fitRigid(flat(line), flat(lineEnd), [0, 1]) === null && fitRigid(flat(line.map((): P => [1, 1, 1])), flat(line), ids) === null, "too few or coincident atoms give no rotation");
  const fallback = frame(helix("A", 5).atoms, line, lineEnd, 0.5);
  check(fallback.plan.bodies.length === 0 && fallback.at.every((p, i) => dist(p, [i / 2, i / 2, 3]) < 1e-12), "degenerate sets move linearly");
  const mirrored = fitRigid(flat(one.xyz), flat(one.xyz.map((p): P => [-p[0], p[1], p[2]])), one.xyz.map((_, i) => i));
  check(!mirrored || Math.abs(Math.hypot(...mirrored.q) - 1) < 1e-9, "mirror images still give a proper rotation");
  check(frame([], [], [], 0.5).at.length === 0, "empty plan");
}

function testInteractionResults(): void {
  const a = { sid: "s1", chain: "A", seq: 3, icode: "B", resname: "ASP", name: "OD2", altloc: "A", x: 1, y: 0, z: 0 };
  const b = { sid: "s2", chain: "B", seq: 4, resname: "LYS", name: "NZ", x: 0, y: 2, z: 1 };
  const pair = { a, b, distance: 2.45, angle: null };
  const lines: InteractionLine[] = Array.from({ length: INTERACTION_LIMIT + 1 }, (_, i) => ({
    kind: "hbonds", pair: { ...pair, distance: 4 - i / 1000 },
  }));
  const focus = lines[0];
  const closest = lines[lines.length - 1];
  const clash: InteractionLine = { kind: "clashes", pair: { ...pair, overlap: 0.75, severity: "severe" } };
  lines.push(clash);
  const shown = selectInteractionLines(lines, { ...focus });
  check(shown.length === INTERACTION_LIMIT && shown.includes(focus) && shown.includes(closest) && shown.includes(clash),
    "cap preserves selected pair, closest contacts and severe clashes");
  check(!shown.includes(lines[1]) && lines[0] === focus && !selectInteractionLines(lines, { ...focus, pair }).includes(focus),
    "cap does not mutate results or reintroduce an absent focus");
  check(atomLabel(a) === "A:ASP3B.OD2@A", "atom labels include insertion code and conformer");
  const csv = interactionCsv("hbonds", lines.map((line) => line.pair));
  check(csv.trim().split("\r\n").length === lines.length + 1 && csv.includes("4,,,,,\r\n"),
    "CSV includes all results and leaves missing angles blank");
  const [hbHeader, hbRow] = interactionCsv("hbonds", [{
    ...pair, angle: 151.25, h_distance: 1.9, method: "calculated", assumptions: ["his_tautomer", "direction"],
    category: "backbone-sidechain",
  }]).split("\r\n");
  check(hbHeader.endsWith("distance_A,angle_deg,h_distance_A,method,assumptions,category") &&
    hbRow.endsWith("2.45,151.25,1.9,calculated,his_tautomer;direction,backbone-sidechain"),
    `hbonds CSV states method and assumptions (got ${hbRow})`);
  check(interactionCsv("clashes", [clash.pair]).includes("2.45,0.75,severe"), "CSV includes overlap and severity");
  const probe = {
    count: 1, inter_chain: 1, intra_chain: 0, min_distance: 2.45, mean_distance: 2.45, severe: 1, moderate: 0, max_overlap: 0.75,
    method: "all_atom" as const, engine: "probe" as const, clashscore: 2.386634844868735, clashscore_clashes: 12, clashscore_atoms: 5028,
    hydrogens: { source: "reduce" as const, existing: 0, added: 2452, removed: 0, flips_allowed: false, flipped: [] }, without_hydrogens: ["LIG"],
  };
  const [clHeader, clRow] = interactionCsv("clashes", [{ ...clash.pair, a: { ...a, added: true } }], probe).split("\r\n");
  check(clHeader.startsWith("session_a,atom_a,session_b,atom_b,distance_A,overlap_A,severity,method,engine,clashscore") &&
    clHeader.split(",").length === clRow.split(",").length && clRow.includes("severe,all_atom,probe,2.386634844868735,OD2,"),
    `clash CSV states method and unrounded Clashscore (got ${clRow})`);
  check(formatInteractionSummary("clashes", [clash.pair], probe).includes("Clashes [all atoms, Probe] · 1 pair") &&
    formatInteractionSummary("clashes", [clash.pair], probe).includes("Clashscore 2.39 (12 clashes / 5,028 atoms"), "clash summary shows the Clashscore");
  const systemFormat = Number.prototype.toLocaleString;
  try {
    Number.prototype.toLocaleString = function (locale, options) { return systemFormat.call(this, locale ?? "tr-TR", options); };
    check(formatInteractionSummary("clashes", [clash.pair], probe).includes("Clashscore 2.39 (12 clashes / 5,028 atoms") &&
      clashCaveats(probe).some((t) => t.includes("2,452 hydrogens")), "counts do not follow the number format of the system");
  } finally {
    Number.prototype.toLocaleString = systemFormat;
  }
  const fallback = { ...probe, method: "heavy" as const, engine: "built-in" as const, clashscore: null, hydrogens: undefined,
    fallback_code: "probe_missing", fallback_message: "Probe is not installed." };
  check(!formatInteractionSummary("clashes", [clash.pair], fallback).includes("Clashscore") &&
    clashCaveats(fallback)[0].startsWith("All-atom analysis was not possible: Probe is not installed.") &&
    clashCaveats(fallback).some((t) => t.includes("not a MolProbity Clashscore")), "a failed all-atom analysis never shows a score");
  check(clashCaveats(probe).some((t) => t.includes("Calculated, not observed")) && clashCaveats(probe).some((t) => t.includes("No hydrogens on LIG")),
    "added hydrogens and missing coverage are stated");
  check(clashBasis({ ...clash.pair, a: { ...a, added: true }, assumptions: ["bond_distance"] }).includes("unrecorded bond, hydrogen placed by Reduce"),
    "clash tooltip explains notes and added hydrogens");
  const escaped = interactionCsv("saltbridges", [{ ...pair, a: { ...a, chain: '=A,"B' } }]);
  check(escaped.includes(`"'=A,""B:`), "CSV escapes quotes and guards against formula evaluation");

  const start = { x: 1, y: 0, z: 0, label: "A", atom: a };
  const end = { x: 0, y: 1, z: 0, label: "B", atom: b };
  const legacy = { a: start, b: end, distance: 2.45 };
  const torsion = { ...legacy, kind: "dihedral" as const, c: start, d: end, value: 60, visible: false };
  check(measurementLabel(legacy) === "2.45 Å" && measurementLabel(torsion) === "+60.00°" &&
    measurementLabel({ ...torsion, value: -60 }) === "-60.00°", "distance and signed torsion labels");
  check(measurementObjectIds(torsion).join(",") === "s1,s2", "deduplicated measurement ownership");
  const snapshot = snapOf([], "s1");
  snapshot.measurements = [{ ...torsion, objectIds: ["s1", "s2"] }];
  const copy = cloneSnapshot(snapshot).measurements[0];
  check(copy.visible === false && copy.c?.atom?.name === "OD2" && copy.d?.atom?.name === "NZ" &&
    copy.c.atom !== a && copy.d.atom !== b && copy.objectIds !== snapshot.measurements[0].objectIds &&
    copy.objectIds?.join(",") === "s1,s2", "history deep copies all points, atom references and ownership");
}


function testThemeAndConsoleOpacity(): void {
  // Detached console: fixed 95 % opacity; console font zoom clamped to 10-22px (default 11px).
  check(CONSOLE_OPACITY === 0.95, "detached console opacity fixed at 0.95");
  check(clampConsoleFontSize(null) === 11 && clampConsoleFontSize("") === 11 && clampConsoleFontSize("abc") === 11, "console font size default 11px");
  check(clampConsoleFontSize(4) === 10 && clampConsoleFontSize(99) === 22 && clampConsoleFontSize("-3") === 10, "console font size clamps to 10-22px");
  check(clampConsoleFontSize("14") === 14 && clampConsoleFontSize(13.6) === 14 && clampConsoleFontSize(NaN) === 11, "console font size parses and rounds");
  check(clampConsoleFontSize(CONSOLE_FONT_MAX + 1) === CONSOLE_FONT_MAX && clampConsoleFontSize(CONSOLE_FONT_MIN - 1) === CONSOLE_FONT_MIN, "console zoom steps stop at bounds");
  check(consoleLineHeight(11) === 16 && consoleLineHeight(22) === 32, "console line height scales from 11/16");
  // Themes: four options, dark default, legacy "light" -> "slate".
  check(THEME_OPTIONS.map((o) => o.id).join(",") === "dark,slate,sage,clay", "four themes in picker order");
  check(THEME_OPTIONS.map((o) => o.label).join("|") === "Dark Espresso|Studio Slate|Soft Sage|Warm Clay", "theme labels");
  check(parseTheme("light") === "slate", "legacy light theme maps to slate");
  check(parseTheme("sage") === "sage" && parseTheme("clay") === "clay" && parseTheme("dark") === "dark", "theme ids round-trip");
  check(parseTheme(null) === "dark" && parseTheme("x") === "dark" && parseTheme("") === "dark", "theme parse defaults to dark");
  check(!isLightTheme("dark") && isLightTheme("slate") && isLightTheme("sage") && isLightTheme("clay"), "isLightTheme");
  check(THEME_OPTIONS.every((o) => o.isLight === isLightTheme(o.id)), "THEME_OPTIONS isLight matches isLightTheme");
  // Viewer background: only the untouched default black is swapped, per theme.
  const backdrops: Record<string, string> = { dark: "#000000", slate: "#c5cad1", sage: "#c4cac2", clay: "#c2bab0" };
  for (const o of THEME_OPTIONS) {
    check(themedViewerBackground("#000000", o.id, false) === backdrops[o.id], `${o.id} default backdrop`);
    check(themedViewerBackground("#000000", o.id, true) === "#000000", `${o.id} keeps explicit black background`);
    check(themedViewerBackground("#1e3a5f", o.id, false) === "#1e3a5f", `${o.id} never swaps a custom background`);
  }
  check(["#c5cad1", "#c4cac2", "#c2bab0"].every((h) => isLightViewerBackground(h)), "daylight backdrops count as light for overlays");
  check(!isLightViewerBackground("#000000") && !isLightViewerBackground("#14110e") && isLightViewerBackground("#fff"), "viewer light-background test");
  check(isLightBackground("#f0eee9") && !isLightBackground("#000000"), "background luminance test");
  // Plotly chrome: every hex belongs to exactly one role; any theme -> any theme by role.
  const roleOf = new Map<string, string>();
  let roleConflict = false;
  for (const table of Object.values(PLOT_CHROME)) {
    for (const [role, hex] of Object.entries(table)) {
      const prev = roleOf.get(hex.toLowerCase());
      if (prev && prev !== role) roleConflict = true;
      roleOf.set(hex.toLowerCase(), role);
    }
  }
  check(!roleConflict, "plot chrome hex values map to a single role");
  check(THEME_OPTIONS.every((o) => PLOT_CHROME[o.id].paper === (o.id === "dark" ? "#120e0c" : o.swatch)), "plot paper matches each theme panel");
  check(Object.values(PLOT_CHROME).every((t) => Object.values(t).every((c) => c !== "#ffffff")), "plot chrome has no pure white");
  const layout = {
    paper_bgcolor: "#120e0c",
    plot_bgcolor: "#0C0908",
    font: { color: "#ece3dc" },
    title: { font: { color: "#f2eae4" } },
    xaxis: { gridcolor: "#29201b", linecolor: "#362b24", zerolinecolor: "#4a3b31" },
  };
  const data = [{ x: [1, 2], y: [3, 4], marker: { color: "#d9a06c" }, colorscale: [[0, "#120e0c"], [1, "#fff"]] }];
  const slateLayout = themePlotValue(layout, "slate");
  check(slateLayout.paper_bgcolor === "#cfd4da" && slateLayout.plot_bgcolor === "#e2e6eb" && slateLayout.font.color === "#2c333d" && slateLayout.title.font.color === "#111418" && slateLayout.xaxis.linecolor === "#818b98", "slate plot chrome applied");
  const sageLayout = themePlotValue(slateLayout, "sage");
  check(sageLayout.paper_bgcolor === "#d0d5ce" && sageLayout.xaxis.gridcolor === "#c3c9c1" && sageLayout.xaxis.zerolinecolor === "#6c766a", "slate -> sage by role");
  const clayLayout = themePlotValue(sageLayout, "clay");
  check(clayLayout.paper_bgcolor === "#cdc5bc" && clayLayout.plot_bgcolor === "#dfd9d1" && clayLayout.font.color === "#302721", "sage -> clay by role");
  const back = themePlotValue(clayLayout, "dark");
  check(JSON.stringify(back) === JSON.stringify({ ...layout, plot_bgcolor: "#0c0908" }), "clay -> dark restores the authored chrome");
  const clayData = themePlotValue(data, "clay");
  check(clayData[0].marker.color === "#d9a06c", "data palette colour untouched");
  check(clayData[0].colorscale === data[0].colorscale && clayData[0].x === data[0].x, "colorscale and data arrays passed through");
  check(layout.paper_bgcolor === "#120e0c", "themePlotValue does not mutate its input");
}

export function runV031SelfTest(): string {
  failures.length = 0;
  checks = 0;
  const sections: Array<[string, () => void]> = [
    ["commands", testCommandParsing],
    ["interaction-commands", testInteractionCommands],
    ["mass-request-tracker", testMassRequestTracker],
    ["target-camera", testTargetCamera],
    ["movie-morph", testMovieAndMorph],
    ["rigid-morph", testRigidMorph],
    ["side-chain-morph", testSideChainMorph],
    ["interaction-results", testInteractionResults],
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
    ["console-dock-sync", testConsoleDockAndSync],
    ["superpose-objects-splitter", testSuperposeObjectsSplitter],
    ["vmd-axes-flick-gpu", testVmdAxesFlickAndGpuCommand],
    ["pick-highlight-helpers", testPickHighlightHelpers],
    ["pick-selection", testPickSelection],
    ["theme-console-opacity", testThemeAndConsoleOpacity],
    ["secondary-structure-csv", () => {
      const residues = [{
        chain: "Long", seq: 13, icode: "A", resn: "PRO", ss: "P",
        bfactor: 95, raw_bfactor: 12, sasa: 0, rsa: 0,
      }];
      const native = {
        name: "mkdssp", status: "assigned", version: "4.6.1", model_id: "7",
        parameters: { min_pp_stretch: 3 },
      } as const;
      const [header, row] = residueProfileCsv({ residues, ss_method: native }, true);
      check(header.includes("ss_method,ss_status,dssp_version,ss_model_id"), "profile CSV method fields");
      check(row.startsWith("Long,13,A,PRO,P,95,0,0,mkdssp,assigned,4.6.1,7,"), "native identity and metrics");
      check(row.includes('"{""min_pp_stretch"":3}"'), "CSV parameters preserve JSON");
      check(row.endsWith(secondaryStructureMethodLabel(native)!), "CSV matches panel method");
      const fallback = { ...native, name: "eumbra_5state", status: "fallback", reason: 'failed, "test"' } as const;
      const estimate = residueProfileCsv({ residues, ss_method: fallback }, false)[1];
      check(estimate.includes('P,12,0,0,eumbra_5state,fallback,,7,"failed, ""test"""'), "fallback has no assigned DSSP version");
      check(estimate.endsWith(`,4.6.1,${secondaryStructureMethodLabel(fallback)}`), "attempted version and fallback label");
      check(residueProfileCsv({ residues }, false)[1].includes(",unknown,unknown,"), "older profiles have no assumed provenance");
    }],
    ["secondary-structure-label", () => {
      const label = (reason: string) => secondaryStructureMethodLabel({ name: "eumbra_5state", status: "fallback", reason });
      check(label("mkdssp_not_found")?.endsWith("mkdssp unavailable") === true, "missing mkdssp is labelled unavailable");
      check(label("mkdssp calculation failed (exit 1)")?.endsWith("mkdssp failed") === true, "failed mkdssp is labelled failed");
      const native = (status: "assigned" | "partial", missing: number, incomplete_backbone = 0) => ({
        name: "mkdssp" as const, status, version: "4.6.1", coverage: { assigned: 57, missing, incomplete_backbone },
      });
      const labels = [
        native("assigned", 0), native("partial", 5), { name: "eumbra_5state" as const, status: "fallback" as const, reason: "x" },
        { name: "mkdssp" as const, status: "failed" as const }, { name: "mkdssp" as const, status: "pending" as const },
      ].map(secondaryStructureMethodLabel);
      check(new Set(labels).size === labels.length, "complete, partial, estimated, failed and running DSSP read differently");
      check(labels[1]?.includes("partial, 5 residues missing") === true, "a partial result names the number of missing residues");
      check(secondaryStructureNeedsAttention(native("partial", 5)) && !secondaryStructureNeedsAttention(native("assigned", 0)), "only an incomplete result is marked");
      check(secondaryStructureMethodNote(native("assigned", 0, 2))?.startsWith("2 residue(s)") === true, "skipped residues are explained");
      check(secondaryStructureMethodNote(native("assigned", 0)) === undefined, "a complete result needs no note");
      const row = residueProfileCsv({ residues: [], ss_method: native("partial", 5) }, false);
      check(row.length === 1, "no row is invented for a missing residue");
    }],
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
