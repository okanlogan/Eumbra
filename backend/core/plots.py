"""Structural bioinformatics analysis plots computed from gemmi / Biopython / NumPy."""

from __future__ import annotations

import copy
import hashlib
import io
import math
import re
import threading
from array import array
from collections import Counter, OrderedDict
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import gemmi
import numpy as np
from Bio.PDB.SASA import ShrakeRupley

from ..config import get_top8000_dir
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


# Richardson Lab Top8000 distributions (CC BY 4.0; Williams et al. 2018, Lovell et al. 2003).
# Classification thresholds and residue-class priority follow MolProbity / cctbx
# mmtbx/validation/ramalyze.py (evalScore and is_cislike_peptide) and rama_eval.h.
_RAMA_TABLES: dict[str, tuple[str, float, str]] = {
    "General": (
        "general-noGPIVpreP",
        0.0005,
        "ccdbc6a201ca2510119e77b0dd169ca2cdea7f2c9ed348555a3b1129f8c2b00a",
    ),
    "Glycine": (
        "gly-sym",
        0.001,
        "89c75a5ac036ff3309c51b46a2412f30137827abaff4606209ed41e04fcba637",
    ),
    "Trans-Proline": (
        "transpro",
        0.001,
        "092b4c0bcd2fe846a063000c83d13cbe62ff43b2dafd67ecb8a47042cce747ec",
    ),
    "Cis-Proline": (
        "cispro",
        0.002,
        "143a3004668baefaf6749bd9c2acbe829d3b1a93059c74ba766b04f1e00f43ab",
    ),
    "Pre-Proline": (
        "prepro-noGP",
        0.001,
        "1cc10b92911d47ca775f0a8131a029b42634dbe26364cece4cfdc8c85b9c3fab",
    ),
    "Isoleucine / Valine": (
        "ileval-nopreP",
        0.001,
        "567e1318128a50b8f44362427bf717d564749936d22d5dbfd34e5b0c17819276",
    ),
}
_RAMA_FAVORED = 0.02

