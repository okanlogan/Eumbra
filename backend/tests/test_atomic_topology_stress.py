"""Stress tests for atomic mapping, structural topology, chain permutation and RMSD/TM math.

Every scenario builds a synthetic native, derives a "model" with a known ground-truth transform and
chain permutation plus one kind of real-world mess, and checks Workbench (EditorSessionStore),
superpose.py, Batch (USalign) and coordinate export against the exact expected answer.
"""

from __future__ import annotations

import time
from pathlib import Path

import gemmi
import numpy as np
import pytest

from backend.config import load_config
from backend.core import superpose as sp
from backend.core.editor import EditorError, EditorSessionStore
from backend.core.structure_io import load_structure, to_biopython
from backend.tests import structgen as sg

G_R = sg.rot([0.6, -0.3, 0.74], 137.0)
G_T = np.array([120.0, -75.0, 42.0])


def _store_pair(native: Path, model: Path):
    store = EditorSessionStore()
    return store, store.open_path(model)["session_id"], store.open_path(native)["session_id"]


def _bio(path: Path):
    return {c.id: c for c in to_biopython(load_structure(path).analysis_structure, "x")[0]}


def _assert_aligned_coords(store, sid, native_st: gemmi.Structure, mapping: dict[str, str], tmp: Path, fmt: str, tol=0.01):
    """Export the aligned mobile, re-parse it from disk, and compare CA coordinates to the native."""
    out = tmp / f"aligned.{fmt}"
    store.save_to_path(sid, out, fmt=fmt)
    st = gemmi.read_structure(str(out))
    worst = 0.0
    for m_ch, n_ch in mapping.items():
        got = sg.ca_coords(st, m_ch)
        want = sg.ca_coords(native_st, n_ch)
        common = set(got) & set(want)
        assert len(common) >= 3, (m_ch, n_ch, len(common))
        worst = max(worst, max(np.linalg.norm(got[k] - want[k]) for k in common))
    assert worst < tol, worst
    return st


def _usalign_or_skip():
    from backend.engines.usalign import USALIGN_ENGINE

    exe, _ = USALIGN_ENGINE.find_executable(load_config())
    if exe is None:
        pytest.skip("USalign not available")
    return USALIGN_ENGINE


# ---------------------------------------------------------------------------
# 1. Scrambled and messy atom mapping
# ---------------------------------------------------------------------------


def test_shuffled_atom_order_recovers_exact_coordinates(tmp_path):
    rng = np.random.default_rng(1)
    chains, _, _ = sg.oligomer(2, 60, seed=11)
    native = sg.write(sg.build([chains]), tmp_path / "native.pdb")
    moved = []
    for ch in chains:
        mc = sg.transform_chain(ch, G_R, G_T)
        for r in mc.residues:
            order = rng.permutation(len(r.atoms))
            r.atoms = [r.atoms[i] for i in order]
        moved.append(mc)
    model = sg.write(sg.build([moved]), tmp_path / "model.pdb")

    store, sm, sn = _store_pair(native, model)
    assert store.compute_rmsd(sm, sn)["rmsd"] < 1e-3
    store.align_session(sm, sn)
    st = _assert_aligned_coords(store, sm, gemmi.read_structure(str(native)), {"A": "A", "B": "B"}, tmp_path, "cif")
    # every atom (matched by chain/residue/atom NAME, not file order) is back on the native atom
    nat = gemmi.read_structure(str(native))
    for ch in nat[0]:
        for r_n, r_m in zip(ch, st[0][ch.name]):
            for a in r_n:
                b = r_m.find_atom(a.name, "*")
                assert b is not None and a.pos.dist(b.pos) < 0.01, (ch.name, r_n.seqid.num, a.name)


