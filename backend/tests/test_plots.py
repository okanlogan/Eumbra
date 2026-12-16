"""Tests for interactive structural analysis plots (Ramachandran, Contact Map, Residue Profiles)."""

from __future__ import annotations

import io
import math
import zipfile
from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_sample_zip_path
from backend.core.plots import (
    _classify_rama_region,
    _detect_bfactor_mode,
    _eval_rama_grid,
    compute_contact_map,
    compute_plddt_summary,
    compute_ramachandran,
    compute_residue_profiles,
    structure_content_fingerprint,
)

SKIP_NO_SAMPLE = pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)


def _two_chain_structure():
    st = gemmi.read_pdb_string(
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.95           C\n"
        "ATOM      2  CA  GLY B   1       3.000   0.000   0.000  1.00  0.75           C\nEND\n"
    )
    st.setup_entities()
    return st


@pytest.mark.parametrize("a,b", [("", ""), ("A", "B"), ("", "B"), ("B", "A")])
@pytest.mark.parametrize("cutoff", [8.0, 16.0])
def test_spatial_contacts_match_dense(monkeypatch, a, b, cutoff):
    st = gemmi.read_pdb_string(
        "ATOM      1  CA  ALA A   1      -3.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      2  CB  ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      3  CA  GLY A   1A      8.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      4  CA  ALA A   2      16.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      5  CA  ALA B   3       8.004   0.000   0.000  1.00 10.00           C\n"
        "ATOM      6  CA  GLY B   4      15.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      7  CA  GLY B   5      16.004   0.000   0.000  1.00 10.00           C\nEND\n"
    )
    args = dict(chain_a=a, chain_b=b, cutoff=cutoff, atom="CB")
    dense = compute_contact_map(st, "test", "example", **args)
    monkeypatch.setattr("backend.core.plots._DENSE_CONTACT_LIMIT", 2)
    spatial = compute_contact_map(st, "test", "example", **args)
    assert spatial["sparse"] and not dense["sparse"]
    for field in ("residues_x", "residues_y", "symmetric", "chain_boundaries", "contact_count"):
        assert spatial[field] == dense[field]
    if a != "B":
        assert spatial["residues_x"][1]["icode"] == "A"
    # Reference distances are unrounded: 8.004 and 16.004 must stay outside
    # their respective cutoffs even if the serialized value rounds down.
    coords = {"A": [0, 8, 16], "B": [8.004, 15, 16.004]}
    coords[""] = coords["A"] + coords["B"]
    expected = [
        [x, y, dense["matrix"][y][x]]
        for y, y_val in enumerate(coords[b]) for x, x_val in enumerate(coords[a])
        if (not dense["symmetric"] or x > y) and abs(x_val - y_val) <= max(15, cutoff)
    ]
    assert spatial["contacts"] == expected


def test_all_vs_named_chain_is_rectangular():
    st = _two_chain_structure()
    rect = compute_contact_map(st, "sid", "two", chain_b="B")
    assert not rect["symmetric"] and rect["chain_a"] == "" and rect["chain_b"] == "B"
    assert [r["chain"] for r in rect["residues_x"]] == ["A", "B"]
    assert [r["chain"] for r in rect["residues_y"]] == ["B"]
    assert rect["matrix"] == [[3.0, 0.0]]
    assert compute_contact_map(st, "sid", "two", chain_a="B")["symmetric"]


@pytest.mark.parametrize("marker", ["chai", "chai1", "Chai-1", "chai_1"])
def test_chai_token_detection(marker):
    st = gemmi.Structure()
    st.raw_remarks = ["REMARK 350 APPLY THE FOLLOWING TO CHAINS: A"]
    assert _detect_bfactor_mode(st, "chain_A.pdb", "foo_chain_A", [25]) == "bfactor"
    assert _detect_bfactor_mode(st, f"model_{marker}.cif", "", [25]) == "plddt"
    st.raw_remarks = [f"REMARK   1 MODEL {marker}"]
    assert _detect_bfactor_mode(st, "model", "", [25]) == "plddt"


