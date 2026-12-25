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
from backend.config import get_sample_zip_path, get_top8000_dir
from backend.core.plots import (
    TOP8000_PROVENANCE,
    _RAMA_TABLES,
    _classify_rama_region,
    _detect_bfactor_mode,
    _eval_rama_grid,
    _load_rama_grid,
    _rama_angles,
    _rama_type,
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


def test_top8000_nodes_interpolation_and_periodic_seam():
    # Four transcribed General file nodes, ordered by psi then phi.
    a, b, c, d = 0.9947157178664311, 0.9567866289765165, 0.9344730176641965, 0.8802982934877109
    assert _eval_rama_grid(-63, -41, "General") == a
    assert _eval_rama_grid(-62.5, -39.5, "General") == pytest.approx((3*a+b+9*c+3*d)/16)
    seam = np.mean([0.005560270487425575, 0.007019335197746127, 0.0034230091396416297, 0.004306548647892551])
    assert _eval_rama_grid(180, -180, "General") == pytest.approx(seam)
    assert _eval_rama_grid(-180, 540, "General") == pytest.approx(seam)
    assert _eval_rama_grid(0, 0, "General") == 0
    assert _eval_rama_grid(-63, -41, "Cis-Proline") == pytest.approx(0.0060207991242474)


@pytest.mark.parametrize("aa,following,omega,label,cut", [
    ("G", "P", None, "Glycine", 0.001),
    ("P", "P", -89.9, "Cis-Proline", 0.002),
    ("P", "A", 90, "Trans-Proline", 0.001),
    ("I", "P", None, "Pre-Proline", 0.001),
    ("V", "A", None, "Isoleucine / Valine", 0.001),
    ("A", "A", None, "General", 0.0005),
])
def test_top8000_class_priority_and_boundaries(aa, following, omega, label, cut):
    assert _rama_type(aa, following, omega) == label
    assert _classify_rama_region(0.02, label) == "Favored"
    assert _classify_rama_region(cut, label) == "Allowed"
    assert _classify_rama_region(np.nextafter(cut, 0), label) == "Outlier"


def _rama_triplet():
    st = gemmi.read_pdb_string(
        "ATOM      1  CA  ALA A   1       0.000   1.000   0.000  1.00 10.00           C\n"
        "ATOM      2  C   ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      3  N   PRO A   1A      1.300   0.000   0.000  1.00 10.00           N\n"
        "ATOM      4  CA APRO A   1A      1.300   0.000   1.000  0.30 10.00           C\n"
        "ATOM      5  CA BPRO A   1A      1.300   1.000   0.000  0.70 10.00           C\n"
        "ATOM      6  C   PRO A   1A      2.200   1.500   1.000  1.00 10.00           C\n"
        "ATOM      7  N   ALA A   2       2.500   2.500   1.200  1.00 10.00           N\nEND\n"
    )
    st.setup_entities()
    return st


def test_top8000_altloc_prefers_geometry_over_occupancy():
    st = _rama_triplet()
    current = st[0][0][1]
    current[2].pos = current[0].pos  # CA B lies on N, leaving CA A as the valid conformer.

    result = compute_ramachandran(st, "s", "alternate")

    assert result["total_evaluated"] == 1
    assert result["points"][0]["altloc"] == "A"
    assert "undefined_angle" not in result["skip_reasons"]


def test_top8000_peptide_link_excludes_two_angstrom_boundary():
    st = _rama_triplet()
    st[0][0][0][1].pos = gemmi.Position(-0.7, 0, 0)

    result = compute_ramachandran(st, "s", "link boundary")

    assert result["points"] == []
    assert result["skip_reasons"]["chain_break"] == 1


def test_top8000_keeps_first_model_and_chain_boundaries():
    st = _rama_triplet()
    second_chain = st[0][0].clone()
    second_chain.name = "B"
    st[0].add_chain(second_chain)
    second_model = gemmi.Model(2)
    second_model.add_chain(st[0][0].clone())
    st.add_model(second_model)

    result = compute_ramachandran(st, "s", "ensemble")

    assert [point["chain"] for point in result["points"]] == ["A", "B"]
    assert result["total_evaluated"] == 2
    assert result["skipped_count"] == 4


def test_top8000_insertion_altloc_omega_modified():
    st = _rama_triplet()
    prev, curr, nxt = st[0][0]
    result = compute_ramachandran(st, "s", "alt")
    point, = result["points"]
    assert (point["seq"], point["icode"], point["altloc"], point["type"]) == (1, "A", "B", "Cis-Proline")
    assert result["skip_reasons"] == {"terminus": 2}
    assert set(result["contours"]) == set(result["contour_thresholds"]) == set(result["histogram_by_type"])
    assert len(result["contours"]) == 6
    assert result["contours"]["General"][0] == result["contours"]["General"][-1]
    prev[0].pos.y = -1
    assert compute_ramachandran(st, "s", "trans")["points"][0]["type"] == "Trans-Proline"
    curr.name = "MSE"
    curr.het_flag = "H"
    assert compute_ramachandran(st, "s", "modified")["points"][0]["type"] == "General"
    curr[0].altloc = "C"
    with pytest.raises(ValueError, match="incompatible_altloc"):
        _rama_angles(prev, curr, nxt, False)


def test_top8000_break_missing_atoms_and_degenerate_backbone():
    st = _rama_triplet()
    prev, curr, nxt = st[0][0]
    nxt[0].pos.x += 10
    with pytest.raises(ValueError, match="chain_break"):
        _rama_angles(prev, curr, nxt, True)
    nxt[0].pos.x -= 10
    del prev[0]
    with pytest.raises(ValueError, match="missing_omega"):
        _rama_angles(prev, curr, nxt, True)
    assert _rama_angles(prev, curr, nxt, False)[2] is None
    curr[1].pos = curr[2].pos = gemmi.Position(2, 0, 0)
    with pytest.raises(ValueError, match="undefined_angle"):
        _rama_angles(prev, curr, nxt, False)
    del curr[0]
    with pytest.raises(ValueError, match="missing_backbone"):
        _rama_angles(prev, curr, nxt, False)


def test_top8000_provenance_checksums_and_corruption_detection(tmp_path: Path):
    import hashlib
    import json
    import shutil

    data_dir = get_top8000_dir()
    prov_path = data_dir / "PROVENANCE.json"
    lic_path = data_dir / "LICENSE.md"
    assert prov_path.is_file() and lic_path.is_file()
    prov = json.loads(prov_path.read_text(encoding="utf-8"))
    assert prov["license"] == "CC-BY-4.0" and prov["modified"] is False
    assert set(prov["tables"]) == set(_RAMA_TABLES) == set(TOP8000_PROVENANCE["tables"])

    for cls_name, (stem, allowed, expected_sha) in _RAMA_TABLES.items():
        tbl_meta = prov["tables"][cls_name]
        fpath = data_dir / f"rama8000-{stem}.data"
        raw = fpath.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == expected_sha == tbl_meta["sha256"]
        assert len(raw) == tbl_meta["bytes"]
        assert tbl_meta["allowed_threshold"] == allowed
        assert tbl_meta["favored_threshold"] == 0.02
        grid = _load_rama_grid(cls_name, data_dir)
        assert int(np.count_nonzero(grid)) == tbl_meta["nonzero_bins"]

    # Tampered offline file must fail SHA-256 verification cleanly.
    bad_dir = tmp_path / "top8000_tampered"
    shutil.copytree(data_dir, bad_dir)
    target = bad_dir / "rama8000-cispro.data"
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Top8000 checksum mismatch"):
        _load_rama_grid("Cis-Proline", bad_dir)


def test_top8000_unk_zero_occupancy_modified_and_microheterogeneity():
    # 1. UNK (8TKG cryo-EM backbone), SAR (sarcosine, gemmi code 'g'), HYP (code 'p'),
    #    D-alanine DAL (ResidueKind.AAD), and zero-occupancy terminal N (1K32 crystallographic pattern).
    st = gemmi.read_pdb_string(
        "ATOM      1  CA  ALA A   1       0.000   1.000   0.000  1.00 10.00           C\n"
        "ATOM      2  C   ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      3  N   UNK A   2       1.320   0.000   0.000  1.00 10.00           N\n"
        "ATOM      4  CA  UNK A   2       2.000   1.200   0.000  1.00 10.00           C\n"
        "ATOM      5  C   UNK A   2       3.500   1.100   0.000  1.00 10.00           C\n"
        "HETATM    6  N   SAR A   3       4.150   0.000   0.000  1.00 10.00           N\n"
        "HETATM    7  CA  SAR A   3       5.600   0.000   0.000  1.00 10.00           C\n"
        "HETATM    8  C   SAR A   3       6.200   1.350   0.000  1.00 10.00           C\n"
        "HETATM    9  N   HYP A   4       7.500   1.450   0.000  1.00 10.00           N\n"
        "HETATM   10  CA  HYP A   4       8.200   2.700   0.000  1.00 10.00           C\n"
        "HETATM   11  C   HYP A   4       9.700   2.600   0.000  1.00 10.00           C\n"
        "ATOM     12  N   ASN A   5      10.350   1.450   0.100  0.00 40.00           N\n"
        "ATOM     13  CA  ASN A   5      11.800   1.400   0.100  0.00 40.00           C\n"
        "ATOM     14  C   ASN A   5      12.400   2.750   0.100  0.00 40.00           C\nEND\n"
    )
    res = compute_ramachandran(st, "s_edge", "edge")
    assert res["points"] == []
    assert res["skip_reasons"] == {"terminus": 2, "unsupported_residue": 3}
    assert res["reference"]["license"] == "CC-BY-4.0"

    # D-amino acid (DAL) must be excluded as unsupported_residue, not scored on L-amino Top8000 grids.
    st_d = gemmi.read_pdb_string(
        "ATOM      1  C   ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "HETATM    2  N   DAL A   2       1.320   0.000   0.000  1.00 10.00           N\n"
        "HETATM    3  CA  DAL A   2       2.000   1.200   0.000  1.00 10.00           C\n"
        "HETATM    4  C   DAL A   2       3.500   1.100   0.000  1.00 10.00           C\n"
        "ATOM      5  N   ALA A   3       4.150   0.000   0.000  1.00 10.00           N\nEND\n"
    )
    res_d = compute_ramachandran(st_d, "s_d", "dal")
    assert res_d["points"] == []
    assert res_d["skip_reasons"] == {"terminus": 2, "unsupported_residue": 1}

    # 2. Microheterogeneity at position 2 (ASER@0.65 vs BGLY@0.35) must not cross-merge A and B or pair SER2->GLY2.
    st_micro = gemmi.read_pdb_string(
        "ATOM      1  CA  ALA A   1       0.000   1.000   0.000  1.00 10.00           C\n"
        "ATOM      2  C   ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      3  N  ASER A   2       1.320   0.000   0.000  0.65 10.00           N\n"
        "ATOM      4  CA ASER A   2       2.000   1.200   0.200  0.65 10.00           C\n"
        "ATOM      5  C  ASER A   2       3.500   1.100   0.100  0.65 10.00           C\n"
        "ATOM      6  N  BGLY A   2       1.320   0.050  -0.100  0.35 10.00           N\n"
        "ATOM      7  CA BGLY A   2       2.050   1.220  -0.300  0.35 10.00           C\n"
        "ATOM      8  C  BGLY A   2       3.520   1.120  -0.200  0.35 10.00           C\n"
        "ATOM      9  N   PRO A   3       4.150   0.000   0.000  1.00 10.00           N\n"
        "ATOM     10  CA  PRO A   3       5.600   0.000   0.000  1.00 10.00           C\n"
        "ATOM     11  C   PRO A   3       6.200   1.350   0.000  1.00 10.00           C\nEND\n"
    )
    res_micro = compute_ramachandran(st_micro, "s_micro", "micro")
    (pt_micro,) = res_micro["points"]
    assert (pt_micro["seq"], pt_micro["resn"], pt_micro["altloc"], pt_micro["type"]) == (
        2,
        "SER",
        "A",
        "Pre-Proline",
    )

    # 3. Non-Proline conformer selection must not be biased by optional prev.CA having only altloc A.
    st_unbiased = gemmi.read_pdb_string(
        "ATOM      1  CA AALA A   1       0.000   1.000   0.000  1.00 10.00           C\n"
        "ATOM      2  C   ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "ATOM      3  N   VAL A   2       1.320   0.000   0.000  1.00 10.00           N\n"
        "ATOM      4  CA AVAL A   2       1.320   0.000   1.000  0.45 10.00           C\n"
        "ATOM      5  CA BVAL A   2       1.320   1.000   0.000  0.55 10.00           C\n"
        "ATOM      6  C   VAL A   2       2.200   1.500   1.000  1.00 10.00           C\n"
        "ATOM      7  N   ALA A   3       2.500   2.500   1.200  1.00 10.00           N\nEND\n"
    )
    (pt_val,) = compute_ramachandran(st_unbiased, "s_unb", "unb")["points"]
    assert (pt_val["altloc"], pt_val["type"], pt_val["omega"]) == ("B", "Isoleucine / Valine", None)


def test_modified_polymer_sasa_and_missing_rsa():
    st = gemmi.read_pdb_string(
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 10.00           C\n"
        "HETATM    2  CA  MSE A   2       3.800   0.000   0.000  1.00 10.00           C\n"
        "HETATM    3  CA  SEP A   3       7.600   0.000   0.000  1.00 10.00           C\n"
        "ATOM      4  CA  ALA A   4      11.400   0.000   0.000  1.00 10.00           C\nEND\n"
    )
    st.setup_entities()
    profile = compute_residue_profiles(st, "s", "modified")
    _, mse, sep, _ = profile["residues"]
    assert mse["sasa"] > 0 and mse["rsa"] == pytest.approx(mse["sasa"] / 224, abs=1e-4)
    assert sep["sasa"] > 0 and sep["rsa"] is None
    assert profile["buried_count"] + profile["exposed_count"] == 3


def test_missing_surface_is_not_buried(monkeypatch):
    from backend.core import plots

    monkeypatch.setattr(plots.ShrakeRupley, "compute", lambda *args, **kwargs: None)
    profile = plots._compute_residue_profiles_uncached(_two_chain_structure(), "s", "missing")
    assert all(r["sasa"] is None and r["rsa"] is None for r in profile["residues"])
    assert profile["mean_sasa"] is None
    assert profile["buried_count"] == profile["exposed_count"] == 0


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
def test_model_name_alone_is_not_confidence_evidence(marker):
    st = gemmi.Structure()
    st.raw_remarks = ["REMARK 350 APPLY THE FOLLOWING TO CHAINS: A"]
    assert _detect_bfactor_mode(st, "chain_A.pdb", "foo_chain_A", [25]) == "bfactor"
    assert _detect_bfactor_mode(st, f"model_{marker}.cif", "", [25]) == "bfactor"
    st.raw_remarks = [f"REMARK   1 MODEL {marker}"]
    assert _detect_bfactor_mode(st, "model", "", [25]) == "bfactor"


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
    assert compute_plddt_summary(st)["mean_plddt"] is None
    assert _detect_bfactor_mode(st, "af_model", "", [90, 92]) == "bfactor"
    st.raw_remarks = ["REMARK   1 B-FACTORS CONTAIN PLDDT"]
    assert _detect_bfactor_mode(st, "", "", [105]) == "bfactor"
    summary = compute_plddt_summary(st)
    profile = compute_residue_profiles(st, "unit", "model")
    assert profile["bfactor_mode"] == "plddt"
    assert [r["bfactor"] for r in profile["residues"]] == [95, 75]
    assert [r["raw_bfactor"] for r in profile["residues"]] == pytest.approx([0.95, 0.75])
    assert summary["mean_plddt"] == profile["mean_bfactor"] == 85
    st.resolution = 1.6
    experimental = compute_residue_profiles(st, "unit", "model")
    assert experimental["bfactor_mode"] == "bfactor"
    assert experimental["mean_bfactor"] == 0.85


def test_alphafold_cif_preserves_plddt_across_session_roundtrip():
    from backend.core.editor import SESSIONS

    st = _two_chain_structure()
    for ch in st[0]:
        for res in ch:
            for atom in res:
                atom.b_iso = 92.5
    sw = gemmi.SoftwareItem()
    sw.name = "AlphaFold"
    st.meta.software = [sw]
    sess = SESSIONS.open_structure("fold_4l0p_af_model_0", st)
    try:
        assert sess["bfactor"]["kind"] == "plddt"
        assert sess["format"] == "cif"
        restored = SESSIONS.open_text("fold_4l0p_af_model_0", sess["data"], sess["format"])
        try:
            assert restored["bfactor"]["kind"] == "plddt"
        finally:
            SESSIONS.delete_session(restored["session_id"])
    finally:
        SESSIONS.delete_session(sess["session_id"])


_AFDB_TITLE = "ALPHAFOLD MONOMER V2.0 PREDICTION FOR HEMOGLOBIN SUBUNIT ALPHA (P69905)"


def _plddt_model(source: str) -> gemmi.Structure:
    """Two-chain model whose pLDDT provenance is either mmCIF software metadata or a PDB TITLE."""
    st = _two_chain_structure()
    for ch in st[0]:
        for res in ch:
            for atom in res:
                atom.b_iso = 92.5
    if source == "software":
        sw = gemmi.SoftwareItem()
        sw.name = "AlphaFold"
        st.meta.software = [sw]
    elif source == "title":
        st.info["_struct.title"] = _AFDB_TITLE
        st = gemmi.read_pdb_string(st.make_pdb_string())  # exactly what a downloaded PDB yields
    return st


def test_alphafold_db_pdb_title_is_confidence_evidence():
    st = _plddt_model("title")
    assert _detect_bfactor_mode(st, "", "", [92.5]) == "plddt"
    assert _detect_bfactor_mode(st, "", "", [105]) == "bfactor"
    assert compute_plddt_summary(st)["mean_plddt"] == 92.5
    st.resolution = 1.8  # experimental evidence always wins
    assert _detect_bfactor_mode(st, "", "", [92.5]) == "bfactor"


@pytest.mark.parametrize("title", [
    "CRYSTAL STRUCTURE SOLVED WITH AN ALPHAFOLD PREDICTION",
    "ALPHAFOLD-GUIDED DESIGN OF A BINDER",
    "COMPARISON WITH THE ALPHAFOLD MONOMER V2.0 PREDICTION FOR P69905",
    "",
])
def test_title_mentioning_alphafold_is_not_confidence_evidence(title):
    st = _plddt_model("none")
    st.info["_struct.title"] = title
    assert _detect_bfactor_mode(st, "", "", [92.5]) == "bfactor"


_PLDDT_SOURCES = [("software", "plddt"), ("title", "plddt"), ("none", "unknown")]


@pytest.mark.parametrize("source,kind", _PLDDT_SOURCES)
def test_sync_sessions_preserves_bfactor_kind(source, kind):
    from backend.core.editor import EditorSessionStore

    store = EditorSessionStore()
    opened = store.open_structure("model", _plddt_model(source))
    sid = opened["session_id"]
    assert opened["bfactor"]["kind"] == kind

    # A payload carrying coordinates replaces the live structure, as undo/redo does.
    # Two passes prove that the serialized form is stable.
    for _ in range(2):
        target = EditorSessionStore()
        target.sync_sessions([opened])
        restored = target.get_summary(sid)
        assert restored["bfactor"] == opened["bfactor"]
        assert restored["chains"] == opened["chains"]
        assert restored["counts"] == opened["counts"]
        summary = compute_plddt_summary(target._get(sid).structure)
        assert summary["available"] is (kind == "plddt")
        opened = restored

    for part in target.split_chains(sid):
        assert part["bfactor"]["kind"] == kind


@pytest.mark.parametrize("source,kind", _PLDDT_SOURCES)
def test_eumbra_file_preserves_bfactor_kind(source, kind, tmp_path: Path):
    from backend.core.editor import SESSIONS

    client = TestClient(create_app())
    opened = SESSIONS.open_structure("model", _plddt_model(source))
    sid = opened["session_id"]
    try:
        payload = {
            "schema_version": 1,
            "active_session_id": sid,
            "objects": [{"session": opened, "visible": True, "layers": []}],
        }
        path = str(tmp_path / "model.eumbra")
        assert client.post("/api/sessions/save", json={"path": path, "session": payload}).status_code == 200
        SESSIONS.clear_all()  # the file must be the only source of the metadata
        resp = client.post("/api/sessions/open", json={"path": path})
        assert resp.status_code == 200, resp.text
        restored = resp.json()["session"]["objects"][0]["session"]
        assert restored["bfactor"] == opened["bfactor"]
        assert restored["bfactor"]["kind"] == kind
        assert restored["counts"] == opened["counts"]
        plddt = client.get(f"/api/analysis/{sid}/plddt").json()
        assert plddt["available"] is (kind == "plddt")
    finally:
        SESSIONS.clear_all()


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
    assert data["grid_axes"] == [-180, *range(-179, 180, 2), 180]
    assert np.shape(data["contours"]["General"]) == (182, 182)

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
    assert prof["bfactor_mode"] == "bfactor"
    assert [b["chain"] for b in prof["chain_boundaries"]] == ["A", "B", "C", "D", "E"]
    assert prof["ss_summary"]["counts"]["H"] >= 20

    r_sess = client.get("/api/editor/sessions")
    assert r_sess.status_code == 200
    assert any(s["session_id"] == sid for s in r_sess.json()["sessions"])


@pytest.mark.parametrize("sparse", [False, True])
@pytest.mark.parametrize("distance", [7.996, 8.0, 8.004])
def test_contact_slider_uses_unrounded_distances(monkeypatch, sparse, distance):
    """A 15 Å fetch must support a subsequent inclusive 8 Å UI/CSV filter."""
    st = _two_chain_structure()
    st[0][1][0][0].pos = gemmi.Position(distance, 0, 0)
    if sparse:
        monkeypatch.setattr("backend.core.plots._DENSE_CONTACT_LIMIT", 1)
    result = compute_contact_map(st, "sid", "two", cutoff=15.0)
    assert result["sparse"] is sparse
    if sparse:
        (x, y, reported), = result["contacts"]
        assert (x, y) == (1, 0)
    else:
        reported = result["matrix"][0][1]
    assert reported == distance
    expected = int(distance <= 8.0)
    assert int(reported <= 8.0) == expected
    assert compute_contact_map(st, "sid", "two", cutoff=8.0)["contact_count"] == expected
