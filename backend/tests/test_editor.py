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


def test_duplicate_chain_ids_6pyu_deduplicated_in_pdb_and_mmcif(tmp_path: Path):
    """Polymer chains followed by non-contiguous HETATM/solvent blocks sharing chain IDs (A, B, A, B)
    merge into unique chains preserving first-seen order without losing any polymer, ligand, or water atoms."""
    split_pdb = """\
HEADER    6PYU STYLE SPLIT CHAINS
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N
ATOM      2  CA  ALA A   1      11.450  10.000  10.000  1.00 20.00           C
ATOM      3  C   ALA A   1      12.000  11.400  10.000  1.00 20.00           C
ATOM      4  O   ALA A   1      11.300  12.400  10.000  1.00 20.00           O
TER       5      ALA A   1
ATOM      6  N   VAL B   1      10.000  20.000  10.000  1.00 22.00           N
ATOM      7  CA  VAL B   1      11.450  20.000  10.000  1.00 22.00           C
ATOM      8  C   VAL B   1      12.000  21.400  10.000  1.00 22.00           C
ATOM      9  O   VAL B   1      11.300  22.400  10.000  1.00 22.00           O
TER      10      VAL B   1
HETATM   11  C1  ATP A 401      14.500  10.500  10.000  1.00 28.00           C
HETATM   12  O1  ATP A 401      15.700  10.500  10.000  1.00 28.00           O
HETATM   13  C1  LIG B 402      14.500  20.500  10.000  1.00 29.00           C
HETATM   14  O   HOH A 501      18.000  10.000  10.000  1.00 35.00           O
HETATM   15  O   HOH B 502      18.000  20.000  10.000  1.00 36.00           O
END
"""
    raw_st = gemmi.read_pdb_string(split_pdb)
    # Confirm raw gemmi parsing produces 4 duplicate chain blocks ['A', 'B', 'A', 'B', ...] before our fix
    assert len(raw_st[0]) >= 4
    raw_st.setup_entities()
    split_mmcif = raw_st.make_mmcif_document().as_string()
    assert len(gemmi.make_structure_from_block(gemmi.cif.read_string(split_mmcif)[0])[0]) >= 4

    pdb_path = tmp_path / "6PYU_split.pdb"
    cif_path = tmp_path / "6PYU_split.cif"
    pdb_path.write_text(split_pdb, encoding="utf-8")
    cif_path.write_text(split_mmcif, encoding="utf-8")

    store = EditorSessionStore()
    for p in (pdb_path, cif_path):
        s = store.open_path(p)
        assert [c["name"] for c in s["chains"]] == ["A", "B"]
        assert s["counts"]["atoms"] == 13  # TER records consume serials 5 and 10
        assert s["counts"]["residues"] == 6
        assert s["counts"]["ligands"] == 2
        assert s["counts"]["waters"] == 2
        res_a = [r["resn"] for r in s["chains"][0]["residues"]]
        res_b = [r["resn"] for r in s["chains"][1]["residues"]]
        assert res_a == ["ALA", "ATP", "HOH"]
        assert res_b == ["VAL", "LIG", "HOH"]

        # Rename / swap chains works without ChainRelabelError on deduplicated structure
        swapped = store.rename_chains(s["session_id"], {"A": "B", "B": "A"})
        assert [c["name"] for c in swapped["chains"]] == ["A", "B"]

    summaries = store.list_summaries()
    assert all(item["chain_count"] == 2 for item in summaries)