TOP8000_PROVENANCE: dict[str, Any] = {
    "dataset": "Top8000 Ramachandran Percentage Contour Grids",
    "version": "Top8000-2016 (rlabduke/reference_data Top8000_ramachandran_pct_contour_grids)",
    "source": "https://github.com/rlabduke/reference_data/tree/master/Top8000/Top8000_ramachandran_pct_contour_grids",
    "license": "CC-BY-4.0",
    "attribution": "Richardson Lab at Duke University (Williams et al., Protein Sci. 2018; Lovell et al., Proteins 2003)",
    "interpolation": "periodic_bilinear_2deg_odd_nodes",
    "tables": {
        cls_name: {
            "filename": f"rama8000-{stem}.data",
            "sha256": sha256_hex,
            "favored_threshold": _RAMA_FAVORED,
            "allowed_threshold": allowed,
        }
        for cls_name, (stem, allowed, sha256_hex) in _RAMA_TABLES.items()
    },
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

    Kabsch-Sander N-H...O=C electrostatic hydrogen-bond model combined with explicit header
    HELIX/SHEET annotations when available. H-bonds are kept as a sparse pair set (KD-tree candidate
    search), so memory and time scale ~linearly with residue count (no n x n matrices), which matters
    because every editor session serialization runs this.
    """
    if len(st) == 0:
        return {}

    work = st.clone()
    if len(work) > 1:
        del work[1:]
    work.setup_entities()
    model = work[0]

    keys: list[tuple[str, int, str]] = []
    chain_names: list[str] = []
    seqs: list[int] = []
    pos_in_chain: list[int] = []
    is_pro: list[bool] = []
    nan3 = (math.nan, math.nan, math.nan)
    xyz: dict[str, list[tuple[float, float, float]]] = {k: [] for k in ("N", "CA", "C", "O", "H")}
    chain_spans: dict[str, list[int]] = {}

    def _xyz(res: gemmi.Residue, name: str):
        # "\0" matches only unlabelled atoms; take the first conformer of an altLoc-only backbone.
        atom = res.find_atom(name, "\0") or res.find_atom(name, "*")
        return None if atom is None else (atom.pos.x, atom.pos.y, atom.pos.z)

    for ch in model:
        poly = ch.get_polymer()
        res_iter = list(poly) if len(poly) > 0 else [
            r for r in ch if not r.is_water() and r.find_atom("CA", "*") is not None
        ]
        idxs: list[int] = []
        for p_i, res in enumerate(res_iter):
            idxs.append(len(keys))
            keys.append((ch.name, res.seqid.num, _res_icode(res)))
            chain_names.append(ch.name)
            seqs.append(res.seqid.num)
            pos_in_chain.append(p_i)
            resn = res.name.strip().upper()
            is_pro.append(resn == "PRO")
            n_xyz = _xyz(res, "N")
            for nm in ("N", "CA", "C", "O"):
                v = n_xyz if nm == "N" else _xyz(res, nm)
                xyz[nm].append(v if v is not None else nan3)
            h_xyz = nan3
            if n_xyz is not None and resn != "PRO":
                for h_name in ("H", "HN", "H1"):
                    cand = _xyz(res, h_name)
                    if cand is not None and float(np.linalg.norm(np.array(cand) - np.array(n_xyz))) <= 1.35:
                        h_xyz = cand
                        break
            xyz["H"].append(h_xyz)
        chain_spans.setdefault(ch.name, []).extend(idxs)

    n = len(keys)
    if n == 0:
        return {}

    N = np.asarray(xyz["N"], dtype=np.float64)
    CA = np.asarray(xyz["CA"], dtype=np.float64)
    C = np.asarray(xyz["C"], dtype=np.float64)
    O = np.asarray(xyz["O"], dtype=np.float64)
    H = np.asarray(xyz["H"], dtype=np.float64)
    has = {k: ~np.isnan(v[:, 0]) for k, v in (("N", N), ("CA", CA), ("C", C), ("O", O), ("H", H))}
    pos_arr = np.asarray(pos_in_chain)

    # Peptide link to the previous residue of the same chain (C(i-1)-N(i) <= 2.2 A).
    prev_linked = np.zeros(n, dtype=bool)
    if n > 1:
        d_link = np.linalg.norm(N[1:] - C[:-1], axis=1)
        prev_linked[1:] = (pos_arr[1:] > 0) & has["C"][:-1] & has["N"][1:] & (d_link <= 2.2)

    # Ideal amide H on the C(i-1)-N-CA bisector when no explicit H is present.
    pro = np.asarray(is_pro)
    need_h = ~has["H"] & has["N"] & ~pro & prev_linked & has["CA"]
    if np.any(need_h):
        idx = np.nonzero(need_h)[0]

        def _unit(v: np.ndarray) -> np.ndarray:
            nrm = np.linalg.norm(v, axis=1)
            out = np.zeros_like(v)
            ok = nrm >= 1e-8
            out[ok] = v[ok] / nrm[ok][:, None]
            return out

        bis = _unit(_unit(N[idx] - C[idx - 1]) + _unit(N[idx] - CA[idx]))
        ok = np.linalg.norm(bis, axis=1) > 0.1
        H[idx[ok]] = N[idx[ok]] + 1.01 * bis[ok]
        has["H"][idx[ok]] = True

    states = ["C"] * n

    index_of = {key: i for i, key in enumerate(keys)}

    def _header_span(start: gemmi.AtomAddress, end: gemmi.AtomAddress) -> list[int]:
        """Residues covered by a HELIX/SHEET record, honouring insertion codes at both ends."""
        ch_id = start.chain_name.strip()
        span = chain_spans.get(ch_id, [])
        ends = [index_of.get((ch_id, a.res_id.seqid.num, _res_icode(a.res_id))) for a in (start, end)]
        if None not in ends:
            return [i for i in span if min(ends) <= i <= max(ends)]
        nums = [a.res_id.seqid.num for a in (start, end)]
        return [i for i in span if min(nums) <= seqs[i] <= max(nums)]

    header_helix: dict[int, str] = {}
    for hx in work.helices:
        code = "G" if int(hx.pdb_helix_class.value) == 5 else "H"
        header_helix.update(dict.fromkeys(_header_span(hx.start, hx.end), code))

    header_sheet: set[int] = set()
    for sh in work.sheets:
        for strand in sh.strands:
            header_sheet.update(_header_span(strand.start, strand.end))

    # Sparse H-bonds: (acceptor i: C=O, donor j: N-H) with E < -0.5 kcal/mol.
    hb: set[tuple[int, int]] = set()
    acc = np.nonzero(has["C"] & has["O"])[0]
    don = np.nonzero(has["N"] & has["H"])[0]
    if len(acc) and len(don):
        from scipy.spatial import cKDTree

        tree = cKDTree(N[don])
        hits = tree.query_ball_point(O[acc], r=5.2)
        ii_l: list[int] = []
        jj_l: list[int] = []
        for a_pos, lst in enumerate(hits):
            if lst:
                ii_l.extend([int(acc[a_pos])] * len(lst))
                jj_l.extend(int(don[k]) for k in lst)
        if ii_l:
            ii = np.asarray(ii_l)
            jj = np.asarray(jj_l)
            chain_arr = np.asarray(chain_names)
            d_on = np.linalg.norm(O[ii] - N[jj], axis=1)
            keep = (d_on < 5.2) & ~((chain_arr[ii] == chain_arr[jj]) & (np.abs(ii - jj) < 2))
            ii, jj, d_on = ii[keep], jj[keep], d_on[keep]
            q_const = 0.42 * 0.20 * 332.0
            r_on = np.maximum(0.4, d_on)
            r_ch = np.maximum(0.4, np.linalg.norm(C[ii] - H[jj], axis=1))
            r_oh = np.maximum(0.4, np.linalg.norm(O[ii] - H[jj], axis=1))
            r_cn = np.maximum(0.4, np.linalg.norm(C[ii] - N[jj], axis=1))
            energy = q_const * ((1.0 / r_on) + (1.0 / r_ch) - (1.0 / r_oh) - (1.0 / r_cn))
            good = energy < -0.5
            hb = set(zip(ii[good].tolist(), jj[good].tolist()))

    # cont(i, span): residues i+1..i+span are all peptide-linked (and i+span < n).
    link_cum = np.concatenate([[0], np.cumsum(prev_linked.astype(np.int64))])

    def _turn(span: int) -> np.ndarray:
        out = np.zeros(n, dtype=bool)
        for i in range(max(0, n - span)):
            if (i, i + span) in hb and link_cum[i + span + 1] - link_cum[i + 1] == span:
                out[i] = True
        return out

    turn3, turn4, turn5 = _turn(3), _turn(4), _turn(5)

    # 1. Alpha-helix (H): consecutive 4-turns
    for i in range(1, n - 4):
        if turn4[i - 1] and turn4[i]:
            for k in range(i, min(n, i + 4)):
                states[k] = "H"
    for i in range(n):
        if header_helix.get(i) == "H":
            states[i] = "H"

    # 2. Beta-sheet (E): antiparallel / parallel bridges (j - i >= 3)
    bridge = np.zeros(n, dtype=bool)

    def ok_mid(i: int) -> bool:
        return 0 <= i and i + 1 < n and bool(prev_linked[i]) and bool(prev_linked[i + 1])

    for a, b in hb:
        # direct antiparallel pair: i -> j and j -> i
        if b - a >= 3 and (b, a) in hb:
            bridge[a] = bridge[b] = True
        if n >= 5:
            # antiparallel (i-1 -> j+1, j-1 -> i+1): a = i-1, b = j+1
            i, j = a + 1, b - 1
            if j - i >= 3 and i <= n - 2 and j >= 1 and (j - 1, i + 1) in hb and ok_mid(i) and ok_mid(j):
                bridge[i] = bridge[j] = True
        if n >= 4:
            # parallel (i-1 -> j, j -> i+1): a = i-1, b = j
            i, j = a + 1, b
            if j - i >= 3 and i <= n - 2 and (j, i + 1) in hb and ok_mid(i):
                bridge[i] = bridge[j] = True
            # parallel (j-1 -> i, i -> j+1): a = j-1, b = i
            i, j = b, a + 1
            if j - i >= 3 and j <= n - 2 and (i, j + 1) in hb and ok_mid(j):
                bridge[i] = bridge[j] = True

    for i in range(n):
        if bridge[i] and states[i] != "H":
            states[i] = "E"
    for i in range(1, n - 1):
        if states[i] == "C" and prev_linked[i] and prev_linked[i + 1] and states[i - 1] == "E" and states[i + 1] == "E":
            states[i] = "E"
    for i in range(n):
        if i in header_sheet and states[i] != "H":
            states[i] = "E"

    # 3. 3_10 helix (G): consecutive 3-turns not already H or E
    for i in range(1, n - 3):
        if turn3[i - 1] and turn3[i]:
            for k in range(i, min(n, i + 3)):
                if states[k] not in ("H", "E"):
                    states[k] = "G"
    for i in range(n):
        if header_helix.get(i) == "G" and states[i] not in ("H", "E"):
            states[i] = "G"

    # 4. Turns (T): internal residues of 3/4/5-turns or tight CA bend > 70 deg near an H-bond
    for span, turn in ((3, turn3), (4, turn4), (5, turn5)):
        for i in np.nonzero(turn)[0].tolist():
            for k in range(i + 1, min(n, i + span)):
                if states[k] == "C":
                    states[k] = "T"

    has_any_hb = np.zeros(n, dtype=bool)
    for a, b in hb:
        has_any_hb[a] = has_any_hb[b] = True
    for i in range(2, n - 2):
        if states[i] != "C":
            continue
        if not (prev_linked[i - 1] and prev_linked[i] and prev_linked[i + 1] and prev_linked[i + 2]):
            continue
        if not (has["CA"][i - 2] and has["CA"][i] and has["CA"][i + 2]):
            continue
        v1 = _normalize(CA[i] - CA[i - 2])
        v2 = _normalize(CA[i + 2] - CA[i])
        dot = float(np.clip(np.dot(v1, v2), -1.0, 1.0))
        kappa = math.degrees(math.acos(dot))
        if kappa > 70.0 and bool(np.any(has_any_hb[max(0, i - 1) : min(n, i + 2)])):
            states[i] = "T"

    return {keys[i]: states[i] for i in range(n)}


@lru_cache(maxsize=12)
def _load_rama_grid(res_type: str, data_dir: Path) -> np.ndarray:
    """Load and SHA-256-verify sparse (phi, psi, probability) Top8000 rows offline."""
    stem, _, expected_sha256 = _RAMA_TABLES[res_type]
    path = data_dir / f"rama8000-{stem}.data"
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ValueError(
            f"Top8000 checksum mismatch for {path.name}: expected {expected_sha256}, got {digest}"
        )
    rows = np.loadtxt(io.StringIO(raw.decode("utf-8")), dtype=np.float64, ndmin=2)
    bins = (rows[:, :2] + 179.0) / 2.0
    if (
        rows.shape[1] != 3
        or not np.isfinite(rows).all()
        or not np.all(bins == np.floor(bins))
        or np.any((bins < 0) | (bins >= 180))
        or np.any((rows[:, 2] < 0) | (rows[:, 2] > 1))
    ):
        raise ValueError(f"Invalid Top8000 table: {path.name}")
    x, y = bins.astype(np.intp).T
    flat = y * 180 + x
    if len(np.unique(flat)) != len(flat):
        raise ValueError(f"Duplicate (phi, psi) bin in Top8000 table: {path.name}")
    grid = np.zeros((180, 180), dtype=np.float64)
    grid[y, x] = rows[:, 2]
    grid.setflags(write=False)
    return grid


def _rama_grid(res_type: str) -> np.ndarray:
    """Return immutable 180x180 Top8000 probability grid from bundled offline resources."""
    return _load_rama_grid(res_type, get_top8000_dir())


def _eval_rama_grid(phi: np.ndarray | float, psi: np.ndarray | float, res_type: str) -> np.ndarray:
    """Periodic bilinear interpolation on odd-degree nodes (-179..179, step 2°), wrapping across ±180°."""
    grid = _rama_grid(res_type)
    x = (np.asarray(phi, dtype=np.float64) + 179.0) / 2.0
    y = (np.asarray(psi, dtype=np.float64) + 179.0) / 2.0
    ix, iy = np.floor(x).astype(np.intp), np.floor(y).astype(np.intp)
    dx, dy = x - ix, y - iy
    x0, x1 = ix % 180, (ix + 1) % 180
    y0, y1 = iy % 180, (iy + 1) % 180
    lo = grid[y0, x0] * (1.0 - dx) + grid[y0, x1] * dx
    hi = grid[y1, x0] * (1.0 - dx) + grid[y1, x1] * dx
    return lo * (1.0 - dy) + hi * dy


def _classify_rama_region(score: float, res_type: str = "General") -> Literal["Favored", "Allowed", "Outlier"]:
    if score >= _RAMA_FAVORED:
        return "Favored"
    return "Allowed" if score >= _RAMA_TABLES[res_type][1] else "Outlier"


def _rama_type(aa: str, following: str, omega: float | None) -> str:
    """Assign one of the six MolProbity/cctbx Top8000 residue classes.

    Accepts canonical 3-letter residue names (e.g. ``GLY``, ``PRO``, ``ILE``, ``VAL``, ``MSE``,
    ``UNK``, ``SAR``) as used by ``mmtbx.validation.ramalyze``, as well as canonical 1-letter codes
    for unit-test convenience.
    """
    cur = aa.strip().upper()
    nxt = following.strip().upper()
    if cur in ("GLY", "G"):
        return "Glycine"
    if cur in ("PRO", "P"):
        if omega is None:
            raise ValueError("missing_omega")
        return "Cis-Proline" if abs(omega) < 90.0 else "Trans-Proline"
    if nxt in ("PRO", "P"):
        return "Pre-Proline"
    if cur in ("ILE", "VAL", "I", "V"):
        return "Isoleucine / Valine"
    return "General"


def _wrap_angle_deg(rad: float) -> float:
    return (math.degrees(rad) + 180.0) % 360.0 - 180.0


def _rama_conformer(
    prev: gemmi.Residue | Sequence[gemmi.Residue],
    curr: gemmi.Residue,
    nxt: gemmi.Residue | Sequence[gemmi.Residue],
    proline: bool,
) -> tuple[float, float, float | None, str, float, str]:
    """Select one complete, unmixed backbone conformer and compute (phi, psi, omega, altloc, mean_occ, nxt_resn).

    Blank-altloc atoms are shared across conformers, while distinct non-blank conformers (e.g. A and B)
    are never mixed. Zero-occupancy modeled backbone coordinates (occ >= 0) are retained to match
    MolProbity / cctbx ramalyze crystallographic handling; positive occupancy wins via mean occupancy.
    """
    prev_group = (prev,) if isinstance(prev, gemmi.Residue) else tuple(prev)
    nxt_group = (nxt,) if isinstance(nxt, gemmi.Residue) else tuple(nxt)
    sites = (
        (prev_group, "C"),
        ((curr,), "N"),
        ((curr,), "CA"),
        ((curr,), "C"),
        (nxt_group, "N"),
        (prev_group, "CA"),
    )
    choices: list[dict[str, tuple[gemmi.Atom, str]]] = []
    for res_group, atom_name in sites:
        by_alt: dict[str, tuple[gemmi.Atom, str]] = {}
        for residue in res_group:
            res_label = residue.name.strip().upper()
            for atom in residue:
                if (
                    atom.name == atom_name
                    and math.isfinite(atom.occ)
                    and atom.occ >= 0.0
                    and all(map(math.isfinite, atom.pos.tolist()))
                ):
                    alt = atom.altloc.strip(" \x00")
                    if alt not in by_alt or atom.occ > by_alt[alt][0].occ:
                        by_alt[alt] = (atom, res_label)
        choices.append(by_alt)

    req = 6 if proline else 5
    if not all(choices[:5]):
        raise ValueError("missing_backbone")
    if proline and not choices[5]:
        raise ValueError("missing_omega")

    non_blank = sorted(set().union(*(d.keys() for d in choices[:req])) - {""})
    labels = (["", *non_blank] if all("" in d for d in choices[:req]) else non_blank) or [""]

    # Gemmi can return zero for a dihedral with a collinear defining plane.
    def valid_plane(a: gemmi.Atom | None, b: gemmi.Atom | None, c: gemmi.Atom | None) -> bool:
        return a is not None and b is not None and c is not None and (a.pos - b.pos).cross(c.pos - b.pos).length() > 1e-8

    candidates: list[tuple[float, int, str, list[gemmi.Atom | None], str]] = []
    has_compatible_altloc = False
    has_linked_backbone = False
    for order_idx, label in enumerate(labels):
        picked = [d.get(label, d.get("")) for d in choices]
        if any(p is None for p in picked[:req]):
            continue
        has_compatible_altloc = True
        atoms = [p[0] if p is not None else None for p in picked]
        assert atoms[0] is not None and atoms[1] is not None and atoms[3] is not None and atoms[4] is not None
        if not (0.0 < atoms[0].pos.dist(atoms[1].pos) < 2.0 and 0.0 < atoms[3].pos.dist(atoms[4].pos) < 2.0):
            continue
        has_linked_backbone = True
        if not all(valid_plane(*atoms[i : i + 3]) for i in range(3)):
            continue
        if proline and not valid_plane(atoms[5], atoms[0], atoms[1]):
            continue
        # Mean occupancy over the required dihedral atoms prevents optional prev.CA from biasing non-Proline.
        mean_occ = sum(a.occ for a in atoms[:req] if a is not None) / float(req)
        nxt_resn = picked[4][1] if picked[4] is not None else ""
        candidates.append((mean_occ, -order_idx, label, atoms, nxt_resn))

    if not candidates:
        if has_linked_backbone:
            raise ValueError("undefined_angle")
        if has_compatible_altloc:
            raise ValueError("chain_break")
        raise ValueError("incompatible_altloc")

    mean_occ, _, label, atoms, nxt_resn = max(candidates, key=lambda c: (c[0], c[1]))

    left, middle, right = gemmi.Residue(), gemmi.Residue(), gemmi.Residue()
    for residue, atom in zip((left, middle, middle, middle, right, left), atoms):
        if atom is not None:
            residue.add_atom(atom).altloc = "\x00"
    phi, psi = gemmi.calculate_phi_psi(left, middle, right)
    if not (math.isfinite(phi) and math.isfinite(psi)):
        raise ValueError("undefined_angle")
    has_omega = atoms[5] is not None and valid_plane(atoms[5], atoms[0], atoms[1])
    omega_rad = gemmi.calculate_omega(left, middle) if has_omega else math.nan
    omega_deg = _wrap_angle_deg(omega_rad) if math.isfinite(omega_rad) else None
    return _wrap_angle_deg(phi), _wrap_angle_deg(psi), omega_deg, label, mean_occ, nxt_resn


def _rama_angles(
    prev: gemmi.Residue | Sequence[gemmi.Residue],
    curr: gemmi.Residue,
    nxt: gemmi.Residue | Sequence[gemmi.Residue],
    proline: bool,
) -> tuple[float, float, float | None, str]:
    """Use one complete backbone conformer, sharing blank atoms. Never mix A and B."""
    phi, psi, omega, label, _, _ = _rama_conformer(prev, curr, nxt, proline)
    return phi, psi, omega, label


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


def _group_polymer_positions(poly: gemmi.ResidueSpan) -> list[list[gemmi.Residue]]:
    """Group consecutive polymer records sharing (seqid.num, icode) to preserve microheterogeneity."""
    groups: list[list[gemmi.Residue]] = []
    for res in poly:
        pos_key = (res.seqid.num, _res_icode(res))
        if groups and (groups[-1][0].seqid.num, _res_icode(groups[-1][0])) == pos_key:
            groups[-1].append(res)
        else:
            groups.append([res])
    return groups


def compute_ramachandran(
    st: gemmi.Structure, session_id: str, name: str
) -> dict[str, Any]:
    """Compute backbone (phi, psi) torsion angles, Top8000 residue classes, contours, and 36x36 density."""
    hist_bins = list(range(-175, 180, 10))
    hist_edges = np.linspace(-180.0, 180.0, 37)

    work = st.clone()
    if len(work) > 1:
        del work[1:]
    work.merge_chain_parts()
    work.setup_entities()

    points: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    # cctbx's common_amino_acid selection includes the canonical 20 and MSE.
    common_amino_acids = {
        "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
        "LEU", "LYS", "MET", "MSE", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL",
    }
    for ch in work[0] if len(work) else ():
        groups = []
        for position in _group_polymer_positions(ch.get_polymer()):
            eligible = [r for r in position if r.name in common_amino_acids]
            if not eligible:
                skipped["unsupported_residue"] += 1
            else:
                groups.append(eligible)
        for idx, eligible in enumerate(groups):
            if idx == 0 or idx == len(groups) - 1:
                skipped["terminus"] += 1
                continue
            prev_group, nxt_group = groups[idx - 1], groups[idx + 1]

            best_candidate: tuple[float, int, gemmi.Residue, float, float, float | None, str, str] | None = None
            first_error: str | None = None
            for res_order, curr in enumerate(eligible):
                resn = curr.name.strip().upper()
                try:
                    phi, psi, omega, alt, mean_occ, nxt_resn = _rama_conformer(
                        prev_group, curr, nxt_group, resn == "PRO"
                    )
                    res_type = _rama_type(resn, nxt_resn, omega)
                except ValueError as exc:
                    if first_error is None:
                        first_error = str(exc)
                    continue
                cand = (mean_occ, -res_order, curr, phi, psi, omega, alt, res_type)
                if best_candidate is None or (cand[0], cand[1]) > (best_candidate[0], best_candidate[1]):
                    best_candidate = cand

            if best_candidate is None:
                skipped[first_error or "missing_backbone"] += 1
                continue

            _, _, curr, phi, psi, omega, alt, res_type = best_candidate
            score = float(_eval_rama_grid(phi, psi, res_type))
            points.append({
                "chain": ch.name,
                "seq": curr.seqid.num,
                "icode": _res_icode(curr),
                "resn": curr.name.strip().upper(),
                "altloc": alt,
                "phi": phi,
                "psi": psi,
                "omega": omega,
                "type": res_type,
                "score": score,
                "region": _classify_rama_region(score, res_type),
            })

    outliers = [p for p in points if p["region"] == "Outlier"]
    favored_count = sum(p["region"] == "Favored" for p in points)
    outlier_count = len(outliers)
    allowed_count = len(points) - favored_count - outlier_count
    total = len(points)
    fav_pct = round(100.0 * favored_count / total, 2) if total else 0.0
    all_pct = round(100.0 * allowed_count / total, 2) if total else 0.0
    out_pct = round(100.0 * outlier_count / total, 2) if total else 0.0

    grid_axes = [-180, *range(-179, 180, 2), 180]
    gx = np.array(grid_axes, dtype=np.float64)
    gxx, gyy = np.meshgrid(gx, gx)
    contours: dict[str, list[list[float]]] = {}
    for tname in _RAMA_TABLES:
        z = _eval_rama_grid(gxx, gyy, tname)
        contours[tname] = z.tolist()

    histogram_counts = _histogram2d_rama(points, hist_edges)
    histogram_by_type = {
        tname: _histogram2d_rama([p for p in points if p["type"] == tname], hist_edges)
        for tname in _RAMA_TABLES
    }

    return {
        "session_id": session_id,
        "name": name,
        "reference": copy.deepcopy(TOP8000_PROVENANCE),
        "total_evaluated": total,
        "skipped_count": sum(skipped.values()),
        "skip_reasons": dict(skipped),
        "contour_thresholds": {
            key: {"favored": _RAMA_FAVORED, "allowed": allowed}
            for key, (_, allowed, _) in _RAMA_TABLES.items()
        },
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


_DENSE_CONTACT_LIMIT = 1200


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

    avail_chains = list(dict.fromkeys(ch.name for ch in model))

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
    # Empty X with a named Y is a rectangular all-chains vs Y request.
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

    if nx <= _DENSE_CONTACT_LIMIT and ny <= _DENSE_CONTACT_LIMIT:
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
            # Clients reapply a slider cutoff to the same distances for plots and CSV.
            "matrix": dists.tolist(),
            "contacts": None,
            "contact_count": contact_count,
        }

    # Keep the original y-major order, X/Y indices and distance-map halo. Query
    # one batch at a time so temporary memory scales with neighbors, not nx*ny.
    from scipy.spatial import cKDTree

    max_r = max(float(cutoff), 15.0)
    contacts: list[list[float]] = []
    contact_count = 0
    valid_x = np.flatnonzero(np.isfinite(coords_x).all(axis=1))
    valid_y = np.flatnonzero(np.isfinite(coords_y).all(axis=1))
    tree = cKDTree(coords_x[valid_x])
    # Pad only the candidate search. Apply both inclusive thresholds to the
    # same float64 Euclidean norm as the dense implementation.
    radius = np.nextafter(max_r, np.inf)
    for start in range(0, len(valid_y), 256):
        rows = valid_y[start:start + 256]
        neighbors = tree.query_ball_point(coords_y[rows], radius, return_sorted=True)
        for y, indices in zip(rows, neighbors):
            if not indices:
                continue
            xs = valid_x[indices]
            if symmetric:
                xs = xs[xs > y]
            distances = np.linalg.norm(coords_y[y] - coords_x[xs], axis=1)
            contact_count += int(np.count_nonzero(distances <= cutoff))
            contacts.extend([int(x), int(y), float(d)]
                            for x, d in zip(xs, distances) if d <= max_r)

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


_EXPERIMENT_METHOD = re.compile(r"X[- ]?RAY|ELECTRON|NMR|NEUTRON|FIBER|DIFFRACTION|SOLUTION SCATTERING", re.I)
_EXPERIMENT_REMARK = re.compile(
    r"\bRESOLUTION\.?\s*[:=]?\s*[0-9.]+\s+ANGSTROMS?\b"
    r"|\bR[-_ ]?(?:VALUE|FACTOR|WORK|FREE)\b[^\n:]*[:=]\s*(?:0?\.\d+|1\.0+)", re.I
)


def _has_experimental_data(st: gemmi.Structure) -> bool:
    if st.resolution > 0 or any(_EXPERIMENT_METHOD.search(e.method) for e in st.meta.experiments):
        return True
    if any(ref.resolution_high > 0 or any(0 < r <= 1 for r in (ref.r_all, ref.r_free, ref.r_work))
           for ref in st.meta.refinement):
        return True
    for key, value in st.info.items():
        field = key.lower()
        if field.startswith("_exptl.method") and _EXPERIMENT_METHOD.search(value):
            return True
        if field in {"_refine.ls_d_res_high", "_reflns.d_resolution_high", "_refine.ls_r_factor_r_work",
                     "_refine.ls_r_factor_r_free", "_refine.ls_r_factor_obs"}:
            try:
                if float(value) > 0:
                    return True
            except ValueError:
                pass  # Unknown CIF values such as '?' and '.' carry no evidence.
    return any(_EXPERIMENT_REMARK.search(line) for line in st.raw_remarks)


def _unit_confidence(values: list[float]) -> bool:
    return bool(values) and min(values) >= 0.0 and max(values) <= 1.0


def _confidence_values(values: list[float]) -> list[float]:
    scale = 100.0 if _unit_confidence(values) else 1.0
    return [min(100.0, max(0.0, v * scale)) for v in values]


_PLDDT_SOFTWARE = {"alphafold", "alphafold2", "alphafold3", "colabfold"}
_PLDDT_REMARK = re.compile(r"\bB[-_ ]?FACTORS?\s*(?:=|:|CONTAIN[S]?|STORE[S]?)\s*PLDDT\b", re.I)
# AlphaFold DB PDB files carry no software record, only "TITLE  ALPHAFOLD MONOMER V2.0 PREDICTION FOR ...".
# Anchored, so titles that merely mention AlphaFold are not taken as evidence.
_PLDDT_TITLE = re.compile(r"\s*ALPHAFOLD(?:\s+(?:MONOMER|MULTIMER))?(?:\s+V?\d+(?:\.\d+)*)?\s+PREDICTION\s+FOR\b", re.I)


def pdb_drops_plddt_metadata(st: gemmi.Structure) -> bool:
    """True when pLDDT provenance lives only in software metadata omitted by gemmi's PDB writer."""
    return (
        any(sw.name.strip().lower() in _PLDDT_SOFTWARE for sw in st.meta.software)
        and not any(_PLDDT_REMARK.search(line) for line in st.raw_remarks)
    )


def _detect_bfactor_mode(
    st: gemmi.Structure, name: str, source_path: str, b_vals: list[float]
) -> Literal["plddt", "bfactor"]:
    # Names, score distributions and generic ModelCIF tags cannot establish
    # what was stored in the B column. Prefer experimental evidence.
    if _has_experimental_data(st) or not b_vals or not all(0 <= b <= 100 for b in b_vals):
        return "bfactor"
    if any(sw.name.strip().lower() in _PLDDT_SOFTWARE for sw in st.meta.software):
        return "plddt"
    if any(_PLDDT_REMARK.search(line) for line in st.raw_remarks):
        return "plddt"
    if "_struct.title" in st.info and _PLDDT_TITLE.match(st.info["_struct.title"]):
        return "plddt"
    return "bfactor"


def structure_content_fingerprint(st: gemmi.Structure) -> str:
    """Exact digest of everything compute_residue_profiles reads from a structure.

    Covers metadata used by the pLDDT detector (name, info, remarks), every model's chain /
    residue identity (name, seqid, het flag, entity type, subchain) and every atom's name,
    altloc, element, coordinates, B-factor and occupancy. Any edit (relabel, crop, alter,
    transform, undo/redo, sync) changes the digest, so a cache keyed on it can never go stale.
    """
    h = hashlib.blake2b(digest_size=20)
    # Cell, refinement and header-only edits can change confidence mode or SS
    # without changing any coordinates or atom properties.
    h.update(repr((st.cell.parameters, st.resolution,
                   [e.method for e in st.meta.experiments],
                   [sw.name for sw in st.meta.software],
                   [(r.resolution_high, r.r_all, r.r_free, r.r_work) for r in st.meta.refinement],
                   [(str(hx.start), str(hx.end), hx.pdb_helix_class.value) for hx in st.helices],
                   [(str(s.start), str(s.end)) for sheet in st.sheets for s in sheet.strands]
                   )).encode("utf-8"))
    h.update(f"{st.name}\x1f{len(st)}\x1e".encode("utf-8", "replace"))
    try:
        for k, v in sorted(st.info.items()):
            h.update(f"{k}\x1f{v}\x1e".encode("utf-8", "replace"))
    except Exception:
        pass
    try:
        for line in st.raw_remarks:
            h.update(f"{line}\x1e".encode("utf-8", "replace"))
    except Exception:
        pass
    nums = array("d")
    for model in st:
        h.update(f"\x1dM{model.num}\x1f".encode("ascii"))
        for ch in model:
            h.update(f"\x1dC{ch.name}".encode("utf-8", "replace"))
            for res in ch:
                h.update(
                    f"\x1dR{res.name}\x1f{res.seqid.num}\x1f{res.seqid.icode}\x1f{res.het_flag}"
                    f"\x1f{res.entity_type.name}\x1f{res.subchain}".encode("utf-8", "replace")
                )
                for a in res:
                    h.update(f"\x1f{a.name}\x1f{a.altloc}\x1f{a.element.name}".encode("utf-8", "replace"))
                    p = a.pos
                    nums.extend((p.x, p.y, p.z, a.b_iso, a.occ))
    h.update(nums.tobytes())
    return h.hexdigest()


# LRU of profile results keyed by (structure fingerprint, name, source_path). The Fovea plots
# window re-requests profiles for unchanged structures; Shrake-Rupley SASA is pure-Python and
# holds the GIL (~1.4 s for 10k atoms), so recomputing it stalls every concurrent API request.
_PROFILE_CACHE_MAX = 16
_profile_cache: "OrderedDict[tuple, dict[str, Any]]" = OrderedDict()
_profile_cache_lock = threading.Lock()


def clear_residue_profile_cache() -> None:
    with _profile_cache_lock:
        _profile_cache.clear()


def compute_residue_profiles(
    st: gemmi.Structure, session_id: str, name: str, source_path: str = ""
) -> dict[str, Any]:
    """Compute cached B-factor/pLDDT, ShrakeRupley SASA, RSA and secondary structure."""
    from ..engines.dssp import resolve_dssp

    runtime = resolve_dssp()
    key = (structure_content_fingerprint(st), str(name), str(source_path or ""), runtime)
    with _profile_cache_lock:
        hit = _profile_cache.get(key)
        if hit is not None:
            _profile_cache.move_to_end(key)
    if hit is not None:
        out = copy.deepcopy(hit)
        out["session_id"] = session_id
        return out

    result = _compute_residue_profiles_uncached(st, session_id, name, source_path, runtime)
    if runtime.executable is not None and result["ss_method"]["status"] in ("failed", "fallback"):
        return result  # mkdssp may succeed next time (e.g. after a timeout)
    with _profile_cache_lock:
        _profile_cache[key] = copy.deepcopy(result)
        _profile_cache.move_to_end(key)
        while len(_profile_cache) > _PROFILE_CACHE_MAX:
            _profile_cache.popitem(last=False)
    return result


def _compute_residue_profiles_uncached(
    st: gemmi.Structure, session_id: str, name: str, source_path: str = "", runtime=None
) -> dict[str, Any]:
    from ..engines.dssp import DSSP_CODES
    from .secondary_structure import annotate_secondary_structure

    ss = annotate_secondary_structure(st, runtime)
    if len(st) == 0:
        return {
            "session_id": session_id,
            "name": name,
            "bfactor_mode": "bfactor",
            "chains": [],
            "chain_boundaries": [],
            "residues": [],
            "ss_summary": {"counts": {k: 0 for k in DSSP_CODES}, "pct": {k: 0.0 for k in DSSP_CODES}},
            "ss_method": ss.method,
            "mean_bfactor": None,
            "mean_sasa": None,
            "buried_count": 0,
            "exposed_count": 0,
        }

    work = st.clone()
    if len(work) > 1:
        del work[1:]
    work.setup_entities()
    work.remove_hydrogens()
    work.remove_ligands_and_waters()
    work.remove_empty_chains()

    sasa_map: dict[tuple[str, int, str, str], float] = {}
    if len(work) > 0 and sum(len(r) for c in work[0] for r in c) > 0:
        bio = to_biopython(work, safe_block_name(name))
        bio_model = bio[0]
        sr = ShrakeRupley()
        sr.compute(bio_model, level="R")
        for bch in bio_model:
            for bres in bch:
                # The cleaned polymer can still contain HETATM residues such as MSE.
                _, seq_num, ic = bres.id
                if getattr(bres, "sasa", None) is None:
                    continue
                ic_clean = "" if not ic or ic == " " else str(ic).strip()
                sasa_map[(str(bch.id).strip(), int(seq_num), ic_clean, bres.resname.strip().upper())] = float(bres.sasa)

    orig_model = st[0]
    chains: list[str] = []
    chain_boundaries: list[dict[str, Any]] = []
    residues_out: list[dict[str, Any]] = []
    b_vals: list[float] = []
    ss_counts = dict.fromkeys(DSSP_CODES, 0)
    buried = 0
    exposed = 0

    for ch in orig_model:
        poly = ch.get_polymer()
        res_iter = list(poly) if len(poly) > 0 else [
            r for r in ch if not r.is_water() and r.find_atom("CA", "\0") is not None
        ]
        if not res_iter:
            continue
        if ch.name not in chains:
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
                bfac = float(sum(bs) / len(bs)) if bs else None
            if bfac is not None and np.isfinite(bfac):
                b_vals.append(bfac)
            else:
                bfac = None

            sasa_val = sasa_map.get((ch.name.strip(), res.seqid.num, ic, resn))
            max_asa = MAX_ASA_TIEN_2013.get(resn)
            rsa_val = None
            if sasa_val is not None and max_asa is not None:
                rsa_val = round(min(1.5, sasa_val / max_asa), 4)
                if rsa_val < 0.20:
                    buried += 1
                else:
                    exposed += 1

            ss_code = ss.assignments.get(key, "?")
            ss_counts[ss_code] += 1

            residues_out.append(
                {
                    "chain": ch.name,
                    "seq": res.seqid.num,
                    "icode": ic,
                    "resn": resn,
                    "bfactor": bfac,
                    "raw_bfactor": bfac,
                    "sasa": round(sasa_val, 2) if sasa_val is not None else None,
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
    bfactor_mode = _detect_bfactor_mode(st, name, source_path, b_vals) if len(b_vals) == n_res else "bfactor"
    if bfactor_mode == "plddt":
        b_vals = _confidence_values(b_vals)
        for row, value in zip(residues_out, b_vals):
            row["bfactor"] = round(value, 2)
    ss_pct = {k: round((100.0 * v / n_res) if n_res else 0.0, 2) for k, v in ss_counts.items()}
    mean_b = round(sum(b_vals) / len(b_vals), 2) if b_vals else None
    areas = [r["sasa"] for r in residues_out if r["sasa"] is not None]
    mean_sasa = round(sum(areas) / len(areas), 2) if areas else None

    return {
        "session_id": session_id,
        "name": name,
        "bfactor_mode": bfactor_mode,
        "chains": chains,
        "chain_boundaries": chain_boundaries,
        "residues": residues_out,
        "ss_summary": {"counts": ss_counts, "pct": ss_pct},
        "ss_method": ss.method,
        "mean_bfactor": mean_b,
        "mean_sasa": mean_sasa,
        "buried_count": buried,
        "exposed_count": exposed,
    }


def compute_plddt_summary(st: gemmi.Structure) -> dict[str, Any]:
    """Compute AlphaFold pLDDT confidence summary & 4-tier breakdown from residue B-factors."""
    unavailable = {"residue_count": 0, "mean_plddt": None, "scale": None, "bins": None,
                   "available": False}
    if len(st) == 0:
        return unavailable

    raw_vals: list[float] = []
    for ch in st[0]:
        poly = ch.get_polymer()
        res_iter = list(poly) if len(poly) > 0 else [
            r for r in ch if not r.is_water() and r.find_atom("CA", "\0") is not None
        ]
        for res in res_iter:
            ca = res.find_atom("CA", "\0")
            if ca is not None:
                raw_vals.append(float(ca.b_iso))
            else:
                bs = [float(a.b_iso) for a in res]
                if bs:
                    raw_vals.append(sum(bs) / len(bs))

    if _detect_bfactor_mode(st, "", "", raw_vals) != "plddt":
        return unavailable

    is_unit = _unit_confidence(raw_vals)
    vals = _confidence_values(raw_vals)
    n = len(vals)
    c_vh = sum(1 for v in vals if v >= 90.0)
    c_cf = sum(1 for v in vals if 70.0 <= v < 90.0)
    c_lw = sum(1 for v in vals if 50.0 <= v < 70.0)
    c_vl = sum(1 for v in vals if v < 50.0)

    def _pct(c: int) -> float:
        return round(100.0 * c / n, 1) if n else 0.0

    return {
        "available": True,
        "residue_count": n,
        "mean_plddt": round(sum(vals) / n, 2),
        "scale": "0-1" if is_unit else "0-100",
        "bins": {
            "very_high": {"count": c_vh, "pct": _pct(c_vh), "label": "Very High (>90)", "color": "#0053D6"},
            "confident": {"count": c_cf, "pct": _pct(c_cf), "label": "Confident (70–90)", "color": "#65CBF3"},
            "low": {"count": c_lw, "pct": _pct(c_lw), "label": "Low (50–70)", "color": "#FFDB13"},
            "very_low": {"count": c_vl, "pct": _pct(c_vl), "label": "Very Low (<50)", "color": "#FF7D45"},
        },
    }


def _clean_polymer_copy(st: gemmi.Structure) -> gemmi.Structure:
    copy = st.clone()
    if len(copy) > 1:
        del copy[1:]
    copy.setup_entities()
    copy.remove_hydrogens()
    copy.remove_ligands_and_waters()
    copy.remove_empty_chains()
    return copy


def _panel_lddt(native_st, model_st, pairs, chains_out) -> dict[str, Any]:
    """C-alpha lDDT for the deviation panel. Adds ``lddt`` to every point.

    It uses the RMSD-optimal chain mapping as Batch Analysis does, whatever frame the structures are shown in, so that
    both places give the same score.
    """
    from ..engines.lddt import compute_ca_lddt
    from .superpose import compute_optimal_rmsd

    by_residue: dict[tuple[str, int, str], float | None] = {}
    try:
        result = compute_ca_lddt(model_st, native_st, pairs or compute_optimal_rmsd(model_st, native_st).pairs)
        by_residue = {(r.chain, r.seq, r.icode): r.lddt for r in result.residues}
        out = result.summary()
        out["missing"] = [
            {"chain": r.chain, "seq": r.seq, "icode": r.icode, "resn": r.resn, "status": r.status}
            for r in result.residues
            if r.status != "matched"
        ]
    except ValueError as exc:
        out = {"complex_lddt": None, "status": "failed", "error": str(exc)}
    for ch in chains_out:
        for p in ch["points"]:
            p["lddt"] = by_residue.get((ch["native_chain"], p["seq"], p["icode"]))
    return out


def compute_ca_deviation(
    native_st: gemmi.Structure,
    model_st: gemmi.Structure,
    *,
    native_name: str = "native",
    model_name: str = "model",
    fit: bool = False,
    chain_mapping: dict[str, str] | None = None,
    objective: Literal["rmsd", "tm"] = "rmsd",
) -> dict[str, Any]:
    """Compute per-residue C-alpha Euclidean deviation (Angstrom) across matched chains."""
    from .superpose import apply_transform, kabsch, optimal_chain_mapping, rmsd as _rmsd

    st_n = _clean_polymer_copy(native_st)
    st_m = _clean_polymer_copy(model_st)
    if len(st_n) == 0 or len(st_m) == 0 or len(st_n[0]) == 0 or len(st_m[0]) == 0:
        raise ValueError("Both structures must have polymer chains for C-alpha deviation.")

    def _centroid(s_: gemmi.Structure) -> np.ndarray:
        xyz = np.array([a.pos.tolist() for ch in s_[0] for r in ch for a in r], dtype=np.float64)
        return np.round(xyz.mean(axis=0)) if len(xyz) else np.zeros(3, dtype=np.float64)

    shift_n = _centroid(st_n)
    shift_m = _centroid(st_m) if fit else shift_n
    for s_, sh in ((st_n, shift_n), (st_m, shift_m)):
        if np.any(sh != 0):
            for ch in s_[0]:
                for r in ch:
                    for a in r:
                        a.pos = gemmi.Position(
                            a.pos.x - float(sh[0]),
                            a.pos.y - float(sh[1]),
                            a.pos.z - float(sh[2]),
                        )

    bio_n = to_biopython(st_n, "N")[0]
    bio_m = to_biopython(st_m, "M")[0]
    n_chains = {c.id: c for c in bio_n}
    m_chains = {c.id: c for c in bio_m}

    # Build a lookup from Bio residue full_id -> (seq, icode, resn) from the gemmi chains
    def _bio_res_info(bio_atom: Any) -> tuple[int, str, str]:
        bres = bio_atom.get_parent()
        _het, seq_num, ic = bres.id
        ic_str = "" if not ic or ic == " " else str(ic).strip()
        return int(seq_num), ic_str, str(bres.get_resname()).strip().upper()

    mapping_obj = optimal_chain_mapping(m_chains, n_chains, fit=fit, objective=objective)
    if chain_mapping:
        explicit_pairs = [
            (mc, nc)
            for mc, nc in chain_mapping.items()
            if (mc, nc) in mapping_obj.pair_data and mapping_obj.pair_data[(mc, nc)].compatible
        ]
        pairs = explicit_pairs if explicit_pairs else list(mapping_obj.pairs)
    else:
        pairs = list(mapping_obj.pairs)

    if not pairs:
        raise ValueError("No sequence-compatible chain pairs found for C-alpha deviation.")

    P_all = np.vstack([mapping_obj.pair_data[p].mobile_xyz for p in pairs])
    Q_all = np.vstack([mapping_obj.pair_data[p].target_xyz for p in pairs])
    if fit:
        R_fit, t_fit = kabsch(P_all, Q_all)
        P_eval = apply_transform(P_all, R_fit, t_fit)
    else:
        R_fit, t_fit = np.eye(3, dtype=np.float64), np.zeros(3, dtype=np.float64)
        P_eval = P_all

    overall_rmsd = _rmsd(P_eval, Q_all)

    chains_out: list[dict[str, Any]] = []
    all_dists: list[float] = []
    global_idx = 0

    for mc, nc in pairs:
        pd_pair = mapping_obj.pair_data[(mc, nc)]
        mod_coords = (
            apply_transform(pd_pair.mobile_xyz, R_fit, t_fit)
            if fit
            else pd_pair.mobile_xyz
        )
        dists = np.linalg.norm(mod_coords - pd_pair.target_xyz, axis=1)
        ch_rmsd = float(np.sqrt(np.mean(dists * dists))) if len(dists) else 0.0
        pts: list[dict[str, Any]] = []
        for idx_local, (a_m, a_n, dist) in enumerate(
            zip(pd_pair.mobile_atoms, pd_pair.target_atoms, dists.tolist()), start=1
        ):
            global_idx += 1
            n_seq, n_ic, n_resn = _bio_res_info(a_n)
            m_seq, m_ic, m_resn = _bio_res_info(a_m)
            d_val = round(float(dist), 3)
            all_dists.append(d_val)
            pts.append(
                {
                    "index": global_idx,
                    "local_index": idx_local,
                    "seq": n_seq,
                    "icode": n_ic,
                    "resn": n_resn,
                    "model_seq": m_seq,
                    "model_icode": m_ic,
                    "model_resn": m_resn,
                    "distance": d_val,
                }
            )
        chains_out.append(
            {
                "model_chain": mc,
                "native_chain": nc,
                "residue_count": len(pts),
                "rmsd": round(ch_rmsd, 3),
                "mean_deviation": round(float(np.mean(dists)), 3) if len(dists) else 0.0,
                "max_deviation": round(float(np.max(dists)), 3) if len(dists) else 0.0,
                "points": pts,
            }
        )

    return {
        "lddt": _panel_lddt(native_st, model_st, pairs if chain_mapping else None, chains_out),
        "native_name": native_name,
        "model_name": model_name,
        "fitted": fit,
        "rmsd": round(float(overall_rmsd), 3),
        "mean_deviation": round(float(sum(all_dists) / len(all_dists)), 3) if all_dists else 0.0,
        "max_deviation": round(float(max(all_dists)), 3) if all_dists else 0.0,
        "total_residues": len(all_dists),
        "chain_mapping": {mc: nc for mc, nc in pairs},
        "chains": chains_out,
    }
