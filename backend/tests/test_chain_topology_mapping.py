"""Chain-ID correction (atomic relabel, `alter`), 2D subunit topology and `*_corrected` model export."""

from __future__ import annotations

from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import load_config
from backend.core import superpose as sp
from backend.core.chain_relabel import ChainRelabelError, describe_mapping, relabel_chains_atomic
from backend.core.structure_io import load_structure, to_biopython
from backend.core.topology import compute_subunit_topology
from backend.tests import structgen as sg

G_R = sg.rot([0.2, 0.9, -0.4], 121.0)
G_T = np.array([-60.0, 33.0, 80.0])


def _tetramer(tmp: Path, swap: dict[str, str] | None = None, move_chain: str | None = None, name="model.pdb"):
    """Native asymmetric homotetramer + model (global transform, optional relabel / displaced chain)."""
    chains, _, _ = sg.oligomer(4, 80, seed=314)
    ca = next(a[1] for a in chains[0].residues[5].atoms if a[0] == "CA")
    chains[0].residues.append(sg.Res("ZN", 900, [("ZN", ca + np.array([2.0, 0, 0]), "", 1.0)], het=True))
    native = sg.write(sg.build([chains]), tmp / "native.pdb")
    model_chains = []
    for c in chains:
        mc = sg.transform_chain(c, G_R, G_T, name=(swap or {}).get(c.name, c.name))
        if move_chain and c.name == move_chain:
            mc = sg.transform_chain(mc, np.eye(3), np.array([45.0, 0, 0]))
        model_chains.append(mc)
    model = sg.write(sg.build([model_chains]), tmp / name)
    return native, model


def _naive_id_rmsd(model_st: gemmi.Structure, native_st: gemmi.Structure) -> float:
    """Pair chains strictly by chain ID (what a naive tool does), fit once, report RMSD."""
    P, Q = [], []
    for ch in native_st[0]:
        if ch.name not in [c.name for c in model_st[0]]:
            continue
        want = sg.ca_coords(native_st, ch.name)
        got = sg.ca_coords(model_st, ch.name)
        for k in want:
            if k in got:
                P.append(got[k])
                Q.append(want[k])
    P, Q = np.array(P), np.array(Q)
    R, t = sp.kabsch(P, Q)
    return sp.rmsd(sp.apply_transform(P, R, t), Q)


# ---------------------------------------------------------------------------
# Atomic relabel primitive
# ---------------------------------------------------------------------------


def _coords_by_chain(st):
    return {ch.name: np.array([a.pos.tolist() for r in ch for a in r]) for ch in st[0]}


@pytest.mark.parametrize(
    "mapping, desc",
    [({"A": "B", "B": "A"}, "A<->B"), ({"A": "B", "B": "C", "C": "A"}, "A->B->C->A"), ({"D": "Q"}, "D->Q")],
)
def test_relabel_swaps_cycles_and_renames_preserve_every_atom(tmp_path, mapping, desc):
    native, _ = _tetramer(tmp_path)
    st = gemmi.read_structure(str(native))
    before = _coords_by_chain(st)
    displaced = relabel_chains_atomic(st, mapping)
    after = _coords_by_chain(st)
    assert displaced == {}
    for old, new in mapping.items():
        assert np.array_equal(after[new], before[old]), (old, new)
    for c in before:
        if c not in mapping and c not in mapping.values():
            assert np.array_equal(after[c], before[c])
    assert describe_mapping(mapping) == desc
    assert sum(1 for ch in st[0] for r in ch if r.name == "ZN") == 1  # HETATM kept, moved with its chain


