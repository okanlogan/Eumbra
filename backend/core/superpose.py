"""Rigid-body superposition (Kabsch) and globally optimal chain mapping for multi-chain structures.

Conventions used everywhere in Eumbra:

* ``kabsch(mobile, target)`` returns ``(R, t)`` such that ``mobile @ R.T + t`` is the least-squares
  superposition of ``mobile`` onto ``target`` (``x' = R x + t`` for a column vector). ``R`` is always a
  proper rotation (``det(R) == +1``); a reflection is never returned.
* Residue correspondence inside a chain pair comes from a BLOSUM62 global alignment with exact 1:1
  C-alpha pairing (``backend.engines.rmsd._aligned_ca_pairs``), so terminal tails present in only one
  structure (typical for AlphaFold models) are left unpaired instead of shifting the register.
* Chain mapping for oligomers supports both direct Complex C-alpha RMSD minimization
  (``objective="rmsd"``, default) and TM-like similarity maximization (``objective="tm"``). Small
  assemblies (<= 720 possible assignments, i.e. up to 6 chains) are solved exactly by scoring every
  max-cardinality compatible assignment; larger ones anchor on each compatible chain pair,
  transform the whole mobile complex, Hungarian-assign all chains and refit. This recovers
  permuted / relabelled subunits of homomers and heteromers.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping

import gemmi
import numpy as np
from scipy.optimize import linear_sum_assignment

from ..engines.rmsd import _aligned_ca_pairs
from .structure_io import to_biopython

# Pairs whose sequence identity over the aligned C-alpha pairs is below this are never mapped
# (stops unrelated heteromer chains being paired).
MIN_PAIR_IDENTITY = 0.3
MIN_PAIR_ATOMS = 3
# Score every chain assignment exactly when there are at most this many (e.g. 6 chains -> 720).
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
    pair_data: dict[tuple[str, str], ChainPairData] = field(default_factory=dict)

    def mobile_atoms(self) -> list[Any]:
        return [a for p in self.pairs for a in self.pair_data[p].mobile_atoms]

    def target_atoms(self) -> list[Any]:
        return [a for p in self.pairs for a in self.pair_data[p].target_atoms]


def _pair_data(mobile_chain: Any, target_chain: Any, m_id: str, t_id: str) -> ChainPairData:
    cas_m, cas_t = _aligned_ca_pairs(mobile_chain, target_chain)
    if cas_m:
        same = sum(
            1 for a, b in zip(cas_m, cas_t) if a.get_parent().get_resname() == b.get_parent().get_resname()
        )
        identity = same / len(cas_m)
    else:
        identity = 0.0
    target_len = sum(1 for r in target_chain if "CA" in r)
    return ChainPairData(
        mobile_chain=m_id,
        target_chain=t_id,
        mobile_xyz=np.array([a.get_coord() for a in cas_m], dtype=np.float64).reshape(-1, 3),
        target_xyz=np.array([a.get_coord() for a in cas_t], dtype=np.float64).reshape(-1, 3),
        mobile_atoms=list(cas_m),
        target_atoms=list(cas_t),
        identity=identity,
        target_length=max(target_len, len(cas_t)),
    )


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
    """
    m_ids = list(mobile_chains)
    t_ids = list(target_chains)
    if not m_ids or not t_ids:
        raise ValueError("Both structures need at least one polymer chain")

    data: dict[tuple[str, str], ChainPairData] = {}
    for m in m_ids:
        for t in t_ids:
            data[(m, t)] = _pair_data(mobile_chains[m], target_chains[t], m, t)
    compatible = [k for k, v in data.items() if v.compatible]
    if not compatible:
        raise ValueError("No sequence-compatible chain pairs (identity >= 30%) between the structures")

    compat_mat = np.array(
        [[1.0 if data[(m, tc)].compatible else 0.0 for tc in t_ids] for m in m_ids],
        dtype=np.float64,
    )
    cr, cc = linear_sum_assignment(-compat_mat)
    max_card = max(1, int(sum(1 for r, c in zip(cr, cc) if compat_mat[r, c] > 0.0)))

    def score_matrix(R: np.ndarray, t: np.ndarray) -> np.ndarray:
        S = np.zeros((len(m_ids), len(t_ids)), dtype=np.float64)
        for i, m in enumerate(m_ids):
            for j, tc in enumerate(t_ids):
                pd = data[(m, tc)]
                if not pd.compatible:
                    continue
                d = np.linalg.norm(apply_transform(pd.mobile_xyz, R, t) - pd.target_xyz, axis=1)
                S[i, j] = tm_like_sum(d, pd.target_length)
        return S

    def mse_cost_matrix(R: np.ndarray, t: np.ndarray) -> np.ndarray:
        C = np.full((len(m_ids), len(t_ids)), 1e12, dtype=np.float64)
        for i, m in enumerate(m_ids):
            for j, tc in enumerate(t_ids):
                pd = data[(m, tc)]
                if not pd.compatible:
                    continue
                diff = apply_transform(pd.mobile_xyz, R, t) - pd.target_xyz
                C[i, j] = float(np.mean(np.sum(diff * diff, axis=1)))
        return C

    def assign_rmsd(R: np.ndarray, t: np.ndarray) -> list[tuple[str, str]]:
        rows, cols = linear_sum_assignment(mse_cost_matrix(R, t))
        return [(m_ids[r], t_ids[c]) for r, c in zip(rows, cols) if data[(m_ids[r], t_ids[c])].compatible]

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

    def rmsd_key(pairs: list[tuple[str, str]], R: np.ndarray, t: np.ndarray) -> tuple[int, float, int, int]:
        P = np.vstack([apply_transform(data[p].mobile_xyz, R, t) for p in pairs])
        Q = np.vstack([data[p].target_xyz for p in pairs])
        val = rmsd(P, Q)
        same_id = sum(1 for m, tc in pairs if m == tc)
        return (-len(pairs), round(val, 7), -len(P), -same_id)

    identity_R = np.eye(3)
    zero_t = np.zeros(3)
    if not fit:
        if objective == "rmsd":
            pairs = assign_rmsd(identity_R, zero_t)
        else:
            pairs = _assign(score_matrix(identity_R, zero_t), m_ids, t_ids)
        if not pairs:
            pairs = [max(compatible, key=lambda k: len(data[k].mobile_xyz))]
        best_R, best_t, best_pairs = identity_R, zero_t, pairs
    elif objective == "rmsd":
        best_key: tuple[int, float, int, int] | None = None
        best_pairs: list[tuple[str, str]] = []
        best_R, best_t = identity_R, zero_t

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
                    pairs = [(m, tc) for m, tc in zip(perm, tperm) if data[(m, tc)].compatible]
                    if len(pairs) < max_card or sum(len(data[p].mobile_xyz) for p in pairs) < MIN_PAIR_ATOMS:
                        continue
                    R, t = fit_pairs(pairs)
                    cand_key = rmsd_key(pairs, R, t)
                    if best_key is None or cand_key < best_key:
                        best_key, best_pairs, best_R, best_t = cand_key, pairs, R, t

        anchors = compatible if len(compatible) <= MAX_ANCHORS else sorted(
            compatible, key=lambda kk: -len(data[kk].mobile_xyz)
        )[:MAX_ANCHORS]
        rounds = max(2, refine_rounds)
        for anchor in anchors:
            R, t = kabsch(data[anchor].mobile_xyz, data[anchor].target_xyz)
            pairs = [anchor]
            for _ in range(rounds):
                new_pairs = assign_rmsd(R, t) or pairs
                if sum(len(data[p].mobile_xyz) for p in new_pairs) < MIN_PAIR_ATOMS:
                    break
                R, t = fit_pairs(new_pairs)
                if set(new_pairs) == set(pairs):
                    pairs = new_pairs
                    break
                pairs = new_pairs
            if sum(len(data[p].mobile_xyz) for p in pairs) >= MIN_PAIR_ATOMS:
                cand_key = rmsd_key(pairs, R, t)
                if best_key is None or cand_key < best_key:
                    best_key, best_pairs, best_R, best_t = cand_key, pairs, R, t
    else:
        best_score = -1.0
        best_pairs = []
        best_R, best_t = identity_R, zero_t

        # Small oligomers: score every injective chain assignment exactly (global optimum guaranteed).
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
                    pairs = [(m, tc) for m, tc in zip(perm, tperm) if data[(m, tc)].compatible]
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
    score_val = -comp_rmsd if objective == "rmsd" else total(best_pairs, best_R, best_t)
    return ChainMapping(
        pairs=best_pairs,
        R=best_R,
        t=best_t,
        rmsd=comp_rmsd,
        aligned_ca=len(P),
        score=score_val,
        pair_data=data,
    )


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
    )