def test_selection_scoped_save_format_inference_and_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Selection-scoped save exports only matching residues/atoms in inferred format (.pdb/.cif/.gz)
    and rejects unsupported write formats like .mol2 with a clear 400 error without touching disk."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    pdb_file = tmp_path / "6PYU.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")

    client = TestClient(create_app())

    r_cwd = client.get("/api/cwd")
    assert r_cwd.status_code == 200
    assert Path(r_cwd.json()["cwd"]).is_dir()

    r_open = client.post("/api/editor/open", json={"path": str(pdb_file)})
    assert r_open.status_code == 200
    opened = r_open.json()
    sid = opened["session_id"]
    orig_atoms = opened["counts"]["atoms"]

    # 1. Unsupported write format (.mol2) returns clear 400 listing supported formats & writes no file
    bad_mol2 = tmp_path / "6PYU_ligand_v2.mol2"
    r_bad = client.post(
        f"/api/editor/{sid}/save",
        json={
            "path": str(bad_mol2),
            "residues": [{"chain": "A", "seq": 201, "icode": ""}],
        },
    )
    assert r_bad.status_code == 400
    detail = r_bad.json()["detail"]
    assert ".mol2" in detail and ".pdb" in detail and ".cif" in detail
    assert not bad_mol2.exists()

    # 2. Selection-scoped save to .pdb exports ONLY the ligand residue (NAG A 201, 1 atom)
    lig_pdb = tmp_path / "6PYU_ligand.pdb"
    r_lig_pdb = client.post(
        f"/api/editor/{sid}/save",
        json={
            "path": str(lig_pdb),
            "residues": [{"chain": "A", "seq": 201, "icode": "", "resn": "NAG"}],
        },
    )
    assert r_lig_pdb.status_code == 200
    assert r_lig_pdb.json()["format"] == "pdb"
    # Ligand-only output has no polymer, which load_structure() rejects by design.
    saved_lig_st = gemmi.read_structure(str(lig_pdb))
    saved_res = [(ch.name, r.name, r.seqid.num, len(r)) for ch in saved_lig_st[0] for r in ch]
    assert saved_res == [("A", "NAG", 201, 1)]

    # 3. Selection-scoped save to .mmcif infers 'cif' from extension and exports only selected residues
    lig_mmcif = tmp_path / "6PYU_ligand.mmcif"
    r_lig_cif = client.post(
        f"/api/editor/{sid}/save",
        json={
            "path": str(lig_mmcif),
            "residues": [{"chain": "A", "seq": 201, "icode": ""}],
        },
    )
    assert r_lig_cif.status_code == 200
    assert r_lig_cif.json()["format"] == "cif"
    assert lig_mmcif.read_text(encoding="utf-8").startswith("data_")
    saved_cif_st = gemmi.read_structure(str(lig_mmcif))
    assert [(ch.name, r.name, r.seqid.num) for ch in saved_cif_st[0] for r in ch] == [("A", "NAG", 201)]

    # 4. Partial-atom subset selection (e.g. CA-only export) exports only requested atom names
    ca_pdb = tmp_path / "chainA_ca.pdb"
    r_ca = client.post(
        f"/api/editor/{sid}/save",
        json={
            "path": str(ca_pdb),
            "residues": [
                {"chain": "A", "seq": 1, "icode": "", "atoms": ["CA"]},
                {"chain": "A", "seq": 2, "icode": "", "atoms": ["CA"]},
            ],
        },
    )
    assert r_ca.status_code == 200
    ca_st = load_structure(ca_pdb).gemmi_structure
    exported_atoms = [(r.seqid.num, a.name) for ch in ca_st[0] for r in ch for a in r]
    assert exported_atoms == [(1, "CA"), (2, "CA")]

    # 5. Empty selection returns 400 and parent session retains 100% of its original atoms
    r_empty = client.post(
        f"/api/editor/{sid}/save",
        json={"path": str(tmp_path / "empty.pdb"), "residues": []},
    )
    assert r_empty.status_code == 400
    assert client.get(f"/api/editor/{sid}").json()["counts"]["atoms"] == orig_atoms

    # 6. .eumbra session save/open preserves the new 'ligand' active_preset
    sess_file = tmp_path / "ligand_preset.eumbra"
    r_sess = client.post(
        "/api/sessions/save",
        json={
            "path": str(sess_file),
            "session": {
                "schema_version": 1,
                "active_session_id": sid,
                "active_preset": "ligand",
                "objects": [{"session": client.get(f"/api/editor/{sid}").json()}],
            },
        },
    )
    assert r_sess.status_code == 200
    r_restore = client.post("/api/sessions/open", json={"path": str(sess_file)})
    assert r_restore.status_code == 200
    assert r_restore.json()["session"]["active_preset"] == "ligand"


