"""Structural bioinformatics analysis plots computed from gemmi / Biopython / NumPy."""

from __future__ import annotations

import math
from typing import Any, Literal

import gemmi
import numpy as np
from Bio.PDB.SASA import ShrakeRupley

from .structure_io import safe_block_name, to_biopython

# Tien et al. (2013) theoretical maximum ASA (A^2, Wilke/empirical)
MAX_ASA_TIEN_2013: dict[str, float] = {
    "ALA": 129.0,
    "ARG": 274.0,
    "ASN": 195.0,
    "ASP": 193.0,
    "CYS": 167.0,
    "GLN": 225.0,
    "GLU": 223.0,
    "GLY": 104.0,
    "HIS": 224.0,
    "ILE": 197.0,
    "LEU": 201.0,
    "LYS": 236.0,
    "MET": 224.0,
    "MSE": 224.0,
    "PHE": 240.0,
    "PRO": 159.0,
    "SER": 155.0,
    "THR": 172.0,
    "TRP": 285.0,
    "TYR": 263.0,
    "VAL": 174.0,
}

_AI_MODEL_MARKERS = (
    "af-",
    "_af_",
    "af_model",
    "af2",
    "af3",
    "fold_",
    "alphafold",
    "colabfold",
    "esmfold",
    "esm2",
    "esm3",
    "boltz",
    "chai",
    "openfold",
    "omegafold",
    "rosettafold",
    "_unrelaxed",
    "_relaxed",
    "rank_00",
    "model_idx_",
)

# Multi-basin Ramachandran periodic rotated-Gaussian calibration:
# (phi0, psi0, sigma_u, sigma_v, theta_deg, weight)
_RAMA_BASINS: dict[str, list[tuple[float, float, float, float, float, float]]] = {
    "General": [
        # Right-handed alpha-helix + extension
        (-63.0, -41.0, 24.0, 17.0, -24.0, 3.0),
        (-78.0, -18.0, 23.0, 18.0, -15.0, 2.1),
        (-95.0, -5.0, 20.0, 15.0, 0.0, 1.5),
        # Beta-sheet + PPII continuum
        (-142.0, 154.0, 30.0, 24.0, -18.0, 2.6),
        (-114.0, 132.0, 30.0, 25.0, -15.0, 2.6),
        (-74.0, 138.0, 23.0, 23.0, 10.0, 2.6),
        # Left-handed alpha_L
        (58.0, 40.0, 17.0, 19.0, 15.0, 2.0),
        # Broad allowed bridge/gamma/loop envelopes (peak ~0.7 < 1.0 -> Allowed, not Favored)
        (-78.0, 20.0, 28.0, 34.0, 0.0, 0.65),
        (-125.0, 35.0, 34.0, 34.0, 0.0, 0.62),
        (-110.0, 82.0, 42.0, 26.0, 0.0, 0.60),
        (55.0, 38.0, 26.0, 34.0, 0.0, 0.55),
        (72.0, -155.0, 24.0, 28.0, 0.0, 0.45),
    ],
    "Glycine": [
        # Four characteristic Gly quadrants
        (-78.0, 155.0, 30.0, 30.0, -10.0, 2.5),
        (78.0, -155.0, 30.0, 30.0, -10.0, 2.5),
        (-75.0, -162.0, 30.0, 28.0, 0.0, 2.3),
        (75.0, 162.0, 30.0, 28.0, 0.0, 2.3),
        (-72.0, -30.0, 28.0, 28.0, -15.0, 2.4),
        (72.0, 30.0, 28.0, 28.0, -15.0, 2.4),
        (-155.0, 160.0, 34.0, 26.0, 0.0, 1.9),
        (155.0, -160.0, 34.0, 26.0, 0.0, 1.9),
        # Allowed symmetric bridge corridors & wide turns
        (-95.0, 60.0, 36.0, 52.0, 0.0, 0.60),
        (95.0, -60.0, 36.0, 52.0, 0.0, 0.60),
        (-102.0, -105.0, 34.0, 32.0, 0.0, 0.52),
        (102.0, 105.0, 34.0, 32.0, 0.0, 0.52),
    ],
    "Proline": [
        # Alpha-Pro & PPII-Pro restricted to phi ~ -63
        (-63.0, -34.0, 15.0, 20.0, -10.0, 2.8),
        (-65.0, 146.0, 15.0, 23.0, 5.0, 2.8),
        # Allowed Pro bridge & high-psi band (still tightly bound in phi)
        (-66.0, 20.0, 18.0, 38.0, 0.0, 0.58),
        (-66.0, -172.0, 16.0, 24.0, 0.0, 0.55),
    ],
    "Pre-Pro": [
        # Pre-Pro: tighter steric constraints near beta / PPII / alpha_R
        (-63.0, -40.0, 20.0, 15.0, -20.0, 2.8),
        (-132.0, 144.0, 25.0, 23.0, -15.0, 2.4),
        (-108.0, 128.0, 23.0, 22.0, -10.0, 2.4),
        (-72.0, 142.0, 18.0, 20.0, 10.0, 2.4),
        (56.0, 42.0, 14.0, 15.0, 10.0, 1.7),
        # Allowed Pre-Pro envelope
        (-115.0, 48.0, 32.0, 34.0, 0.0, 0.55),
        (-102.0, -22.0, 28.0, 24.0, 0.0, 0.55),
        (-78.0, 15.0, 20.0, 22.0, 0.0, 0.48),
        (56.0, 42.0, 24.0, 28.0, 0.0, 0.48),
    ],
}


