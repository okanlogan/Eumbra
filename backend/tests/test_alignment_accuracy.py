"""Mathematical accuracy of superposition, chain mapping, TM-score and RMSD (Batch + Workbench + viewer).

Fixture: a realistic, deliberately *asymmetric* homotetramer (one non-repetitive 120-residue chain
conformation placed four times with different rigid transforms, so the true chain permutation is
unique). The "AlphaFold-like" model is the same complex with chains relabelled A,B,C,D -> C,D,A,B,
extra N- (8 aa) and C-terminal (12 aa) tails, and a large arbitrary rotation + translation applied to
every atom. Correct code must report TM ~ 1.0 and RMSD ~ 0.0 A, recover the permutation, and produce
superposed coordinates that re-measure to ~0 A when read back from the written files.
"""

from __future__ import annotations

import math
from pathlib import Path

import gemmi
import numpy as np
import pytest

from backend.config import load_config
from backend.core import superpose as sp
from backend.core.editor import EditorSessionStore
from backend.core.structure_io import load_structure, to_biopython

AA3 = ["ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
       "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL"]
CORE_LEN = 120
N_TAIL = 8
C_TAIL = 12
TRUE_MAP = {"C": "A", "D": "B", "A": "C", "B": "D"}  # model chain -> native chain


def _rot(axis, deg):
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    a = math.radians(deg)
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def _ca_trace(n, rng):
    """Protein-like C-alpha trace: 3.8 A steps, ~110 deg bend, varying torsion (no self-overlap)."""
    pts = [np.zeros(3), np.array([3.8, 0, 0]), np.array([5.0, 3.6, 0])]
    while len(pts) < n:
        p1, p2, p3 = pts[-3], pts[-2], pts[-1]
        bc = (p3 - p2) / np.linalg.norm(p3 - p2)
        nrm = np.cross(p2 - p1, bc)
        nrm /= np.linalg.norm(nrm)
        m = np.cross(nrm, bc)
        theta = math.radians(180 - 110)
        tors = math.radians(rng.uniform(-170, 170) if rng.random() < 0.35 else 50 + rng.normal(0, 8))
        cand = p3 + 3.8 * (bc * math.cos(theta) + m * math.sin(theta) * math.cos(tors) + nrm * math.sin(theta) * math.sin(tors))
        if min(np.linalg.norm(np.array(pts[:-2]) - cand, axis=1)) > 4.0:
            pts.append(cand)
    return np.array(pts[:n])


def _backbone_atoms(ca, prev_ca, next_ca):
    """Place N, C, O, CB deterministically around each CA (full-atom PDB, realistic-ish geometry)."""
    u = (next_ca - prev_ca)
    u /= np.linalg.norm(u)
    v = np.cross(u, [0.3, 0.5, 0.8])
    v /= np.linalg.norm(v)
    w = np.cross(u, v)
    return {
        "N": ca - 1.2 * u + 0.6 * v,
        "C": ca + 1.2 * u + 0.6 * v,
        "O": ca + 1.6 * u + 1.7 * v,
        "CB": ca - 0.5 * v + 1.4 * w,
    }


def _write_pdb(path: Path, chains: dict[str, list[tuple[str, int, dict[str, np.ndarray]]]], hetatm: dict | None = None):
    lines, serial = [], 1
    for ch, residues in chains.items():
        for resn, num, atoms in residues:
            for name in ("N", "CA", "C", "O", "CB"):
                if resn == "GLY" and name == "CB":
                    continue
                x, y, z = atoms[name]
                el = name[0]
                lines.append(f"ATOM  {serial:5d} {name:<4s} {resn} {ch}{num:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 30.00          {el:>2s}")
                serial += 1
        lines.append(f"TER   {serial:5d}      {residues[-1][0]} {ch}{residues[-1][1]:4d}")
        serial += 1
    for ch, (x, y, z) in (hetatm or {}).items():
        lines.append(f"HETATM{serial:5d} ZN    ZN {ch} 901    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 30.00          ZN")
        serial += 1
    lines.append("END")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _residues(ca_trace, seq, start_num):
    out = []
    n = len(ca_trace)
    for i in range(n):
        prev_ca = ca_trace[max(0, i - 1)] if i > 0 else ca_trace[0] - (ca_trace[1] - ca_trace[0])
        next_ca = ca_trace[i + 1] if i + 1 < n else ca_trace[-1] + (ca_trace[-1] - ca_trace[-2])
        atoms = {"CA": ca_trace[i], **_backbone_atoms(ca_trace[i], prev_ca, next_ca)}
        out.append((seq[i], start_num + i, atoms))
    return out