def test_altlocs_insertion_codes_negative_numbers_and_gaps(tmp_path):
    rng = np.random.default_rng(2)
    seq = [sg.AA3[i] for i in rng.integers(0, 20, size=40)]
    trace = sg.ca_trace(40, rng)
    nat_chain = sg.Chain("A", sg.protein_residues(trace, seq, start=1))
    native = sg.write(sg.build([[nat_chain]]), tmp_path / "native.pdb")

    model_chain = sg.transform_chain(nat_chain, G_R, G_T)
    # numbering: -5..-1, then 0..9 with 10A/10B insertion codes, then a 5-residue internal gap removed
    for i, r in enumerate(model_chain.residues):
        r.num = i - 5
    model_chain.residues[16].num, model_chain.residues[16].icode = 10, "A"
    model_chain.residues[17].num, model_chain.residues[17].icode = 10, "B"
    del model_chain.residues[25:30]  # missing internal loop in the model
    # altlocs: major conformer A (occ 0.6) on the true position, minor B (0.4) displaced by 2.5 A
    for r in model_chain.residues[3:9]:
        new_atoms = []
        for nm, xyz, _, _ in r.atoms:
            new_atoms.append((nm, xyz, "A", 0.6))
            new_atoms.append((nm, xyz + np.array([2.5, 0, 0]), "B", 0.4))
        r.atoms = new_atoms
    model = sg.write(sg.build([[model_chain]]), tmp_path / "model.pdb")

    store, sm, sn = _store_pair(native, model)
    r = store.compute_rmsd(sm, sn)
    assert r["aligned_ca"] == 35, r  # 40 minus the 5-residue gap; altlocs never double-count
    assert r["rmsd"] < 1e-3, r
    m = sp.optimal_chain_mapping(_bio(model), _bio(native))
    assert m.aligned_ca == 35 and m.rmsd < 1e-3


def test_modified_residues_mse_and_sep_are_paired(tmp_path):
    rng = np.random.default_rng(3)
    seq = [sg.AA3[i] for i in rng.integers(0, 20, size=50)]
    seq[10], seq[20], seq[30] = "MET", "SER", "MET"
    nat_chain = sg.Chain("A", sg.protein_residues(sg.ca_trace(50, rng), seq))
    native = sg.write(sg.build([[nat_chain]]), tmp_path / "native.pdb")
    model_chain = sg.transform_chain(nat_chain, G_R, G_T)
    for idx, new in ((10, "MSE"), (20, "SEP"), (30, "MSE")):
        model_chain.residues[idx].name = new
        model_chain.residues[idx].het = True
    model = sg.write(sg.build([[model_chain]]), tmp_path / "model.pdb")

    store, sm, sn = _store_pair(native, model)
    r = store.compute_rmsd(sm, sn)
    assert r["aligned_ca"] == 50, r
    assert r["rmsd"] < 1e-3


def test_missing_and_duplicate_backbone_atoms_never_shift_the_register(tmp_path):
    rng = np.random.default_rng(4)
    seq = [sg.AA3[i] for i in rng.integers(0, 20, size=50)]
    nat_chain = sg.Chain("A", sg.protein_residues(sg.ca_trace(50, rng), seq))
    native = sg.write(sg.build([[nat_chain]]), tmp_path / "native.pdb")
    model_chain = sg.transform_chain(nat_chain, G_R, G_T)
    model_chain.residues[5].atoms = [a for a in model_chain.residues[5].atoms if a[0] != "CA"]  # no CA
    model_chain.residues[12].atoms = [a for a in model_chain.residues[12].atoms if a[0] not in ("N", "C")]
    ca = next(a for a in model_chain.residues[20].atoms if a[0] == "CA")
    model_chain.residues[20].atoms.append(("CA", ca[1] + 30.0, "", 1.0))  # duplicated CA far away
    model = sg.write(sg.build([[model_chain]]), tmp_path / "model.pdb")

    store, sm, sn = _store_pair(native, model)
    r = store.compute_rmsd(sm, sn)
    assert r["aligned_ca"] == 49, r  # only the CA-less residue is skipped
    assert r["rmsd"] < 1e-3, r


# ---------------------------------------------------------------------------
# 2. Oligomeric & topological edge cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n_chains", [6, 8, 12])
def test_high_order_oligomers_scrambled_ids_global_optimum_and_speed(tmp_path, n_chains):
    chains, _, _ = sg.oligomer(n_chains, 80, seed=100 + n_chains)
    native = sg.write(sg.build([chains]), tmp_path / "native.cif")
    rng = np.random.default_rng(n_chains)
    ids = [c.name for c in chains]
    perm = list(rng.permutation(ids))
    while perm == ids:
        perm = list(rng.permutation(ids))
    truth = {perm[i]: ids[i] for i in range(n_chains)}  # model chain -> native chain
    model_chains = [sg.transform_chain(c, G_R, G_T, name=perm[i]) for i, c in enumerate(chains)]
    model = sg.write(sg.build([model_chains]), tmp_path / "model.cif")

    t0 = time.perf_counter()
    m = sp.optimal_chain_mapping(_bio(model), _bio(native))
    dt = time.perf_counter() - t0
    assert dict(m.pairs) == truth
    assert m.rmsd < 1e-3
    assert dt < 20.0, f"{n_chains}-mer mapping took {dt:.1f}s"