def _res_icode(res: gemmi.Residue) -> str:
    ic = res.seqid.icode
    return "" if not ic or ic == " " else ic.strip()


def _atom_xyz(res: gemmi.Residue, name: str) -> np.ndarray | None:
    atom = res.find_atom(name, "\0")
    if atom is None:
        return None
    return np.array([atom.pos.x, atom.pos.y, atom.pos.z], dtype=np.float64)


def _normalize(v: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(v))
    if norm < 1e-8:
        return np.zeros(3, dtype=np.float64)
    return v / norm


def compute_secondary_structure_5state(
    st: gemmi.Structure,
) -> dict[tuple[str, int, str], str]:
    """Assign 5-state VMD secondary structure (H, G, E, T, C) per residue.

    Uses a vectorized Kabsch-Sander N-H...O=C electrostatic hydrogen bond model
    combined with explicit header HELIX/SHEET annotations when available.
    """
    if len(st) == 0:
        return {}

    work = st.clone()
    if len(work) > 1:
        del work[1:]
    work.setup_entities()
    model = work[0]

    # Flatten residues per chain
    records: list[dict[str, Any]] = []
    chain_spans: dict[str, list[int]] = {}

    for ch in model:
        poly = ch.get_polymer()
        res_iter = list(poly) if len(poly) > 0 else [
            r for r in ch if not r.is_water() and r.find_atom("CA", "\0") is not None
        ]
        idxs: list[int] = []
        for pos_in_chain, res in enumerate(res_iter):
            ic = _res_icode(res)
            n_pos = _atom_xyz(res, "N")
            ca_pos = _atom_xyz(res, "CA")
            c_pos = _atom_xyz(res, "C")
            o_pos = _atom_xyz(res, "O")
            has_bb = n_pos is not None and ca_pos is not None and c_pos is not None

            prev_linked = False
            if pos_in_chain > 0 and records:
                prev_rec = records[-1]
                if prev_rec["chain"] == ch.name and prev_rec["c"] is not None and n_pos is not None:
                    if float(np.linalg.norm(n_pos - prev_rec["c"])) <= 2.2:
                        prev_linked = True

            h_pos: np.ndarray | None = None
            resn = res.name.strip().upper()
            if n_pos is not None and resn != "PRO":
                for h_name in ("H", "HN", "H1"):
                    cand_h = _atom_xyz(res, h_name)
                    if cand_h is not None and float(np.linalg.norm(cand_h - n_pos)) <= 1.35:
                        h_pos = cand_h
                        break
                if h_pos is None and prev_linked and ca_pos is not None:
                    prev_c = records[-1]["c"]
                    v1 = _normalize(n_pos - prev_c)
                    v2 = _normalize(n_pos - ca_pos)
                    bisec = _normalize(v1 + v2)
                    if float(np.linalg.norm(bisec)) > 0.1:
                        h_pos = n_pos + 1.01 * bisec

            idx = len(records)
            idxs.append(idx)
            records.append(
                {
                    "key": (ch.name, res.seqid.num, ic),
                    "chain": ch.name,
                    "seq": res.seqid.num,
                    "resn": resn,
                    "n": n_pos,
                    "ca": ca_pos,
                    "c": c_pos,
                    "o": o_pos,
                    "h": h_pos,
                    "has_bb": has_bb,
                    "prev_linked": prev_linked,
                }
            )
        chain_spans[ch.name] = idxs

    n = len(records)
    if n == 0:
        return {}

    states = ["C"] * n

    # Optional explicit header HELIX / SHEET seeding
    header_helix: dict[tuple[str, int], str] = {}
    for hx in work.helices:
        ch_id = hx.start.chain_name.strip()
        s_num = hx.start.res_id.seqid.num
        e_num = hx.end.res_id.seqid.num
        lo, hi = min(s_num, e_num), max(s_num, e_num)
        code = "G" if int(hx.pdb_helix_class.value) == 5 else "H"
        for idx in chain_spans.get(ch_id, []):
            seq = records[idx]["seq"]
            if lo <= seq <= hi:
                header_helix[(ch_id, seq)] = code

    header_sheet: set[tuple[str, int]] = set()
    for sh in work.sheets:
        for strand in sh.strands:
            ch_id = strand.start.chain_name.strip()
            s_num = strand.start.res_id.seqid.num
            e_num = strand.end.res_id.seqid.num
            lo, hi = min(s_num, e_num), max(s_num, e_num)
            for idx in chain_spans.get(ch_id, []):
                seq = records[idx]["seq"]
                if lo <= seq <= hi:
                    header_sheet.add((ch_id, seq))

    # Build arrays for vectorized H-bond energy calculation
    acc_valid = np.array([r["c"] is not None and r["o"] is not None for r in records], dtype=bool)
    don_valid = np.array([r["n"] is not None and r["h"] is not None for r in records], dtype=bool)

    c_coords = np.zeros((n, 3), dtype=np.float64)
    o_coords = np.zeros((n, 3), dtype=np.float64)
    n_coords = np.zeros((n, 3), dtype=np.float64)
    h_coords = np.zeros((n, 3), dtype=np.float64)
    for i, r in enumerate(records):
        if r["c"] is not None:
            c_coords[i] = r["c"]
        if r["o"] is not None:
            o_coords[i] = r["o"]
        if r["n"] is not None:
            n_coords[i] = r["n"]
        if r["h"] is not None:
            h_coords[i] = r["h"]

    chain_arr = np.array([r["chain"] for r in records])
    idx_arr = np.arange(n, dtype=np.int32)
    hbond = np.zeros((n, n), dtype=bool)

    q_const = 0.42 * 0.20 * 332.0
    chunk = 256
    for s0 in range(0, n, chunk):
        s1 = min(n, s0 + chunk)
        av = acc_valid[s0:s1]
        if not np.any(av):
            continue
        o_blk = o_coords[s0:s1]
        c_blk = c_coords[s0:s1]

        d_on = np.linalg.norm(o_blk[:, None, :] - n_coords[None, :, :], axis=2)
        same_chain = chain_arr[s0:s1, None] == chain_arr[None, :]
        seq_diff = np.abs(idx_arr[s0:s1, None] - idx_arr[None, :])
        cand = (
            av[:, None]
            & don_valid[None, :]
            & (d_on < 5.2)
            & (~(same_chain & (seq_diff < 2)))
        )
        ii, jj = np.where(cand)
        if len(ii) == 0:
            continue
        gi = ii + s0
        r_on = np.maximum(0.4, d_on[ii, jj])
        r_ch = np.maximum(0.4, np.linalg.norm(c_blk[ii] - h_coords[jj], axis=1))
        r_oh = np.maximum(0.4, np.linalg.norm(o_blk[ii] - h_coords[jj], axis=1))
        r_cn = np.maximum(0.4, np.linalg.norm(c_blk[ii] - n_coords[jj], axis=1))
        energy = q_const * ((1.0 / r_on) + (1.0 / r_ch) - (1.0 / r_oh) - (1.0 / r_cn))
        good = energy < -0.5
        if np.any(good):
            hbond[gi[good], jj[good]] = True

    def _cont(start: int, span: int) -> bool:
        if start < 0 or start + span >= n:
            return False
        return all(records[start + k]["prev_linked"] for k in range(1, span + 1))

    turn3 = np.array([_cont(i, 3) and bool(hbond[i, i + 3]) for i in range(n)], dtype=bool)
    turn4 = np.array([_cont(i, 4) and bool(hbond[i, i + 4]) for i in range(n)], dtype=bool)
    turn5 = np.array([_cont(i, 5) and bool(hbond[i, i + 5]) for i in range(n)], dtype=bool)

    # 1. Alpha-helix (H): consecutive 4-turns
    for i in range(1, n - 4):
        if turn4[i - 1] and turn4[i]:
            for k in range(i, min(n, i + 4)):
                states[k] = "H"
    for i, r in enumerate(records):
        hcode = header_helix.get((r["chain"], r["seq"]))
        if hcode == "H":
            states[i] = "H"

    # 2. Beta-sheet (E): parallel and antiparallel bridges (not already H)
    bridge = np.zeros(n, dtype=bool)
    for i in range(n):
        for j in range(i + 3, n):
            if records[i]["chain"] == records[j]["chain"] and j - i < 3:
                continue
            anti = bool(hbond[i, j] and hbond[j, i])
            if not anti and i > 0 and j > 0 and i + 1 < n and j + 1 < n:
                if (
                    records[i]["prev_linked"]
                    and records[i + 1]["prev_linked"]
                    and records[j]["prev_linked"]
                    and records[j + 1]["prev_linked"]
                ):
                    anti = bool(hbond[i - 1, j + 1] and hbond[j - 1, i + 1])
            para = False
            if i > 0 and i + 1 < n and records[i]["prev_linked"] and records[i + 1]["prev_linked"]:
                if hbond[i - 1, j] and hbond[j, i + 1]:
                    para = True
            if not para and j > 0 and j + 1 < n and records[j]["prev_linked"] and records[j + 1]["prev_linked"]:
                if hbond[j - 1, i] and hbond[i, j + 1]:
                    para = True
            if anti or para:
                bridge[i] = True
                bridge[j] = True

    for i in range(n):
        if bridge[i] and states[i] != "H":
            states[i] = "E"
    # Close single-residue bulges flanked by E on same linked chain
    for i in range(1, n - 1):
        if (
            states[i] == "C"
            and records[i]["prev_linked"]
            and records[i + 1]["prev_linked"]
            and states[i - 1] == "E"
            and states[i + 1] == "E"
        ):
            states[i] = "E"
    for i, r in enumerate(records):
        if (r["chain"], r["seq"]) in header_sheet and states[i] != "H":
            states[i] = "E"

    # 3. 3_10 helix (G): consecutive 3-turns not already H or E
    for i in range(1, n - 3):
        if turn3[i - 1] and turn3[i]:
            for k in range(i, min(n, i + 3)):
                if states[k] not in ("H", "E"):
                    states[k] = "G"
    for i, r in enumerate(records):
        if header_helix.get((r["chain"], r["seq"])) == "G" and states[i] not in ("H", "E"):
            states[i] = "G"

    # 4. Turns (T): internal residues of 3/4/5-turns or tight CA bend > 70 deg near H-bond
    for i in range(n):
        if turn3[i]:
            for k in range(i + 1, min(n, i + 3)):
                if states[k] == "C":
                    states[k] = "T"
        if turn4[i]:
            for k in range(i + 1, min(n, i + 4)):
                if states[k] == "C":
                    states[k] = "T"
        if turn5[i]:
            for k in range(i + 1, min(n, i + 5)):
                if states[k] == "C":
                    states[k] = "T"

    has_any_hb = np.any(hbond, axis=0) | np.any(hbond, axis=1)
    for i in range(2, n - 2):
        if states[i] != "C":
            continue
        if not (
            records[i - 1]["prev_linked"]
            and records[i]["prev_linked"]
            and records[i + 1]["prev_linked"]
            and records[i + 2]["prev_linked"]
        ):
            continue
        ca0, ca2, ca4 = records[i - 2]["ca"], records[i]["ca"], records[i + 2]["ca"]
        if ca0 is None or ca2 is None or ca4 is None:
            continue
        v1 = _normalize(ca2 - ca0)
        v2 = _normalize(ca4 - ca2)
        dot = float(np.clip(np.dot(v1, v2), -1.0, 1.0))
        kappa = math.degrees(math.acos(dot))
        if kappa > 70.0 and bool(np.any(has_any_hb[max(0, i - 1) : min(n, i + 2)])):
            states[i] = "T"

    return {records[i]["key"]: states[i] for i in range(n)}


