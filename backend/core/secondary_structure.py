"""Secondary-structure annotations shared by the Workbench and residue plots."""

from collections import OrderedDict
from dataclasses import dataclass
import subprocess
import threading

import gemmi

from ..engines.dssp import (
    DSSP_VERSION,
    DsspRuntime,
    ResidueKey,
    dssp_method,
    dssp_version,
    resolve_dssp,
    run_dssp,
)


@dataclass
class SecondaryStructure:
    assignments: dict[ResidueKey, str]
    method: dict

    def response(self) -> dict:
        return {
            "ss_method": self.method,
            "residues": [
                {"chain": chain, "seq": seq, "icode": icode, "ss": code}
                for (chain, seq, icode), code in self.assignments.items()
            ],
        }


_cache: OrderedDict[tuple[str, DsspRuntime], dict[ResidueKey, str]] = OrderedDict()
_cache_lock = threading.Lock()


def _protein_residues(st: gemmi.Structure):
    if len(st):
        for chain in st[0]:
            for residue in chain:
                if (
                    residue.entity_type in (gemmi.EntityType.Polymer, gemmi.EntityType.Unknown)
                    and gemmi.find_tabulated_residue(residue.name).is_amino_acid()
                ):
                    yield chain.name, residue


_BACKBONE = {"N", "CA", "C", "O"}


def _coverage(st: gemmi.Structure, assignments: dict[ResidueKey, str]) -> dict[str, int]:
    """Residues with and without an assignment; mkdssp skips those whose backbone is incomplete."""
    complete, incomplete = set(), set()
    for chain, residue in _protein_residues(st):
        key = (chain, residue.seqid.num, residue.seqid.icode.strip())
        (complete if _BACKBONE <= {atom.name for atom in residue} else incomplete).add(key)
    # Gemmi's table does not know every modified amino acid; in a polymer the backbone tells
    complete |= {
        (chain.name, residue.seqid.num, residue.seqid.icode.strip())
        for chain in (st[0] if len(st) else ()) for residue in chain
        if residue.entity_type == gemmi.EntityType.Polymer and _BACKBONE <= {atom.name for atom in residue}
    }
    return {
        "assigned": len(assignments),
        "missing": len(complete - assignments.keys()),
        "incomplete_backbone": len(incomplete - complete - assignments.keys()),
    }


def _estimate(st: gemmi.Structure) -> dict[ResidueKey, str]:
    """Built-in 5-state assignment, limited to residues with a complete backbone."""
    from .plots import compute_secondary_structure_5state

    approximate = compute_secondary_structure_5state(st)
    complete = {
        (chain, residue.seqid.num, residue.seqid.icode.strip())
        for chain, residue in _protein_residues(st)
        if _BACKBONE <= {atom.name for atom in residue}
    }
    return {key: value for key, value in approximate.items() if key in complete}


def annotate_secondary_structure(
    st: gemmi.Structure,
    runtime: DsspRuntime | None = None,
    *,
    defer_native: bool = False,
) -> SecondaryStructure:
    runtime = resolve_dssp() if runtime is None else runtime
    if next(_protein_residues(st), None) is None:
        return SecondaryStructure({}, dssp_method(st, runtime, "not_applicable"))
    if runtime.executable is None:
        return SecondaryStructure(
            _estimate(st), dssp_method(st, runtime, "fallback", reason="mkdssp_not_found"),
        )
    if defer_native:
        return SecondaryStructure({}, dssp_method(st, runtime, "pending"))

    from .plots import structure_content_fingerprint

    version = None
    try:
        version = dssp_version(runtime)
        if version != DSSP_VERSION:
            raise ValueError(f"mkdssp {DSSP_VERSION} is required")
        key = (structure_content_fingerprint(st), runtime)
        with _cache_lock:
            if key not in _cache:
                _cache[key] = run_dssp(st, runtime)
                if len(_cache) > 16:
                    _cache.popitem(last=False)
            _cache.move_to_end(key)
            assignments = dict(_cache[key])
        coverage = _coverage(st, assignments)
        details = {"version": version, "coverage": coverage}
        if coverage["missing"]:
            total = coverage["assigned"] + coverage["missing"]
            details["reason"] = f"mkdssp returned no assignment for {coverage['missing']} of {total} residues"
        return SecondaryStructure(assignments, dssp_method(
            st, runtime, "partial" if coverage["missing"] else "assigned", **details,
        ))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        reason = "mkdssp did not finish within the time limit" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        estimate = _estimate(st)
        if not estimate:
            return SecondaryStructure({}, dssp_method(st, runtime, "failed", version=version, reason=reason))
        return SecondaryStructure(estimate, dssp_method(
            st, runtime, "fallback", name="eumbra_5state", parameters={}, version=version, reason=reason,
        ))
