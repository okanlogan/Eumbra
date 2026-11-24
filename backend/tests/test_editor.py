"""Tests for single-structure interactive editor sessions, undo/redo, mmCIF export, and API."""

from __future__ import annotations

import zipfile
from pathlib import Path

import gemmi
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_sample_zip_path
from backend.core.editor import EditorError, EditorSessionStore
from backend.core.structure_io import load_structure

SYNTHETIC_PDB = """\
HEADER    SYNTHETIC TEST
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N
ATOM      2  CA  ALA A   1      11.450  10.000  10.000  1.00 20.00           C
ATOM      3  C   ALA A   1      12.000  11.400  10.000  1.00 20.00           C
ATOM      4  O   ALA A   1      11.300  12.400  10.000  1.00 20.00           O
ATOM      5  H   ALA A   1       9.500  10.000  10.800  1.00 20.00           H
ATOM      6  N   GLY A   2      13.300  11.400  10.000  1.00 20.00           N
ATOM      7  CA  GLY A   2      14.000  12.700  10.000  1.00 20.00           C
ATOM      8  C   GLY A   2      15.500  12.600  10.000  1.00 20.00           C
ATOM      9  O   GLY A   2      16.100  11.500  10.000  1.00 20.00           O
HETATM   10  N   MSE A   3      16.100  13.800  10.000  1.00 20.00           N
HETATM   11  CA  MSE A   3      17.550  13.900  10.000  1.00 20.00           C
HETATM   12  C   MSE A   3      18.100  15.300  10.000  1.00 20.00           C
HETATM   13  O   MSE A   3      17.400  16.300  10.000  1.00 20.00           O
HETATM   14  C1  NAG A 201      25.000  25.000  25.000  1.00 30.00           C
HETATM   15  O   HOH A 301      30.000  30.000  30.000  1.00 40.00           O
HETATM   16  O   HOH A 302      33.000  30.000  30.000  1.00 40.00           O
ATOM     17  N   VAL B   1      10.000  20.000  10.000  1.00 20.00           N
ATOM     18  CA  VAL B   1      11.450  20.000  10.000  1.00 20.00           C
ATOM     19  C   VAL B   1      12.000  21.400  10.000  1.00 20.00           C
ATOM     20  O   VAL B   1      11.300  22.400  10.000  1.00 20.00           O
ATOM     21  N   LEU B   2      13.300  21.400  10.000  1.00 20.00           N
ATOM     22  CA  LEU B   2      14.000  22.700  10.000  1.00 20.00           C
ATOM     23  C   LEU B   2      15.500  22.600  10.000  1.00 20.00           C
ATOM     24  O   LEU B   2      16.100  21.500  10.000  1.00 20.00           O
END
"""

SAMPLE_SDF = """\
ethanol
  EumbraTest

  3  2  0  0  0  0  0  0  0  0999 V2000
    0.0000    0.0000    0.0000 C   0  0  0  0  0  0
    1.5000    0.0000    0.0000 C   0  0  0  0  0  0
    2.1000    1.2000    0.0000 O   0  0  0  0  0  0
  1  2  1  0
  2  3  1  0
M  END
$$$$
"""


def _extract_4l0p(tmp_path: Path) -> Path:
    with zipfile.ZipFile(get_sample_zip_path()) as zf:
        data = zf.read("Hetero2Mers/4L0P.pdb")
    out = tmp_path / "4L0P.pdb"
    out.write_bytes(data)
    return out


def test_cleanup_undo_redo_and_mse_semantics(tmp_path: Path):
    pdb_file = tmp_path / "synth.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")

    store = EditorSessionStore()
    s = store.open_path(pdb_file)
    sid = s["session_id"]
    assert s["counts"]["waters"] == 2
    assert s["counts"]["ligands"] == 1
    assert s["counts"]["hydrogens"] == 1

    # Remove solvent + undo/redo
    after_wat = store.apply_op(sid, "remove_solvent")
    assert after_wat["counts"]["waters"] == 0
    assert after_wat["can_undo"] is True

    undone = store.undo(sid)
    assert undone["counts"]["waters"] == 2
    assert undone["can_redo"] is True

    redone = store.redo(sid)
    assert redone["counts"]["waters"] == 0

    # Undo back so we can test remove_ligands keeping HOH and MSE
    store.undo(sid)
    no_lig = store.apply_op(sid, "remove_ligands")
    assert no_lig["counts"]["ligands"] == 0
    assert no_lig["counts"]["waters"] == 2
    resnames_a = [r["resn"] for r in no_lig["chains"][0]["residues"]]
    assert "MSE" in resnames_a
    assert "NAG" not in resnames_a

    # Keep only standard amino acids removes MSE, HOH, NAG
    store.undo(sid)
    std_only = store.apply_op(sid, "keep_standard_aa")
    resnames_std = [r["resn"] for r in std_only["chains"][0]["residues"]]
    assert resnames_std == ["ALA", "GLY"]
    assert std_only["counts"]["waters"] == 0
    assert std_only["counts"]["ligands"] == 0