def _eval_rama_grid(phi: np.ndarray, psi: np.ndarray, res_type: str) -> np.ndarray:
    """Evaluate periodic Lovell-style multi-basin density at arrays (phi, psi) in degrees."""
    basins = _RAMA_BASINS.get(res_type, _RAMA_BASINS["General"])
    score = np.zeros_like(phi, dtype=np.float64)
    for phi0, psi0, su, sv, theta_deg, weight in basins:
        dphi = ((phi - phi0 + 180.0) % 360.0) - 180.0
        dpsi = ((psi - psi0 + 180.0) % 360.0) - 180.0
        rad = math.radians(theta_deg)
        ct = math.cos(rad)
        st_v = math.sin(rad)
        u = dphi * ct + dpsi * st_v
        v = -dphi * st_v + dpsi * ct
        score += weight * np.exp(-0.5 * ((u / su) ** 2 + (v / sv) ** 2))
    return score


def _classify_rama_region(score: float) -> Literal["Favored", "Allowed", "Outlier"]:
    if score >= 1.0:
        return "Favored"
    if score >= 0.22:
        return "Allowed"
    return "Outlier"


def _histogram2d_rama(
    pts_subset: list[dict[str, Any]], hist_edges: np.ndarray
) -> list[list[int]]:
    if not pts_subset:
        return [[0] * 36 for _ in range(36)]
    phi_arr = np.clip(np.array([p["phi"] for p in pts_subset], dtype=np.float64), -180.0, 180.0)
    psi_arr = np.clip(np.array([p["psi"] for p in pts_subset], dtype=np.float64), -180.0, 180.0)
    # psi along rows (y-axis), phi along columns (x-axis) to match Plotly z[y][x]
    counts, _, _ = np.histogram2d(psi_arr, phi_arr, bins=[hist_edges, hist_edges])
    return counts.astype(int).tolist()


