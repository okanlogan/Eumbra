"""Synthetic geometry, chemical exclusions and FastAPI contract tests."""

import math

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core.editor import SESSIONS
from backend.core.geometry import bond_angle, dihedral_angle
from backend.core.interactions import AtomScene, detect_interactions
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


def test_clash_12_13_optional_14_and_alternate_locations():
    carbon_chain = _structure(("C1", "LIG", 1, 0), ("C2", "LIG", 1, 1.5),
                              ("C3", "LIG", 1, 1.5, 1.5), ("C4", "LIG", 1, 0.3, 2.4))
    pair, = _detect("clashes", carbon_chain)
    assert (pair["a"]["name"], pair["b"]["name"]) == ("C1", "C4")
    assert pair["overlap"] == pytest.approx(3.4 - np.hypot(0.3, 2.4))
    assert pair["severity"] == "severe"
    assert not _detect("clashes", carbon_chain, exclude_14=True)
    alternate = _structure(("CA", "ALA", 1, 0, 0, 0, "A", "A"),
                           ("CA", "ALA", 1, 2.5, 0, 0, "A", "B"))
    assert not _detect("clashes", alternate)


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