@pytest.mark.parametrize("n_chains", [6, 8])
def test_symmetric_rings_never_trap_in_local_optimum(tmp_path, n_chains):
    chains, _, _ = sg.oligomer(n_chains, 60, seed=7, symmetric=True)
    native = sg.write(sg.build([chains]), tmp_path / "native.pdb")
    ids = [c.name for c in chains]
    shuffled = ids[3:] + ids[:3]
    model_chains = [sg.transform_chain(c, G_R, G_T, name=shuffled[i]) for i, c in enumerate(chains)]
    model = sg.write(sg.build([model_chains]), tmp_path / "model.pdb")
    m = sp.optimal_chain_mapping(_bio(model), _bio(native))
    assert len(m.pairs) == n_chains and m.rmsd < 1e-3  # any symmetry-equivalent mapping, but exact


def test_near_identical_paralog_heterotetramer_resolves_true_subunits(tmp_path):
    rng = np.random.default_rng(9)
    L = 90

    def mutate(seq, frac):
        out = list(seq)
        for i in rng.choice(len(seq), size=int(frac * len(seq)), replace=False):
            out[i] = sg.AA3[(sg.AA3.index(out[i]) + 1 + rng.integers(0, 18)) % 20]
        return out

    seq_a = [sg.AA3[i] for i in rng.integers(0, 20, size=L)]
    seq_b = mutate(seq_a, 0.08)  # 92% identical paralog
    seq_c = [sg.AA3[i] for i in rng.integers(0, 20, size=L)]
    seq_d = mutate(seq_c, 0.08)
    tr1, tr2 = sg.ca_trace(L, rng), sg.ca_trace(L, rng)
    natives = [
        sg.transform_chain(sg.Chain("A", sg.protein_residues(tr1, seq_a)), sg.rot([0, 0, 1], 0), np.zeros(3)),
        sg.transform_chain(sg.Chain("B", sg.protein_residues(tr1, seq_b)), sg.rot([0, 1, 0], 120), np.array([35.0, 0, 0])),
        sg.transform_chain(sg.Chain("C", sg.protein_residues(tr2, seq_c)), sg.rot([1, 0, 0], 70), np.array([0, 38.0, 0])),
        sg.transform_chain(sg.Chain("D", sg.protein_residues(tr2, seq_d)), sg.rot([1, 1, 0], 200), np.array([36.0, 36.0, 10.0])),
    ]
    native = sg.write(sg.build([natives]), tmp_path / "native.pdb")
    swap = {"A": "B", "B": "A", "C": "D", "D": "C"}  # model labels swapped within each paralog pair
    model = sg.write(sg.build([[sg.transform_chain(c, G_R, G_T, name=swap[c.name]) for c in natives]]), tmp_path / "model.pdb")
    m = sp.optimal_chain_mapping(_bio(model), _bio(native))
    assert dict(m.pairs) == swap and m.rmsd < 1e-3
    store, sm, sn = _store_pair(native, model)
    r = store.compute_rmsd(sm, sn)
    assert sorted(r["chain_pairs"]) == sorted(f"{k}->{v}" for k, v in swap.items()) and r["rmsd"] < 1e-3


