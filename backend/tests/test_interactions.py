"""Synthetic geometry, chemical exclusions and FastAPI contract tests."""

import math

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core.editor import SESSIONS
from backend.core.geometry import bond_angle, dihedral_angle
from backend.core.interactions import AtomScene, detect_interactions, summarize_interactions
from backend.core.session_file import decode_session_bytes, encode_session_bytes


def _structure(*atoms):
    """Each site is (name, resname, seq, x[, y, z, chain, altloc, icode])."""
    lines = []
    for serial, site in enumerate(atoms, 1):
        name, res, seq, x, *rest = site
        y, z, chain, alt, icode = rest + [0, 0, "A", " ", " "][len(rest):]
        lines.append(
            f"ATOM  {serial:5} {name:^4}{alt}{res:3} {chain}{seq:4}{icode}   "
            f"{x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{20.0:6.2f}          {name[0]:>2}"
        )
    return gemmi.read_pdb_string("\n".join(lines) + "\nEND\n")


def _detect(mode, structure, **options):
    scene = AtomScene({"one": structure})
    all_atoms = scene.selection("one", {})
    return detect_interactions(scene, mode, all_atoms, all_atoms, **options)


@pytest.mark.parametrize("degrees", [90, 120, 180])
def test_bond_angle(degrees):
    t = math.radians(degrees)
    end = (math.cos(t), math.sin(t), 0)
    assert bond_angle((1, 0, 0), (0, 0, 0), end) == pytest.approx(degrees)


@pytest.mark.parametrize("degrees", [0, -60, 60, 180])
def test_dihedral_sign(degrees):
    t = math.radians(degrees)
    pts = [(0, 1, 0), (0, 0, 0), (1, 0, 0), (1, math.cos(t), math.sin(t))]
    assert dihedral_angle(*pts) == pytest.approx(degrees)
    reference = gemmi.calculate_dihedral(*(gemmi.Position(*p) for p in pts))
    assert dihedral_angle(*pts) == pytest.approx(math.degrees(reference))


def test_degenerate_geometry():
    with pytest.raises(ValueError):
        bond_angle((0, 0, 0), (0, 0, 0), (0, 1, 0))
    with pytest.raises(ValueError):
        dihedral_angle((0, 0, 0), (1, 0, 0), (2, 0, 0), (2, 1, 0))


def test_hbond_heavy_explicit_h_and_interchain():
    n, o = ("N", "GLY", 1, 0), ("O", "GLY", 2, 3.5)
    assert _detect("hbonds", _structure(o, n))[0]["angle"] is None
    assert not _detect("hbonds", _structure(n, o), inter_chain=True)
    assert not _detect("hbonds", _structure(n, o), cutoff=3.49)
    assert not _detect("hbonds", _structure(n, ("H", "GLY", 1, 0, 1), o))
    explicit = _structure(n, ("H", "GLY", 1, 1), (*o, 0, 0, "B"))
    pair, = _detect("hbonds", explicit, inter_chain=True)
    assert pair["a"]["name"] == "N" and pair["b"]["name"] == "O"
    assert pair["angle"] == pytest.approx(180)
    assert pair["distance"] == pytest.approx(3.5)


def test_proline_donor_depends_on_chain_position_and_explicit_h():
    pro = ("N", "PRO", 17, 0)
    oxygen = ("O", "GLY", 1, 3, 0, 0, "B")
    previous = ("C", "ALA", 16, -1.3)
    assert not _detect("hbonds", _structure(previous, pro, oxygen))
    # Numbering need not start at 1, and a leading water is not a peptide residue.
    terminal = _structure(("O", "HOH", 1, -10), pro, oxygen)
    pair, = _detect("hbonds", terminal)
    assert pair["a"]["resname"] == "PRO" and pair["angle"] is None
    explicit = _structure(previous, pro, ("H", "PRO", 17, 1), oxygen)
    pair, = _detect("hbonds", explicit)
    assert pair["angle"] == pytest.approx(180)


