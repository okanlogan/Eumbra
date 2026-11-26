"""2D subunit topology (chain-centroid schematic) for Native vs Model after complex superposition.

Each chain is reduced to its C-alpha centroid. The model is superposed onto the native with ONE rigid
fit over all mapped chain pairs (sequence-matched C-alpha pairs, same as the complex RMSD), so both
complexes share a frame. Centroids are projected onto the native's principal 2D plane (PCA of the
native centroids) and scaled by one common factor, so Native and Model panels are directly comparable.

Status:
  * ``topology_match``      every model chain sits on the native chain with the same ID
  * ``chain_ids_swapped``   subunits sit in the right places but carry different IDs (e.g. A<->B)
  * ``quaternary_mismatch`` a mapped subunit's centroid is far from its native partner, OR the complex
                            C-alpha RMSD after the shared superposition exceeds QUATERNARY_RMSD_LIMIT
"""

from __future__ import annotations

from typing import Any

import gemmi
import numpy as np

from ..engines.rmsd import _aligned_ca_pairs
from .chain_relabel import describe_mapping
from .structure_io import to_biopython
from .superpose import apply_transform, kabsch

MIN_OFFSET_THRESHOLD = 8.0  # A; a centroid within this of its partner counts as "same slot"
# Whole-chain centroids can sit in the right slots while domains inside the subunits are rearranged
# (8WWE: centroids within 5.5 A, complex C-alpha RMSD 31.7 A). Above this complex RMSD the arrangement
# is reported as a quaternary mismatch regardless of centroid offsets.
QUATERNARY_RMSD_LIMIT = 8.0


def _centroids(bio_model) -> dict[str, np.ndarray]:
    out = {}
    for ch in bio_model:
        cas = [r["CA"].get_coord() for r in ch if "CA" in r]
        if cas:
            out[ch.id] = np.mean(np.asarray(cas, dtype=np.float64), axis=0)
    return out


def _plane_basis(points: np.ndarray) -> np.ndarray:
    """2x3 orthonormal basis of the best-fit plane (PCA); deterministic signs."""
    n = len(points)
    if n >= 3:
        _, _, vt = np.linalg.svd(points - points.mean(axis=0))
        e1, e2 = vt[0], vt[1]
    elif n == 2:
        e1 = points[1] - points[0]
        e1 = e1 / (np.linalg.norm(e1) or 1.0)
        helper = np.array([0.0, 0.0, 1.0]) if abs(e1[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        e2 = np.cross(e1, helper)
        e2 /= np.linalg.norm(e2)
    else:
        return np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    for e in (e1, e2):
        if e[np.argmax(np.abs(e))] < 0:
            e *= -1.0
    return np.vstack([e1, e2])


def compute_subunit_topology(
    model_st: gemmi.Structure,
    native_st: gemmi.Structure,
    pairs: list[tuple[str, str]],
) -> dict[str, Any]:
    """``pairs`` are (model_chain, native_chain) from the optimal chain mapping."""
    mb = to_biopython(model_st, "m")[0]
    nb = to_biopython(native_st, "n")[0]
    P, Q = [], []
    for m, n in pairs:
        if m in mb and n in nb:
            cm, cn = _aligned_ca_pairs(mb[m], nb[n])
            P += [a.get_coord() for a in cm]
            Q += [b.get_coord() for b in cn]
    if len(P) < 3:
        raise ValueError("Not enough mapped C-alpha pairs for a topology superposition")
    P_arr = np.asarray(P, dtype=np.float64)
    Q_arr = np.asarray(Q, dtype=np.float64)
    shift_m, shift_n = P_arr.mean(axis=0), Q_arr.mean(axis=0)  # float64 math near the origin
    R, t_local = kabsch(P_arr - shift_m, Q_arr - shift_n)
    fit = apply_transform(P_arr - shift_m, R, t_local) - (Q_arr - shift_n)
    complex_rmsd = float(np.sqrt(np.mean(np.sum(fit**2, axis=1))))

    nat_c = _centroids(nb)
    mod_c_raw = _centroids(mb)
    mod_c = {k: apply_transform((v - shift_m)[None, :], R, t_local)[0] + shift_n for k, v in mod_c_raw.items()}

    nat_ids = list(nat_c)
    nat_pts = np.array([nat_c[k] for k in nat_ids]) if nat_ids else np.zeros((0, 3))
    origin = nat_pts.mean(axis=0) if len(nat_pts) else np.zeros(3)
    basis = _plane_basis(nat_pts) if len(nat_pts) else np.eye(3)[:2]
    proj = lambda v: (v - origin) @ basis.T  # noqa: E731
    nat_2d = {k: proj(v) for k, v in nat_c.items()}
    mod_2d = {k: proj(v) for k, v in mod_c.items()}
    all_pts = np.array(list(nat_2d.values()) + list(mod_2d.values()))
    scale = float(np.max(np.abs(all_pts))) if len(all_pts) else 1.0
    scale = scale if scale > 1e-6 else 1.0

    def min_sep(pts: list[np.ndarray]) -> float:
        best = 2.0
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                best = min(best, float(np.linalg.norm(pts[i] - pts[j])))
        return best

    if len(nat_pts) >= 2:
        d = np.linalg.norm(nat_pts[:, None, :] - nat_pts[None, :, :], axis=2)
        np.fill_diagonal(d, np.inf)
        nn = float(np.median(d.min(axis=1)))
    else:
        nn = 0.0
    threshold = max(MIN_OFFSET_THRESHOLD, 0.3 * nn)

    pair_map = {m: n for m, n in pairs}
    model_rows, offsets = [], []
    for k, v in mod_c.items():
        partner = pair_map.get(k)
        off = float(np.linalg.norm(v - nat_c[partner])) if partner in nat_c else None
        if off is not None:
            offsets.append(off)
        xy = mod_2d[k] / scale
        model_rows.append({"chain": k, "mapped_to": partner, "x": round(float(xy[0]), 4), "y": round(float(xy[1]), 4), "offset": None if off is None else round(off, 2)})
    native_rows = [{"chain": k, "x": round(float(v[0] / scale), 4), "y": round(float(v[1] / scale), 4)} for k, v in nat_2d.items()]

    swapped = {m: n for m, n in pairs if m != n}
    if (offsets and max(offsets) > threshold) or complex_rmsd > QUATERNARY_RMSD_LIMIT:
        status, label = "quaternary_mismatch", "Quaternary Mismatch"
    elif swapped:
        status, label = "chain_ids_swapped", "Chain IDs Swapped"
    else:
        status, label = "topology_match", "Topology Match"

    return {
        "status": status,
        "label": label,
        "swaps": describe_mapping(swapped),
        "threshold": round(threshold, 2),
        "max_offset": round(max(offsets), 2) if offsets else None,
        "complex_rmsd": round(complex_rmsd, 3),
        "rmsd_limit": QUATERNARY_RMSD_LIMIT,
        "min_separation": round(min(min_sep([np.array([r["x"], r["y"]]) for r in native_rows]), min_sep([np.array([r["x"], r["y"]]) for r in model_rows])), 4),
        "native_topology": native_rows,
        "model_topology": model_rows,
    }