def test_domain_swap_and_circular_permutation_stay_rigid_and_finite(tmp_path):
    rng = np.random.default_rng(12)
    L = 80
    seq = [sg.AA3[i] for i in rng.integers(0, 20, size=L)]
    tr = sg.ca_trace(L, rng)
    a = sg.Chain("A", sg.protein_residues(tr, seq))
    b = sg.transform_chain(a, sg.rot([0, 0, 1], 180), np.array([30.0, 0, 0]), "B")
    native = sg.write(sg.build([[a, b]]), tmp_path / "native.pdb")
    # domain swap: C-terminal halves exchanged between the chains
    a_sw = sg.Chain("A", a.residues[: L // 2] + [sg.Res(r.name, r.num, r.atoms) for r in b.residues[L // 2 :]])
    b_sw = sg.Chain("B", b.residues[: L // 2] + [sg.Res(r.name, r.num, r.atoms) for r in a.residues[L // 2 :]])
    swapped = sg.write(sg.build([[sg.transform_chain(a_sw, G_R, G_T), sg.transform_chain(b_sw, G_R, G_T)]]), tmp_path / "swapped.pdb")
    # circular permutation: second half first, renumbered
    cp_res = [sg.Res(r.name, i + 1, r.atoms) for i, r in enumerate(a.residues[L // 2 :] + a.residues[: L // 2])]
    circ = sg.write(sg.build([[sg.transform_chain(sg.Chain("A", cp_res), G_R, G_T)]]), tmp_path / "circ.pdb")

    for model, expect_pairs in ((swapped, 2 * L), (circ, None)):
        store, sm, sn = _store_pair(native, model)
        r = store.compute_rmsd(sm, sn)
        assert np.isfinite(r["rmsd"]) and r["aligned_ca"] >= L // 2 - 1, r
        if expect_pairs:
            assert r["aligned_ca"] == expect_pairs
            # Chain-level correspondence cannot split a chain: model A carries B's C-terminal half, so
            # the full-length RMSD is honestly large (this is what a domain swap looks like) ...
            assert r["rmsd"] > 5.0, r
            # ... while the unswapped N-terminal halves superpose exactly.
            mapping = sp.optimal_chain_mapping(_bio(model), _bio(native))
            Pn = np.vstack([mapping.pair_data[p].mobile_xyz[: L // 2] for p in mapping.pairs])
            Qn = np.vstack([mapping.pair_data[p].target_xyz[: L // 2] for p in mapping.pairs])
            R_, t_ = sp.kabsch(Pn, Qn)
            assert sp.rmsd(sp.apply_transform(Pn, R_, t_), Qn) < 1e-3
        before = gemmi.read_structure(str(model))
        store.align_session(sm, sn)
        out = tmp_path / "rigid.cif"
        store.save_to_path(sm, out, fmt="cif")
        after = gemmi.read_structure(str(out))
        for ch in before[0]:
            for r0, r1 in zip(ch, after[0][ch.name]):
                d0 = r0.find_atom("N", "*").pos.dist(r0.find_atom("C", "*").pos)
                d1 = r1.find_atom("N", "*").pos.dist(r1.find_atom("C", "*").pos)
                assert abs(d0 - d1) < 1e-3  # rigid-body only, no distortion


def test_multi_model_only_first_model_is_used(tmp_path):
    chains, _, _ = sg.oligomer(2, 50, seed=21)
    native = sg.write(sg.build([chains]), tmp_path / "native.pdb")
    m1 = [sg.transform_chain(c, G_R, G_T) for c in chains]
    m2 = [sg.transform_chain(c, sg.rot([1, 0, 0], 90), np.array([500.0, 0, 0])) for c in chains]
    for fmt in ("pdb", "cif"):
        model = sg.write(sg.build([m1, m2]), tmp_path / f"ensemble.{fmt}")
        store, sm, sn = _store_pair(native, model)
        assert store.compute_rmsd(sm, sn)["rmsd"] < 1e-3
        store.align_session(sm, sn)
        _assert_aligned_coords(store, sm, gemmi.read_structure(str(native)), {"A": "A", "B": "B"}, tmp_path, "cif")
        assert len(load_structure(model).analysis_structure) == 1


def test_ligands_ions_and_waters_ride_rigidly_with_their_chain(tmp_path):
    chains, _, _ = sg.oligomer(2, 50, seed=31)
    ca10 = next(a[1] for a in chains[0].residues[10].atoms if a[0] == "CA")
    zn = sg.Res("ZN", 501, [("ZN", ca10 + np.array([2.1, 0, 0]), "", 1.0)], het=True)
    atp = sg.Res("ATP", 502, [(nm, ca10 + off, "", 1.0) for nm, off in (("PA", np.array([4.0, 1, 0])), ("PB", np.array([5.3, 2, 0.5])), ("PG", np.array([6.4, 3.1, 1.0])))], het=True)
    hoh = sg.Res("HOH", 601, [("O", ca10 + np.array([0, 3.0, 0]), "", 1.0)], het=True)
    chains[0].residues += [zn, atp, hoh]
    nat_st = sg.build([chains])
    native = sg.write(nat_st, tmp_path / "native.pdb")
    model = sg.write(sg.build([[sg.transform_chain(c, G_R, G_T) for c in chains]]), tmp_path / "model.pdb")

    store, sm, sn = _store_pair(native, model)
    store.align_session(sm, sn)
    for fmt in ("pdb", "cif"):
        out = tmp_path / f"lig.{fmt}"
        store.save_to_path(sm, out, fmt=fmt)
        st = gemmi.read_structure(str(out))
        nat = gemmi.read_structure(str(native))

        def atoms_named(s):
            return {(r.name, a.name): np.array(a.pos.tolist()) for ch in s[0] for r in ch if r.name in ("ZN", "ATP", "HOH") for a in r}

        got, want = atoms_named(st), atoms_named(nat)
        assert set(got) == set(want), (set(want) - set(got))
        for k in want:
            assert np.linalg.norm(got[k] - want[k]) < 0.01, k
        ca_got = np.array(st[0]["A"][10].find_atom("CA", "*").pos.tolist())
        for k in want:  # ligand-to-protein distances preserved to < 0.001 A (beyond PDB 0.001 rounding)
            d_native = np.linalg.norm(want[k] - ca10)
            assert abs(np.linalg.norm(got[k] - ca_got) - d_native) < 0.002, k


# ---------------------------------------------------------------------------
# 3. Mathematical & geometric invariants
# ---------------------------------------------------------------------------


def test_mirror_image_is_never_reflected_and_chirality_survives_export(tmp_path):
    chains, _, _ = sg.oligomer(1, 60, seed=41)
    native = sg.write(sg.build([chains]), tmp_path / "native.pdb")
    mirror = sg.Chain("A", [sg.Res(r.name, r.num, [(nm, xyz * np.array([-1.0, 1, 1]), alt, occ) for nm, xyz, alt, occ in r.atoms]) for r in chains[0].residues])
    model = sg.write(sg.build([[mirror]]), tmp_path / "mirror.pdb")

    m = sp.optimal_chain_mapping(_bio(model), _bio(native))
    assert abs(np.linalg.det(m.R) - 1.0) < 1e-12
    assert m.rmsd > 2.0, "an enantiomer must not superpose (that would need a reflection)"
    store, sm, sn = _store_pair(native, model)
    res = store.align_session(sm, sn)
    assert res["rmsd"] > 2.0
    out = tmp_path / "mirror_aligned.cif"
    store.save_to_path(sm, out, fmt="cif")
    nat_sign = [np.sign(sg.signed_volume(r)) for r in gemmi.read_structure(str(native))[0]["A"] if sg.signed_volume(r) is not None]
    mir_sign = [np.sign(sg.signed_volume(r)) for r in gemmi.read_structure(str(out))[0]["A"] if sg.signed_volume(r) is not None]
    assert nat_sign and all(s == -n for s, n in zip(mir_sign, nat_sign)), "rigid alignment must keep the mirror's chirality"


def test_symmetry_idempotency_and_triangle_inequality(tmp_path):
    rng = np.random.default_rng(51)
    chains, _, _ = sg.oligomer(2, 70, seed=52)
    base = sg.build([chains])
    paths = []
    for i, sigma in enumerate((0.0, 0.7, 1.5)):
        st = base.clone()
        for ch in st[0]:
            for r in ch:
                for a in r:
                    a.pos = gemmi.Position(*(np.array(a.pos.tolist()) @ sg.rot(rng.normal(size=3), 0).T + rng.normal(0, sigma, 3)))
        paths.append(sg.write(st, tmp_path / f"s{i}.pdb"))
    store = EditorSessionStore()
    sids = [store.open_path(p)["session_id"] for p in paths]
    rab = store.compute_rmsd(sids[0], sids[1])["rmsd"]
    rba = store.compute_rmsd(sids[1], sids[0])["rmsd"]
    assert abs(rab - rba) < 1e-3  # values are rounded to 1e-4 by the API
    m_ab = sp.optimal_chain_mapping(_bio(paths[0]), _bio(paths[1]))
    m_ba = sp.optimal_chain_mapping(_bio(paths[1]), _bio(paths[0]))
    assert abs(m_ab.rmsd - m_ba.rmsd) < 1e-6
    rbc = sp.optimal_chain_mapping(_bio(paths[1]), _bio(paths[2])).rmsd
    rac = sp.optimal_chain_mapping(_bio(paths[0]), _bio(paths[2])).rmsd
    assert rac <= m_ab.rmsd + rbc + 1e-9

    store.align_session(sids[1], sids[0])
    out = tmp_path / "aligned_once.pdb"
    store.save_to_path(sids[1], out, fmt="pdb")
    again = sp.optimal_chain_mapping(_bio(out), _bio(paths[0]))
    assert np.allclose(again.R, np.eye(3), atol=1e-3) and np.linalg.norm(again.t) < 0.05
    assert abs(again.rmsd - m_ab.rmsd) < 1e-3


def test_degenerate_geometry_collinear_coplanar_and_tiny(tmp_path):
    R = sg.rot([1, 2, 3], 77)
    t = np.array([5.0, -3, 2])
    collinear = np.array([[i * 3.8, 0, 0] for i in range(10)], dtype=float)
    coplanar = np.array([[i * 3.8, (i % 3) * 2.0, 0] for i in range(10)], dtype=float)
    for X in (collinear, coplanar):
        R2, t2 = sp.kabsch(X, X @ R.T + t)
        assert abs(np.linalg.det(R2) - 1.0) < 1e-9
        assert sp.rmsd(sp.apply_transform(X, R2, t2), X @ R.T + t) < 1e-9
    # single residue structures: clean editor error, never a crash
    chains, _, _ = sg.oligomer(1, 1, seed=61) if False else ([sg.Chain("A", sg.protein_residues(np.array([[0.0, 0, 0], [3.8, 0, 0]]), ["ALA", "GLY"])[:1])], None, None)
    one = sg.write(sg.build([chains]), tmp_path / "one.pdb")
    store = EditorSessionStore()
    a = store.open_path(one)["session_id"]
    b = store.open_path(one)["session_id"]
    with pytest.raises(EditorError):
        store.compute_rmsd(a, b)


def test_far_from_origin_coordinates_keep_precision_and_valid_export(tmp_path):
    chains, _, _ = sg.oligomer(2, 50, seed=71)
    far = np.array([50_000.0, -50_000.0, 50_000.0])
    native = sg.write(sg.build([chains]), tmp_path / "native.cif")
    model = sg.write(sg.build([[sg.transform_chain(c, G_R, G_T + far) for c in chains]]), tmp_path / "model_far.cif")
    store, sm, sn = _store_pair(native, model)
    assert store.compute_rmsd(sm, sn)["rmsd"] < 1e-3
    assert store.compute_rms_cur(sm, sn)["rmsd"] > 10_000
    # the far model must survive a session round trip: no PDB column overflow in the viewer payload
    sess = store.get_summary(sm)
    data, fmt = sess["data"], sess["format"]
    st = gemmi.read_pdb_string(data) if fmt == "pdb" else gemmi.make_structure_from_block(gemmi.cif.read_string(data).sole_block())
    xs = [a.pos.x for ch in st[0] for r in ch for a in r]
    assert max(xs) > 40_000, "far coordinates were corrupted in the serialized session"
    store.align_session(sm, sn)
    _assert_aligned_coords(store, sm, gemmi.read_structure(str(native)), {"A": "A", "B": "B"}, tmp_path, "cif")


def test_large_20k_atom_complex_accuracy_and_speed(tmp_path):
    chains, _, _ = sg.oligomer(4, 1000, seed=81, spacing=90.0)
    native = sg.write(sg.build([chains]), tmp_path / "big_native.cif")
    ids = ["C", "D", "A", "B"]
    model = sg.write(sg.build([[sg.transform_chain(c, G_R, G_T, name=ids[i]) for i, c in enumerate(chains)]]), tmp_path / "big_model.cif")
    store, sm, sn = _store_pair(native, model)
    t0 = time.perf_counter()
    r = store.compute_rmsd(sm, sn)
    store.align_session(sm, sn)
    dt = time.perf_counter() - t0
    assert r["rmsd"] < 1e-3 and r["aligned_ca"] == 4000
    assert sorted(r["chain_pairs"]) == sorted(["C->A", "D->B", "A->C", "B->D"])
    assert dt < 60.0, f"20k-atom rms+align took {dt:.1f}s"


# ---------------------------------------------------------------------------
# 4. Coordinate round-trip integrity (Workbench + Batch/viewer)
# ---------------------------------------------------------------------------


def _bond_lengths(st, chain):
    out = []
    for r in st[0][chain]:
        n, ca, c = (r.find_atom(x, "*") for x in ("N", "CA", "C"))
        if n is not None and ca is not None and c is not None:
            out.append((n.pos.dist(ca.pos), ca.pos.dist(c.pos)))
    return np.array(out)


@pytest.mark.parametrize("fmt", ["pdb", "cif"])
def test_workbench_align_export_roundtrip_integrity(tmp_path, fmt):
    rng = np.random.default_rng(91)
    chains, _, _ = sg.oligomer(3, 70, seed=92)
    nat_st = sg.build([chains])
    native = sg.write(nat_st, tmp_path / "native.pdb")
    noisy = [sg.Chain(c.name, [sg.Res(r.name, r.num, [(nm, xyz @ G_R.T + G_T + rng.normal(0, 0.3, 3), a, o) for nm, xyz, a, o in r.atoms]) for r in c.residues]) for c in chains]
    model = sg.write(sg.build([noisy]), tmp_path / "model.pdb")
    store, sm, sn = _store_pair(native, model)
    before = gemmi.read_structure(str(model))
    reported = store.align_session(sm, sn)["rmsd"]
    out = tmp_path / f"rt.{fmt}"
    store.save_to_path(sm, out, fmt=fmt)
    after = gemmi.read_structure(str(out))
    assert [c.name for c in after[0]] == [c.name for c in before[0]]
    for ch in ("A", "B", "C"):
        assert np.allclose(_bond_lengths(before, ch), _bond_lengths(after, ch), atol=0.002)
        sb = [np.sign(v) for v in (sg.signed_volume(r) for r in before[0][ch]) if v is not None]
        sa = [np.sign(v) for v in (sg.signed_volume(r) for r in after[0][ch]) if v is not None]
        assert len(sb) > 10
        assert sb == sa
    P = np.vstack([list(sg.ca_coords(after, c).values()) for c in "ABC"])
    Q = np.vstack([list(sg.ca_coords(nat_st, c).values()) for c in "ABC"])
    assert abs(sp.rmsd(P, Q) - reported) < 0.01  # re-measured from disk == reported


def test_batch_and_viewer_superposition_roundtrip(tmp_path):
    eng = _usalign_or_skip()
    from backend.core.analyzer import analyze_structure_pair
    from backend.core.matcher import StructurePair

    chains, _, _ = sg.oligomer(4, 90, seed=101)
    native = sg.write(sg.build([chains]), tmp_path / "native.pdb")
    names = ["B", "C", "D", "A"]
    truth = {names[i]: c.name for i, c in enumerate(chains)}
    model = sg.write(sg.build([[sg.transform_chain(c, G_R, G_T, name=names[i]) for i, c in enumerate(chains)]]), tmp_path / "model.cif")
    res = analyze_structure_pair(StructurePair("p", "Homo4Mers", "SYN", native, model), tmp_path, load_config())
    assert {c.model_chain: c.native_chain for c in res.chains} == truth
    assert res.complex_tm > 0.99 and res.complex_rmsd < 0.01
    out = eng.superpose_structures(load_structure(model), load_structure(native), tmp_path / "v", mode="complex", cfg=load_config())
    st = gemmi.read_pdb_string(out["model_data"]) if out["model_format"] == "pdb" else gemmi.make_structure_from_block(gemmi.cif.read_string(out["model_data"]).sole_block())
    assert sorted(c.name for c in st[0]) == sorted(names)  # chain IDs preserved, never relabelled
    nat = gemmi.read_structure(str(native))
    for m_ch, n_ch in truth.items():
        got, want = sg.ca_coords(st, m_ch), sg.ca_coords(nat, n_ch)
        assert max(np.linalg.norm(got[k] - want[k]) for k in want) < 0.01