def compute_ramachandran(
    st: gemmi.Structure, session_id: str, name: str
) -> dict[str, Any]:
    """Compute backbone (phi, psi) torsion angles, residue classes, contours, and 36x36 density."""
    hist_bins = list(range(-175, 180, 10))
    hist_edges = np.linspace(-180.0, 180.0, 37)

    if len(st) == 0:
        empty_hist = [[0] * 36 for _ in range(36)]
        return {
            "session_id": session_id,
            "name": name,
            "total_evaluated": 0,
            "favored_count": 0,
            "allowed_count": 0,
            "outlier_count": 0,
            "favored_pct": 0.0,
            "allowed_pct": 0.0,
            "outlier_pct": 0.0,
            "outliers": [],
            "points": [],
            "grid_axes": list(range(-180, 181, 5)),
            "contours": {},
            "histogram_bins": hist_bins,
            "histogram_counts": empty_hist,
            "histogram_by_type": {
                tname: [row[:] for row in empty_hist]
                for tname in ("General", "Glycine", "Proline", "Pre-Pro")
            },
        }

    work = st.clone()
    if len(work) > 1:
        del work[1:]
    work.setup_entities()

    points: list[dict[str, Any]] = []
    outliers: list[dict[str, Any]] = []
    favored_count = 0
    allowed_count = 0
    outlier_count = 0

    for ch in work[0]:
        poly = ch.get_polymer()
        if len(poly) < 3:
            continue
        for idx in range(1, len(poly) - 1):
            r_prev, r_curr, r_next = poly[idx - 1], poly[idx], poly[idx + 1]
            c_prev = _atom_xyz(r_prev, "C")
            n_curr = _atom_xyz(r_curr, "N")
            c_curr = _atom_xyz(r_curr, "C")
            n_next = _atom_xyz(r_next, "N")
            if c_prev is None or n_curr is None or c_curr is None or n_next is None:
                continue
            if (
                float(np.linalg.norm(n_curr - c_prev)) > 2.0
                or float(np.linalg.norm(n_next - c_curr)) > 2.0
            ):
                continue

            phi_rad, psi_rad = gemmi.calculate_phi_psi(r_prev, r_curr, r_next)
            if math.isnan(phi_rad) or math.isnan(psi_rad):
                continue
            phi_deg = ((math.degrees(phi_rad) + 180.0) % 360.0) - 180.0
            psi_deg = ((math.degrees(psi_rad) + 180.0) % 360.0) - 180.0

            curr_name = r_curr.name.strip().upper()
            next_name = r_next.name.strip().upper()
            if curr_name == "GLY":
                res_type = "Glycine"
            elif curr_name == "PRO":
                res_type = "Proline"
            elif next_name == "PRO":
                res_type = "Pre-Pro"
            else:
                res_type = "General"

            sc = float(
                _eval_rama_grid(
                    np.array([phi_deg], dtype=np.float64),
                    np.array([psi_deg], dtype=np.float64),
                    res_type,
                )[0]
            )
            region = _classify_rama_region(sc)
            if region == "Favored":
                favored_count += 1
            elif region == "Allowed":
                allowed_count += 1
            else:
                outlier_count += 1

            pt = {
                "chain": ch.name,
                "seq": r_curr.seqid.num,
                "icode": _res_icode(r_curr),
                "resn": curr_name,
                "phi": round(phi_deg, 2),
                "psi": round(psi_deg, 2),
                "type": res_type,
                "region": region,
            }
            points.append(pt)
            if region == "Outlier":
                outliers.append(pt)

    total = len(points)
    fav_pct = round(100.0 * favored_count / total, 2) if total else 0.0
    all_pct = round(100.0 * allowed_count / total, 2) if total else 0.0
    out_pct = round(100.0 * outlier_count / total, 2) if total else 0.0

    grid_axes = list(range(-180, 181, 5))
    gx = np.array(grid_axes, dtype=np.float64)
    gxx, gyy = np.meshgrid(gx, gx)
    contours: dict[str, list[list[float]]] = {}
    for tname in ("General", "Glycine", "Proline", "Pre-Pro"):
        z = _eval_rama_grid(gxx, gyy, tname)
        contours[tname] = np.round(z, 3).tolist()

    histogram_counts = _histogram2d_rama(points, hist_edges)
    histogram_by_type = {
        tname: _histogram2d_rama([p for p in points if p["type"] == tname], hist_edges)
        for tname in ("General", "Glycine", "Proline", "Pre-Pro")
    }

    return {
        "session_id": session_id,
        "name": name,
        "total_evaluated": total,
        "favored_count": favored_count,
        "allowed_count": allowed_count,
        "outlier_count": outlier_count,
        "favored_pct": fav_pct,
        "allowed_pct": all_pct,
        "outlier_pct": out_pct,
        "outliers": outliers,
        "points": points,
        "grid_axes": grid_axes,
        "contours": contours,
        "histogram_bins": hist_bins,
        "histogram_counts": histogram_counts,
        "histogram_by_type": histogram_by_type,
    }


