"""Superposition-independent C-alpha Local Distance Difference Test (lDDT)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

import gemmi
import numpy as np
from scipy.spatial import cKDTree

from ..core.structure_io import to_biopython
from .rmsd import _aligned_ca_pairs

DEFAULT_INCLUSION_RADIUS = 15.0
DEFAULT_THRESHOLDS: tuple[float, ...] = (0.5, 1.0, 2.0, 4.0)


@dataclass
class ChainLDDT:
    """Intra-chain C-alpha lDDT result for one matched Model -> Native chain pair."""

    model_chain: str
    native_chain: str
    lddt: float | None
    residue_count: int
    pair_count: int


@dataclass
class ComplexLDDTResult:
    """Global complex and per-chain C-alpha lDDT scores."""

    complex_lddt: float | None
    per_chain_lddt_mean: float | None
    per_chain_lddt_list: str
    per_chain: list[ChainLDDT] = field(default_factory=list)
    total_pairs: int = 0
    aligned_ca: int = 0


def _score_coords_ca_lddt(
    mod_xyz: np.ndarray,
    nat_xyz: np.ndarray,
    *,
    inclusion_radius: float = DEFAULT_INCLUSION_RADIUS,
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
) -> tuple[float | None, int]:
    """Compute C-alpha lDDT in [0, 1] using cKDTree sparse pairs (no O(N^2) matrix)."""
    n = len(nat_xyz)
    if n < 2 or len(mod_xyz) != n:
        return None, 0

    tree = cKDTree(nat_xyz)
    pair_idx = tree.query_pairs(r=float(inclusion_radius), output_type="ndarray")
    if len(pair_idx) == 0:
        return None, 0

    i_idx = pair_idx[:, 0]
    j_idx = pair_idx[:, 1]
    d_nat = np.linalg.norm(nat_xyz[i_idx] - nat_xyz[j_idx], axis=1)
    valid = d_nat > 1e-6
    if not np.any(valid):
        return None, 0

    i_idx = i_idx[valid]
    j_idx = j_idx[valid]
    d_nat = d_nat[valid]
    d_mod = np.linalg.norm(mod_xyz[i_idx] - mod_xyz[j_idx], axis=1)
    delta = np.abs(d_mod - d_nat)

    preserved = np.zeros(len(delta), dtype=np.float64)
    for thr in thresholds:
        preserved += (delta < float(thr)).astype(np.float64)
    preserved /= float(len(thresholds))
    return float(np.mean(preserved)), int(len(delta))


def _prep_polymer_centered(st: gemmi.Structure) -> tuple[gemmi.Structure, np.ndarray]:
    """Clone model 0 polymer-only structure and center around integer-rounded centroid for float64 safety."""
    clean = st.clone()
    if len(clean) > 1:
        del clean[1:]
    clean.setup_entities()
    clean.remove_hydrogens()
    clean.remove_ligands_and_waters()
    clean.remove_empty_chains()
    if len(clean) == 0 or len(clean[0]) == 0:
        return clean, np.zeros(3, dtype=np.float64)

    xyz = np.array(
        [a.pos.tolist() for ch in clean[0] for r in ch for a in r],
        dtype=np.float64,
    )
    shift = np.round(xyz.mean(axis=0)) if len(xyz) else np.zeros(3, dtype=np.float64)
    if np.any(shift != 0):
        for ch in clean[0]:
            for r in ch:
                for a in r:
                    a.pos = gemmi.Position(
                        a.pos.x - float(shift[0]),
                        a.pos.y - float(shift[1]),
                        a.pos.z - float(shift[2]),
                    )
    return clean, shift


def compute_ca_lddt(
    model_st: gemmi.Structure,
    native_st: gemmi.Structure,
    pairs: Iterable[tuple[str, str]],
    *,
    inclusion_radius: float = DEFAULT_INCLUSION_RADIUS,
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
) -> ComplexLDDTResult:
    """Compute global complex and per-chain C-alpha lDDT on matched chain pairs."""
    pair_list = list(pairs)
    if not pair_list:
        return ComplexLDDTResult(
            complex_lddt=None,
            per_chain_lddt_mean=None,
            per_chain_lddt_list="",
            per_chain=[],
            total_pairs=0,
            aligned_ca=0,
        )

    st_m, _ = _prep_polymer_centered(model_st)
    st_n, _ = _prep_polymer_centered(native_st)
    if len(st_m) == 0 or len(st_n) == 0 or len(st_m[0]) == 0 or len(st_n[0]) == 0:
        return ComplexLDDTResult(
            complex_lddt=None,
            per_chain_lddt_mean=None,
            per_chain_lddt_list="",
            per_chain=[],
            total_pairs=0,
            aligned_ca=0,
        )

    bio_m = to_biopython(st_m, "M")[0]
    bio_n = to_biopython(st_n, "N")[0]
    m_map = {c.id: c for c in bio_m}
    n_map = {c.id: c for c in bio_n}

    all_mod_blocks: list[np.ndarray] = []
    all_nat_blocks: list[np.ndarray] = []
    per_chain: list[ChainLDDT] = []
    chain_scores: list[float] = []

    for m_id, n_id in pair_list:
        ch_m = m_map.get(m_id)
        ch_n = n_map.get(n_id)
        if ch_m is None or ch_n is None:
            per_chain.append(ChainLDDT(m_id, n_id, None, 0, 0))
            continue

        cas_m, cas_n = _aligned_ca_pairs(ch_m, ch_n)
        if len(cas_m) < 2:
            per_chain.append(ChainLDDT(m_id, n_id, None, len(cas_m), 0))
            continue

        mod_xyz = np.asarray([a.get_coord() for a in cas_m], dtype=np.float64)
        nat_xyz = np.asarray([a.get_coord() for a in cas_n], dtype=np.float64)
        all_mod_blocks.append(mod_xyz)
        all_nat_blocks.append(nat_xyz)

        ch_lddt, ch_pairs = _score_coords_ca_lddt(
            mod_xyz,
            nat_xyz,
            inclusion_radius=inclusion_radius,
            thresholds=thresholds,
        )
        if ch_lddt is not None:
            chain_scores.append(ch_lddt)
        per_chain.append(ChainLDDT(m_id, n_id, ch_lddt, len(cas_m), ch_pairs))

    if not all_mod_blocks:
        return ComplexLDDTResult(
            complex_lddt=None,
            per_chain_lddt_mean=None,
            per_chain_lddt_list="",
            per_chain=per_chain,
            total_pairs=0,
            aligned_ca=0,
        )

    all_mod = np.vstack(all_mod_blocks)
    all_nat = np.vstack(all_nat_blocks)
    comp_lddt, comp_pairs = _score_coords_ca_lddt(
        all_mod,
        all_nat,
        inclusion_radius=inclusion_radius,
        thresholds=thresholds,
    )

    per_chain_mean = float(np.mean(chain_scores)) if chain_scores else None
    per_chain_str = "/".join(
        f"{c.lddt:.3f}" if c.lddt is not None else "—" for c in per_chain
    )

    return ComplexLDDTResult(
        complex_lddt=comp_lddt,
        per_chain_lddt_mean=per_chain_mean,
        per_chain_lddt_list=per_chain_str,
        per_chain=per_chain,
        total_pairs=comp_pairs,
        aligned_ca=len(all_mod),
    )
