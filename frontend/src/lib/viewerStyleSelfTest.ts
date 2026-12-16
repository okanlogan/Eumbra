import type { WorkbenchObject, WorkbenchRepLayer } from "../types/api";
import { layerOwner, patchAtomStyle, styleChanges } from "./viewerStyle";

function check(ok: boolean, message: string) {
  if (!ok) throw new Error("Viewer style: " + message);
}

const base: WorkbenchRepLayer = {
  id: "main", selection: "protein", method: "ball_stick", colorMethod: "solid",
  solidColor: "#abcdef", opacity: 1, visible: true,
};
const surface: WorkbenchRepLayer = { ...base, method: "surface", id: "surface" };
const obj = { layers: [base, surface], baseColor: base.solidColor, version: 1 } as WorkbenchObject;
const edited = { ...obj, baseColor: "#ffffff", layers: [
  { ...base, solidColor: "#ffffff" }, { ...surface, opacity: 0.3 },
] };
check(styleChanges([obj], [edited])?.length === 2, "color and surface opacity use the fast path");
check(styleChanges([edited], [edited])?.length === 0, "unchanged styles");
for (const patch of [{ selection: "all" }, { visible: false }, { method: "line" as const }]) {
  check(styleChanges([obj], [{ ...obj, layers: [{ ...base, ...patch }, surface] }]) === null,
    "selection, visibility and representation changes require a rebuild");
}
check(styleChanges([obj], [{ ...obj, version: 2 }]) === null, "coordinate changes require a rebuild");

const style = (id: string) => ({ [layerOwner]: id, opacity: 1 });
const atoms = [
  { style: { stick: style("main"), sphere: style("other") } },
  { style: { stick: style("other"), sphere: style("main") } },
];
const model = {
  setStyle(spec: object, update: object, add: boolean) {
    check(add, "preserve unrelated representation channels");
    const { predicate } = spec as { predicate: (atom: typeof atoms[number]) => boolean };
    for (const atom of atoms.filter(predicate)) {
      for (const key of Object.keys(update) as Array<"stick" | "sphere">) {
        Object.assign(atom.style[key], (update as Record<string, object>)[key]);
      }
    }
  },
};
patchAtomStyle(model, "main", ["stick", "sphere"], { opacity: 0.5 });
check(atoms[0].style.stick.opacity === 0.5 && atoms[1].style.sphere.opacity === 0.5 &&
  atoms[0].style.sphere.opacity === 1 && atoms[1].style.stick.opacity === 1,
  "overlapping ball-and-stick styles retain independent owners");