def test_clash_12_13_default_14_and_alternate_locations():
    carbon_chain = _structure(("C1", "LIG", 1, 0), ("C2", "LIG", 1, 1.5),
                              ("C3", "LIG", 1, 1.5, 1.5), ("C4", "LIG", 1, 0.3, 2.4))
    assert not _detect("clashes", carbon_chain)
    pair, = _detect("clashes", carbon_chain, exclude_14=False)
    assert (pair["a"]["name"], pair["b"]["name"]) == ("C1", "C4")
    assert pair["overlap"] == pytest.approx(3.4 - np.hypot(0.3, 2.4))
    assert pair["severity"] == "severe"
    assert not _detect("clashes", carbon_chain, exclude_14=True)
    alternate = _structure(("CA", "ALA", 1, 0, 0, 0, "A", "A"),
                           ("CA", "ALA", 1, 2.5, 0, 0, "A", "B"))
    assert not _detect("clashes", alternate)


def test_hbond_excludes_12_13_14_by_default(api):
    # Intra-residue backbone N-CA-C-O is 1-4 bonded and within 3.5 A. Its O=C...N angle is acute, so the
    # acceptor criterion has to be off as well to see the effect of the bond exclusion alone.
    backbone_atoms = [("N", "ALA", 1, 0, 0, 0), ("CA", "ALA", 1, 1.46, 0, 0),
                      ("C", "ALA", 1, 1.46, 1.52, 0), ("O", "ALA", 1, 0.55, 2.35, 0)]
    backbone = _structure(*backbone_atoms)
    assert not _detect("hbonds", backbone, acceptor_angle=0)
    assert not _detect("hbonds", backbone, exclude_14=False)
    pair, = _detect("hbonds", backbone, exclude_14=False, acceptor_angle=0)
    assert (pair["a"]["name"], pair["b"]["name"]) == ("N", "O")
    # 1-2 and 1-3 remain excluded even when exclude_14=False.
    bonded_12 = _structure(("N", "LIG", 1, 0, 0, 0), ("O", "LIG", 1, 1.4, 0, 0))
    assert not _detect("hbonds", bonded_12, exclude_14=False)
    bonded_13 = _structure(("N", "LIG", 1, 0, 0, 0), ("C", "LIG", 1, 1.4, 0, 0), ("O", "LIG", 1, 1.4, 1.4, 0))
    assert not _detect("hbonds", bonded_13, exclude_14=False)
    # FastAPI endpoints default exclude_14=True for both hbonds and clashes.
    client, register = api
    sid = register(*backbone_atoms)
    assert client.post(f"/api/analysis/{sid}/hbonds", json={"acceptor_angle": 0}).json()["pairs"] == []
    assert len(client.post(f"/api/analysis/{sid}/hbonds",
                           json={"exclude_14": False, "acceptor_angle": 0}).json()["pairs"]) == 1
    sid = register(("N", "ALA", 1, 0, 0, 0), ("CA", "ALA", 1, 1.46, 0, 0),
                   ("C", "ALA", 1, 1.46, 1.52, 0), ("O", "ALA", 1, 0.25, 2.0, 0))
    assert client.post(f"/api/analysis/{sid}/clashes", json={}).json()["pairs"] == []
    assert len(client.post(f"/api/analysis/{sid}/clashes", json={"exclude_14": False}).json()["pairs"]) == 1


def test_clash_polymer_links_disulfides_and_explicit_conect():
    peptide = _structure(("CA", "ALA", 1, 0), ("C", "ALA", 1, 1.5), ("N", "GLY", 2, 2.8))
    assert not _detect("clashes", peptide)
    disulfide = _structure(("SG", "CYS", 5, 0), ("SG", "CYS", 100, 2.05, 0, 0, "B"))
    assert not _detect("clashes", disulfide)
    unrelated = _structure(("C", "LIG", 1, 0), ("C", "LIG", 2, 1.5))
    assert _detect("clashes", unrelated)
    unrelated.add_conect(1, 2, 1)
    assert not _detect("clashes", unrelated)