def compute_contact_map(
    st: gemmi.Structure,
    session_id: str,
    name: str,
    cutoff: float = 8.0,
    atom: Literal["CA", "CB"] = "CA",
    chain_a: str = "",
    chain_b: str = "",
) -> dict[str, Any]:
    """Compute vectorized pairwise residue distance / contact map (dense or sparse)."""
    if len(st) == 0:
        return {
            "session_id": session_id,
            "name": name,
            "cutoff": cutoff,
            "atom": atom,
            "chains": [],
            "chain_a": chain_a,
            "chain_b": chain_b,
            "symmetric": True,
            "sparse": False,
            "residues_x": [],
            "residues_y": [],
            "chain_boundaries": [],
            "matrix": [],
            "contacts": None,
            "contact_count": 0,
        }

    work = st.clone()
    if len(work) > 1:
        del work[1:]
    work.setup_entities()
    model = work[0]

    avail_chains = [ch.name for ch in model]

    def _collect_chain_res(ch_filter: str) -> tuple[list[dict[str, Any]], np.ndarray]:
        meta: list[dict[str, Any]] = []
        coords: list[np.ndarray] = []
        for ch in model:
            if ch_filter and ch.name != ch_filter:
                continue
            poly = ch.get_polymer()
            res_iter = list(poly) if len(poly) > 0 else [
                r for r in ch if not r.is_water()
            ]
            for res in res_iter:
                resn = res.name.strip().upper()
                xyz: np.ndarray | None = None
                if atom == "CB" and resn != "GLY":
                    xyz = _atom_xyz(res, "CB")
                if xyz is None:
                    xyz = _atom_xyz(res, "CA")
                if xyz is None:
                    continue
                meta.append(
                    {
                        "chain": ch.name,
                        "seq": res.seqid.num,
                        "icode": _res_icode(res),
                        "resn": resn,
                    }
                )
                coords.append(xyz)
        arr = np.vstack(coords) if coords else np.zeros((0, 3), dtype=np.float64)
        return meta, arr

    ca_clean = chain_a.strip()
    cb_clean = chain_b.strip()
    if not ca_clean and cb_clean:
        ca_clean = cb_clean

    if not ca_clean and not cb_clean:
        res_x, coords_x = _collect_chain_res("")
        res_y, coords_y = res_x, coords_x
        symmetric = True
    elif ca_clean and (not cb_clean or ca_clean == cb_clean):
        res_x, coords_x = _collect_chain_res(ca_clean)
        res_y, coords_y = res_x, coords_x
        symmetric = True
    else:
        res_x, coords_x = _collect_chain_res(ca_clean)
        res_y, coords_y = _collect_chain_res(cb_clean)
        symmetric = False

    # Chain boundary indices along X axis
    boundaries: list[dict[str, Any]] = []
    if res_x:
        prev_c = res_x[0]["chain"]
        for i, item in enumerate(res_x):
            if item["chain"] != prev_c:
                boundaries.append({"index": i, "chain": item["chain"]})
                prev_c = item["chain"]

    nx, ny = len(res_x), len(res_y)
    if nx == 0 or ny == 0:
        return {
            "session_id": session_id,
            "name": name,
            "cutoff": cutoff,
            "atom": atom,
            "chains": avail_chains,
            "chain_a": ca_clean,
            "chain_b": cb_clean,
            "symmetric": symmetric,
            "sparse": False,
            "residues_x": res_x,
            "residues_y": res_y,
            "chain_boundaries": boundaries,
            "matrix": [],
            "contacts": None,
            "contact_count": 0,
        }

    if nx <= 1200 and ny <= 1200:
        diff = coords_y[:, None, :] - coords_x[None, :, :]
        dists = np.linalg.norm(diff, axis=2)
        if symmetric:
            iu, ju = np.triu_indices(nx, k=1)
            contact_count = int(np.sum(dists[iu, ju] <= cutoff))
        else:
            contact_count = int(np.sum(dists <= cutoff))
        return {
            "session_id": session_id,
            "name": name,
            "cutoff": cutoff,
            "atom": atom,
            "chains": avail_chains,
            "chain_a": ca_clean,
            "chain_b": cb_clean,
            "symmetric": symmetric,
            "sparse": False,
            "residues_x": res_x,
            "residues_y": res_y,
            "chain_boundaries": boundaries,
            "matrix": np.round(dists, 2).tolist(),
            "contacts": None,
            "contact_count": contact_count,
        }

    # Sparse vectorized mode for large complexes (> 1200 residues)
    max_r = max(float(cutoff), 15.0)
    contacts: list[list[float]] = []
    contact_count = 0
    chunk = 256
    for y0 in range(0, ny, chunk):
        y1 = min(ny, y0 + chunk)
        diff = coords_y[y0:y1, None, :] - coords_x[None, :, :]
        d_blk = np.linalg.norm(diff, axis=2)
        if symmetric:
            r_idx = np.arange(y0, y1)[:, None]
            c_idx = np.arange(nx)[None, :]
            mask = (c_idx > r_idx) & (d_blk <= max_r)
        else:
            mask = d_blk <= max_r
        yi_loc, xi = np.where(mask)
        for yl, x_i in zip(yi_loc.tolist(), xi.tolist()):
            d_val = float(d_blk[yl, x_i])
            if d_val <= cutoff:
                contact_count += 1
            contacts.append([int(x_i), int(y0 + yl), round(d_val, 2)])

    return {
        "session_id": session_id,
        "name": name,
        "cutoff": cutoff,
        "atom": atom,
        "chains": avail_chains,
        "chain_a": ca_clean,
        "chain_b": cb_clean,
        "symmetric": symmetric,
        "sparse": True,
        "max_sparse_dist": max_r,
        "residues_x": res_x,
        "residues_y": res_y,
        "chain_boundaries": boundaries,
        "matrix": None,
        "contacts": contacts,
        "contact_count": contact_count,
    }


