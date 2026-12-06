"""SASA and Interface SASA (half-BSA) engine via Biopython ShrakeRupley or optional VMD."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Bio.PDB.SASA import ShrakeRupley

from ..config import AppConfig, load_config
from ..core.structure_io import LoadedStructure, ensure_pdb, to_biopython
from .vmd import VMD_ENGINE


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


def _compute_single_vmd(loaded: LoadedStructure, out_dir: Path, prefix: str, cfg: AppConfig) -> SASASummary:
    bridge = ensure_pdb(loaded, out_dir, analysis_only=True, filename_prefix=prefix)
    comp_sasa, raw_per_chain = VMD_ENGINE.compute_sasa(bridge.pdb_path, cfg)
    per_chain = {
        bridge.chain_map_to_orig.get(ch_id, ch_id): val
        for ch_id, val in raw_per_chain.items()
    }
    sum_isolated = sum(per_chain.values())
    if len(per_chain) <= 1 or comp_sasa <= 0.0:
        interface_sasa = 0.0
        norm_iface = 0.0
    else:
        interface_sasa = max(0.0, (sum_isolated - comp_sasa) / 2.0)
        norm_iface = interface_sasa / comp_sasa
    return SASASummary(
        complex_sasa=comp_sasa,
        per_chain_sasa=per_chain,
        interface_sasa=interface_sasa,
        norm_interface_sasa=norm_iface,
    )


def compute_sasa(
    model_loaded: LoadedStructure,
    native_loaded: LoadedStructure,
    work_dir: Path,
    cfg: AppConfig | None = None,
) -> PairSASAResult:
    """Compute Per-Chain, Complex, and half-BSA Interface SASA for Native and Model."""
    cfg = cfg or load_config()
    warnings: list[str] = []

    if cfg.use_vmd_sasa:
        vmd_status = VMD_ENGINE.detect(cfg)
        if vmd_status.found:
            try:
                vmd_dir = work_dir / "vmd_sasa"
                nat_sum = _compute_single_vmd(native_loaded, vmd_dir, "n", cfg)
                mod_sum = _compute_single_vmd(model_loaded, vmd_dir, "m", cfg)
                return PairSASAResult(
                    native=nat_sum,
                    model=mod_sum,
                    engine_used="vmd",
                    warnings=warnings,
                )
            except Exception as exc:
                warnings.append(f"VMD SASA failed ({exc}); fell back to Biopython ShrakeRupley.")
        else:
            warnings.append("VMD SASA enabled in settings, but VMD was not found; used Biopython.")

    nat_sum = _compute_single_shrake_rupley(native_loaded, "native")
    mod_sum = _compute_single_shrake_rupley(model_loaded, "model")
    return PairSASAResult(
        native=nat_sum,
        model=mod_sum,
        engine_used="biopython",
        warnings=warnings,
    )
