"""What a `*_corrected` export did, as API metadata and as a note inside the written file.

"Corrected" means chain IDs were renamed to the native's. It never means a subunit was moved or
swapped in space: at most the whole model carries one rigid-body superposition (Fovea 3D exports).
"""

from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING, Any, Literal

import gemmi

from .chain_relabel import describe_mapping

if TYPE_CHECKING:
    from .jobs import PairResult

_REMARK = "REMARK 999 EUMBRA "
_FILE_KEYS = (
    "operation",
    "coordinate_frame",
    "subunits_moved",
    "chain_ids_renamed",
    "chain_id_objective",
    "topology_status",
    "quaternary_mismatch",
    "mappings_diverge",
    "tm_chain_mapping",
    "tm_map_auto_paired",
    "rmsd_chain_mapping",
    "rmsd_map_method",
    "rmsd_map_equivalents",
    "maps_equivalent",
)


def build_correction_report(
    pair: "PairResult | None",
    *,
    coordinate_frame: Literal["input_model", "workbench_session"],
    mapping: dict[str, str] | None = None,
    objective: str | None = None,
) -> dict[str, Any]:
    """``mapping=None`` means the caller saves chain IDs as they currently are (Workbench objects)."""
    status = (pair.topology or {}).get("status") if pair else None
    mismatch = None if status is None else status == "quaternary_mismatch"
    diverge = pair.mappings_diverge if pair else None
    # Chain pairs that USalign left out of the complex alignment and Eumbra completed (engines/usalign.py).
    auto = ";".join(f"{c.model_chain}->{c.native_chain}" for c in pair.chains if c.auto_paired) if pair else None
    detail = (pair.mapping_detail or {}) if pair else {}
    rmsd_map, tm_map = detail.get("rmsd") or {}, detail.get("tm") or {}
    equivalent = tm_map.get("equivalent_to_rmsd_map")
    by_position = tm_map.get("completed_by") == ["position"]
    warnings = []
    if mismatch:
        warnings.append(
            "Quaternary mismatch: after one rigid fit the complex still differs strongly from the native, in "
            "subunit placement, orientation or chain conformation. This file does not repair that. Only chain IDs were matched; no subunit was moved or swapped, so "
            "Complex TM is unchanged."
        )
    if diverge:
        warnings.append(
            "TM and RMSD chain maps differ, so the chain IDs depend on which map is used. "
            + (
                "Both describe the same arrangement: the complex is symmetric and the RMSD is the same within 0.1 A."
                if equivalent
                else "Symmetric assemblies can have several equivalent maps."
                if equivalent is None
                else "They are not equivalent: USalign superposes a part of the complex, the RMSD fit all of it."
            )
        )
    if auto:
        warnings.append(
            f"USalign aligned only part of the complex. Pairs {auto} of the TM map are not from its complex alignment: "
            + (
                "Eumbra added them by position after USalign's superposition, among chains of matching sequence."
                if by_position
                else "Eumbra added them from single-chain TM-scores."
            )
        )
    return {
        "operation": "chain_id_relabel",
        "coordinate_frame": coordinate_frame,
        "subunits_moved": False,
        "chain_ids_renamed": "as_saved" if mapping is None else describe_mapping(mapping) or "none",
        "chain_id_objective": objective,
        "topology_status": status,
        "quaternary_mismatch": mismatch,
        "mappings_diverge": diverge,
        "tm_chain_mapping": (pair.tm_chain_mapping or None) if pair else None,
        "tm_map_auto_paired": None if auto is None else auto or "none",
        "rmsd_chain_mapping": (pair.rmsd_chain_mapping or None) if pair else None,
        "rmsd_map_method": f"{rmsd_map['method']}, {'optimal' if rmsd_map['optimal'] else 'not proven optimal'}" if rmsd_map else None,
        "rmsd_map_equivalents": rmsd_map.get("equivalent_count"),
        "maps_equivalent": equivalent,
        "warnings": warnings,
    }


def _text(value: Any) -> str:
    return "unknown" if value is None else ("yes" if value else "no") if isinstance(value, bool) else str(value)


def annotate_pdb(st: gemmi.Structure, report: dict[str, Any]) -> None:
    """Add REMARK 999 lines, replacing those of an earlier corrected export."""
    lines = [
        # Chain IDs are case-sensitive: only fixed vocabulary is upper-cased.
        f"{k.upper()}: {_text(report[k]) if k == 'chain_ids_renamed' or '_map' in k else _text(report[k]).upper()}"
        for k in _FILE_KEYS
    ] + [f"WARNING: {w}" for w in report["warnings"]]
    remarks = [r for r in st.raw_remarks if not r.startswith(_REMARK)]
    for line in lines:
        remarks += [_REMARK + part for part in textwrap.wrap(line, 80 - len(_REMARK))]
    st.raw_remarks = remarks


def annotate_mmcif(doc: gemmi.cif.Document, report: dict[str, Any]) -> None:
    block = doc.sole_block()
    for key in _FILE_KEYS:
        block.set_pair(f"_eumbra_correction.{key}", gemmi.cif.quote(_text(report[key])))
    if report["warnings"]:
        block.set_pair("_eumbra_correction.warning", gemmi.cif.quote(" ".join(report["warnings"])))