def _detect_bfactor_mode(
    st: gemmi.Structure, name: str, source_path: str, b_vals: list[float]
) -> Literal["plddt", "bfactor"]:
    combined = f"{name} {source_path}".lower()
    if any(m in combined for m in _AI_MODEL_MARKERS):
        return "plddt"

    meta_tokens: list[str] = [st.name or ""]
    try:
        meta_tokens.extend(f"{k}:{v}" for k, v in st.info.items())
    except Exception:
        pass
    try:
        meta_tokens.extend(st.raw_remarks)
    except Exception:
        pass
    st_meta = " ".join(meta_tokens).lower()
    if any(
        m in st_meta
        for m in (
            "alphafold",
            "colabfold",
            "esmfold",
            "boltz",
            "chai",
            "openfold",
            "omegafold",
            "rosettafold",
            "plddt",
            "ma_qa_metric",
        )
    ):
        return "plddt"

    if not b_vals:
        return "bfactor"
    arr = np.asarray(b_vals, dtype=np.float64)
    min_b = float(np.min(arr))
    max_b = float(np.max(arr))
    med_b = float(np.median(arr))
    pct_ge_70 = float(np.mean(arr >= 70.0))
    if (
        0.0 <= min_b
        and max_b <= 100.05
        and not st.cell.is_crystal()
        and float(st.resolution or 0.0) == 0.0
        and (med_b >= 68.0 or pct_ge_70 >= 0.55)
    ):
        return "plddt"
    return "bfactor"