@pytest.mark.parametrize("x, expected", [(3.01, None), (3.0, "moderate"), (2.8, "severe")])
def test_clash_thresholds(x, expected):
    pairs = _detect("clashes", _structure(("CA", "GLY", 1, 0), ("CA", "GLY", 2, x)))
    assert (pairs[0]["severity"] if pairs else None) == expected


@pytest.mark.parametrize("acid", [("OD1", "ASP"), ("OE2", "GLU"), ("OXT", "VAL")])
@pytest.mark.parametrize("base", [("NZ", "LYS"), ("NH1", "ARG"), ("NE", "ARG")])
def test_salt_bridges_cutoff_and_roles(acid, base):
    st = _structure((*base, 1, 0), (*acid, 2, 4.0), (*acid, 3, 4.001))
    pair, = _detect("saltbridges", st)
    assert pair["a"]["name"] == acid[0] and pair["b"]["name"] == base[0]
    assert pair["distance"] == 4


def test_salt_bridge_histidine_opt_in():
    st = _structure(("ND1", "HIS", 1, 0), ("OD2", "ASP", 2, 3))
    assert not _detect("saltbridges", st)
    assert _detect("saltbridges", st, include_his=True)


def _atom_names(pairs):
    return sorted((p["a"]["name"], p["b"]["name"]) for p in pairs)


@pytest.mark.parametrize("resname", ["GLY", "ACT"])
def test_salt_bridge_measures_from_the_nearer_terminal_carboxylate_oxygens(resname):
    # The nearer oxygen is O. OXT alone would report 3.72 A, or miss the contact entirely.
    st = _structure(("O", resname, 1, 0), ("OXT", resname, 1, 0, 2.2), ("NZ", "LYS", 2, 3))
    pairs = _detect("saltbridges", st)
    assert _atom_names(pairs) == [("O", "NZ")]
    assert pairs[0]["distance"] == 3 and pairs[0]["atom_contacts"] == 2
    assert summarize_interactions("saltbridges", pairs)["residue_pairs"] == 1


def test_backbone_carbonyl_without_oxt_is_not_acidic():
    assert not _detect("saltbridges", _structure(("O", "GLY", 1, 0), ("NZ", "LYS", 2, 3)))
    # OXT in another residue, even one with the same number in another chain, does not count.
    st = _structure(("O", "GLY", 1, 0), ("OXT", "GLY", 1, 50, 0, 0, "B"), ("NZ", "LYS", 2, 3))
    assert not _detect("saltbridges", st)


def test_salt_bridge_needs_two_residues():
    # A C-terminal ARG/LYS side chain near its own carboxylate is not a bridge.
    own = _structure(("O", "ARG", 5, 0), ("OXT", "ARG", 5, 0, 2.2), ("NH1", "ARG", 5, 3))
    assert not _detect("saltbridges", own)


@pytest.mark.parametrize("resname,name,expected", [
    ("HIS", "ND1", True), ("HIS", "NE2", True), ("HIP", "NE2", True), ("HSP", "ND1", True),
    ("HID", "NE2", False), ("HIE", "ND1", False), ("HSD", "NE2", False), ("HSE", "ND1", False),
    ("HIS", "N", False),
])
def test_salt_bridge_histidine_names(resname, name, expected):
    st = _structure((name, resname, 1, 0), ("OD2", "ASP", 2, 3))
    # Only a name that states the charged form is listed without include_his.
    assert bool(_detect("saltbridges", st)) is (resname in ("HIP", "HSP"))
    pairs = _detect("saltbridges", st, include_his=True)
    assert bool(pairs) is expected
    assert summarize_interactions("saltbridges", pairs)["his_pairs"] == int(expected)


