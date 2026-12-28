"""Rigid-body superposition (Kabsch) and globally optimal chain mapping for multi-chain structures.

Conventions used everywhere in Eumbra:

* ``kabsch(mobile, target)`` returns ``(R, t)`` such that ``mobile @ R.T + t`` is the least-squares
  superposition of ``mobile`` onto ``target`` (``x' = R x + t`` for a column vector). ``R`` is always a
  proper rotation (``det(R) == +1``); a reflection is never returned.
* Residue correspondence inside a chain pair comes from a BLOSUM62 global alignment, corrected by the residue
  numbers where they fit at least as well (``backend.engines.rmsd.match_residues``, also used for lDDT), so terminal tails present in only one
  structure (typical for AlphaFold models) are left unpaired instead of shifting the register.
* Chain mapping: ``backend.core.chain_mapping`` finds the assignment with the lowest complex C-alpha RMSD
  (``objective="rmsd"``, default) among chains of matching sequence and proves it optimal where it can.
  ``objective="tm"`` maximises a TM-like sum at the least-squares fit. That is not USalign's TM-score and not
  a proven optimum.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping

import gemmi
import numpy as np
from scipy.optimize import linear_sum_assignment

from .chain_mapping import (
    MIN_PAIR_ATOMS,
    MIN_PAIR_IDENTITY,
    EQUIVALENT_RMSD,
    ChainTrace,
    Compatibility,
    PairSums,
    chain_compatibility,
    chain_groups,
    search,
    trace,
)
from .structure_io import to_biopython

# TM-like objective: score every chain assignment when there are at most this many (e.g. 6 chains -> 720).
EXHAUSTIVE_LIMIT = 720
# Cap on anchor pairs for very large assemblies (anchors are tried largest-first).
MAX_ANCHORS = 400


def kabsch(mobile: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Optimal proper rotation + translation mapping ``mobile`` onto ``target`` (both ``(N, 3)``)."""
    P = np.asarray(mobile, dtype=np.float64)
    Q = np.asarray(target, dtype=np.float64)
    if P.shape != Q.shape or P.ndim != 2 or P.shape[1] != 3:
        raise ValueError(f"kabsch expects two (N, 3) arrays of equal shape, got {P.shape} and {Q.shape}")
    if P.shape[0] < MIN_PAIR_ATOMS:
        raise ValueError(f"kabsch needs at least {MIN_PAIR_ATOMS} point pairs, got {P.shape[0]}")
    mu_p = P.mean(axis=0)
    mu_q = Q.mean(axis=0)
    H = (P - mu_p).T @ (Q - mu_q)  # 3x3 covariance, mobile rows x target columns
    U, _S, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    if d == 0:
        d = 1.0
    D = np.diag([1.0, 1.0, d])  # reflection guard: flip the smallest singular direction if needed
    R = Vt.T @ D @ U.T
    t = mu_q - R @ mu_p
    return R, t