def test_desktop_coordinator_console_popout_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """DesktopCoordinator opens, focuses/restores without duplicates, toggles on_top, persists bounds,
    notifies main window on close, and destroys child console window when main window closes."""
    import eumbra
    from backend.config import get_console_window_prefs

    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))

    class FakeEvent:
        def __init__(self) -> None:
            self.handlers: list = []

        def __iadd__(self, fn):
            self.handlers.append(fn)
            return self

        def fire(self, *args):
            for fn in list(self.handlers):
                fn(*args)

    class FakeEvents:
        def __init__(self) -> None:
            self.moved = FakeEvent()
            self.resized = FakeEvent()
            self.closed = FakeEvent()

    class FakeWindow:
        def __init__(self, title: str, url: str, **kwargs) -> None:
            self.title = title
            self.url = url
            self.width = kwargs.get("width", 780)
            self.height = kwargs.get("height", 360)
            self.x = kwargs.get("x")
            self.y = kwargs.get("y")
            self.on_top = kwargs.get("on_top", False)
            self.minimized = False
            self.shown_calls = 0
            self.restored_calls = 0
            self.destroyed = False
            self.js_calls: list[str] = []
            self.events = FakeEvents()

        def show(self) -> None:
            self.shown_calls += 1

        def restore(self) -> None:
            self.minimized = False
            self.restored_calls += 1

        def evaluate_js(self, script: str):
            self.js_calls.append(script)

        def destroy(self) -> None:
            self.destroyed = True
            if self in fake_windows:
                fake_windows.remove(self)
            self.events.closed.fire()

    fake_windows: list[FakeWindow] = []

    def fake_create_window(title: str, url: str, **kwargs):
        w = FakeWindow(title, url, **kwargs)
        fake_windows.append(w)
        return w

    monkeypatch.setattr(eumbra.webview, "windows", fake_windows)
    monkeypatch.setattr(eumbra.webview, "screens", [])
    monkeypatch.setattr(eumbra.webview, "create_window", fake_create_window)

    coord = eumbra.DesktopCoordinator("http://127.0.0.1:8765/")
    main_win = FakeWindow("Main", "http://127.0.0.1:8765/")
    fake_windows.append(main_win)
    coord.main_window = main_win
    api = eumbra.JsApi(coord)
    api.bind_window(main_win)

    assert api.open_console_window(False) is True
    cw = coord.console_window
    assert cw is not None
    assert cw.title == "Eumbra — Console"
    assert cw.url == "http://127.0.0.1:8765/?popout=console"
    assert cw.on_top is False
    assert len(fake_windows) == 2

    # Second open focuses/restores existing window instead of spawning a duplicate
    cw.minimized = True
    assert api.open_console_window(True) is True
    assert len(fake_windows) == 2
    assert cw.restored_calls == 1 and cw.shown_calls == 1 and cw.on_top is True

    # Dynamic Always-on-Top toggle & geometry move/resize persistence
    assert api.set_console_on_top(False) is False
    assert cw.on_top is False
    assert api.set_console_on_top(True) is True
    assert cw.on_top is True
    cw.events.moved.fire(240, 180)
    cw.events.resized.fire(840, 410)
    coord._flush_console_prefs()
    prefs = get_console_window_prefs()
    assert prefs == {"on_top": True, "x": 240, "y": 180, "width": 840, "height": 410}

    # Closing console window notifies main window so docked console restores
    cw.destroy()
    import time
    for _ in range(20):
        if main_win.js_calls:
            break
        time.sleep(0.02)
    assert coord.console_window is None
    assert any("console:closed" in call for call in main_win.js_calls)
    coord.close_child_windows()  # saves now what the closed window would have saved 0.25 s later

    # Reopening restores saved (x, y, width, height) and closing main window destroys child console cleanly
    coord2 = eumbra.DesktopCoordinator("http://127.0.0.1:8765/")
    coord2.main_window = main_win
    assert coord2.open_console_window(True) is True
    cw2 = coord2.console_window
    assert cw2 is not None
    assert (cw2.x, cw2.y, cw2.width, cw2.height, cw2.on_top) == (240, 180, 840, 410, True)
    coord2.close_child_windows()
    assert cw2.destroyed is True and coord2.console_window is None