def test_experimental_evidence_beats_model_markers_and_invalidates_cache():
    base = _two_chain_structure()
    original = structure_content_fingerprint(base)
    experiment = gemmi.ExperimentInfo()
    experiment.method = "SOLUTION NMR"
    refinement = gemmi.RefinementInfo()
    refinement.r_free = 0.23
    for key in ("method", "resolution", "r_free", "remark", "info"):
        st = base.clone()
        if key == "method":
            st.meta.experiments = [experiment]
        elif key == "resolution":
            st.resolution = 1.8
        elif key == "r_free":
            st.meta.refinement = [refinement]
        elif key == "remark":
            st.raw_remarks = ["REMARK   3   R VALUE (WORKING SET) : 0.187"]
        else:
            st.info["_exptl.method"] = "X-RAY DIFFRACTION"
        assert _detect_bfactor_mode(st, "chai1", "af_model", [95]) == "bfactor"
        assert structure_content_fingerprint(st) != original


def test_profile_cache_includes_cell_and_secondary_structure_headers():
    st = _two_chain_structure()
    keys = {structure_content_fingerprint(st)}
    st.cell = gemmi.UnitCell(30, 40, 50, 90, 90, 90)
    keys.add(structure_content_fingerprint(st))
    st.helices.append(gemmi.Helix())
    keys.add(structure_content_fingerprint(st))
    sheet = gemmi.Sheet("S")
    sheet.strands.append(gemmi.Sheet.Strand())
    st.sheets.append(sheet)
    keys.add(structure_content_fingerprint(st))
    assert len(keys) == 4


def test_normalized_confidence_matches_summary_and_preserves_experimental_values():
    st = _two_chain_structure()
    summary = compute_plddt_summary(st)
    profile = compute_residue_profiles(st, "unit", "model")
    assert profile["bfactor_mode"] == "plddt"
    assert [r["bfactor"] for r in profile["residues"]] == [95, 75]
    assert summary["mean_plddt"] == profile["mean_bfactor"] == 85
    st.resolution = 1.6
    experimental = compute_residue_profiles(st, "unit", "model")
    assert experimental["bfactor_mode"] == "bfactor"
    assert experimental["mean_bfactor"] == 0.85


def _extract_pair(tmp_path: Path) -> tuple[Path, Path]:
    with zipfile.ZipFile(get_sample_zip_path()) as zf:
        pdb_bytes = zf.read("Hetero2Mers/4L0P.pdb")
        cif_bytes = zf.read("Hetero2Mers/fold_4l0p_af_model_0.cif")
    p_pdb = tmp_path / "4L0P.pdb"
    p_cif = tmp_path / "fold_4l0p_af_model_0.cif"
    p_pdb.write_bytes(pdb_bytes)
    p_cif.write_bytes(cif_bytes)
    return p_pdb, p_cif


@SKIP_NO_SAMPLE
def test_ramachandran_4l0p_and_outlier(tmp_path: Path):
    p_pdb, _ = _extract_pair(tmp_path)
    client = TestClient(create_app())
    r_open = client.post("/api/editor/open", json={"path": str(p_pdb)})
    assert r_open.status_code == 200
    sid = r_open.json()["session_id"]

    r_rama = client.get(f"/api/analysis/{sid}/ramachandran")
    assert r_rama.status_code == 200
    data = r_rama.json()

    assert data["total_evaluated"] > 300
    assert data["favored_pct"] > 85.0
    assert (
        data["favored_count"] + data["allowed_count"] + data["outlier_count"]
        == data["total_evaluated"]
    )
    assert len(data["grid_axes"]) == 73
    assert len(data["contours"]["General"]) == 73
    assert len(data["contours"]["General"][0]) == 73

    # 36x36 VMD-style 3D histogram bins & counts
    assert len(data["histogram_bins"]) == 36
    assert data["histogram_bins"][0] == -175
    assert data["histogram_bins"][-1] == 175
    hist = np.array(data["histogram_counts"], dtype=int)
    assert hist.shape == (36, 36)
    assert int(np.sum(hist)) == data["total_evaluated"]
    assert "General" in data["histogram_by_type"]

    # (0, 0) steric clash must classify as Outlier for General residues
    sc0 = float(_eval_rama_grid(np.array([0.0]), np.array([0.0]), "General")[0])
    assert _classify_rama_region(sc0) == "Outlier"

    # Also test direct compute helper
    st = gemmi.read_pdb_string(p_pdb.read_text(encoding="utf-8"))
    direct = compute_ramachandran(st, "s_direct", "4L0P")
    assert direct["total_evaluated"] == data["total_evaluated"]