def test_phosphohistidine_is_not_a_basic_residue():
    # The PDB component HIP is phosphohistidine, not the Amber name for protonated HIS.
    st = _structure(("NE2", "HIP", 1, 0), ("P", "HIP", 1, -3), ("OD2", "ASP", 2, 3))
    assert not _detect("saltbridges", st, include_his=True)


def test_salt_bridge_summary_counts_unique_residue_pairs():
    bidentate = [("OD1", "ASP", 1, 0), ("OD2", "ASP", 1, 0, 2.2),
                 ("NH1", "ARG", 2, 2.9), ("NH2", "ARG", 2, 2.9, 2.3)]
    pairs = _detect("saltbridges", _structure(*bidentate))
    summary = summarize_interactions("saltbridges", pairs)
    assert (summary["count"], summary["atom_contacts"], summary["residue_pairs"]) == (1, 4, 1)
    # Same residue number in another chain or with an insertion code is another residue.
    # LYS B2 reaches OD1 (3.0 A) and OD2 (3.72 A); LYS A2A reaches OD1 only.
    extra = _structure(*bidentate, ("NZ", "LYS", 2, -3, 0, 0, "B"), ("NZ", "LYS", 2, 0, -3, 0, "A", " ", "A"))
    summary = summarize_interactions("saltbridges", _detect("saltbridges", extra))
    assert (summary["count"], summary["atom_contacts"], summary["residue_pairs"]) == (3, 7, 3)
    assert (summary["acidic_residues"], summary["basic_residues"]) == (1, 3)
    assert summarize_interactions("saltbridges", [])["residue_pairs"] == 0


def test_interaction_api_summary_output(api):
    client, register = api
    # Salt bridges: one intra-chain (ASP1-LYS2 @ 3.0 A), one inter-chain HIS (ASP1-HIS1/B @ 3.5 A).
    sid = register(
        ("OD1", "ASP", 1, 0, 0, 0, "A"),
        ("NZ", "LYS", 2, 3.0, 0, 0, "A"),
        ("NE2", "HIS", 1, 0, 3.5, 0, "B"),
        ("CA", "GLY", 10, 20.0, 0, 0, "A"),
        ("CA", "GLY", 11, 22.7, 0, 0, "A"),  # overlap 0.7 -> severe
        ("CA", "GLY", 12, 20.0, 3.0, 0, "B"),  # overlap 0.4 -> moderate, inter-chain
    )
    sb = client.post(f"/api/analysis/{sid}/saltbridges", json={"include_his": True}).json()["summary"]
    assert sb["count"] == 2 and sb["residue_pairs"] == 2
    assert sb["inter_chain"] == 1 and sb["intra_chain"] == 1
    assert sb["his_pairs"] == 1
    assert sb["acidic_residues"] == 1 and sb["basic_residues"] == 2
    assert sb["min_distance"] == 3.0 and sb["mean_distance"] == 3.25

    sb_empty = client.post(f"/api/analysis/{sid}/saltbridges", json={"inter_chain": True}).json()["summary"]
    assert sb_empty["count"] == 0 and sb_empty["min_distance"] is None and sb_empty["mean_distance"] is None

    cl = client.post(f"/api/analysis/{sid}/clashes", json={}).json()["summary"]
    assert cl["severe"] == 1 and cl["moderate"] == 1 and cl["inter_chain"] == 1
    assert cl["max_overlap"] == pytest.approx(0.7)

    hb = client.post(f"/api/analysis/{sid}/hbonds", json={}).json()["summary"]
    assert hb["count"] == 2 and hb["with_angle"] == 0 and hb["heavy_only"] == 2


def test_large_cutoff_scoped_and_overlapping_selections():
    st = _structure(("OD1", "ASP", 1, 0), ("NZ", "LYS", 2, 50), ("NZ", "LYS", 3, 100))
    scene = AtomScene({"one": st})
    left = np.array([True, True, False])
    right = np.array([True, True, False])
    pair, = detect_interactions(scene, "saltbridges", left, right, cutoff=1e300)
    assert pair["distance"] == 50