def test_invalid_inputs_return_400_and_safe_content_disposition(tmp_path: Path):
    """Malformed residue keys and non-finite interface cutoffs are client errors (400, not 500);
    export filenames are sanitized in Content-Disposition (no quote/CRLF header injection)."""
    pdb_file = tmp_path / "x.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")
    client = TestClient(create_app(), raise_server_exceptions=False)
    sid = client.post("/api/editor/open", json={"path": str(pdb_file)}).json()["session_id"]

    for bad in ([{"seq": 1}], [{"chain": "A"}], [{"chain": "A", "seq": "abc"}], ["A:1"]):
        r = client.post(f"/api/editor/{sid}/save", json={"path": str(tmp_path / "o.pdb"), "residues": bad})
        assert r.status_code in (400, 422), (bad, r.status_code, r.text)
    r = client.post(f"/api/editor/{sid}/save", json={"path": str(tmp_path / "o.pdb"), "residues": [{"seq": 1}]})
    assert r.status_code == 400 and "chain" in r.json()["detail"]

    r = client.post(
        f"/api/editor/{sid}/interface",
        content='{"cutoff": NaN}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400

    r = client.post(f"/api/editor/{sid}/export", json={"filename": 'a"b\r\nX-Evil: 1 ç.pdb'})
    assert r.status_code == 200
    cd = r.headers["content-disposition"]
    assert "\r" not in cd and "\n" not in cd
    assert cd.startswith('attachment; filename="ab')
    assert cd.count('"') == 2
    assert "filename*=UTF-8''" in cd and "%C3%A7" in cd
    assert "x-evil" not in {k.lower() for k in r.headers.keys()}


def test_console_on_top_is_async_on_winforms_and_open_is_serialized(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """'Always on Top' must not touch Form.TopMost from the js_api worker thread (it froze the app):
    on WinForms it is marshalled with BeginInvoke, the preference is persisted immediately, and
    concurrent open_console_window() calls (double-click) create exactly one window."""
    import sys
    import threading
    import types

    import eumbra
    from backend.config import get_console_window_prefs

    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))

    class _Func:
        def __class_getitem__(cls, _item):
            return lambda fn: fn

    monkeypatch.setitem(sys.modules, "System", types.SimpleNamespace(Func=_Func, Type=object))
    monkeypatch.setattr(eumbra.sys, "platform", "win32")

    class FakeNative:
        def __init__(self) -> None:
            self.TopMost = False
            self.queued: list = []

        def BeginInvoke(self, fn):  # noqa: N802 - .NET name
            self.queued.append(fn)  # runs later on the UI thread

    class FakeEvent:
        def __iadd__(self, fn):
            return self

    created: list = []
    gate = threading.Event()

    class FakeWindow:
        def __init__(self, *args, **kwargs) -> None:
            self.native = FakeNative()
            self.events = types.SimpleNamespace(moved=FakeEvent(), resized=FakeEvent(), closed=FakeEvent())
            self._Window__on_top = kwargs.get("on_top", False)
            self.minimized = False

        @property
        def on_top(self):
            return self._Window__on_top

        @on_top.setter
        def on_top(self, value):  # the blocking cross-thread path must not be used
            raise AssertionError("on_top setter must not be called on WinForms")

        def show(self):
            pass

        def restore(self):
            pass

    windows: list = []

    def fake_create_window(*args, **kwargs):
        gate.wait(1.0)  # widen the race window for concurrent opens
        w = FakeWindow(*args, **kwargs)
        created.append(w)
        windows.append(w)
        return w

    monkeypatch.setattr(eumbra.webview, "windows", windows)
    monkeypatch.setattr(eumbra.webview, "screens", [])
    monkeypatch.setattr(eumbra.webview, "create_window", fake_create_window)
    monkeypatch.setattr(eumbra, "apply_windows_icon_async", lambda *a, **k: None)

    coord = eumbra.DesktopCoordinator("http://127.0.0.1:1")
    results: list = []
    threads = [threading.Thread(target=lambda: results.append(coord.open_console_window(False))) for _ in range(2)]
    for t in threads:
        t.start()
    gate.set()
    for t in threads:
        t.join(5)
    assert results == [True, True]
    assert len(created) == 1

    cw = created[0]
    assert coord.set_console_on_top(True) is True
    # Not applied synchronously from the caller's thread; queued for the UI thread instead.
    assert cw.native.TopMost is False and len(cw.native.queued) >= 1
    assert cw.on_top is True  # pywebview's cached state kept in sync
    assert get_console_window_prefs().get("on_top") is True  # persisted immediately
    for fn in cw.native.queued:
        fn()
    assert cw.native.TopMost is True
    coord.close_child_windows()