def test_relabel_displaces_colliding_untouched_chain_and_validates(tmp_path):
    native, _ = _tetramer(tmp_path)
    st = gemmi.read_structure(str(native))
    before = _coords_by_chain(st)
    displaced = relabel_chains_atomic(st, {"A": "B"})  # B untouched -> must move out of the way
    # B is in the way of A->B; it moves to a free ID (A is free once A has become B)
    assert list(displaced) == ["B"] and displaced["B"] not in {"B", "C", "D"}
    after = _coords_by_chain(st)
    assert np.array_equal(after["B"], before["A"]) and np.array_equal(after[displaced["B"]], before["B"])
    with pytest.raises(ChainRelabelError):
        relabel_chains_atomic(st, {"Z": "A"})
    with pytest.raises(ChainRelabelError):
        relabel_chains_atomic(st, {"C": "Q", "D": "Q"})
    with pytest.raises(ChainRelabelError):
        relabel_chains_atomic(st, {"C": "bad id!"})


# ---------------------------------------------------------------------------
# Editor ops: relabel_chains, alter_chain, apply-chain-mapping (+ undo / redo)
# ---------------------------------------------------------------------------


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    c = TestClient(create_app())
    c.delete("/api/editor/sessions")
    yield c
    c.delete("/api/editor/sessions")


def _chain_ca(client, sid):
    sess = client.get(f"/api/editor/{sid}").json()
    st = gemmi.read_pdb_string(sess["data"]) if sess["format"] == "pdb" else gemmi.make_structure_from_block(gemmi.cif.read_string(sess["data"]).sole_block())
    return {ch.name: np.array([r.find_atom("CA", "*").pos.tolist() for r in ch if r.find_atom("CA", "*")]) for ch in st[0]}


def test_editor_relabel_and_alter_with_undo_redo(client, tmp_path):
    native, _ = _tetramer(tmp_path)
    sid = client.post("/api/editor/open", json={"path": str(native)}).json()["session_id"]
    before = _chain_ca(client, sid)

    r = client.post(f"/api/editor/{sid}/op", json={"op": "relabel_chains", "mapping": {"A": "B", "B": "A"}})
    assert r.status_code == 200, r.text
    assert r.json()["op_info"]["description"] == "A<->B"
    swapped = _chain_ca(client, sid)
    assert np.array_equal(swapped["A"], before["B"]) and np.array_equal(swapped["B"], before["A"])
    client.post(f"/api/editor/{sid}/undo")
    assert np.array_equal(_chain_ca(client, sid)["A"], before["A"])
    client.post(f"/api/editor/{sid}/redo")
    assert np.array_equal(_chain_ca(client, sid)["A"], before["B"])
    client.post(f"/api/editor/{sid}/undo")

    # alter whole chain C -> 'Cnew' (PyMOL: alter chain C, chain='Cnew')
    sess = client.get(f"/api/editor/{sid}").json()
    chain_c = next(c for c in sess["chains"] if c["name"] == "C")
    keys = [{"chain": "C", "seq": res["seq"], "icode": res["icode"]} for res in chain_c["residues"]]
    r = client.post(f"/api/editor/{sid}/op", json={"op": "alter_chain", "residues": keys, "new": "Cnew"})
    assert r.status_code == 200, r.text
    n_atoms = sum(1 for _ in keys) * 5 - sum(1 for res in chain_c["residues"] if res["resn"] == "GLY")
    assert r.json()["op_info"]["atoms"] == n_atoms
    names = [c["name"] for c in r.json()["chains"]]
    assert "Cnew" in names and "C" not in names and names.index("Cnew") == 2  # position kept
    assert np.array_equal(_chain_ca(client, sid)["Cnew"], before["C"])
    client.post(f"/api/editor/{sid}/undo")
    assert "C" in [c["name"] for c in client.get(f"/api/editor/{sid}").json()["chains"]]

    # partial alter: move residues 1-10 of D into a new chain E
    part = [{"chain": "D", "seq": i, "icode": ""} for i in range(1, 11)]
    r = client.post(f"/api/editor/{sid}/op", json={"op": "alter_chain", "residues": part, "new": "E"})
    assert r.status_code == 200, r.text
    chains = {c["name"]: len(c["residues"]) for c in r.json()["chains"]}
    assert chains["E"] == 10 and chains["D"] == 70
    # moving those residue numbers into a chain that already has them must be refused cleanly
    clash = [{"chain": "E", "seq": i, "icode": ""} for i in range(1, 4)]
    r = client.post(f"/api/editor/{sid}/op", json={"op": "alter_chain", "residues": clash, "new": "A"})
    assert r.status_code == 400 and "already exists" in r.json()["detail"]
    bad = client.post(f"/api/editor/{sid}/op", json={"op": "alter_chain", "residues": part, "new": "x y"})
    assert bad.status_code == 400