@SKIP_NO_SAMPLE
def test_contact_map_modes_and_sparse_large_complex(tmp_path: Path):
    p_pdb, _ = _extract_pair(tmp_path)
    client = TestClient(create_app())
    r_open = client.post("/api/editor/open", json={"path": str(p_pdb)})
    sid = r_open.json()["session_id"]

    # Full matrix CA
    r_full = client.get(f"/api/analysis/{sid}/contact-map", params={"cutoff": 8.0, "atom": "CA"})
    assert r_full.status_code == 200
    full = r_full.json()
    assert full["sparse"] is False
    assert full["symmetric"] is True
    assert len(full["residues_x"]) > 300
    assert len(full["matrix"]) == len(full["residues_y"])
    assert full["matrix"][0][0] == 0.0
    assert any(b["chain"] == "B" for b in full["chain_boundaries"])

    # Inter-chain A vs B with CB (GLY falls back to CA)
    r_ab = client.get(
        f"/api/analysis/{sid}/contact-map",
        params={"cutoff": 8.0, "atom": "CB", "chain_a": "A", "chain_b": "B"},
    )
    assert r_ab.status_code == 200
    ab = r_ab.json()
    assert ab["symmetric"] is False
    assert len(ab["residues_x"]) == 175
    assert len(ab["residues_y"]) == 139
    assert ab["contact_count"] > 10

    # Synthetic >1200 residue structure triggers sparse mode cleanly
    st_big = gemmi.Structure()
    model = gemmi.Model("1")
    chain = gemmi.Chain("A")
    for idx in range(1, 1251):
        res = gemmi.Residue()
        res.name = "ALA" if idx % 10 != 0 else "GLY"
        res.seqid = gemmi.SeqId(idx, " ")
        res.entity_type = gemmi.EntityType.Polymer
        atom = gemmi.Atom()
        atom.name = "CA"
        atom.element = gemmi.Element("C")
        atom.pos = gemmi.Position(float(idx * 3.8), float((idx % 5) * 1.5), 0.0)
        res.add_atom(atom)
        chain.add_residue(res)
    model.add_chain(chain)
    st_big.add_model(model)

    sparse_cm = compute_contact_map(st_big, "s_big", "Big1250", cutoff=8.0, atom="CB")
    assert sparse_cm["sparse"] is True
    assert sparse_cm["matrix"] is None
    assert sparse_cm["contacts"] is not None
    assert len(sparse_cm["contacts"]) > 0
    assert sparse_cm["contact_count"] > 1000