def test_console_opacity_config_and_native_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """config.json console_opacity (default 0.84, clamped 0.3-1.0) is applied to the pop-out
    console as WinForms Form.Opacity through BeginInvoke (never set from the caller's thread)."""
    import json
    import sys
    import types

    import eumbra
    from backend.config import get_config_path, get_console_opacity

    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    assert get_console_opacity() == pytest.approx(0.84)
    cfg_path = get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    for raw, expected in ((0.6, 0.6), (5, 1.0), (0.01, 0.3), ("bad", 0.84)):
        cfg_path.write_text(json.dumps({"console_opacity": raw}), encoding="utf-8")
        assert get_console_opacity() == pytest.approx(expected)

    class _Func:
        def __class_getitem__(cls, _item):
            return lambda fn: fn

    monkeypatch.setitem(sys.modules, "System", types.SimpleNamespace(Func=_Func, Type=object))
    monkeypatch.setattr(eumbra.sys, "platform", "win32")

    class FakeNative:
        Opacity = 1.0

        def __init__(self) -> None:
            self.queued: list = []

        def BeginInvoke(self, fn):  # noqa: N802 - .NET name
            self.queued.append(fn)

    win = types.SimpleNamespace(native=FakeNative())
    eumbra.apply_window_opacity(win, 0.84)
    assert win.native.Opacity == 1.0 and len(win.native.queued) == 1  # not applied synchronously
    win.native.queued[0]()
    assert win.native.Opacity == pytest.approx(0.84)
    eumbra.apply_window_opacity(types.SimpleNamespace(native=None), 0.5)  # no native window: no-op