def test_workbench_apply_chain_mapping_makes_naive_rmsd_exact(client, tmp_path):
    native, model = _tetramer(tmp_path, swap={"A": "B", "B": "A", "C": "D", "D": "C"})
    sm = client.post("/api/editor/open", json={"path": str(model)}).json()["session_id"]
    sn = client.post("/api/editor/open", json={"path": str(native)}).json()["session_id"]
    nat_st = gemmi.read_structure(str(native))
    assert _naive_id_rmsd(gemmi.read_structure(str(model)), nat_st) > 20.0

    r = client.post("/api/editor/apply-chain-mapping", json={"mobile_sid": sm, "target_sid": sn})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] and body["mapping"] == {"B": "A", "A": "B", "D": "C", "C": "D"}
    out = tmp_path / "model_corrected.pdb"
    assert client.post(f"/api/editor/{sm}/save", json={"path": str(out), "format": "pdb"}).status_code == 200
    corrected = gemmi.read_structure(str(out))
    assert sorted(c.name for c in corrected[0]) == ["A", "B", "C", "D"]
    assert _naive_id_rmsd(corrected, nat_st) < 0.01
    again = client.post("/api/editor/apply-chain-mapping", json={"mobile_sid": sm, "target_sid": sn}).json()
    assert again["changed"] is False
    client.post(f"/api/editor/{sm}/undo")
    assert client.get(f"/api/editor/{sm}").json()["can_redo"] is True


# ---------------------------------------------------------------------------
# 2D subunit topology
# ---------------------------------------------------------------------------


def _topology(native: Path, model: Path) -> dict:
    mb = {c.id: c for c in to_biopython(load_structure(model).analysis_structure, "m")[0]}
    nb = {c.id: c for c in to_biopython(load_structure(native).analysis_structure, "n")[0]}
    pairs = sp.optimal_chain_mapping(mb, nb).pairs
    return compute_subunit_topology(load_structure(model).analysis_structure, load_structure(native).analysis_structure, pairs)


def test_topology_identical_layout_and_swap_detection(tmp_path):
    native, model = _tetramer(tmp_path, swap={"A": "B", "B": "A"})
    topo = _topology(native, model)
    assert topo["status"] == "chain_ids_swapped" and topo["label"] == "Chain IDs Swapped"
    assert topo["swaps"] == "A<->B"
    nat = {r["chain"]: (r["x"], r["y"]) for r in topo["native_topology"]}
    for row in topo["model_topology"]:
        assert row["offset"] < 0.01
        assert np.allclose((row["x"], row["y"]), nat[row["mapped_to"]], atol=1e-3)  # same spatial slot
    assert {r["chain"]: r["mapped_to"] for r in topo["model_topology"]}["A"] == "B"
    pts = np.array(list(nat.values()))
    assert np.max(np.abs(pts)) <= 1.0 + 1e-9 and topo["min_separation"] > 0.1  # normalised, no overlap


def test_topology_match_and_quaternary_mismatch(tmp_path):
    native, model = _tetramer(tmp_path)
    assert _topology(native, model)["status"] == "topology_match"
    native2, moved = _tetramer(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, move_chain="C", name="moved.pdb")
    topo = _topology(native2, moved)
    assert topo["status"] == "quaternary_mismatch" and topo["max_offset"] > topo["threshold"]


# ---------------------------------------------------------------------------
# Batch Analysis: topology in results + one-click corrected model export
# ---------------------------------------------------------------------------