def test_chain_delete_rename_residues_and_crop(tmp_path: Path):
    pdb_file = tmp_path / "synth.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")

    store = EditorSessionStore()
    s = store.open_path(pdb_file)
    sid = s["session_id"]

    # Rename conflict fails
    with pytest.raises(EditorError):
        store.apply_op(sid, "rename_chain", old_chain="A", new_chain="B")

    # Delete chain B
    after_del = store.apply_op(sid, "delete_chains", chains=["B"])
    assert [c["name"] for c in after_del["chains"]] == ["A"]

    # Rename chain A -> C
    after_ren = store.apply_op(sid, "rename_chain", old_chain="A", new_chain="C")
    assert [c["name"] for c in after_ren["chains"]] == ["C"]

    # Delete selected residues (NAG 201 and HOH 301, 302)
    after_res_del = store.apply_op(
        sid,
        "delete_residues",
        residues=[
            {"chain": "C", "seq": 201, "icode": ""},
            {"chain": "C", "seq": 301, "icode": ""},
        ],
    )
    seqs = [r["seq"] for r in after_res_del["chains"][0]["residues"]]
    assert 201 not in seqs and 301 not in seqs

    # Crop creates a new session leaving source unchanged
    cropped = store.crop(
        sid,
        residues=[{"chain": "C", "seq": 1, "icode": ""}, {"chain": "C", "seq": 2, "icode": ""}],
    )
    assert cropped["session_id"] != sid
    assert len(cropped["chains"][0]["residues"]) == 2
    assert len(store.get_summary(sid)["chains"][0]["residues"]) > 2


@pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)
def test_save_pdb_and_valid_mmcif_4l0p(tmp_path: Path):
    p_4l0p = _extract_4l0p(tmp_path)
    store = EditorSessionStore()
    s = store.open_path(p_4l0p)
    sid = s["session_id"]

    # Also test rename chain before mmCIF save to catch stale entity/subchain bugs
    edited = store.apply_op(sid, "rename_chain", old_chain="B", new_chain="C")
    expected_atoms = edited["counts"]["atoms"]

    pdb_out = tmp_path / "edited_4L0P.pdb"
    cif_out = tmp_path / "edited_4L0P.cif"
    store.save_to_path(sid, pdb_out, fmt="pdb")
    store.save_to_path(sid, cif_out, fmt="cif")

    # Re-load both
    reloaded_pdb = load_structure(pdb_out)
    reloaded_cif = load_structure(cif_out)
    assert [c.name for c in reloaded_pdb.gemmi_structure[0]] == ["A", "C"]
    assert [c.name for c in reloaded_cif.gemmi_structure[0]] == ["A", "C"]
    assert sum(len(r) for c in reloaded_pdb.gemmi_structure[0] for r in c) == expected_atoms
    assert sum(len(r) for c in reloaded_cif.gemmi_structure[0] for r in c) == expected_atoms

    cif_text = cif_out.read_text(encoding="utf-8")
    assert cif_text.startswith("data_4L0P")
    blk = gemmi.cif.read_string(cif_text).sole_block()
    groups = list(blk.find_loop("_atom_site.group_PDB"))
    label_seqs = list(blk.find_loop("_atom_site.label_seq_id"))
    assert len(groups) == expected_atoms
    for grp, lseq in zip(groups, label_seqs):
        if grp == "ATOM":
            assert lseq != "." and lseq.isdigit()


@pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)
def test_interface_sasa_rmsd_and_view_only(tmp_path: Path):
    p_4l0p = _extract_4l0p(tmp_path)
    store = EditorSessionStore()
    s1 = store.open_path(p_4l0p)
    s2 = store.open_path(p_4l0p)

    iface = store.interface_residues(s1["session_id"], cutoff=4.5)
    chains_hit = {item["chain"] for item in iface}
    assert chains_hit == {"A", "B"}

    sasa_res = store.compute_sasa(s1["session_id"])
    assert sasa_res["complex"] > 0
    assert sasa_res["interface"] > 0

    rmsd_res = store.compute_rmsd(s1["session_id"], s2["session_id"])
    assert rmsd_res["rmsd"] < 1e-3

    # View-only format rejects edits
    sdf_path = tmp_path / "ligand.sdf"
    sdf_path.write_text(SAMPLE_SDF, encoding="utf-8")
    sdf_sess = store.open_path(sdf_path)
    assert sdf_sess["editable"] is False
    with pytest.raises(EditorError):
        store.apply_op(sdf_sess["session_id"], "remove_solvent")