@SKIP_NO_SAMPLE
def test_residue_profiles_bfactor_plddt_and_vmd_ss(tmp_path: Path):
    p_pdb, p_cif = _extract_pair(tmp_path)
    client = TestClient(create_app())

    r_pdb = client.post("/api/editor/open", json={"path": str(p_pdb)})
    assert r_pdb.status_code == 200
    pdb_sess = r_pdb.json()
    # Serialized residues now include 5-state VMD SS codes
    ss_vals_in_sess = {r.get("ss") for r in pdb_sess["chains"][0]["residues"]}
    assert {"E", "T", "C"}.issubset(ss_vals_in_sess)

    r_prof_pdb = client.get(f"/api/analysis/{pdb_sess['session_id']}/profiles")
    assert r_prof_pdb.status_code == 200
    prof_pdb = r_prof_pdb.json()
    assert prof_pdb["bfactor_mode"] == "bfactor"
    assert prof_pdb["mean_sasa"] > 0
    assert prof_pdb["buried_count"] > 0 and prof_pdb["exposed_count"] > 0
    assert prof_pdb["ss_summary"]["counts"]["E"] > 50

    r_cif = client.post("/api/editor/open", json={"path": str(p_cif)})
    assert r_cif.status_code == 200
    cif_sid = r_cif.json()["session_id"]

    r_prof_cif = client.get(f"/api/analysis/{cif_sid}/profiles")
    assert r_prof_cif.status_code == 200
    assert r_prof_cif.json()["bfactor_mode"] == "plddt"


@SKIP_NO_SAMPLE
def test_fold_2i0f_plddt_chain_boundaries_sessions_and_charts_bundle(tmp_path: Path):
    with zipfile.ZipFile(get_sample_zip_path()) as zf:
        af_2i0f_bytes = zf.read("Homo5Mers/fold_2i0f_af_model_0.cif")
    p_2i0f_af = tmp_path / "fold_2i0f_af_model_0.cif"
    p_2i0f_af.write_bytes(af_2i0f_bytes)

    client = TestClient(create_app())
    r_open = client.post("/api/editor/open", json={"path": str(p_2i0f_af)})
    assert r_open.status_code == 200
    sid = r_open.json()["session_id"]

    # Sessions listing route must not collide with /{sid}
    r_sess = client.get("/api/editor/sessions")
    assert r_sess.status_code == 200
    sessions = r_sess.json()["sessions"]
    assert any(s["session_id"] == sid and s["name"] == "fold_2i0f_af_model_0" for s in sessions)

    # Multi-chain profiles return plddt mode and A..E chain boundaries
    r_prof = client.get(f"/api/analysis/{sid}/profiles")
    assert r_prof.status_code == 200
    prof = r_prof.json()
    assert prof["bfactor_mode"] == "plddt"
    assert [b["chain"] for b in prof["chain_boundaries"]] == ["A", "B", "C", "D", "E"]
    assert prof["chain_boundaries"][0]["start_index"] == 1
    assert prof["chain_boundaries"][-1]["end_index"] == len(prof["residues"])

    # Charts bundle export: folder mode & zip fallback
    sample_png_b64 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    items = [
        {"filename": "test_ramachandran_2d.png", "data_url": sample_png_b64},
        {"filename": "test_ramachandran_3d.png", "data_url": sample_png_b64},
        {"filename": "test_contact_map.png", "data_url": sample_png_b64},
        {"filename": "test_profiles.png", "data_url": sample_png_b64},
    ]
    out_dir = tmp_path / "png_out"
    r_dir = client.post(
        "/api/export/charts-bundle",
        json={"items": items, "output_dir": str(out_dir)},
    )
    assert r_dir.status_code == 200
    assert len(r_dir.json()["files"]) == 4
    for it in items:
        assert (out_dir / it["filename"]).is_file()

    r_zip = client.post(
        "/api/export/charts-bundle",
        json={"items": items, "output_dir": None, "zip_name": "test_plots.zip"},
    )
    assert r_zip.status_code == 200
    assert r_zip.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf_out:
        assert sorted(zf_out.namelist()) == sorted([it["filename"] for it in items])