@pytest.fixture
def api():
    client = TestClient(create_app())
    ids = []

    def register(*atoms):
        sid = SESSIONS.open_structure("synthetic", _structure(*atoms))["session_id"]
        ids.append(sid)
        return sid

    try:
        yield client, register
    finally:
        for sid in ids:
            SESSIONS.delete_session(sid)
        client.close()


def _ref(name, seq=1, **fields):
    return dict(chain="A", seq=seq, name=name, **fields)


def test_geometry_api_exact_atom_identity_and_multiobject(api):
    client, register = api
    sid = register(("CA", "ALA", 1, 0, 1, 0, "A", "A", "I"),
                   ("CA", "ALA", 1, 0, 2, 0, "A", "B", "I"),
                   ("N", "ALA", 1, 0), ("C", "ALA", 1, 1))
    other = register(("O", "GLY", 1, 1, 0, -1))
    url = f"/api/analysis/{sid}"
    refs = [_ref("CA", icode="I"), _ref("N"), _ref("C")]
    result = client.post(f"{url}/angle", json={"atoms": refs})
    assert result.status_code == 400 and "ambiguous" in result.json()["detail"]
    refs[0]["altloc"] = "A"
    result = client.post(f"{url}/angle", json={"atoms": refs})
    assert result.status_code == 200 and result.json()["value"] == pytest.approx(90)
    assert result.json()["points"][0]["y"] == 1
    for ref in [_ref("CA", xyz=[0, 1.003, 0]), _ref("CA", icode="", xyz=[0, 1, 0]),
                _ref("CA", altloc="B", xyz=[0, 1, 0]), _ref("CA", xyz=[0, 1, 0, 0])]:
        invalid = client.post(f"{url}/angle", json={"atoms": [ref, *refs[1:]]})
        assert invalid.status_code == 400
    refs[0] = _ref("CA", xyz=[0, 1.001, 0])
    refs.append(_ref("O", sid=other))
    result = client.post(f"{url}/dihedral", json={"atoms": refs})
    assert result.status_code == 200 and result.json()["value"] == pytest.approx(-90)
    assert result.json()["points"][0]["y"] == 1
    assert client.post(f"{url}/angle", json={"atoms": refs}).status_code == 400


def test_selection_scope_cross_object_and_hidden_hydrogens(api):
    client, register = api
    sid = register(("NZ", "LYS", 1, 0), ("H", "LYS", 1, 1), ("OD2", "ASP", 2, -3))
    other = register(("OE1", "GLU", 1, 3))
    url = f"/api/analysis/{sid}"
    sel1 = {"atoms": [_ref("NZ")]}
    assert client.post(f"{url}/saltbridges", json={"sel1": sel1}).json()["pairs"] == []
    assert client.post(f"{url}/saltbridges", json={}).json()["pairs"][0]["distance"] == 3
    selections = {"sel1": sel1, "sel2": {"sid": other}}
    pair, = client.post(f"{url}/hbonds", json=selections).json()["pairs"]
    assert pair["a"]["sid"] == sid and pair["b"]["sid"] == other
    assert pair["angle"] == pytest.approx(180)
    selections["sel2"] = {"atoms": [_ref("OD2", 2)]}
    assert not client.post(f"{url}/hbonds", json=selections).json()["pairs"]
    both = {"atoms": [_ref("OD2", 2), _ref("NZ"), _ref("NZ")]}
    result = client.post(f"{url}/saltbridges", json={"sel1": both, "sel2": both})
    assert len(result.json()["pairs"]) == 1