@pytest.fixture(scope="module")
def tetramer(tmp_path_factory):
    rng = np.random.default_rng(20261126)
    d = tmp_path_factory.mktemp("tetramer")
    full_len = N_TAIL + CORE_LEN + C_TAIL
    seq = [AA3[i] for i in rng.integers(0, 20, size=full_len)]
    full_trace = _ca_trace(full_len, rng)
    full_trace -= full_trace[N_TAIL : N_TAIL + CORE_LEN].mean(axis=0)
    core_trace = full_trace[N_TAIL : N_TAIL + CORE_LEN]
    core_seq = seq[N_TAIL : N_TAIL + CORE_LEN]

    # Asymmetric placement of the 4 subunits (distinct rotations + offsets => unique mapping)
    placements = {
        "A": (_rot([0, 0, 1], 0), np.array([0.0, 0.0, 0.0])),
        "B": (_rot([0, 0, 1], 95), np.array([34.0, 4.0, 2.0])),
        "C": (_rot([1, 1, 0], 170), np.array([6.0, 37.0, -5.0])),
        "D": (_rot([0.2, 1, 0.3], 260), np.array([38.0, 40.0, 9.0])),
    }
    native_chains, native_ca = {}, {}
    for ch, (R, t) in placements.items():
        xyz = core_trace @ R.T + t
        native_ca[ch] = xyz
        native_chains[ch] = _residues(xyz, core_seq, N_TAIL + 1)  # native numbering starts at 9
    native_path = d / "native.pdb"
    _write_pdb(native_path, native_chains, hetatm={"A": native_ca["A"][10] + 2.0})

    # Model: relabel chains, add tails, then a large global rotation + translation of EVERY atom
    G_R = _rot([0.6, -0.3, 0.74], 137.0)
    G_t = np.array([120.0, -75.0, 42.0])
    model_chains, model_ca_core = {}, {}
    for model_ch, native_ch in sorted(TRUE_MAP.items()):
        R, t = placements[native_ch]
        xyz = (full_trace @ R.T + t) @ G_R.T + G_t
        model_chains[model_ch] = _residues(xyz, seq, 1)
        model_ca_core[model_ch] = xyz[N_TAIL : N_TAIL + CORE_LEN]
    model_path = d / "model.pdb"
    _write_pdb(model_path, model_chains, hetatm={"C": (native_ca["A"][10] + 2.0) @ G_R.T + G_t})
    return {"dir": d, "native": native_path, "model": model_path, "G_R": G_R, "G_t": G_t, "native_ca": native_ca}


def _bio_chains(path: Path):
    st = load_structure(path).analysis_structure
    return {c.id: c for c in to_biopython(st, "x")[0]}


def _ca_by_resnum(st: gemmi.Structure, chain: str, offset: int = 0) -> dict[int, np.ndarray]:
    return {
        r.seqid.num + offset: np.array(r.find_atom("CA", "*").pos.tolist())
        for r in st[0][chain]
        if r.find_atom("CA", "*")
    }


# ---------------------------------------------------------------------------
# Kabsch math
# ---------------------------------------------------------------------------


