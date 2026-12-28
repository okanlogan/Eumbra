/** Plain-language limits of `*_corrected` models, shared by Batch Analysis and Fovea 3D. */

import type { SubunitTopology } from "../types/api";

export interface CorrectionNotice {
  level: "warn" | "danger";
  title: string;
  text: string;
}

export const CORRECTION_SCOPE =
  "Corrected models only get the native's chain IDs. No subunit is moved or swapped in space.";

/**
 * `mappingsDiverge` alone is not a quaternary mismatch: symmetric assemblies have several equivalent
 * chain maps, and USalign and the RMSD engine may pick different ones for a perfect model.
 */
export function correctionNotice(
  topologyStatus: SubunitTopology["status"] | null | undefined,
  mappingsDiverge: boolean,
  equivalent: boolean | null = null,
  idsFrom: "RMSD" | "TM" = "RMSD"
): CorrectionNotice | null {
  if (topologyStatus === "quaternary_mismatch") {
    return {
      level: "danger",
      title: "Quaternary mismatch is not repaired",
      text:
        "After one rigid fit the complex still differs strongly from the native, in subunit placement, orientation or chain conformation. Correction only renames chain IDs, so Complex TM and Complex RMSD stay the same." +
        (mappingsDiverge && !equivalent ? ` The TM and RMSD chain maps also differ; chain IDs follow the ${idsFrom} map.` : ""),
    };
  }
  if (mappingsDiverge && equivalent) return null; // two names for the same symmetric arrangement
  if (mappingsDiverge) {
    return {
      level: "warn",
      title: "TM and RMSD chain maps differ",
      text:
        `Chain IDs follow the ${idsFrom} map. ` +
        (equivalent === false
          ? "The maps describe different arrangements: USalign superposes a part of the complex, the RMSD fit all of it."
          : "Symmetric assemblies can have several equivalent maps."),
    };
  }
  return null;
}
