import { hasLigand, isLigandLayer, ligandLayersVisible, ligandPresetLayers } from "./ligandLayers";
import { applyMeasurementSnapshot, type DistanceMeasurement } from "./measurements";

function check(ok: boolean, message: string) {
  if (!ok) throw new Error(message);
}

const protein = { residues: [
  { resn: "ALA", het: false, water: false },
  { resn: "MSE", het: true, water: false },
  { resn: "HOH", het: true, water: true },
] };
const empty = { chains: [protein] };
const bound = { chains: [protein, { residues: [{ resn: "ATP", het: true, water: false }] }] };
let id = 0;
const newId = () => String(++id);
const fallback = ligandPresetLayers(empty, "#dddddd", 0, newId);
check(!hasLigand(empty) && fallback.length === 1 && fallback[0].visible &&
  fallback[0].method === "cartoon" && fallback[0].opacity === 1, "Apo preset must remain readable");
const layers = ligandPresetLayers(bound, "#dddddd", 1, newId);
check(hasLigand(bound) && layers.length === 3 && layers[0].opacity === 0.52, "Ligand in second chain");
const legacy = [...layers, { ...layers[2], id: newId(), selection: "HETATM", solidColor: "#fb7185" }];
const hidden = ligandLayersVisible(legacy, false);
check(hidden.length === 3 && hidden[0].visible && !hidden[1].visible && !hidden[2].visible,
  "Hide must also hide pocket sticks and eliminate duplicate legacy layers");
const visible = ligandLayersVisible(ligandLayersVisible(hidden, true), true);
check(visible.every(l => l.visible) && visible.filter(isLigandLayer).length === 1 &&
  visible[2].id === layers[2].id, "Show must be idempotent and retain the preset style");
check(!ligandLayersVisible([{ ...layers[2], selection: "hetatm" }], false)[0].visible,
  "Legacy-only layer must be recognized");
const custom = { ...layers[2], method: "stick" as const, id: newId(), selection: "organic" };
const restored = ligandLayersVisible(ligandLayersVisible([...legacy, custom], false), true);
check(restored.length === 4 && restored.some(l => l.id === custom.id && l.visible),
  "A distinct custom ligand representation must survive hide/show");

// Simulate the response callback of an outstanding measurement with unchanged coordinates.
let epoch = 0;
for (const operation of ["undo", "redo"]) {
  const before = epoch;
  const snapshot: DistanceMeasurement[] = [];
  let restored = false;
  applyMeasurementSnapshot(snapshot, () => { epoch++; }, values => {
    restored = values === snapshot && before !== epoch;
  });
  check(restored, operation + " must invalidate pending geometry before publishing measurements");
}
console.log("Ligand preset, visibility and measurement history checks passed");
