"""Unified per-pair structural analysis orchestrator."""

from __future__ import annotations

from pathlib import Path
from statistics import mean

from ..config import AppConfig
from ..engines.rmsd import compute_rmsd
from ..engines.sasa import compute_sasa
from ..engines.usalign import USALIGN_ENGINE
from .jobs import ChainResult, PairResult
from .matcher import StructurePair
from .structure_io import load_structure
from .topology import compute_subunit_topology


def analyze_structure_pair(
    pair: StructurePair,
    work_dir: Path,
    cfg: AppConfig,
) -> PairResult:
    """Run structure loading, USalign TM-score, RMSD, and SASA for one Native/Model pair."""
    native_loaded = load_structure(pair.native_path)
    model_loaded = load_structure(pair.model_path)

    warnings = list(dict.fromkeys(native_loaded.warnings + model_loaded.warnings))

    tm_res = USALIGN_ENGINE.analyze_complex(model_loaded, native_loaded, work_dir, cfg)
    warnings.extend(tm_res.warnings)

    mapped_pairs = [(c.model_chain, c.native_chain) for c in tm_res.chain_pairs]
    rmsd_res = compute_rmsd(model_loaded, native_loaded, mapped_pairs, work_dir, cfg)
    warnings.extend(rmsd_res.warnings)

    try:
        topology = compute_subunit_topology(
            model_loaded.analysis_structure, native_loaded.analysis_structure, mapped_pairs
        )
    except Exception as exc:  # never fail a pair because of the schematic
        topology = None
        warnings.append(f"Subunit topology unavailable: {exc}")

    sasa_res = compute_sasa(model_loaded, native_loaded, work_dir, cfg)
    warnings.extend(sasa_res.warnings)

    chain_results: list[ChainResult] = []
    for tm_ch, rmsd_ch in zip(tm_res.chain_pairs, rmsd_res.per_chain):
        nat_sasa = sasa_res.native.per_chain_sasa.get(tm_ch.native_chain)
        mod_sasa = sasa_res.model.per_chain_sasa.get(tm_ch.model_chain)
        chain_results.append(
            ChainResult(
                model_chain=tm_ch.model_chain,
                native_chain=tm_ch.native_chain,
                tm_score=round(tm_ch.tm_score, 4),
                rmsd=round(rmsd_ch.rmsd, 4),
                aligned_ca=rmsd_ch.aligned_ca,
                native_sasa=round(nat_sasa, 2) if nat_sasa is not None else None,
                model_sasa=round(mod_sasa, 2) if mod_sasa is not None else None,
                auto_paired=tm_ch.auto_paired,
                tm_aligned_len=tm_ch.aligned_len,
                tm_core_rmsd=round(tm_ch.core_rmsd, 3) if tm_ch.core_rmsd is not None else None,
            )
        )

    per_chain_tms = [c.tm_score for c in tm_res.chain_pairs]
    per_chain_rmsds = [c.rmsd for c in rmsd_res.per_chain]
    nat_chain_sasas = list(sasa_res.native.per_chain_sasa.values())
    mod_chain_sasas = list(sasa_res.model.per_chain_sasa.values())

    chain_mapping = ";".join(f"{c.model_chain}->{c.native_chain}" for c in chain_results)
    tm_list_str = "/".join(f"{v:.3f}" for v in per_chain_tms)
    rmsd_list_str = "/".join(f"{v:.3f}" for v in per_chain_rmsds)

    return PairResult(
        pair_id=pair.pair_id,
        category=pair.category,
        pdb_id=pair.pdb_id,
        native_path=str(pair.native_path),
        model_path=str(pair.model_path),
        status="ok",
        warnings=list(dict.fromkeys(warnings)),
        chain_count=len(chain_results),
        complex_tm=round(tm_res.complex_tm, 4),
        per_chain_tm_mean=round(mean(per_chain_tms), 4) if per_chain_tms else None,
        per_chain_tm_list=tm_list_str,
        complex_rmsd=round(rmsd_res.complex_rmsd, 4),
        per_chain_rmsd_mean=round(mean(per_chain_rmsds), 4) if per_chain_rmsds else None,
        per_chain_rmsd_list=rmsd_list_str,
        rmsd_engine=rmsd_res.engine_used,
        native_complex_sasa=round(sasa_res.native.complex_sasa, 2),
        model_complex_sasa=round(sasa_res.model.complex_sasa, 2),
        native_per_chain_sasa_mean=round(mean(nat_chain_sasas), 2) if nat_chain_sasas else None,
        model_per_chain_sasa_mean=round(mean(mod_chain_sasas), 2) if mod_chain_sasas else None,
        native_interface_sasa=round(sasa_res.native.interface_sasa, 2),
        model_interface_sasa=round(sasa_res.model.interface_sasa, 2),
        native_norm_interface_sasa=round(sasa_res.native.norm_interface_sasa, 4),
        sasa_engine=sasa_res.engine_used,
        chain_mapping=chain_mapping,
        chains=chain_results,
        topology=topology,
    )