def test_console_pin_reasserts_win32_topmost_and_runtime_opacity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Pin applies Form.TopMost *and* SetWindowPos(HWND_TOPMOST) on the UI thread, a Deactivate
    guard re-pins the console when focus returns to the main window, get_console_on_top reports
    the real native flag, and the pop-out opacity defaults to 0.95 with a runtime override."""
    import sys
    import types

    import eumbra

    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))

    class _Func:
        def __class_getitem__(cls, _item):
            return lambda fn: fn

    monkeypatch.setitem(sys.modules, "System", types.SimpleNamespace(Func=_Func, Type=object))
    monkeypatch.setattr(eumbra.sys, "platform", "win32")
    topmost_calls: list[tuple[int, bool]] = []
    monkeypatch.setattr(eumbra, "set_window_topmost", lambda hwnd, flag: topmost_calls.append((hwnd, flag)) or True)
    monkeypatch.setattr(eumbra, "apply_windows_icon_async", lambda *a, **k: None)

    class FakeHandle:
        def ToInt64(self):  # noqa: N802 - .NET name
            return 4242

    class FakeDeactivate:
        def __init__(self) -> None:
            self.handlers: list = []

        def __iadd__(self, fn):
            self.handlers.append(fn)
            return self

    class FakeNative:
        def __init__(self) -> None:
            self.TopMost = False
            self.Opacity = 1.0
            self.Handle = FakeHandle()
            self.Deactivate = FakeDeactivate()
            self.queued: list = []

        def BeginInvoke(self, fn):  # noqa: N802 - .NET name
            self.queued.append(fn)

        def run(self):
            while self.queued:
                self.queued.pop(0)()

    class FakeEvent:
        def __iadd__(self, fn):
            return self

    class FakeWindow:
        def __init__(self, *args, **kwargs) -> None:
            self.native = FakeNative()
            self.events = types.SimpleNamespace(moved=FakeEvent(), resized=FakeEvent(), closed=FakeEvent())
            self._Window__on_top = kwargs.get("on_top", False)

        def show(self):
            pass

    windows: list = []

    def fake_create_window(*args, **kwargs):
        w = FakeWindow(*args, **kwargs)
        windows.append(w)
        return w

    monkeypatch.setattr(eumbra.webview, "windows", windows)
    monkeypatch.setattr(eumbra.webview, "screens", [])
    monkeypatch.setattr(eumbra.webview, "create_window", fake_create_window)

    coord = eumbra.DesktopCoordinator("http://127.0.0.1:1")
    assert coord.get_console_opacity() == pytest.approx(0.95)  # legacy 0.84 config default upgraded
    assert coord.open_console_window(False) is True
    cw = windows[0]
    assert len(cw.native.Deactivate.handlers) == 1

    assert coord.set_console_on_top(True) is True
    assert coord.get_console_on_top() is False  # not applied until the UI thread runs it
    cw.native.run()
    assert cw.native.TopMost is True and topmost_calls[-1] == (4242, True)
    assert coord.get_console_on_top() is True

    topmost_calls.clear()
    cw.native.Deactivate.handlers[0](None, None)  # focus moved to the main window
    assert topmost_calls == [(4242, True)]

    coord.set_console_on_top(False)
    cw.native.run()
    assert cw.native.TopMost is False and topmost_calls[-1] == (4242, False)
    topmost_calls.clear()
    cw.native.Deactivate.handlers[0](None, None)
    assert topmost_calls == []  # unpinned: no re-pin

    assert coord.set_console_opacity(1.0) == pytest.approx(1.0)
    cw.native.run()
    assert cw.native.Opacity == pytest.approx(1.0)
    assert coord.set_console_opacity(0.1) == pytest.approx(0.3)  # clamped
    assert coord.get_console_opacity() == pytest.approx(0.3)
    coord.close_child_windows()


def test_console_opacity_legacy_defaults_upgrade_to_095(monkeypatch: pytest.MonkeyPatch):
    """Untouched shipped defaults (0.84, 0.94) become the fixed 0.95; custom values are kept."""
    import eumbra

    for cfg, expected in ((0.84, 0.95), (0.94, 0.95), (0.7, 0.7), (1.0, 1.0)):
        monkeypatch.setattr(eumbra, "get_console_opacity", lambda cfg=cfg: cfg)
        assert eumbra.default_console_opacity() == pytest.approx(expected)
    assert eumbra.clamp_console_opacity("bad") == pytest.approx(0.95)
