/**
 * Self-contained unit checks for Eumbra v0.3.0 selection parser, object-prefix routing,
 * command grammar, and console autocomplete. Zero Node-only imports so `tsc -b` stays clean.
 */
import { completeConsoleInput } from "./autocomplete";
import {
  computeCameraFitView,
  computeOrientQuaternion,
  easeOutCubic,
  interpolateView,
  rotatePointByQuat,
  slerpQuaternion,
} from "./cameraMath";
import { parseCommand } from "./commands";
import { applyNonDestructiveColor } from "./layerStyling";
import {
  extractSingleChainTarget,
  parseSelectionExpr,
  resolveObjectPrefixExpr,
  validateSelectionExpr,
} from "./selection";
import {
  MAX_WORKBENCH_HISTORY,
  createEmptyHistory,
  diffSessionsForBackendSync,
  popRedo,
  popUndo,
  pushHistory,
  resolveUndoRedoShortcut,
  type WorkbenchSnapshot,
} from "./workbenchHistory";
import type { EditorSessionSummary } from "../types/api";

function assert(cond: unknown, msg: string): void {
  if (!cond) {
    throw new Error(`Assertion failed: ${msg}`);
  }
}

export function runV030SelfTest(): string {
  // 1. Selection validation catches invalid terms like 'ss' or bare 'A'
  const badSs = validateSelectionExpr("ss");
  assert(!badSs.ok && badSs.error.includes("Unknown selection term"), "Expected 'ss' to fail");

  const badBareChain = validateSelectionExpr("A");
  assert(!badBareChain.ok, "Expected bare 'A' to fail validation");

  const badChainArg = validateSelectionExpr("chain");
  assert(!badChainArg.ok, "Expected bare 'chain' without ID to fail");

  const badParens = validateSelectionExpr("(chain A");
  assert(!badParens.ok, "Expected unclosed paren to fail");

  const okNamed = validateSelectionExpr("iface", {
    namedSelections: {
      iface: {
        name: "iface",
        expr: "chain A",
        residues: [{ chain: "A", seq: 10, icode: "" }],
        visible: true,
      },
    },
  });
  assert(okNamed.ok, "Expected named selection 'iface' to validate");

  const slashParsed = parseSelectionExpr("//B/10-12");
  assert(slashParsed.chain === "B", "Expected //B/10-12 chain to be B");
  assert(
    Array.isArray(slashParsed.resi) && slashParsed.resi.length === 3,
    "Expected //B/10-12 resi [10,11,12]"
  );

  // 2. Single-chain extraction & object-prefix resolution
  assert(extractSingleChainTarget("chain A") === "A", "Expected single chain A");
  assert(extractSingleChainTarget("(chain B)") === "B", "Expected parenthesized chain B");
  assert(extractSingleChainTarget("/C") === "C", "Expected /C -> C");
  assert(extractSingleChainTarget("chain A and resi 10") === null, "Subset with resi is not single chain");
  assert(extractSingleChainTarget("chain A+B") === null, "Multi-chain is not single chain");

  const loadedObjs = [
    { sessionId: "s1", name: "2I0F" },
    { sessionId: "s2", name: "2I0F_chain_A" },
  ];
  const rExact = resolveObjectPrefixExpr("2I0F", loadedObjs, "s2");
  assert(rExact.targetSid === "s1" && rExact.innerExpr === "all", "Exact object route");

  const rAnd = resolveObjectPrefixExpr("2I0F and chain B", loadedObjs, "s2");
  assert(rAnd.targetSid === "s1" && rAnd.innerExpr === "chain B", "Object and chain route");

  const rChild = resolveObjectPrefixExpr("2I0F_chain_A and resi 5-10", loadedObjs, "s1");
  assert(
    rChild.targetSid === "s2" && rChild.innerExpr === "resi 5-10",
    "Longest object name should win before shorter prefix"
  );

  const rSlashObj = resolveObjectPrefixExpr("/2I0F//B/10-20", loadedObjs, "s2");
  assert(
    rSlashObj.targetSid === "s1" && rSlashObj.innerExpr === "chain B and resi 10-20",
    "Slash macro /2I0F//B/10-20 routing"
  );

  // 3. Command parsing (color/colour, create/extract, split_chains, delete all, reinitialize)
  const c1 = parseCommand("color salmon, chain A");
  assert(
    c1.type === "color" &&
      c1.colorMethod === "solid" &&
      c1.solidColor === "#ff8888" &&
      c1.expr === "chain A" &&
      !c1.autoChainHighlight,
    "color salmon, chain A"
  );

  const c2 = parseCommand("colour blue, 2I0F and chain B");
  assert(
    c2.type === "color" &&
      c2.colorMethod === "solid" &&
      c2.solidColor === "#0044ff" &&
      c2.expr === "2I0F and chain B",
    "colour blue, 2I0F and chain B"
  );

  const c3 = parseCommand("color ss_5state, chain A");
  assert(
    c3.type === "color" && c3.colorMethod === "ss_vmd" && c3.expr === "chain A",
    "color ss_5state, chain A"
  );

  const cShort = parseCommand("colour chain A");
  assert(
    cShort.type === "color" && cShort.expr === "chain A" && cShort.autoChainHighlight === true,
    "colour chain A shorthand"
  );

  const cShortObj = parseCommand("colour 2I0F/A");
  assert(
    cShortObj.type === "color" && cShortObj.expr === "2I0F/A" && cShortObj.autoChainHighlight === true,
    "colour 2I0F/A shorthand"
  );

  const cScheme = parseCommand("color chain");
  assert(
    cScheme.type === "color" &&
      cScheme.colorMethod === "chain" &&
      cScheme.expr === "all" &&
      !cScheme.autoChainHighlight,
    "bare color chain scheme"
  );

  const cmdCreate = parseCommand("create domA, 2I0F and chain A");
  assert(cmdCreate.type === "create" && cmdCreate.name === "domA", "create command");

  const cmdExtract = parseCommand("extract domB, chain B");
  assert(cmdExtract.type === "extract" && cmdExtract.name === "domB", "extract command");

  const cmdSplit = parseCommand("split_chains 2I0F");
  assert(cmdSplit.type === "split_chains" && cmdSplit.target === "2I0F", "split_chains command");

  const cmdDelAll = parseCommand("delete all");
  assert(cmdDelAll.type === "delete" && cmdDelAll.target === "all", "delete all command");

  const cmdDelStar = parseCommand("delete *");
  assert(cmdDelStar.type === "delete" && cmdDelStar.target === "*", "delete * command");

  const cmdReinit = parseCommand("reinitialize");
  assert(cmdReinit.type === "reinitialize", "reinitialize command");

  // 4. Autocomplete
  const ac1 = completeConsoleInput("reinit", 6, { objectNames: ["2I0F"], selectionNames: [] });
  assert(ac1.nextInput === "reinitialize ", "autocomplete reinitialize");

  const ac2 = completeConsoleInput("split_ch", 8, { objectNames: ["2I0F"], selectionNames: [] });
  assert(ac2.nextInput === "split_chains ", "autocomplete split_chains");

  const ac3 = completeConsoleInput("delete al", 9, { objectNames: ["2I0F"], selectionNames: [] });
  assert(ac3.nextInput === "delete all", "autocomplete delete all");

  // 5. Camera math: easing, SLERP shortest-path, view interpolation, PCA orient & fit
  assert(easeOutCubic(0) === 0 && easeOutCubic(1) === 1, "easeOutCubic endpoints");
  assert(easeOutCubic(0.5) > 0.5, "easeOutCubic decelerates at end");

  const qIdent: [number, number, number, number] = [0, 0, 0, 1];
  const s90 = Math.SQRT1_2;
  const qRotZ90: [number, number, number, number] = [0, 0, s90, s90];
  const qAnti: [number, number, number, number] = [0, 0, -s90, -s90];
  const qMid = slerpQuaternion(qIdent, qRotZ90, 0.5);
  const qMidAnti = slerpQuaternion(qIdent, qAnti, 0.5);
  const dotMid =
    qMid[0] * qMidAnti[0] +
    qMid[1] * qMidAnti[1] +
    qMid[2] * qMidAnti[2] +
    qMid[3] * qMidAnti[3];
  assert(Math.abs(dotMid) > 0.9999, "SLERP takes shortest path for antipodal quaternions");

  const interpMid = interpolateView([0, 0, 0, 10, 0, 0, 0, 1], [10, -4, 2, 20, 0, 0, s90, s90], 0.5);
  assert(
    Math.abs(interpMid[0] - 5) < 1e-6 &&
      Math.abs(interpMid[1] + 2) < 1e-6 &&
      Math.abs(interpMid[3] - 15) < 1e-6,
    "interpolateView lerps position and zoom"
  );
  const interpEased = interpolateView(
    [0, 0, 0, 10, 0, 0, 0, 1],
    [10, -4, 2, 20, 0, 0, s90, s90],
    easeOutCubic(0.5)
  );
  assert(Math.abs(interpEased[0] - 8.75) < 1e-6, "eased interpolateView uses easeOutCubic");

  // Rod rotated 45deg in XY plane: PCA orient must align longest axis to screen +X (Var(X) > Var(Y) > Var(Z))
  const c45 = Math.cos(Math.PI / 4);
  const s45 = Math.sin(Math.PI / 4);
  const rodPoints = [-10, -5, 0, 5, 10].flatMap((u) =>
    [-2, 2].map((v) => ({
      x: u * c45 - v * s45,
      y: u * s45 + v * s45,
      z: v * 0.25,
    }))
  );
  const qOrient = computeOrientQuaternion(rodPoints);
  const orientedPts = rodPoints.map((p) => rotatePointByQuat(p, qOrient));
  const variance = (vals: number[]) => {
    const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
    return vals.reduce((a, v) => a + (v - mean) * (v - mean), 0) / vals.length;
  };
  const vx = variance(orientedPts.map((p) => p[0]));
  const vy = variance(orientedPts.map((p) => p[1]));
  const vz = variance(orientedPts.map((p) => p[2]));
  assert(vx > vy * 5 && vy > vz, `PCA orient expects Var(X) > Var(Y) > Var(Z), got ${vx}, ${vy}, ${vz}`);

  const fitView = computeCameraFitView(rodPoints, qIdent, { aspect: 800 / 600 });
  assert(
    fitView.view.length === 8 && fitView.view[7] === 1 && fitView.view[3] < 150,
    "computeCameraFitView fits atoms"
  );

  // 6. Unified Workbench Undo / Redo stack + backend diffing
  const makeSnap = (bg: string, objs: WorkbenchSnapshot["objects"] = []): WorkbenchSnapshot => ({
    objects: objs,
    activeSessionId: objs[0]?.session.session_id || "",
    selections: {},
    measurements: [],
    bgColor: bg,
    outlineMode: false,
    activePreset: "pymol",
    colorCounter: objs.length,
  });

  let stacks = createEmptyHistory();
  stacks = pushHistory(stacks, "Bg white", makeSnap("#000000"));
  stacks = pushHistory(stacks, "Bg gray", makeSnap("#ffffff"));
  assert(stacks.undoStack.length === 2 && stacks.redoStack.length === 0, "pushHistory adds entries");

  const u1 = popUndo(stacks, makeSnap("#222222"));
  assert(u1 !== null && u1.restored.bgColor === "#ffffff" && u1.label === "Bg gray", "popUndo restores last");
  const r1 = popRedo(u1!.stacks, makeSnap("#ffffff"));
  assert(r1 !== null && r1.restored.bgColor === "#222222", "popRedo re-applies undone state");

  let capped = createEmptyHistory();
  for (let i = 0; i < MAX_WORKBENCH_HISTORY + 10; i += 1) {
    capped = pushHistory(capped, `step-${i}`, makeSnap(`#${i}`));
  }
  assert(capped.undoStack.length === MAX_WORKBENCH_HISTORY, "history stack respects 50-entry cap");

  const dummySessA: EditorSessionSummary = {
    session_id: "sid-a",
    name: "2I0F",
    format: "pdb",
    editable: true,
    edited: false,
    source_path: "",
    can_undo: false,
    can_redo: false,
    history: [],
    warnings: [],
    counts: { atoms: 1, residues: 1, waters: 0, ligands: 0, hydrogens: 0 },
    chains: [],
    data: "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n",
  };
  const dummyObjA: WorkbenchSnapshot["objects"][0] = {
    session: dummySessA,
    baseColor: "#26e626",
    paletteIndex: 0,
    visible: true,
    labelMode: "none",
    layers: [],
    version: 1,
  };
  assert(
    diffSessionsForBackendSync([dummyObjA], [dummyObjA]) === null,
    "Identical sessions skip backend sync"
  );
  const diffRestore = diffSessionsForBackendSync([], [dummyObjA]);
  assert(
    diffRestore !== null && diffRestore.length === 1 && diffRestore[0].session_id === "sid-a",
    "Restoring deleted session emits backend sync payload"
  );

  // 7. Keyboard shortcut resolution: Command Console always routes to Workbench Undo/Redo
  const consoleTargetEmpty = {
    isConsoleInput: true,
    tagName: "INPUT",
    inputType: "text",
    textValue: "",
  };
  const consoleTargetTyping = {
    isConsoleInput: true,
    tagName: "INPUT",
    inputType: "text",
    textValue: "color salmon, chain A",
  };
  assert(
    resolveUndoRedoShortcut({
      key: "z",
      code: "KeyZ",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: consoleTargetEmpty,
    }) === "undo",
    "Ctrl+Z in empty console input triggers Workbench undo"
  );
  assert(
    resolveUndoRedoShortcut({
      key: "Z",
      code: "KeyZ",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: consoleTargetTyping,
    }) === "undo",
    "Ctrl+Z (including CapsLock) inside console input overrides native text undo"
  );
  assert(
    resolveUndoRedoShortcut({
      key: "y",
      code: "KeyY",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: consoleTargetTyping,
    }) === "redo",
    "Ctrl+Y inside console input triggers Workbench redo"
  );
  assert(
    resolveUndoRedoShortcut({
      key: "Z",
      code: "KeyZ",
      ctrlKey: false,
      metaKey: true,
      shiftKey: true,
      target: consoleTargetTyping,
    }) === "redo",
    "Cmd+Shift+Z inside console input triggers Workbench redo"
  );
  assert(
    resolveUndoRedoShortcut({
      key: "ы",
      code: "KeyZ",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: consoleTargetTyping,
    }) === "undo",
    "KeyZ layout-independent code triggers Workbench undo"
  );

  // Other text inputs only skip Workbench Undo/Redo when user has non-empty text there
  assert(
    resolveUndoRedoShortcut({
      key: "z",
      code: "KeyZ",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: { isConsoleInput: false, tagName: "INPUT", inputType: "text", textValue: "2I0F" },
    }) === null,
    "Ctrl+Z inside non-empty search/filter input preserves native text undo"
  );
  assert(
    resolveUndoRedoShortcut({
      key: "z",
      code: "KeyZ",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: { isConsoleInput: false, tagName: "INPUT", inputType: "text", textValue: "" },
    }) === "undo",
    "Ctrl+Z inside empty FetchBox input triggers Workbench undo"
  );
  assert(
    resolveUndoRedoShortcut({
      key: "z",
      code: "KeyZ",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: { isConsoleInput: false, tagName: "INPUT", inputType: "checkbox", textValue: "on" },
    }) === "undo",
    "Ctrl+Z while checkbox is focused still triggers Workbench undo"
  );
  assert(
    resolveUndoRedoShortcut({
      key: "y",
      code: "KeyY",
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      target: { isConsoleInput: false, tagName: "INPUT", inputType: "range", textValue: "0.75" },
    }) === "redo",
    "Ctrl+Y while opacity range slider is focused still triggers Workbench redo"
  );

  // 8. End-to-end multi-step Undo/Redo round-trip (Load -> Color -> Delete all -> Undo -> Undo -> Redo)
  const snapLoaded = makeSnap("#000000", [
    {
      ...dummyObjA,
      layers: [
        {
          id: "l1",
          selection: "protein",
          method: "cartoon",
          colorMethod: "chain",
          solidColor: "#26e626",
          opacity: 1,
          visible: true,
        },
      ],
    },
  ]);
  snapLoaded.cameraView = [1, 2, 3, -40, 0, 0, 0, 1];

  const snapColored = makeSnap("#000000", [
    {
      ...snapLoaded.objects[0],
      layers: [{ ...snapLoaded.objects[0].layers[0], colorMethod: "solid", solidColor: "#ff8888" }],
    },
  ]);
  snapColored.cameraView = [1, 2, 3, -40, 0, 0, 0, 1];

  const snapDeleted = makeSnap("#000000", []);
  snapDeleted.cameraView = [1, 2, 3, -40, 0, 0, 0, 1];

  let fullStacks = createEmptyHistory();
  fullStacks = pushHistory(fullStacks, "Color salmon", snapLoaded);
  fullStacks = pushHistory(fullStacks, "Delete all", snapColored);

  const undoDelAll = popUndo(fullStacks, snapDeleted);
  assert(
    undoDelAll !== null &&
      undoDelAll.restored.objects.length === 1 &&
      undoDelAll.restored.objects[0].layers[0].solidColor === "#ff8888" &&
      undoDelAll.restored.cameraView?.[3] === -40,
    "Undo Delete All restores molecule, solid salmon layer, and cameraView"
  );
  const syncAfterUndoDelAll = diffSessionsForBackendSync(
    snapDeleted.objects,
    undoDelAll!.restored.objects
  );
  assert(
    syncAfterUndoDelAll !== null && syncAfterUndoDelAll.length === 1,
    "Undo Delete All schedules backend session restoration"
  );

  const undoColor = popUndo(undoDelAll!.stacks, undoDelAll!.restored);
  assert(
    undoColor !== null &&
      undoColor.restored.objects[0].layers[0].colorMethod === "chain",
    "Second Undo restores original chain color scheme"
  );

  const redoColor = popRedo(undoColor!.stacks, undoColor!.restored);
  assert(
    redoColor !== null &&
      redoColor.restored.objects[0].layers[0].solidColor === "#ff8888",
    "Redo re-applies solid salmon coloring"
  );

  // 9. Non-destructive chain coloring preserves 5-chain parent (5FJV) without cutting atoms/layers
  const pentamerObj: WorkbenchSnapshot["objects"][0] = {
    session: {
      ...dummySessA,
      session_id: "sid-5fjv",
      name: "5FJV",
      counts: { atoms: 50, residues: 5, waters: 0, ligands: 0, hydrogens: 0 },
      chains: ["A", "B", "C", "D", "E"].map((c) => ({
        name: c,
        residues: [{ seq: 1, icode: "", resn: "ALA", code: "A", het: false, water: false }],
      })),
    },
    baseColor: "#26e626",
    paletteIndex: 0,
    visible: true,
    labelMode: "none",
    layers: [
      {
        id: "base-prot",
        selection: "protein",
        method: "cartoon",
        colorMethod: "chain",
        solidColor: "#26e626",
        opacity: 1,
        visible: true,
      },
    ],
    version: 1,
  };
  let nextLayerSeq = 1;
  const afterTealA = applyNonDestructiveColor(
    pentamerObj,
    "solid",
    "#00bfa5",
    "chain A",
    () => `layer-${nextLayerSeq++}`
  );
  assert(afterTealA.session.chains.length === 5, "5FJV retains all 5 chains");
  assert(
    afterTealA.layers.length === 2 && afterTealA.layers[0].selection === "protein",
    "Parent 'protein' layer must NOT be mutated with 'and not (chain A)'"
  );
  assert(
    afterTealA.layers[1].selection === "chain A" && afterTealA.layers[1].solidColor === "#00bfa5",
    "Scoped chain A teal layer added non-destructively"
  );
  const recoloredA = applyNonDestructiveColor(
    afterTealA,
    "solid",
    "#ff8888",
    "chain A",
    () => `layer-${nextLayerSeq++}`
  );
  assert(
    recoloredA.layers.length === 2 && recoloredA.layers[1].solidColor === "#ff8888",
    "Re-coloring chain A updates existing scoped layer in place"
  );

  // Undo restores exact prior single-layer state
  const snapPentBase = makeSnap("#000000", [pentamerObj]);
  const snapPentTeal = makeSnap("#000000", [afterTealA]);
  const pentHist = pushHistory(createEmptyHistory(), "Color chain A teal", snapPentBase);
  const pentUndone = popUndo(pentHist, snapPentTeal);
  assert(
    pentUndone !== null &&
      pentUndone.restored.objects[0].layers.length === 1 &&
      pentUndone.restored.objects[0].session.chains.length === 5,
    "Undo restores pre-color 5FJV layers cleanly"
  );

  // 10. Session console commands & autocomplete
  const cmdSaveSess = parseCommand('save_session "C:/work/my complex.eumbra"');
  assert(
    cmdSaveSess.type === "save_session" && cmdSaveSess.path === "C:/work/my complex.eumbra",
    "save_session command parses quoted path"
  );
  const cmdLoadSess = parseCommand("load_session C:/work/my.eumbra");
  assert(
    cmdLoadSess.type === "load_session" && cmdLoadSess.path === "C:/work/my.eumbra",
    "load_session command parses path"
  );
  const acSess = completeConsoleInput("save_sess", 9, { objectNames: ["5FJV"], selectionNames: [] });
  assert(acSess.nextInput === "save_session ", "autocomplete save_session");

  return "v030SelfTest: all assertions passed";
}