def test_batch_result_topology_and_corrected_model_export(client, tmp_path):
    from backend.engines.usalign import USALIGN_ENGINE

    if USALIGN_ENGINE.find_executable(load_config())[0] is None:
        pytest.skip("USalign not available")
    native, model = _tetramer(tmp_path, swap={"A": "B", "B": "A"}, name="fold_syn4_af_model_0.pdb")
    nat_named = tmp_path / "SYN4.pdb"
    native.rename(nat_named)
    r = client.post("/api/batch", json={"source_type": "files", "paths": [str(nat_named), str(model)], "run_async": False})
    assert r.status_code == 200, r.text
    job = r.json()
    pair = job["results"][0] if "results" in job else client.get(f"/api/jobs/{job['job_id']}").json()["results"][0]
    assert pair["status"] == "ok", pair
    topo = pair["topology"]
    assert topo["status"] == "chain_ids_swapped" and topo["swaps"] == "A<->B"
    assert {r_["chain"] for r_ in topo["native_topology"]} == {"A", "B", "C", "D"}

    out = tmp_path / "exports" / "fold_syn4_af_model_0_corrected.pdb"
    res = client.post("/api/viewer/corrected-model", json={"job_id": job["job_id"], "pair_id": pair["pair_id"], "output_path": str(out)})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["filename"] == "fold_syn4_af_model_0_corrected.pdb" and body["path"] == str(out)
    assert body["description"] == "A<->B"
    corrected = gemmi.read_structure(str(out))
    nat_st = gemmi.read_structure(str(nat_named))
    assert sorted(c.name for c in corrected[0]) == ["A", "B", "C", "D"]
    assert _naive_id_rmsd(gemmi.read_structure(str(model)), nat_st) > 20.0
    assert _naive_id_rmsd(corrected, nat_st) < 0.01
    zn = [r_ for ch in corrected[0] for r_ in ch if r_.name == "ZN"]
    assert len(zn) == 1  # HETATM preserved
    # coordinates unchanged by relabelling (only IDs move)
    orig = {tuple(np.round(a.pos.tolist(), 3)) for ch in gemmi.read_structure(str(model))[0] for r_ in ch for a in r_}
    new = {tuple(np.round(a.pos.tolist(), 3)) for ch in corrected[0] for r_ in ch for a in r_}
    assert orig == new
    assert client.post("/api/viewer/corrected-model", json={"job_id": "nope", "pair_id": "x"}).status_code == 404


def test_session_sequence_mode_persists_and_defaults(client, tmp_path):
    native, _ = _tetramer(tmp_path)
    sess = client.post("/api/editor/open", json={"path": str(native)}).json()
    obj = {"session": sess, "baseColor": "#26e626", "paletteIndex": 0, "visible": True, "layers": []}
    for given, expected in (("chains", "chains"), ("residues", "residues"), (None, "residues"), ("weird", "residues")):
        payload = {"schema_version": 1, "objects": [obj]}
        if given is not None:
            payload["sequence_mode"] = given
        out = tmp_path / f"seq_{given}.eumbra"
        assert client.post("/api/sessions/save", json={"path": str(out), "session": payload}).status_code == 200
        r = client.post("/api/sessions/open", json={"path": str(out)})
        assert r.status_code == 200 and r.json()["session"]["sequence_mode"] == expected


def test_topology_flags_internal_rearrangement_even_when_centroids_line_up(tmp_path):
    # Rotate each model subunit 180 deg about its own centroid: centroids stay put, complex RMSD is huge.
    chains, _, _ = sg.oligomer(4, 80, seed=314)
    native = sg.write(sg.build([chains]), tmp_path / "native.pdb")
    flipped = []
    for c in chains:
        xyz = np.array([a[1] for r in c.residues for a in r.atoms if a[0] == "CA"])
        cen = xyz.mean(axis=0)
        R = sg.rot([0.3, 1, 0.2], 180.0)
        flipped.append(sg.transform_chain(c, R, cen - R @ cen))
    model = sg.write(sg.build([flipped]), tmp_path / "flipped.pdb")
    topo = _topology(native, model)
    assert topo["max_offset"] <= topo["threshold"]  # every centroid still counts as its native slot ...
    assert topo["complex_rmsd"] > topo["rmsd_limit"]  # ... but the subunits are rearranged
    assert topo["status"] == "quaternary_mismatch"