def test_editor_api_roundtrip(tmp_path: Path):
    pdb_file = tmp_path / "synth.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")
    sdf_file = tmp_path / "ligand.sdf"
    sdf_file.write_text(SAMPLE_SDF, encoding="utf-8")

    client = TestClient(create_app())

    r_open = client.post("/api/editor/open", json={"path": str(pdb_file)})
    assert r_open.status_code == 200
    sid = r_open.json()["session_id"]

    r_op = client.post(f"/api/editor/{sid}/op", json={"op": "remove_solvent"})
    assert r_op.status_code == 200
    assert r_op.json()["counts"]["waters"] == 0

    r_undo = client.post(f"/api/editor/{sid}/undo")
    assert r_undo.status_code == 200
    assert r_undo.json()["counts"]["waters"] == 2

    out_cif = tmp_path / "api_saved.cif"
    r_save = client.post(f"/api/editor/{sid}/save", json={"path": str(out_cif)})
    assert r_save.status_code == 200
    assert out_cif.exists() and out_cif.read_text(encoding="utf-8").startswith("data_synth")

    r_iface = client.post(f"/api/editor/{sid}/interface", json={"cutoff": 4.5})
    assert r_iface.status_code == 200

    r_sasa = client.post(f"/api/editor/{sid}/sasa", json={})
    assert r_sasa.status_code == 200
    assert r_sasa.json()["complex"] > 0

    r_rmsd = client.post("/api/editor/rmsd", json={"sid_a": sid, "sid_b": sid})
    assert r_rmsd.status_code == 200
    assert r_rmsd.json()["rmsd"] < 1e-3

    # View-only edit returns 400
    r_sdf = client.post("/api/editor/open", json={"path": str(sdf_file)})
    assert r_sdf.status_code == 200
    sdf_sid = r_sdf.json()["session_id"]
    r_bad = client.post(f"/api/editor/{sdf_sid}/op", json={"op": "remove_solvent"})
    assert r_bad.status_code == 400


@pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)
def test_align_transforms_coordinates_and_supports_undo(tmp_path: Path):
    import math
    import numpy as np

    target_path = _extract_4l0p(tmp_path)
    st_tgt = gemmi.read_pdb_string(target_path.read_text(encoding="utf-8"))
    tgt_atom0 = st_tgt[0][0][0][0].pos

    # Create a rotated & translated copy as mobile structure
    st_mob = st_tgt.clone()
    theta = math.radians(45.0)
    rot = np.array(
        [
            [math.cos(theta), -math.sin(theta), 0.0],
            [math.sin(theta), math.cos(theta), 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    shift = np.array([25.0, -15.0, 10.0])
    for model in st_mob:
        for ch in model:
            for res in ch:
                for atom in res:
                    p = rot @ np.array([atom.pos.x, atom.pos.y, atom.pos.z]) + shift
                    atom.pos = gemmi.Position(float(p[0]), float(p[1]), float(p[2]))

    mobile_path = tmp_path / "4L0P_shifted.pdb"
    mobile_path.write_text(st_mob.make_pdb_string(), encoding="utf-8")
    shifted_atom0 = gemmi.read_pdb_string(mobile_path.read_text(encoding="utf-8"))[0][0][0][0].pos
    assert tgt_atom0.dist(shifted_atom0) > 10.0

    client = TestClient(create_app())
    r_tgt = client.post("/api/editor/open", json={"path": str(target_path)})
    r_mob = client.post("/api/editor/open", json={"path": str(mobile_path)})
    assert r_tgt.status_code == 200 and r_mob.status_code == 200
    tgt_sid = r_tgt.json()["session_id"]
    mob_sid = r_mob.json()["session_id"]

    r_aln = client.post("/api/editor/align", json={"mobile_sid": mob_sid, "target_sid": tgt_sid})
    assert r_aln.status_code == 200
    aln = r_aln.json()
    assert aln["rmsd"] < 0.01
    assert aln["aligned_ca_count"] > 100
    assert aln["mobile"]["can_undo"] is True

    aligned_atom0 = gemmi.read_pdb_string(aln["mobile"]["data"])[0][0][0][0].pos
    assert tgt_atom0.dist(aligned_atom0) < 0.05

    # Undo restores pre-aligned coordinates
    r_undo = client.post(f"/api/editor/{mob_sid}/undo")
    assert r_undo.status_code == 200
    restored_atom0 = gemmi.read_pdb_string(r_undo.json()["data"])[0][0][0][0].pos
    assert shifted_atom0.dist(restored_atom0) < 0.01