def apply_transform(coords: np.ndarray, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Apply ``x' = R x + t`` to an ``(N, 3)`` coordinate array."""
    return np.asarray(coords, dtype=np.float64) @ R.T + t


def rmsd(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if len(a) == 0:
        return float("nan")
    return float(np.sqrt(np.mean(np.sum((a - b) ** 2, axis=1))))


def tm_d0(length: int) -> float:
    """TM-score distance scale d0(L) (Zhang & Skolnick), clamped for short chains."""
    L = max(int(length), 19)
    return max(0.5, 1.24 * (L - 15) ** (1.0 / 3.0) - 1.8)


def tm_like_sum(distances: np.ndarray, ref_length: int) -> float:
    """Unnormalised TM-score sum ``sum 1/(1+(d/d0)^2)`` for already-paired distances."""
    d0 = tm_d0(ref_length)
    return float(np.sum(1.0 / (1.0 + (np.asarray(distances) / d0) ** 2)))


@dataclass
class ChainPairData:
    mobile_chain: str
    target_chain: str
    mobile_xyz: np.ndarray
    target_xyz: np.ndarray
    mobile_atoms: list[Any]
    target_atoms: list[Any]
    identity: float
    target_length: int

    @property
    def compatible(self) -> bool:
        return len(self.mobile_xyz) >= MIN_PAIR_ATOMS and self.identity >= MIN_PAIR_IDENTITY


@dataclass
class ChainMapping:
    pairs: list[tuple[str, str]]
    R: np.ndarray
    t: np.ndarray
    rmsd: float
    aligned_ca: int
    score: float
    # Only pairs of chains that may correspond by sequence.
    pair_data: dict[tuple[str, str], ChainPairData] = field(default_factory=dict)
    # How the map was found: see _mapping_detail().
    detail: dict[str, Any] = field(default_factory=dict)

    def mobile_atoms(self) -> list[Any]:
        return [a for p in self.pairs for a in self.pair_data[p].mobile_atoms]

    def target_atoms(self) -> list[Any]:
        return [a for p in self.pairs for a in self.pair_data[p].target_atoms]


def _chain_pairs(
    mobile: Mapping[str, ChainTrace], target: Mapping[str, ChainTrace]
) -> tuple[dict[tuple[str, str], ChainPairData], Compatibility]:
    """Matched C-alpha atoms of every pair of chains that may correspond by sequence."""
    m_ids, t_ids = list(mobile), list(target)
    compat = chain_compatibility([mobile[m] for m in m_ids], [target[t] for t in t_ids])
    data: dict[tuple[str, str], ChainPairData] = {}
    for (i, j), match in compat.matches.items():
        a, b = mobile[m_ids[i]], target[t_ids[j]]
        data[(m_ids[i], t_ids[j])] = ChainPairData(
            mobile_chain=m_ids[i],
            target_chain=t_ids[j],
            mobile_xyz=a.xyz[match.model_index],
            target_xyz=b.xyz[match.native_index],
            mobile_atoms=[a.atoms[k] for k in match.model_index],
            target_atoms=[b.atoms[k] for k in match.native_index],
            identity=match.identity,
            target_length=len(b.letters),
        )
    return data, compat


def _assign(
    score: np.ndarray, m_ids: list[str], t_ids: list[str]
) -> list[tuple[str, str]]:
    rows, cols = linear_sum_assignment(-score)
    return [(m_ids[r], t_ids[c]) for r, c in zip(rows, cols) if score[r, c] > 0.0]


def optimal_chain_mapping(
    mobile_chains: Mapping[str, Any],
    target_chains: Mapping[str, Any],
    *,
    fit: bool = True,
    refine_rounds: int = 3,
    objective: Literal["rmsd", "tm"] = "rmsd",
) -> ChainMapping:
    """Find the chain-to-chain mapping that best superposes ``mobile`` onto ``target``.

    ``mobile_chains`` / ``target_chains`` map chain IDs to Biopython chains. With ``fit=False`` the
    structures are compared in place (no superposition), which is what ``rms_cur`` needs.

    ``objective="rmsd"`` (default) minimizes Complex C-alpha RMSD directly in float64 while
    preserving maximum compatible chain cardinality; ``objective="tm"`` maximizes ``tm_like_sum``.
    ``ChainMapping.detail`` says how the map was found and whether it is a proven optimum.
    """
    m_ids = [c for c, chain in mobile_chains.items() if any("CA" in r for r in chain)]
    t_ids = [c for c, chain in target_chains.items() if any("CA" in r for r in chain)]
    if not m_ids or not t_ids:
        raise ValueError("Both structures need at least one protein chain with C-alpha atoms")

    data, compat = _chain_pairs({m: trace(mobile_chains[m]) for m in m_ids}, {t: trace(target_chains[t]) for t in t_ids})
    if not data:
        raise ValueError("No sequence-compatible chain pairs (identity >= 30%) between the structures")
    if objective == "rmsd":
        return _rmsd_mapping(data, compat, m_ids, t_ids, fit)
    compatible = list(data)

    def score_matrix(R: np.ndarray, t: np.ndarray) -> np.ndarray:
        S = np.zeros((len(m_ids), len(t_ids)), dtype=np.float64)
        for i, m in enumerate(m_ids):
            for j, tc in enumerate(t_ids):
                pd = data.get((m, tc))
                if pd is None:
                    continue
                d = np.linalg.norm(apply_transform(pd.mobile_xyz, R, t) - pd.target_xyz, axis=1)
                S[i, j] = tm_like_sum(d, pd.target_length)
        return S

    def fit_pairs(pairs: list[tuple[str, str]]) -> tuple[np.ndarray, np.ndarray]:
        P = np.vstack([data[p].mobile_xyz for p in pairs])
        Q = np.vstack([data[p].target_xyz for p in pairs])
        return kabsch(P, Q)

    def total(pairs: list[tuple[str, str]], R: np.ndarray, t: np.ndarray) -> float:
        return sum(
            tm_like_sum(
                np.linalg.norm(apply_transform(data[p].mobile_xyz, R, t) - data[p].target_xyz, axis=1),
                data[p].target_length,
            )
            for p in pairs
        )

    identity_R = np.eye(3)
    zero_t = np.zeros(3)
    if not fit:
        pairs = _assign(score_matrix(identity_R, zero_t), m_ids, t_ids)
        if not pairs:
            pairs = [max(compatible, key=lambda k: len(data[k].mobile_xyz))]
        best_R, best_t, best_pairs = identity_R, zero_t, pairs
    else:
        best_score = -1.0
        best_pairs = []
        best_R, best_t = identity_R, zero_t

        # Small oligomers: score every injective chain assignment exactly (at its least-squares fit).
        k = min(len(m_ids), len(t_ids))
        n_assignments = math.perm(max(len(m_ids), len(t_ids)), k)
        if n_assignments <= EXHAUSTIVE_LIMIT:
            for perm in (
                itertools.permutations(m_ids, k) if len(m_ids) >= len(t_ids) else [tuple(m_ids)]
            ):
                targets = (
                    [tuple(t_ids)] if len(m_ids) >= len(t_ids) else itertools.permutations(t_ids, k)
                )
                for tperm in targets:
                    pairs = [(m, tc) for m, tc in zip(perm, tperm) if (m, tc) in data]
                    if not pairs or sum(len(data[p].mobile_xyz) for p in pairs) < MIN_PAIR_ATOMS:
                        continue
                    R, t = fit_pairs(pairs)
                    sc = total(pairs, R, t)
                    if sc > best_score + 1e-9:
                        best_score, best_pairs, best_R, best_t = sc, pairs, R, t

        # Larger assemblies (and a cross-check for small ones): anchor on every compatible chain pair,
        # transform the whole mobile complex, Hungarian-assign all chains, refit, repeat.
        anchors = compatible if len(compatible) <= MAX_ANCHORS else sorted(
            compatible, key=lambda kk: -len(data[kk].mobile_xyz)
        )[:MAX_ANCHORS]
        for anchor in anchors:
            R, t = kabsch(data[anchor].mobile_xyz, data[anchor].target_xyz)
            pairs = [anchor]
            for _ in range(max(1, refine_rounds)):
                new_pairs = _assign(score_matrix(R, t), m_ids, t_ids) or pairs
                R, t = fit_pairs(new_pairs)
                if set(new_pairs) == set(pairs):
                    pairs = new_pairs
                    break
                pairs = new_pairs
            sc = total(pairs, R, t)
            if sc > best_score + 1e-9:
                best_score, best_pairs, best_R, best_t = sc, pairs, R, t

    t_order = {c: i for i, c in enumerate(t_ids)}
    best_pairs = sorted(best_pairs, key=lambda p: t_order[p[1]])
    P = np.vstack([apply_transform(data[p].mobile_xyz, best_R, best_t) for p in best_pairs])
    Q = np.vstack([data[p].target_xyz for p in best_pairs])
    comp_rmsd = rmsd(P, Q)
    score_val = total(best_pairs, best_R, best_t)
    return ChainMapping(
        pairs=best_pairs,
        R=best_R,
        t=best_t,
        rmsd=comp_rmsd,
        aligned_ca=len(P),
        score=score_val,
        pair_data=data,
        detail=_mapping_detail("tm_like", "heuristic", False, best_pairs, compat, m_ids, t_ids),
    )


def _mapping_detail(
    objective: str,
    method: str,
    optimal: bool,
    pairs: list[tuple[str, str]],
    compat: Compatibility,
    m_ids: list[str],
    t_ids: list[str],
) -> dict[str, Any]:
    """Where a chain map comes from. JSON-ready."""
    return {
        "objective": objective,
        "method": method,
        "optimal": optimal,
        "chain_groups": chain_groups(compat.allowed, m_ids, t_ids),
        "unmapped_model_chains": [m for m in m_ids if m not in {p[0] for p in pairs}],
        "unmapped_native_chains": [t for t in t_ids if t not in {p[1] for p in pairs}],
        "substituted_pairs": format_map((m, t) for m, t in pairs if compat.matches[(m_ids.index(m), t_ids.index(t))].substitutions),
        "residue_correspondence": "BLOSUM62 global alignment, residue numbers where they fit at least as well",
        # Pairs in which the residue numbers changed what the alignment paired.
        "renumbered_pairs": format_map((m, t) for m, t in pairs if compat.matches[(m_ids.index(m), t_ids.index(t))].renumbered),
    }


def format_map(pairs: Any) -> str:
    return ";".join(f"{m}->{n}" for m, n in pairs)


def _rmsd_mapping(
    data: dict[tuple[str, str], ChainPairData], compat: Compatibility, m_ids: list[str], t_ids: list[str], fit: bool
) -> ChainMapping:
    sums = PairSums.build(
        compat.allowed.shape, {(i, j): (data[(m_ids[i], t_ids[j])].mobile_xyz, data[(m_ids[i], t_ids[j])].target_xyz) for i, j in compat.matches}
    )
    found = search(sums, compat, fit=fit, model_ids=m_ids, native_ids=t_ids)
    pairs = [(m_ids[i], t_ids[j]) for i, j in found.pairs]
    P = np.vstack([data[p].mobile_xyz for p in pairs])
    Q = np.vstack([data[p].target_xyz for p in pairs])
    R, t = kabsch(P, Q) if fit else (np.eye(3), np.zeros(3))
    value = rmsd(apply_transform(P, R, t), Q)
    detail = _mapping_detail("rmsd", found.method, found.optimal, pairs, compat, m_ids, t_ids)
    detail["evaluated"] = found.evaluated
    detail["equivalent_rmsd_limit"] = EQUIVALENT_RMSD
    detail["equivalent_count"] = found.equivalent_count
    detail["equivalent"] = [
        {"mapping": format_map((m_ids[i], t_ids[j]) for i, j in p), "rmsd": round(v, 4)} for v, p in found.equivalent
    ]
    return ChainMapping(pairs=pairs, R=R, t=t, rmsd=value, aligned_ca=len(P), score=-value, pair_data=data, detail=detail)


def rmsd_of_map(data: Mapping[tuple[str, str], ChainPairData], pairs: list[tuple[str, str]]) -> float | None:
    """Complex RMSD after the best rigid fit for a given chain map; None if a pair does not match by sequence."""
    if not pairs or any(p not in data for p in pairs):
        return None
    P = np.vstack([data[p].mobile_xyz for p in pairs])
    Q = np.vstack([data[p].target_xyz for p in pairs])
    return rmsd(apply_transform(P, *kabsch(P, Q)), Q)


def per_chain_independent_rmsd(mapping: ChainMapping) -> dict[tuple[str, str], float]:
    """Per-chain RMSD with each mapped pair superposed independently (never the complex transform)."""
    out: dict[tuple[str, str], float] = {}
    for p in mapping.pairs:
        pd = mapping.pair_data[p]
        R, t = kabsch(pd.mobile_xyz, pd.target_xyz)
        out[p] = rmsd(apply_transform(pd.mobile_xyz, R, t), pd.target_xyz)
    return out


@dataclass
class PrunedFit:
    rmsd: float
    retained: int
    total: int
    cycles: int
    R: np.ndarray
    t: np.ndarray
    mask: np.ndarray  # True for retained pairs

    @property
    def fraction(self) -> float:
        return self.retained / self.total if self.total else 0.0


def iterative_pruned_fit(
    mobile: np.ndarray, target: np.ndarray, cutoff: float = 2.0, cycles: int = 5
) -> PrunedFit:
    """PyMOL ``align`` outlier rejection (layer3/Executive.cpp, ExecutiveRMS).

    Fit all pairs; then up to ``cycles`` times drop *every* pair whose post-fit deviation exceeds
    ``cutoff * current RMSD`` and refit on the survivors. Stops early when nothing is rejected.
    The reported RMSD is over the retained pairs only (PyMOL's "RMSD = x (n to m atoms)").
    """
    P = np.asarray(mobile, dtype=np.float64)
    Q = np.asarray(target, dtype=np.float64)
    mask = np.ones(len(P), dtype=bool)
    R, t = kabsch(P, Q)
    cur = rmsd(apply_transform(P, R, t), Q)
    done = 0
    for _ in range(max(0, cycles)):
        if cur <= 1e-4 or cutoff <= 1e-4:
            break
        dev = np.linalg.norm(apply_transform(P, R, t) - Q, axis=1)
        keep = mask & (dev / cur <= cutoff)
        if keep.sum() == mask.sum():
            break
        if keep.sum() < MIN_PAIR_ATOMS:
            break
        mask = keep
        R, t = kabsch(P[mask], Q[mask])
        cur = rmsd(apply_transform(P[mask], R, t), Q[mask])
        done += 1
    return PrunedFit(rmsd=cur, retained=int(mask.sum()), total=len(P), cycles=done, R=R, t=t, mask=mask)


@dataclass
class ChainRMSDDetail:
    model_chain: str
    native_chain: str
    rmsd: float
    aligned_ca: int
    pruned_rmsd: float
    pruned_ca: int
    pruned_cycles: int


@dataclass
class ComplexRMSDReport:
    pairs: list[tuple[str, str]]
    complex_rmsd: float
    aligned_ca: int
    pruned_rmsd: float
    pruned_ca: int
    pruned_cycles: int
    per_chain: list[ChainRMSDDetail]
    R: np.ndarray
    t: np.ndarray
    objective: str = "rmsd"
    mapping: dict[str, Any] = field(default_factory=dict)  # ChainMapping.detail
    pair_data: dict[tuple[str, str], ChainPairData] = field(default_factory=dict, repr=False)


def compute_optimal_rmsd(
    model_st: gemmi.Structure,
    native_st: gemmi.Structure,
    *,
    fit: bool = True,
    objective: Literal["rmsd", "tm"] = "rmsd",
) -> ComplexRMSDReport:
    """Dedicated float64 RMSD-optimal complex and per-chain alignment independent of USalign.

    Operates on origin-centred polymer-only copies so Biopython's float32 coordinates never lose
    precision far from the origin, and returns ``(R, t)`` mapped back into the original frame.
    """
    st_m = model_st.clone()
    st_n = native_st.clone()
    for s in (st_m, st_n):
        if len(s) > 1:
            del s[1:]
        s.setup_entities()
        s.remove_hydrogens()
        s.remove_ligands_and_waters()
        s.remove_empty_chains()

    if len(st_m) == 0 or len(st_n) == 0 or len(st_m[0]) == 0 or len(st_n[0]) == 0:
        raise ValueError("Structures have no polymer chains for RMSD calculation")

    def _centroid(s_: gemmi.Structure) -> np.ndarray:
        xyz = np.array([a.pos.tolist() for ch in s_[0] for r in ch for a in r], dtype=np.float64)
        return np.round(xyz.mean(axis=0)) if len(xyz) else np.zeros(3)

    shift_m = _centroid(st_m)
    shift_n = _centroid(st_n) if fit else shift_m
    for s_, sh in ((st_m, shift_m), (st_n, shift_n)):
        if np.any(sh != 0):
            for ch in s_[0]:
                for r in ch:
                    for a in r:
                        a.pos = gemmi.Position(a.pos.x - sh[0], a.pos.y - sh[1], a.pos.z - sh[2])

    bio_m = to_biopython(st_m, "M")[0]
    bio_n = to_biopython(st_n, "N")[0]
    mapping = optimal_chain_mapping(
        {c.id: c for c in bio_m},
        {c.id: c for c in bio_n},
        fit=fit,
        objective=objective,
    )

    P = np.vstack([mapping.pair_data[p].mobile_xyz for p in mapping.pairs])
    Q = np.vstack([mapping.pair_data[p].target_xyz for p in mapping.pairs])
    if len(P) < MIN_PAIR_ATOMS:
        raise ValueError(f"Insufficient aligned C-alpha atoms ({len(P)}) for complex RMSD")

    if fit:
        R_loc, t_loc = kabsch(P, Q)
        comp_rmsd = rmsd(apply_transform(P, R_loc, t_loc), Q)
        pruned = iterative_pruned_fit(P, Q)
        R_orig = R_loc
        t_orig = t_loc - R_loc @ shift_m + shift_n
    else:
        R_orig = np.eye(3, dtype=np.float64)
        t_orig = np.zeros(3, dtype=np.float64)
        comp_rmsd = rmsd(P, Q)
        pruned = PrunedFit(
            rmsd=comp_rmsd,
            retained=len(P),
            total=len(P),
            cycles=0,
            R=R_orig,
            t=t_orig,
            mask=np.ones(len(P), dtype=bool),
        )

    per_chain: list[ChainRMSDDetail] = []
    for p in mapping.pairs:
        pd = mapping.pair_data[p]
        if fit:
            Rc, tc = kabsch(pd.mobile_xyz, pd.target_xyz)
            rc_full = rmsd(apply_transform(pd.mobile_xyz, Rc, tc), pd.target_xyz)
            pf_c = iterative_pruned_fit(pd.mobile_xyz, pd.target_xyz)
        else:
            rc_full = rmsd(pd.mobile_xyz, pd.target_xyz)
            pf_c = PrunedFit(
                rmsd=rc_full,
                retained=len(pd.mobile_xyz),
                total=len(pd.mobile_xyz),
                cycles=0,
                R=R_orig,
                t=t_orig,
                mask=np.ones(len(pd.mobile_xyz), dtype=bool),
            )
        per_chain.append(
            ChainRMSDDetail(
                model_chain=p[0],
                native_chain=p[1],
                rmsd=rc_full,
                aligned_ca=len(pd.mobile_xyz),
                pruned_rmsd=pf_c.rmsd,
                pruned_ca=pf_c.retained,
                pruned_cycles=pf_c.cycles,
            )
        )

    return ComplexRMSDReport(
        pairs=list(mapping.pairs),
        complex_rmsd=comp_rmsd,
        aligned_ca=len(P),
        pruned_rmsd=pruned.rmsd,
        pruned_ca=pruned.retained,
        pruned_cycles=pruned.cycles,
        per_chain=per_chain,
        R=R_orig,
        t=t_orig,
        objective=objective,
        mapping=mapping.detail,
        pair_data=mapping.pair_data,
    )
