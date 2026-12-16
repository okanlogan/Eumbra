import type { EditorResidue, WorkbenchRepLayer } from "../types/api";

export const WATER_RESNS = ["HOH", "WAT", "DOD", "H2O", "SOL", "TIP", "TIP3", "SPC"];
export const POCKET_SELECTION = "byres (protein within 4.5 of ligand)";

// Use the same exclusions as the viewer, even before a model is mounted.
type LigandSession = { chains: { residues: Pick<EditorResidue, "het" | "water" | "resn">[] }[] };

export function hasLigand(session: LigandSession) {
  return session.chains.some(chain => chain.residues.some(r => {
    const name = r.resn.trim().toUpperCase();
    return r.het && !r.water && name !== "MSE" && !WATER_RESNS.includes(name);
  }));
}

export function ligandPresetLayers(
  session: LigandSession, baseColor: string, paletteIndex: number, newId: () => string
): WorkbenchRepLayer[] {
  const found = hasLigand(session);
  const cartoon: WorkbenchRepLayer = {
    id: newId(), selection: "protein", method: "cartoon",
    colorMethod: paletteIndex === 0 ? "chain" : "solid",
    solidColor: baseColor, opacity: found ? 0.52 : 1, visible: true,
  };
  if (!found) return [cartoon];
  return [
    cartoon,
    { id: newId(), selection: POCKET_SELECTION, method: "stick", colorMethod: "element",
      solidColor: "#cbd5e1", opacity: 1, visible: true },
    { id: newId(), selection: "ligand", method: "ball_stick", colorMethod: "element",
      solidColor: "#ff9f1c", opacity: 1, visible: true },
  ];
}

export function isLigandLayer(layer: { selection: string }) {
  return ["ligand", "ligands", "organic", "hetatm"].includes(layer.selection.trim().toLowerCase());
}

export function ligandLayersVisible(layers: WorkbenchRepLayer[], visible: boolean): WorkbenchRepLayer[] {
  // Older sessions can contain both the preset and a duplicate Show layer.
  const seen = new Set<string>();
  return layers.flatMap(layer => {
    if (isLigandLayer(layer)) {
      if (layer.method === "ball_stick") {
        // Element-colored presets ignore the otherwise unused solid color.
        const style = JSON.stringify([layer.colorMethod, layer.opacity,
          layer.colorMethod === "element" ? null : layer.solidColor]);
        if (seen.has(style)) return [];
        seen.add(style);
      }
      return [{ ...layer, visible }];
    }
    if (layer.selection.trim().toLowerCase() === POCKET_SELECTION) return [{ ...layer, visible }];
    return [layer];
  });
}
