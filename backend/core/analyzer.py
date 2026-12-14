"""Unified per-pair structural analysis orchestrator (decoupled TM-score vs RMSD engines)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from ..config import AppConfig
from ..engines.lddt import compute_ca_lddt
from ..engines.rmsd import _aligned_ca_pairs
from ..engines.sasa import compute_sasa
from ..engines.usalign import USALIGN_ENGINE
from .jobs import ChainRMSDResult, ChainResult, PairResult, ViewerPairCache
from .matcher import StructurePair
from .structure_io import load_structure, to_biopython
from .superpose import apply_transform, compute_optimal_rmsd, iterative_pruned_fit, kabsch, rmsd
from .topology import compute_subunit_topology


@dataclass
class _NoTMChain:
    """Stand-in for a USalign chain row when TM-score is skipped or unavailable."""

    model_chain: str
    native_chain: str
    tm_score: float | None = None
    auto_paired: bool = False
    aligned_len: int = 0
    core_rmsd: float | None = None


@dataclass(frozen=True)
class AnalysisOptions:
    """Which metrics a batch run computes. Kabsch RMSD is always computed: it defines the
    RMSD-optimal chain mapping that lDDT and the per-chain breakdown use."""

    tm: bool = True
    lddt: bool = True
    sasa: bool = True

    @classmethod
    def from_metrics(cls, metrics: list[str] | None) -> "AnalysisOptions":
        if metrics is None:
            return cls()
        m = {x.strip().lower() for x in metrics}
        return cls(tm="tm" in m, lddt="lddt" in m, sasa="sasa" in m)


def analyze_structure_pair(
    pair: StructurePair,
    work_dir: Path,
    cfg: AppConfig,
    options: AnalysisOptions | None = None,
) -> PairResult:
    """Run structure loading, USalign TM-score, decoupled float64 RMSD, lDDT and SASA for one pair.

    TM-score needs the USalign binary; when it is missing or fails, the pair still gets the
    built-in metrics (RMSD, lDDT, SASA) and a warning instead of failing as a whole.
    """
    opts = options or AnalysisOptions()
    native_loaded = load_structure(pair.native_path)
    model_loaded = load_structure(pair.model_path)

    warnings = list(dict.fromkeys(native_loaded.warnings + model_loaded.warnings))

    # 1. TM-score pipeline (exclusively USalign; optional)
    tm_res = None
    if opts.tm:
        try:
            tm_res = USALIGN_ENGINE.analyze_complex(model_loaded, native_loaded, work_dir, cfg)
            warnings.extend(tm_res.warnings)
        except Exception as exc:
            warnings.append(f"TM-score unavailable ({exc}); RMSD, lDDT and SASA were still computed.")

    # 2. Dedicated RMSD-optimal pipeline (completely independent of USalign's TM chain mapping)
    rmsd_rep = compute_optimal_rmsd(
        model_loaded.analysis_structure,
        native_loaded.analysis_structure,
        fit=True,
        objective="rmsd",
    )
    rmsd_pairs = list(rmsd_rep.pairs)
    rmsd_engine_used = "eumbra_kabsch_f64"

    complex_rmsd_val = rmsd_rep.complex_rmsd
    complex_pruned_val = rmsd_rep.pruned_rmsd
    complex_pruned_ca = rmsd_rep.pruned_ca
    complex_aligned_ca = rmsd_rep.aligned_ca
    rmsd_per_chain = list(rmsd_rep.per_chain)

    rmsd_by_pair = {(c.model_chain, c.native_chain): c for c in rmsd_per_chain}
    tm_pairs = [(c.model_chain, c.native_chain) for c in tm_res.chain_pairs] if tm_res else list(rmsd_pairs)
    mappings_diverge = tm_res is not None and set(tm_pairs) != set(rmsd_pairs)

    try:
        topology = compute_subunit_topology(
            model_loaded.analysis_structure, native_loaded.analysis_structure, rmsd_pairs
        )
    except Exception as exc:  # never fail a pair because of the schematic
        topology = None
        warnings.append(f"Subunit topology unavailable: {exc}")

    sasa_res = None
    if opts.sasa:
        try:
            sasa_res = compute_sasa(model_loaded, native_loaded, work_dir, cfg)
            warnings.extend(sasa_res.warnings)
        except Exception as exc:
            warnings.append(f"SASA computation failed: {exc}")

    lddt_res = None
    if opts.lddt:
        try:
            lddt_res = compute_ca_lddt(
                model_loaded.analysis_structure,
                native_loaded.analysis_structure,
                rmsd_pairs,
            )
        except Exception as exc:
            warnings.append(f"C-alpha lDDT computation failed: {exc}")

    lddt_by_pair = (
        {(c.model_chain, c.native_chain): c.lddt for c in lddt_res.per_chain}
        if lddt_res is not None
        else {}
    )

    # Per-chain TM list (under TM mapping), with fallback per-chain RMSD if mapping diverges
    bio_m = None
    bio_n = None
    chain_results: list[ChainResult] = []
    tm_chain_rows = tm_res.chain_pairs if tm_res is not None else [_NoTMChain(c.model_chain, c.native_chain) for c in rmsd_per_chain]
    for tm_ch in tm_chain_rows:
        nat_sasa = sasa_res.native.per_chain_sasa.get(tm_ch.native_chain) if sasa_res else None
        mod_sasa = sasa_res.model.per_chain_sasa.get(tm_ch.model_chain) if sasa_res else None
        matched_rmsd = rmsd_by_pair.get((tm_ch.model_chain, tm_ch.native_chain))
        if matched_rmsd is not None:
            ch_rmsd = matched_rmsd.rmsd
            ch_ca = matched_rmsd.aligned_ca
            ch_pruned = matched_rmsd.pruned_rmsd
            ch_pruned_ca = matched_rmsd.pruned_ca
        else:
            if bio_m is None or bio_n is None:
                bio_m = to_biopython(model_loaded.analysis_structure, "m")[0]
                bio_n = to_biopython(native_loaded.analysis_structure, "n")[0]
            cm, cn = _aligned_ca_pairs(bio_m[tm_ch.model_chain], bio_n[tm_ch.native_chain])
            if len(cm) >= 3:
                import numpy as np

                P = np.asarray([a.get_coord() for a in cm], dtype=np.float64)
                Q = np.asarray([b.get_coord() for b in cn], dtype=np.float64)
                Rc, tc = kabsch(P, Q)
                ch_rmsd = rmsd(apply_transform(P, Rc, tc), Q)
                pf = iterative_pruned_fit(P, Q)
                ch_pruned = pf.rmsd
                ch_pruned_ca = pf.retained
                ch_ca = len(cm)
            else:
                ch_rmsd = None
                ch_pruned = None
                ch_pruned_ca = 0
                ch_ca = len(cm)

        chain_results.append(
            ChainResult(
                model_chain=tm_ch.model_chain,
                native_chain=tm_ch.native_chain,
                tm_score=round(tm_ch.tm_score, 4) if tm_ch.tm_score is not None else None,
                rmsd=round(ch_rmsd, 4) if ch_rmsd is not None else None,
                lddt=round(lddt_by_pair[(tm_ch.model_chain, tm_ch.native_chain)], 4)
                if lddt_by_pair.get((tm_ch.model_chain, tm_ch.native_chain)) is not None
                else None,
                aligned_ca=ch_ca,
                native_sasa=round(nat_sasa, 2) if nat_sasa is not None else None,
                model_sasa=round(mod_sasa, 2) if mod_sasa is not None else None,
                auto_paired=tm_ch.auto_paired,
                tm_aligned_len=tm_ch.aligned_len,
                tm_core_rmsd=round(tm_ch.core_rmsd, 3) if tm_ch.core_rmsd is not None else None,
                pruned_rmsd=round(ch_pruned, 4) if ch_pruned is not None else None,
                pruned_ca=ch_pruned_ca,
            )
        )

    rmsd_chain_results = [
        ChainRMSDResult(
            model_chain=c.model_chain,
            native_chain=c.native_chain,
            rmsd=round(c.rmsd, 4),
            lddt=round(lddt_by_pair[(c.model_chain, c.native_chain)], 4)
            if lddt_by_pair.get((c.model_chain, c.native_chain)) is not None
            else None,
            pruned_rmsd=round(c.pruned_rmsd, 4),
            pruned_ca=c.pruned_ca,
            aligned_ca=c.aligned_ca,
        )
        for c in rmsd_per_chain
    ]

    per_chain_tms = [c.tm_score for c in tm_res.chain_pairs] if tm_res is not None else []
    per_chain_rmsds = [c.rmsd for c in rmsd_per_chain]
    nat_chain_sasas = list(sasa_res.native.per_chain_sasa.values()) if sasa_res else []
    mod_chain_sasas = list(sasa_res.model.per_chain_sasa.values()) if sasa_res else []

    tm_chain_mapping = ";".join(f"{m}->{n}" for m, n in tm_pairs)
    rmsd_chain_mapping = ";".join(f"{m}->{n}" for m, n in rmsd_pairs)
    tm_list_str = "/".join(f"{v:.3f}" for v in per_chain_tms)
    rmsd_list_str = "/".join(f"{v:.3f}" for v in per_chain_rmsds)

    res = PairResult(
        pair_id=pair.pair_id,
        category=pair.category,
        pdb_id=pair.pdb_id,
        native_path=str(pair.native_path),
        model_path=str(pair.model_path),
        status="ok",
        warnings=list(dict.fromkeys(warnings)),
        chain_count=max(len(chain_results), len(rmsd_chain_results)),
        complex_tm=round(tm_res.complex_tm, 4) if tm_res is not None else None,
        per_chain_tm_mean=round(mean(per_chain_tms), 4) if per_chain_tms else None,
        per_chain_tm_list=tm_list_str,
        complex_rmsd=round(complex_rmsd_val, 4),
        complex_pruned_rmsd=round(complex_pruned_val, 4),
        complex_pruned_ca=complex_pruned_ca,
        complex_aligned_ca=complex_aligned_ca,
        per_chain_rmsd_mean=round(mean(per_chain_rmsds), 4) if per_chain_rmsds else None,
        per_chain_rmsd_list=rmsd_list_str,
        rmsd_engine=rmsd_engine_used,
        complex_lddt=round(lddt_res.complex_lddt, 4)
        if lddt_res is not None and lddt_res.complex_lddt is not None
        else None,
        per_chain_lddt_mean=round(lddt_res.per_chain_lddt_mean, 4)
        if lddt_res is not None and lddt_res.per_chain_lddt_mean is not None
        else None,
        per_chain_lddt_list=lddt_res.per_chain_lddt_list if lddt_res is not None else "",
        native_complex_sasa=round(sasa_res.native.complex_sasa, 2) if sasa_res else None,
        model_complex_sasa=round(sasa_res.model.complex_sasa, 2) if sasa_res else None,
        native_per_chain_sasa_mean=round(mean(nat_chain_sasas), 2) if nat_chain_sasas else None,
        model_per_chain_sasa_mean=round(mean(mod_chain_sasas), 2) if mod_chain_sasas else None,
        native_interface_sasa=round(sasa_res.native.interface_sasa, 2) if sasa_res else None,
        model_interface_sasa=round(sasa_res.model.interface_sasa, 2) if sasa_res else None,
        native_norm_interface_sasa=round(sasa_res.native.norm_interface_sasa, 4) if sasa_res else None,
        sasa_engine=sasa_res.engine_used if sasa_res else "skipped",
        chain_mapping=tm_chain_mapping,
        tm_chain_mapping=tm_chain_mapping,
        rmsd_chain_mapping=rmsd_chain_mapping,
        mappings_diverge=mappings_diverge,
        chains=chain_results,
        rmsd_chains=rmsd_chain_results,
        topology=topology,
    )
    res._viewer_cache = ViewerPairCache(  # type: ignore[attr-defined]
        complex_tm_transform=tm_res.complex_transform if tm_res is not None else None,
        complex_rmsd_transform=(rmsd_rep.t, rmsd_rep.R),
        chain_transforms=dict(tm_res.chain_transforms) if tm_res is not None else {},
        native_structure=native_loaded.gemmi_structure,
        model_structure=model_loaded.gemmi_structure,
        native_warnings=list(native_loaded.warnings),
        model_warnings=list(model_loaded.warnings),
    )
    return res
