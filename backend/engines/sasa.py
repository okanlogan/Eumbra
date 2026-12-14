"""Built-in SASA and Interface SASA (half-BSA) engine (Shrake-Rupley); no external binaries."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Bio.PDB.SASA import ShrakeRupley

from ..config import AppConfig
from ..core.structure_io import LoadedStructure, to_biopython


@dataclass
class SASASummary:
    complex_sasa: float
    per_chain_sasa: dict[str, float]
    interface_sasa: float  # (sum(per_chain) - complex) / 2  (half-BSA)
    norm_interface_sasa: float  # interface_sasa / complex_sasa


@dataclass
class PairSASAResult:
    native: SASASummary
    model: SASASummary
    engine_used: str
    warnings: list[str]


def _compute_single_shrake_rupley(loaded: LoadedStructure, struct_id: str) -> SASASummary:
    bio = to_biopython(loaded.analysis_structure, struct_id)
    model = bio[0]
    sr = ShrakeRupley()

    sr.compute(model, level="C")
    complex_sasa = float(sum(float(ch.sasa) for ch in model))

    per_chain: dict[str, float] = {}
    for chain in model:
        sr.compute(chain, level="C")
        per_chain[chain.id] = float(chain.sasa)

    sum_isolated = sum(per_chain.values())
    if len(per_chain) <= 1 or complex_sasa <= 0.0:
        interface_sasa = 0.0
        norm_iface = 0.0
    else:
        interface_sasa = max(0.0, (sum_isolated - complex_sasa) / 2.0)
        norm_iface = interface_sasa / complex_sasa
    return SASASummary(
        complex_sasa=complex_sasa,
        per_chain_sasa=per_chain,
        interface_sasa=interface_sasa,
        norm_interface_sasa=norm_iface,
    )


def compute_sasa(
    model_loaded: LoadedStructure,
    native_loaded: LoadedStructure,
    work_dir: Path | None = None,
    cfg: AppConfig | None = None,
) -> PairSASAResult:
    """Compute Per-Chain, Complex, and half-BSA Interface SASA for Native and Model.

    Built-in Shrake-Rupley only; ``work_dir`` and ``cfg`` are accepted for backward compatibility and ignored.
    """
    warnings: list[str] = []

    nat_sum = _compute_single_shrake_rupley(native_loaded, "native")
    mod_sum = _compute_single_shrake_rupley(model_loaded, "model")
    return PairSASAResult(
        native=nat_sum,
        model=mod_sum,
        engine_used="biopython",
        warnings=warnings,
    )