def test_synthetic_plots_sessions_and_charts_bundle(tmp_path: Path):
    """Unconditional plots & export test (works on clean clones without sample_data)."""
    from backend.core.structure_io import prepare_mmcif

    def _place(p1: np.ndarray, p2: np.ndarray, p3: np.ndarray, length: float, angle_deg: float, tors_deg: float) -> np.ndarray:
        bc = p3 - p2
        bc = bc / np.linalg.norm(bc)
        n = np.cross(p2 - p1, bc)
        n = n / np.linalg.norm(n)
        m = np.cross(n, bc)
        th = math.radians(180.0 - angle_deg)
        d = math.radians(tors_deg)
        return p3 + length * (bc * math.cos(th) + m * math.sin(th) * math.cos(d) + n * math.sin(th) * math.sin(d))

    st = gemmi.Structure()
    model = gemmi.Model("1")
    for ci, cid in enumerate(("A", "B", "C", "D", "E")):
        ang = math.radians(ci * 72.0)
        ox, oy = 18.0 * math.cos(ang), 18.0 * math.sin(ang)
        ch = gemmi.Chain(cid)
        p_c_prev = np.array([ox - 1.5, oy - 0.5, -1.2], dtype=np.float64)
        p_n = np.array([ox, oy, 0.0], dtype=np.float64)
        p_ca = np.array([ox + 1.46, oy, 0.0], dtype=np.float64)
        p_c = _place(p_c_prev, p_n, p_ca, 1.52, 111.0, -47.0)
        for ri in range(1, 9):
            res = gemmi.Residue()
            res.name = "ALA"
            res.seqid = gemmi.SeqId(ri, " ")
            p_o = _place(p_n, p_ca, p_c, 1.23, 120.5, 133.0)
            p_cb = _place(p_c, p_n, p_ca, 1.53, 110.5, 122.0)
            for aname, el, pos in (("N", "N", p_n), ("CA", "C", p_ca), ("C", "C", p_c), ("O", "O", p_o), ("CB", "C", p_cb)):
                a = gemmi.Atom()
                a.name = aname
                a.element = gemmi.Element(el)
                a.b_iso = 93.5
                a.occ = 1.0
                a.pos = gemmi.Position(float(pos[0]), float(pos[1]), float(pos[2]))
                res.add_atom(a)
            ch.add_residue(res)
            n_next = _place(p_n, p_ca, p_c, 1.33, 116.5, -47.0)
            ca_next = _place(p_ca, p_c, n_next, 1.46, 121.0, 180.0)
            c_next = _place(p_c, n_next, ca_next, 1.52, 111.0, -57.0)
            p_n, p_ca, p_c = n_next, ca_next, c_next
        model.add_chain(ch)
    st.add_model(model)
    st.setup_entities()

    cif_path = tmp_path / "fold_synth_af_model_0.cif"
    cif_path.write_text(prepare_mmcif(st, "fold_synth_af_model_0").as_string(), encoding="utf-8")

    client = TestClient(create_app())
    r_open = client.post("/api/editor/open", json={"path": str(cif_path)})
    assert r_open.status_code == 200
    sid = r_open.json()["session_id"]

    r_rama = client.get(f"/api/analysis/{sid}/ramachandran")
    assert r_rama.status_code == 200
    rama = r_rama.json()
    assert rama["total_evaluated"] == 30
    assert rama["favored_pct"] == 100.0
    assert len(rama["histogram_bins"]) == 36
    assert np.array(rama["histogram_counts"]).shape == (36, 36)
    assert int(np.sum(rama["histogram_counts"])) == 30

    r_cm = client.get(f"/api/analysis/{sid}/contact-map", params={"cutoff": 8.0, "atom": "CB"})
    assert r_cm.status_code == 200
    assert len(r_cm.json()["residues_x"]) == 40

    r_prof = client.get(f"/api/analysis/{sid}/profiles")
    assert r_prof.status_code == 200
    prof = r_prof.json()
    assert prof["bfactor_mode"] == "plddt"
    assert [b["chain"] for b in prof["chain_boundaries"]] == ["A", "B", "C", "D", "E"]
    assert prof["ss_summary"]["counts"]["H"] >= 20

    r_sess = client.get("/api/editor/sessions")
    assert r_sess.status_code == 200
    assert any(s["session_id"] == sid for s in r_sess.json()["sessions"])