def test_api_invalid_requests_are_clean_400(api):
    client, register = api
    sid = register(("C1", "LIG", 1, 0), ("C2", "LIG", 1, 2))
    url = f"/api/analysis/{sid}"
    for route, body in (
        ("clashes", {"overlap": -1}), ("clashes", {"sel1": {"atoms": []}}),
        ("hbonds", {"cutoff": 0}), ("hbonds", {"angle": 181}),
        ("saltbridges", {"sel1": {"atoms": [_ref("missing")]}}),
        ("angle", {"atoms": [_ref("C1"), _ref("C1"), _ref("C2")]}),
        ("dihedral", {"atoms": []}),
    ):
        response = client.post(f"{url}/{route}", json=body)
        assert response.status_code == 400 and isinstance(response.json()["detail"], str)
    for value in ("NaN", "Infinity", '"NaN"'):
        response = client.post(f"{url}/hbonds", content='{"cutoff":' + value + '}',
                               headers={"Content-Type": "application/json"})
        assert response.status_code == 400 and isinstance(response.json()["detail"], str)
    response = client.post(f"{url}/clashes", headers={"Content-Type": "application/json"},
                           content='{"sel1":{"atoms":[{"chain":"A","seq":1,"name":"C1","xyz":[NaN,0,0]}]}}')
    assert response.status_code == 400
    assert client.post("/api/analysis/missing/clashes", json={}).status_code == 404


def test_measurement_round_trip_and_malformed_entries():
    a, b, c, d = [dict(x=i, y=0, z=0, label=str(i)) for i in range(4)]
    old = dict(a=a, b=b, distance=1)
    new = dict(kind="dihedral", a=a, b=b, c=c, d=d, distance=0, value=-60,
               visible=False, objectIds=["one", "two"])
    payload = {"objects": [], "measurements": [old, new, {**new, "value": float("nan")}]}
    assert decode_session_bytes(encode_session_bytes(payload))["measurements"] == [old, new]


def test_mass_properties_com_rg_inertia_fallback_and_filters(api):
    from backend.core.geometry import mass_properties

    # Two equal-mass atoms along x at +/- 2 A: CoM=0, Rg=2, I=[0, 2*4*2=16, 16] (wait: 2 * 12 * 4 = 96).
    res = mass_properties(np.array([[-2.0, 0.0, 0.0], [2.0, 0.0, 0.0]]), np.array([12.0, 12.0]))
    assert res["mass_weighted"] is True
    assert res["center_of_mass"] == [0.0, 0.0, 0.0]
    assert res["rg"] == pytest.approx(2.0)
    assert res["principal_moments"] == pytest.approx([0.0, 96.0, 96.0])
    assert np.linalg.det(np.asarray(res["principal_axes"]).T) == pytest.approx(1.0)

    # Mass weighting shifts CoM toward heavier atom; unknown mass triggers geometric fallback.
    weighted = mass_properties(np.array([[0.0, 0.0, 0.0], [4.0, 0.0, 0.0]]), np.array([1.0, 3.0]))
    assert weighted["center_of_mass"][0] == pytest.approx(3.0)
    fallback = mass_properties(np.array([[0.0, 0.0, 0.0], [4.0, 0.0, 0.0]]), np.array([12.0, 0.0]))
    assert fallback["mass_weighted"] is False and fallback["unknown_mass_count"] == 1
    assert fallback["total_mass"] is None and fallback["center_of_mass"][0] == pytest.approx(2.0)

    # API endpoint: solvent and hetero excluded by default, opt-in via flags.
    client, _ = api
    pdb_text = "\n".join([
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  ",
        "HETATM    2  O   LIG A   2       6.000   0.000   0.000  1.00 20.00           O  ",
        "HETATM    3  O   HOH A   3      12.000   0.000   0.000  1.00 20.00           O  ",
        "END",
    ]) + "\n"
    st = gemmi.read_pdb_string(pdb_text)
    sid = SESSIONS.open_structure("com_test", st)["session_id"]
    try:
        r_def = client.post(f"/api/analysis/{sid}/inertia", json={})
        assert r_def.status_code == 200
        d = r_def.json()
        assert d["atom_count"] == 1 and d["excluded_solvent"] == 1 and d["excluded_hetero"] == 1
        assert d["center_of_mass"] == [0.0, 0.0, 0.0]

        r_all = client.post(f"/api/analysis/{sid}/inertia", json={"include_solvent": True, "include_hetero": True})
        assert r_all.status_code == 200 and r_all.json()["atom_count"] == 3
    finally:
        SESSIONS.delete_session(sid)

    # Non-editable PQR session cleanly returns HTTP 400 (not 500).
    pqr_sid = SESSIONS.open_text("sample", "ATOM 1 N ALA A 1 0 0 0 -0.3 1.5\n", "pqr")["session_id"]
    try:
        r_pqr = client.post(f"/api/analysis/{pqr_sid}/inertia", json={})
        assert r_pqr.status_code == 400
    finally:
        SESSIONS.delete_session(pqr_sid)