def compute_residue_profiles(
    st: gemmi.Structure, session_id: str, name: str, source_path: str = ""
) -> dict[str, Any]:
    """Compute per-residue B-factor/pLDDT, ShrakeRupley SASA, RSA, and 5-state SS."""
    if len(st) == 0:
        return {
            "session_id": session_id,
            "name": name,
            "bfactor_mode": "bfactor",
            "chains": [],
            "chain_boundaries": [],
            "residues": [],
            "ss_summary": {"counts": {k: 0 for k in "HGETC"}, "pct": {k: 0.0 for k in "HGETC"}},
            "mean_bfactor": 0.0,
            "mean_sasa": 0.0,
            "buried_count": 0,
            "exposed_count": 0,
        }

    ss_map = compute_secondary_structure_5state(st)

    work = st.clone()
    if len(work) > 1:
        del work[1:]
    work.setup_entities()
    work.remove_hydrogens()
    work.remove_ligands_and_waters()
    work.remove_empty_chains()

    sasa_map: dict[tuple[str, int, str], float] = {}
    if len(work) > 0 and sum(len(r) for c in work[0] for r in c) > 0:
        bio = to_biopython(work, safe_block_name(name))
        bio_model = bio[0]
        sr = ShrakeRupley()
        sr.compute(bio_model, level="R")
        for bch in bio_model:
            for bres in bch:
                het, seq_num, ic = bres.id
                if het != " ":
                    continue
                ic_clean = "" if not ic or ic == " " else str(ic).strip()
                sasa_map[(str(bch.id), int(seq_num), ic_clean)] = float(getattr(bres, "sasa", 0.0))

    orig_model = st[0]
    chains: list[str] = []
    chain_boundaries: list[dict[str, Any]] = []
    residues_out: list[dict[str, Any]] = []
    b_vals: list[float] = []
    ss_counts = {"H": 0, "G": 0, "E": 0, "T": 0, "C": 0}
    buried = 0
    exposed = 0

    for ch in orig_model:
        poly = ch.get_polymer()
        res_iter = list(poly) if len(poly) > 0 else [
            r for r in ch if not r.is_water() and r.find_atom("CA", "\0") is not None
        ]
        if not res_iter:
            continue
        chains.append(ch.name)
        start_idx = len(residues_out) + 1
        for res in res_iter:
            ic = _res_icode(res)
            key = (ch.name, res.seqid.num, ic)
            resn = res.name.strip().upper()
            ca = res.find_atom("CA", "\0")
            if ca is not None:
                bfac = float(ca.b_iso)
            else:
                bs = [float(a.b_iso) for a in res]
                bfac = float(sum(bs) / len(bs)) if bs else 0.0
            b_vals.append(bfac)

            sasa_val = float(sasa_map.get(key, 0.0))
            max_asa = MAX_ASA_TIEN_2013.get(resn, 200.0)
            rsa_val = round(min(1.5, sasa_val / max_asa), 4) if max_asa > 0 else 0.0
            if rsa_val < 0.20:
                buried += 1
            else:
                exposed += 1

            ss_code = ss_map.get(key, "C")
            if ss_code not in ss_counts:
                ss_code = "C"
            ss_counts[ss_code] += 1

            residues_out.append(
                {
                    "chain": ch.name,
                    "seq": res.seqid.num,
                    "icode": ic,
                    "resn": resn,
                    "bfactor": round(bfac, 2),
                    "sasa": round(sasa_val, 2),
                    "rsa": rsa_val,
                    "ss": ss_code,
                }
            )
        end_idx = len(residues_out)
        if end_idx >= start_idx:
            chain_boundaries.append(
                {"chain": ch.name, "start_index": start_idx, "end_index": end_idx}
            )

    n_res = len(residues_out)
    bfactor_mode = _detect_bfactor_mode(st, name, source_path, b_vals)
    ss_pct = {k: round((100.0 * v / n_res) if n_res else 0.0, 2) for k, v in ss_counts.items()}
    mean_b = round(sum(b_vals) / n_res, 2) if n_res else 0.0
    mean_sasa = round(sum(r["sasa"] for r in residues_out) / n_res, 2) if n_res else 0.0

    return {
        "session_id": session_id,
        "name": name,
        "bfactor_mode": bfactor_mode,
        "chains": chains,
        "chain_boundaries": chain_boundaries,
        "residues": residues_out,
        "ss_summary": {"counts": ss_counts, "pct": ss_pct},
        "mean_bfactor": mean_b,
        "mean_sasa": mean_sasa,
        "buried_count": buried,
        "exposed_count": exposed,
    }