def test_kabsch_recovers_exact_rotation_translation_and_never_reflects():
    rng = np.random.default_rng(7)
    X = rng.normal(size=(50, 3)) * 10
    R_true = _rot([0.3, -0.8, 0.5], 211.0)
    t_true = np.array([-40.0, 12.5, 88.0])
    Y = X @ R_true.T + t_true
    R, t = sp.kabsch(X, Y)
    assert np.allclose(R, R_true, atol=1e-9) and np.allclose(t, t_true, atol=1e-8)
    assert abs(np.linalg.det(R) - 1.0) < 1e-12
    assert sp.rmsd(sp.apply_transform(X, R, t), Y) < 1e-9

    mirrored = Y * np.array([-1.0, 1.0, 1.0])  # chirality inverted: only a reflection could fit
    R_m, t_m = sp.kabsch(X, mirrored)
    assert abs(np.linalg.det(R_m) - 1.0) < 1e-12, "reflection guard must keep det(R) = +1"
    assert sp.rmsd(sp.apply_transform(X, R_m, t_m), mirrored) > 1.0

    # Transform direction: applying (R, t) to the target-frame copy must not be confused with R.T
    assert sp.rmsd(X @ R + t, Y) > 1.0
    with pytest.raises(ValueError):
        sp.kabsch(X[:2], Y[:2])


def test_tm_d0_matches_reference_formula():
    assert abs(sp.tm_d0(100) - (1.24 * 85 ** (1 / 3) - 1.8)) < 1e-12
    assert sp.tm_d0(5) == 0.5
    assert sp.tm_like_sum(np.zeros(10), 10) == 10.0


# ---------------------------------------------------------------------------
# Optimal chain mapping (pure python, no USalign)
# ---------------------------------------------------------------------------


def test_optimal_chain_mapping_recovers_permutation_and_zero_rmsd(tetramer):
    m = sp.optimal_chain_mapping(_bio_chains(tetramer["model"]), _bio_chains(tetramer["native"]))
    assert dict(m.pairs) == TRUE_MAP
    assert m.aligned_ca == 4 * CORE_LEN  # tails never paired, no register shift
    assert m.rmsd < 1e-3
    assert abs(np.linalg.det(m.R) - 1.0) < 1e-9
    # The fitted transform is the inverse of the global transform applied to the model
    assert np.allclose(m.R, tetramer["G_R"].T, atol=1e-5)
    for pair, val in sp.per_chain_independent_rmsd(m).items():
        assert val < 1e-3, pair


def test_in_place_mapping_for_rms_cur(tetramer):
    m = sp.optimal_chain_mapping(_bio_chains(tetramer["native"]), _bio_chains(tetramer["native"]), fit=False)
    assert dict(m.pairs) == {c: c for c in "ABCD"} and m.rmsd < 1e-6