def _mass(api, *atoms, **options):
    """Each atom is (record, name, altloc, resname, seq, x, occupancy, element)."""
    lines = [
        f"{rec:<6}{i:5} {name:^4}{alt}{res:>3} A{seq:4}    {x:8.3f}{0:8.3f}{0:8.3f}{occ:6.2f}{20:6.2f}          {el:>2}"
        for i, (rec, name, alt, res, seq, x, occ, el) in enumerate(atoms, 1)
    ]
    st = gemmi.read_pdb_string("\n".join(lines) + "\nEND\n")
    sid = SESSIONS.open_structure("mass", st)["session_id"]
    try:
        response = api[0].post(f"/api/analysis/{sid}/inertia", json=options)
        assert response.status_code == 200, response.text
        return response.json()
    finally:
        SESSIONS.delete_session(sid)


@pytest.mark.parametrize("modified", ["MSE", "SEP", "TPO"])
def test_mass_keeps_modified_polymer_residues_but_not_ligands(api, modified):
    d = _mass(
        api,
        ("ATOM", "CA", " ", "ALA", 1, 0, 1, "C"),
        ("HETATM", "CA", " ", modified, 2, 4, 1, "C"),
        ("ATOM", "CA", " ", "GLY", 3, 8, 1, "C"),
        ("HETATM", "C1", " ", "LIG", 50, 40, 1, "C"),
    )
    assert (d["atom_count"], d["excluded_hetero"]) == (3, 1)
    assert d["center_of_mass"][0] == pytest.approx(4.0)


def test_mass_uses_one_conformer_per_residue(api):
    d = _mass(
        api,
        ("ATOM", "CA", " ", "SER", 1, 0, 1, "C"),
        ("ATOM", "CB", "A", "SER", 1, 10, .3, "C"),
        ("ATOM", "CB", "B", "SER", 1, 20, .7, "C"),
        ("ATOM", "OG", "A", "SER", 1, 30, .3, "O"),  # only modelled in the minor conformer
    )
    assert d["atom_count"] == 3
    assert d["centroid"][0] == pytest.approx(50 / 3, abs=1e-3)


@pytest.mark.parametrize("ser_occ, count, centroid", [(.4, 3, 11), (.6, 2, .5), (.5, 2, .5)])
def test_mass_never_mixes_residue_variants_at_one_site(api, ser_occ, count, centroid):
    thr = 1 - ser_occ
    d = _mass(
        api,
        ("ATOM", "CA", "A", "SER", 1, 0, ser_occ, "C"),
        ("ATOM", "OG", "A", "SER", 1, 1, ser_occ, "O"),
        ("ATOM", "CA", "B", "THR", 1, 10, thr, "C"),
        ("ATOM", "OG1", "B", "THR", 1, 11, thr, "O"),
        ("ATOM", "CG2", "B", "THR", 1, 12, thr, "C"),
    )
    assert d["atom_count"] == count
    assert d["centroid"][0] == pytest.approx(centroid)