def test_noise_and_hinge_give_physically_sane_rmsd(tetramer):
    rng = np.random.default_rng(3)
    nat = gemmi.read_structure(str(tetramer["native"]))
    noisy = nat.clone()
    for ch in noisy[0]:
        for r in ch:
            for a in r:
                a.pos = gemmi.Position(*(np.array(a.pos.tolist()) + rng.normal(0, 0.9, 3)))
    hinge = nat.clone()
    for ch in hinge[0]:
        res = list(ch)
        pivot = np.array(res[CORE_LEN // 2].find_atom("CA", "*").pos.tolist())
        R = _rot([0, 1, 0.2], 18.0)
        for r in res[CORE_LEN // 2 :]:
            for a in r:
                a.pos = gemmi.Position(*((np.array(a.pos.tolist()) - pivot) @ R.T + pivot))
    d = tetramer["dir"]
    noisy.write_pdb(str(d / "noisy.pdb"))
    hinge.write_pdb(str(d / "hinge.pdb"))
    m_noise = sp.optimal_chain_mapping(_bio_chains(d / "noisy.pdb"), _bio_chains(tetramer["native"]))
    assert dict(m_noise.pairs) == {c: c for c in "ABCD"}
    assert 0.8 < m_noise.rmsd < 2.5, m_noise.rmsd  # ~ sqrt(3) * 0.9 A
    m_hinge = sp.optimal_chain_mapping(_bio_chains(d / "hinge.pdb"), _bio_chains(tetramer["native"]))
    per_chain = sp.per_chain_independent_rmsd(m_hinge)
    assert dict(m_hinge.pairs) == {c: c for c in "ABCD"}
    assert all(1.0 < v < 10.0 for v in per_chain.values()), per_chain


# ---------------------------------------------------------------------------
# Workbench align / rms / rms_cur through EditorSessionStore (+ written coordinates)
# ---------------------------------------------------------------------------


def test_workbench_rms_align_and_written_coordinates(tetramer, tmp_path):
    store = EditorSessionStore()
    sm = store.open_path(tetramer["model"])["session_id"]
    sn = store.open_path(tetramer["native"])["session_id"]

    r = store.compute_rmsd(sm, sn)
    assert r["rmsd"] < 1e-3 and r["aligned_ca"] == 4 * CORE_LEN
    assert sorted(r["chain_pairs"]) == sorted(f"{m}->{n}" for m, n in TRUE_MAP.items())
    assert store.compute_rms_cur(sm, sn)["rmsd"] > 50.0  # not yet superposed

    res = store.align_session(sm, sn)
    assert res["rmsd"] < 1e-3
    assert store.compute_rms_cur(sm, sn)["rmsd"] < 1e-3

    # Every atom (ATOM + HETATM) moved by the same rigid transform: re-measure from written files
    out = tmp_path / "aligned_model.cif"
    store.save_to_path(sm, out, fmt="cif")
    aligned = gemmi.read_structure(str(out))
    for model_ch, native_ch in TRUE_MAP.items():
        got = _ca_by_resnum(aligned, model_ch, offset=0)
        native_xyz = tetramer["native_ca"][native_ch]
        d = [np.linalg.norm(got[N_TAIL + 1 + i] - native_xyz[i]) for i in range(CORE_LEN)]
        assert max(d) < 0.01, (model_ch, max(d))
    zn_model = [a for ch in aligned[0] for r in ch if r.name == "ZN" for a in r]
    zn_native = tetramer["native_ca"]["A"][10] + 2.0
    assert zn_model and np.linalg.norm(np.array(zn_model[0].pos.tolist()) - zn_native) < 0.01


# ---------------------------------------------------------------------------
# Batch Analysis (USalign -mm 1 -ter 1) + viewer superposition
# ---------------------------------------------------------------------------


def _usalign_or_skip():
    from backend.engines.usalign import USALIGN_ENGINE

    exe, _ = USALIGN_ENGINE.find_executable(load_config())
    if exe is None:
        pytest.skip("USalign binary not available")
    return USALIGN_ENGINE


def test_batch_pair_analysis_reports_perfect_scores_and_true_mapping(tetramer, tmp_path):
    _usalign_or_skip()
    from backend.core.analyzer import analyze_structure_pair
    from backend.core.matcher import StructurePair

    pair = StructurePair("p", "Homo4Mers", "SYN4", tetramer["native"], tetramer["model"])
    res = analyze_structure_pair(pair, tmp_path, load_config())
    assert res.complex_tm > 0.99, res.complex_tm
    assert res.complex_rmsd < 0.01, res.complex_rmsd
    assert {c.model_chain: c.native_chain for c in res.chains} == TRUE_MAP
    for c in res.chains:
        assert c.tm_score > 0.99, c
        assert c.rmsd < 0.01, c
        assert c.aligned_ca == CORE_LEN, c  # tails excluded from the RMSD pairs
        assert c.tm_aligned_len == CORE_LEN and c.tm_core_rmsd is not None and c.tm_core_rmsd < 0.01


@pytest.mark.parametrize("mode", ["complex", "chain"])
def test_viewer_superposition_coordinates_match_reported_scores(tetramer, tmp_path, mode):
    eng = _usalign_or_skip()
    out = eng.superpose_structures(
        load_structure(tetramer["model"]),
        load_structure(tetramer["native"]),
        tmp_path,
        mode=mode,
        model_chain="C",
        native_chain="A",
        cfg=load_config(),
    )
    doc = out["model_data"]
    st = gemmi.read_pdb_string(doc) if out["model_format"] == "pdb" else gemmi.make_structure_from_block(gemmi.cif.read_string(doc).sole_block())
    checks = TRUE_MAP.items() if mode == "complex" else [("C", "A")]
    for model_ch, native_ch in checks:
        got = _ca_by_resnum(st, model_ch)
        d = [np.linalg.norm(got[N_TAIL + 1 + i] - tetramer["native_ca"][native_ch][i]) for i in range(CORE_LEN)]
        assert max(d) < 0.01, (mode, model_ch, max(d))
