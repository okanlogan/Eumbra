"""Steric clashes: radii, exclusions, edge cases, Reduce/Probe integration and its failures."""

import math

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core import clashes as clash_module
from backend.core.editor import SESSIONS
from backend.core.interactions import AtomScene, covalent_graph, detect_clashes, detect_interactions
from backend.core.clashes import atom_radii, bonded, find_clashes
from backend.engines import molprobity as mp


def _model(*residues, models=1):
    """Residues are (chain, seq, name, atoms[, icode]); atoms are (name, x, y, z[, altloc[, occupancy[, element]]])."""
    st = gemmi.Structure()
    model = gemmi.Model("1")
    for chain_name, seq, resname, atoms, *icode in residues:
        if not len(model) or model[-1].name != chain_name:
            model.add_chain(gemmi.Chain(chain_name))
        res = gemmi.Residue()
        res.name, res.seqid = resname, gemmi.SeqId(seq, icode[0] if icode else " ")
        for name, x, y, z, *rest in atoms:
            atom = gemmi.Atom()
            atom.name, atom.pos, atom.occ, atom.b_iso = name, gemmi.Position(x, y, z), 1.0, 20.0
            atom.element = gemmi.Element(rest[2] if len(rest) > 2 else name.lstrip("123")[0])
            if rest and rest[0]:
                atom.altloc = rest[0]
            if len(rest) > 1 and rest[1] is not None:
                atom.occ = rest[1]
            res.add_atom(atom)
        model[-1].add_residue(res)
    st.add_model(model)
    return st


def _clashes(st, method=None, **options):
    scene = AtomScene({"s": st if isinstance(st, gemmi.Structure) else _model(*st)})
    everything = np.ones(len(scene.sites), dtype=bool)
    if method:
        return find_clashes(scene, covalent_graph(scene), everything, everything, method=method, **options)
    return detect_clashes(scene, everything, everything, **options)


def _pair(name_a, name_b, distance, res_a="LEU", res_b="LEU", **kw):
    """Two atoms of residues far apart in sequence."""
    a = ("A", 1, res_a, [(name_a, 0, 0, 0, *kw.get("a", ()))])
    b = ("A", 50, res_b, [(name_b, distance, 0, 0, *kw.get("b", ()))])
    return [a, b]


# -- Radii and overlap ------------------------------------------------------------------------------------


@pytest.mark.parametrize("name,res,element,radius", [
    ("CA", "LEU", "C", 1.70), ("C", "LEU", "C", 1.65), ("CG", "ASP", "C", 1.65), ("CD", "GLN", "C", 1.65), ("CG", "PHE", "C", 1.75),
    ("CD2", "HIS", "C", 1.75), ("N", "LEU", "N", 1.55), ("O", "LEU", "O", 1.40), ("SG", "CYS", "S", 1.80), ("SE", "MSE", "Se", 1.90),
    ("P", "A", "P", 1.80), ("C2", "DA", "C", 1.75), ("ZN", "ZN", "Zn", 0.71), ("FE", "HEM", "Fe", 0.74), ("CL", "CL", "Cl", 1.77),
])
def test_radii_depend_on_element_and_surroundings(name, res, element, radius):
    scene = AtomScene({"s": _model(("A", 1, res, [(name, 0, 0, 0, "", None, element)]))})
    assert atom_radii(scene)[0] == radius


@pytest.mark.parametrize("res,heavy,name,element,electron,nuclear", [
    ("LEU", ("CD1", "C"), "HD11", "H", 1.22, 1.17), ("SER", ("OG", "O"), "HG", "H", 1.05, 1.00),
    ("PHE", ("CZ", "C"), "HZ", "H", 1.05, 1.00), ("LEU", ("N", "N"), "D", "D", 1.05, 1.00), ("PHE", ("CZ", "C"), "DZ", "D", 1.05, 1.00),
])
def test_hydrogen_and_deuterium_radii(res, heavy, name, element, electron, nuclear):
    st = _model(("A", 1, res, [(heavy[0], 0, 0, 0, "", None, heavy[1]), (name, 1.0, 0, 0, "", None, element)]))
    scene = AtomScene({"s": st})
    graph = covalent_graph(scene)
    assert atom_radii(scene, graph)[1] == electron and atom_radii(scene, graph, nuclear=True)[1] == nuclear


def test_overlap_is_radii_minus_distance_without_rounding():
    rows, _ = _clashes(_pair("CB", "CB", 2.7654321))
    assert rows[0]["overlap"] == pytest.approx(3.4 - 2.7654321, abs=1e-12) and rows[0]["distance"] == pytest.approx(2.7654321, abs=1e-12)


@pytest.mark.parametrize("distance,listed", [(3.0 - 1e-6, True), (3.0, True), (3.0 + 1e-6, False)])
def test_limit_is_inclusive(distance, listed):
    assert bool(_clashes(_pair("CB", "CB", distance))[0]) is listed


def test_unknown_elements_are_reported_not_judged():
    rows, info = _clashes(_pair("X1", "CB", 1.0, "UNX", a=("", None, "X")))
    assert not rows and info["unknown_radius"] == 1 and info["unknown_elements"] == ["X"] and info["atoms_checked"] == 1


# -- Bonds -------------------------------------------------------------------------------------------------


def test_bond_path_length():
    graph = [{1}, {0, 2}, {1, 3}, {2, 4}, {3, 5}, {4}, set()]
    assert [next((n for n in range(1, 5) if bonded(graph, 0, k, n)), None) for k in range(1, 7)] == [1, 2, 3, 4, None, None]


def test_four_bonds_are_excluded_only_with_a_hydrogen():
    # C1-C2-C3-C4-X with X folded back near C1.
    chain = [("C1", 0, 0, 0), ("C2", 1.5, 0, 0), ("C3", 1.9, 1.45, 0), ("C4", 1.2, 2.3, 1.1)]
    heavy = [("A", 1, "LIG", [*chain, ("C5", -0.2, 1.8, 1.5)])]
    scene = AtomScene({"s": _model(*heavy)})
    graph = covalent_graph(scene)
    assert bonded(graph, 0, 4, 4) and not bonded(graph, 0, 4, 3)
    assert [r["b"]["name"] for r in _clashes(heavy)[0]] == ["C5"]
    hydrogen = [("A", 1, "LIG", [*chain, ("H5", 0.25, 1.9, 1.2)])]
    assert not [r for r in _clashes(hydrogen, "all_atom")[0] if {"C1", "H5"} == {r["a"]["name"], r["b"]["name"]}]


def test_proline_ring_and_disulfide_are_bonded():
    pro = ("A", 2, "PRO", [("N", 0, 0, 0), ("CA", 1.46, 0, 0), ("CB", 1.95, 1.45, 0), ("CG", 0.75, 2.3, 0.3), ("CD", -0.4, 1.4, 0.1)])
    previous = ("A", 1, "ALA", [("CA", -1.6, -1.9, 0), ("C", -0.7, -1.15, 0), ("O", 0.1, -2.1, 0.1)])
    assert not _clashes([previous, pro])[0]
    disulfide = [("A", 5, "CYS", [("CB", -1.0, 1.5, 0), ("SG", 0, 0, 0)]), ("B", 9, "CYS", [("SG", 2.05, 0, 0), ("CB", 3.0, 1.5, 0.3)])]
    assert not _clashes(disulfide)[0]


def test_metal_coordination_is_not_a_clash():
    histidine = ("A", 87, "HIS", [("NE2", 0, 0, 2.05), ("CE1", 0.9, 0.6, 2.9), ("CD2", -1.0, -0.6, 2.8)])
    heme = ("A", 142, "HEM", [("FE", 0, 0, 0, "", None, "Fe"), ("NA", 2.0, 0, 0.1), ("NB", 0, 2.0, 0.1)])
    water = ("A", 200, "HOH", [("O", 0, 0, -1.8)])
    assert not _clashes([histidine, heme, water])[0]
    # The same positions without the iron are clashes.
    assert _clashes([("A", 87, "HIS", [("CE1", 0, 0, 2.05)]), ("A", 200, "HOH", [("O", 0, 0, -0.5)])])[0]


def test_unrecorded_bond_is_listed_with_a_note():
    rows, _ = _clashes(_pair("CB", "CB", 1.55))
    assert rows[0]["assumptions"] == ["bond_distance"]


# -- Hydrogen bonds, water, occupancy ---------------------------------------------------------------------


@pytest.mark.parametrize("distance,listed", [(2.5, False), (2.41, False), (2.35, True)])
def test_short_hydrogen_bond_between_heavy_atoms(distance, listed):
    rows, info = _clashes(_pair("N", "O", distance))
    assert bool(rows) is listed and info["hbond_contacts"] == int(not listed)
    # Two acceptors, or donor and carbon, get no such allowance.
    assert _clashes(_pair("O", "O", 2.4 - 1e-6))[0] and _clashes(_pair("CB", "O", 2.5))[0]


def test_explicit_hydrogen_bond_allowance():
    def bond(gap):
        return [("A", 1, "SER", [("OG", 0, 0, 0), ("HG", 0.96, 0, 0)]), ("A", 50, "GLY", [("O", 0.96 + gap, 0, 0)])]

    # H 1.05 + O 1.40 = 2.45: overlap 0.6 is a hydrogen bond, what exceeds 0.6 counts.
    assert not _clashes(bond(1.86), "all_atom")[0]
    assert not [r for r in _clashes(bond(1.50), "all_atom")[0] if "HG" in (r["a"]["name"], r["b"]["name"])]
    row, = [r for r in _clashes(bond(1.40), "all_atom")[0] if "HG" in (r["a"]["name"], r["b"]["name"])]
    assert row["overlap"] == pytest.approx(2.45 - 1.40 - 0.6)


def test_water():
    waters = [("W", 1, "HOH", [("O", 0, 0, 0)]), ("W", 2, "HOH", [("O", 2.0, 0, 0)])]
    assert not _clashes(waters)[0]  # as in Probe
    assert _clashes([("A", 1, "LEU", [("CD1", 0, 0, 0)]), ("W", 1, "HOH", [("O", 2.5, 0, 0)])])[0]


def test_alternate_locations_and_occupancy():
    assert not _clashes(_pair("CB", "CB", 2.0, a=("A", 0.5), b=("B", 0.5)))[0]
    assert _clashes(_pair("CB", "CB", 2.0, a=("A", 0.5), b=("A", 0.5)))[0]
    row, = _clashes(_pair("CB", "CB", 2.0, a=("A", 0.5)))[0]
    assert row["assumptions"] == []
    row, = _clashes(_pair("CB", "CB", 2.0, a=("", 0.5), b=("", 0.5)))[0]
    assert row["assumptions"] == ["partial_occupancy"]
    rows, info = _clashes(_pair("CB", "CB", 2.0, a=("", 0.0)))
    assert not rows and info["zero_occupancy"] == 1


def test_two_residue_types_at_one_position():
    # As in PDB 1EN2: SER/THR share a number, and both are bonded to the next residue.
    def variant(name, alt):
        return "A", 5, name, [("CA", 0, 0, 0, alt, 0.5), ("C", 1.5, 0, 0, alt, 0.5), ("O", 2.0, 1.1, 0, alt, 0.5)]

    after = "A", 6, "GLY", [("N", 2.2, -1.1, 0), ("CA", 3.6, -1.2, 0)]
    assert not _clashes([variant("SER", "A"), variant("THR", "B"), after])[0]


def test_crossed_altloc_letters_are_not_a_bond():
    # As in PDB 1EN2, residues 79 and 80: C and N of the same altloc are 0.84 A apart.
    before = "A", 79, "GLY", [("CA", -1.4, 0.4, 0, "B", 0.4), ("C", 0, 0, 0, "B", 0.4)]
    gly = "A", 80, "GLY", [("N", 1.33, 0, 0, "A", 0.4)]
    ser = "A", 80, "SER", [("N", 0.84, 0, 0, "B", 0.6), ("CA", 1.9, 1.0, 0, "B", 0.6)]
    assert _clashes([before, gly, ser])[0]


def test_shared_atom_of_two_residue_types():
    # As in PDB 1EJG, residue 22: N has no altloc, is written with PRO only, and belongs to SER too.
    before = "A", 21, "THR", [("CA", -2.4, 0.3, 0), ("C", -1.2, -0.5, 0), ("O", -1.2, -1.7, 0)]
    pro = "A", 22, "PRO", [("N", 0, 0, 0), ("CA", 1.46, 0, 0, "A", 0.6)]
    ser = "A", 22, "SER", [("CA", 1.40, 0.1, 0, "B", 0.4), ("CB", 1.9, 1.5, 0, "B", 0.4)]
    assert not _clashes([before, pro, ser])[0]


@pytest.mark.skipif(mp.PROBE_ENGINE.find_executable()[0] is None or mp.REDUCE_ENGINE.find_executable()[0] is None,
                    reason="Probe and Reduce are not installed")
def test_probe_labels_of_two_residue_types():
    # Probe calls both types GLY. The row has to name the residue the atom belongs to.
    gly = "A", 14, "GLY", [("N", 0, 0, 0, "A", 0.5), ("CA", 1.46, 0, 0, "A", 0.5)]
    ala = "A", 14, "ALA", [("N", 0, 0, 0, "B", 0.5), ("CA", 1.46, 0, 0, "B", 0.5), ("CB", 2.0, 1.4, 0, "B", 0.5)]
    rows, info = _run_all_atom([gly, ala, ("A", 50, "LEU", [("CD1", 2.7, 3.6, 0)])])
    assert info["engine"] == "probe"
    assert any({"ALA", "LEU"} == {r["a"]["resname"], r["b"]["resname"]} for r in rows)


# -- Duplicates, coincident atoms, insertion codes, models ------------------------------------------------


def test_duplicates_and_coincident_atoms():
    rows, info = _clashes([("A", 1, "LEU", [("CB", 0, 0, 0), ("CB", 0, 0, 0)]), ("A", 50, "LEU", [("CB", 2.5, 0, 0)])])
    assert len(rows) == 1 and info["duplicate_atoms"] == 1
    row, = _clashes(_pair("CB", "CG", 0.0))[0]
    assert row["overlap"] == pytest.approx(3.4) and row["assumptions"] == ["coincident_atoms"]


def test_insertion_codes_chains_and_models():
    st = _model(("A", 100, "LEU", [("CB", 0, 0, 0)]), ("A", 100, "LEU", [("CB", 2.5, 0, 0)], "A"), ("B", 1, "LEU", [("CB", 0, 2.6, 0)]))
    rows, _ = _clashes(st)
    assert {(r["a"]["icode"], r["b"]["icode"], r["b"]["chain"]) for r in rows} == {("", "A", "A"), ("", "", "B")}
    assert [r["b"]["chain"] for r in _clashes(st, inter_chain=True)[0]] == ["B"]
    second = _model(("A", 1, "LEU", [("CB", 0, 0, 0)]), ("A", 9, "LEU", [("CB", 1.0, 0, 0)]))[0]
    second.num = 2
    st.add_model(second)
    assert len(_clashes(st)[0]) == 2  # first model only


def test_heavy_method_ignores_hydrogens_and_says_so():
    st = [("A", 1, "LEU", [("CB", 0, 0, 0), ("HB2", 1.09, 0, 0)]), ("A", 50, "LEU", [("CB", 3.6, 0, 0), ("HB2", 2.5, 0, 0)])]
    rows, info = _clashes(st)
    assert not rows and info["hydrogens_ignored"] == 2
    assert _clashes(st, "all_atom")[0]


def test_random_atoms_match_a_direct_calculation():
    rng = np.random.default_rng(3)
    xyz = rng.uniform(0, 14, (90, 3))
    st = _model(*[("A", 2 * n + 1, "LEU", [("CB", *p)]) for n, p in enumerate(xyz)])
    scene = AtomScene({"s": st})
    every = np.ones(len(xyz), dtype=bool)
    # Without the surface test (exclude_14 off) the rule is the plain distance rule.
    rows, _ = find_clashes(scene, covalent_graph(scene), every, every, exclude_14=False, hbonds=False)
    found = {(r["a"]["seq"], r["b"]["seq"]): r["overlap"] for r in rows}
    d = np.linalg.norm(xyz[:, None] - xyz[None], axis=2)
    expected = {(2 * i + 1, 2 * j + 1): 3.4 - d[i, j] for i in range(90) for j in range(i + 1, 90) if d[i, j] <= 3.0}
    assert len(expected) > 20 and found.keys() == expected.keys()
    assert all(found[k] == pytest.approx(v, abs=1e-9) for k, v in expected.items())


def test_covered_contact_is_not_reported():
    # A third, unbonded atom sits where the two surfaces would meet, and clashes with both of them itself.
    open_ = [("A", 1, "LEU", [("CB", 0, 0, 0)]), ("A", 50, "LEU", [("CG", 2.9, 0, 0)])]
    assert _clashes(open_)[0]
    rows, info = _clashes([*open_, ("A", 90, "LEU", [("CB", 1.45, 0.1, 0)])])
    assert info["covered_contacts"] == 1 and all(90 in (r["a"]["seq"], r["b"]["seq"]) for r in rows)


# -- Reduce and Probe --------------------------------------------------------------------------------------

LINE = ":1->2:{kind}:{a}:{b}:{gap}:{gap}:0:0:0:0:0:C:C:0:0:0:20:20"


def _label(chain, seq, res, name, alt=" "):
    return f"{chain:>2}{seq:>4} {res:>3} {name:<4}{alt}"


def test_probe_output_is_evaluated_like_cctbx():
    a, b, c = _label("A", 1, "LEU", " CB "), _label("A", 9, "LEU", " HA "), _label("A", 20, "GLY", " O  ")
    contacts = mp._Contacts()
    for line in (LINE.format(kind="bo", a=a, b=b, gap=-0.41), LINE.format(kind="bo", a=a, b=b, gap=-0.55),
                 LINE.format(kind="bo", a=b, b=a, gap=-0.60),  # the same pair from the other side
                 LINE.format(kind="bo", a=a, b=c, gap=-0.39), LINE.format(kind="bo", a=b, b=c, gap=-0.7),
                 LINE.format(kind="hb", a=c, b=b, gap=-0.3), "garbage", LINE.format(kind="bo", a=a, b=c, gap="nan?")):
        contacts(line)
    assert contacts.result() == {tuple(sorted((a, b))): 0.60}


def test_clash_lost_by_cctbx_is_listed_apart():
    # Dots of one pair in a row: small overlaps first, then the clash (PDB 1EN2, HOH 154).
    a, b, c = _label("A", 1, "LEU", " CB "), _label("A", 9, "LEU", " HA "), _label("A", 20, "GLY", " O  ")
    contacts = mp._Contacts()
    for line in (LINE.format(kind="so", a=a, b=b, gap=-0.30), LINE.format(kind="bo", a=a, b=b, gap=-0.62),
                 LINE.format(kind="bo", a=a, b=c, gap=-0.50)):
        contacts(line)
    assert contacts.result() == {tuple(sorted((a, c))): 0.50} and contacts.uncounted() == {tuple(sorted((a, b))): 0.62}


def test_hybrid36_residue_numbers():
    assert [mp._hybrid36(n) for n in (-5, 1, 9999, 10000, 10001, 10035, 10036)] == ["  -5", "   1", "9999", "A000", "A001", "A00Z", "A010"]


def test_tool_pdb_keeps_every_atom_apart():
    st = _model(("AAA", 1, "LEU", [("CB", 0, 0, 0)]), ("BBB", 1, "LEU", [("CB", 9, 0, 0)]), ("BBB", 1, "A1BCD", [("C1", 20, 0, 0)], "C"))
    text, labels, notes = mp.to_tool_pdb(st[0])
    assert len(labels) == 3 and notes["renamed_residues"] == {"A1BCD": "~AA"} and notes["duplicate_atoms"] == 0
    assert set(labels.values()) == {(0, 0, 0), (1, 0, 0), (1, 1, 0)}
    assert all(f"{line[20:27]}{line[17:20]} {line[12:16]}{line[16]}" in labels for line in text.splitlines() if line[:4] in ("ATOM", "HETA"))
    with pytest.raises(mp.MolProbityError) as err:
        mp.to_tool_pdb(_model(("A", 1, "LEU", [("CB", 12000, 0, 0)]))[0])
    assert err.value.code == "coordinates_out_of_range"


@pytest.mark.parametrize("code", ["probe_missing", "reduce_missing", "tool_failed", "timeout", "no_atoms"])
def test_failed_all_atom_analysis_is_a_labelled_fallback(monkeypatch, code):
    def fail(*_, **__):
        raise mp.MolProbityError(code, "reason")

    monkeypatch.setattr(mp, "analyze", fail)
    rows, info = _run_all_atom(_pair("CB", "CB", 2.5))
    assert len(rows) == 1
    assert (info["method"], info["engine"], info["clashscore"]) == ("heavy", "built-in", None)
    assert info["fallback_code"] == code and info["fallback_message"] == "reason"
    with_h = [("A", 1, "ALA", [("CB", 0, 0, 0), ("HB1", 0, 1.09, 0)])]
    assert _run_all_atom(with_h)[1]["method"] == "all_atom"  # approximation, still without a Clashscore
    assert _run_all_atom(with_h)[1]["clashscore"] is None


def _run_all_atom(residues, **options):
    scene = AtomScene({"s": residues if isinstance(residues, gemmi.Structure) else _model(*residues)})
    everything = np.ones(len(scene.sites), dtype=bool)
    return detect_clashes(scene, everything, everything, method="all_atom", **options)


def test_packaging_check(tmp_path):
    assert not mp.verify_distribution(tmp_path)  # optional
    exe = ".exe" if mp.sys.platform == "win32" else ""
    names = [f"probe{exe}", f"reduce{exe}", mp.HET_DICT, *mp.LICENSES["probe"].values(), *mp.LICENSES["reduce"].values()]
    for name in names:
        (tmp_path / name).write_text(name)
    with pytest.raises(RuntimeError):
        mp.verify_distribution(tmp_path)  # no manifest
    lines = [f"{mp.hashlib.sha256(name.encode()).hexdigest()}  {name}" for name in names]
    (tmp_path / mp.MANIFEST).write_text("# source\n" + "\n".join(lines) + "\n")
    assert mp.verify_distribution(tmp_path)
    (tmp_path / names[0]).write_text("changed")
    with pytest.raises(RuntimeError):
        mp.verify_distribution(tmp_path)


def test_missing_tools_raise(monkeypatch):
    monkeypatch.setattr(mp.PROBE_ENGINE, "find_executable", lambda cfg=None: (None, ""))
    with pytest.raises(mp.MolProbityError) as err:
        mp.analyze(_model(*_pair("CB", "CB", 2.5))[0])
    assert err.value.code == "probe_missing"


def test_options_that_do_not_fit_the_method():
    for options in ({"overlap": 0.3}, {"exclude_14": False}):
        with pytest.raises(ValueError):
            _run_all_atom(_pair("CB", "CB", 2.5), **options)
    a, b = _model(*_pair("CB", "CB", 2.5)), _model(*_pair("CB", "CB", 2.5))
    scene = AtomScene({"a": a, "b": b})
    every = np.ones(len(scene.sites), dtype=bool)
    with pytest.raises(ValueError):
        detect_clashes(scene, every, every, method="all_atom")


tools = pytest.mark.skipif(mp.PROBE_ENGINE.find_executable()[0] is None or mp.REDUCE_ENGINE.find_executable()[0] is None,
                           reason="Probe and Reduce are not installed")


def _helix(n=8, resname="LEU"):
    """Ideal alpha helix with CB atoms, built from internal coordinates."""
    def place(a, b, c, length, angle, torsion):
        angle, torsion = math.radians(angle), math.radians(torsion)
        u = (c - b) / np.linalg.norm(c - b)
        n_ = np.cross(b - a, u)
        n_ /= np.linalg.norm(n_)
        return c + length * (-math.cos(angle) * u + math.sin(angle) * (math.cos(torsion) * np.cross(n_, u) + math.sin(torsion) * n_))

    N, CA = np.zeros(3), np.array([1.46, 0, 0])
    C = place(np.array([0.0, 1.0, 0.0]), N, CA, 1.52, 111, -60)
    out = []
    for i in range(n):
        next_n = place(N, CA, C, 1.33, 117, -45)
        out.append(("A", i + 1, "ALA", [("N", *N), ("CA", *CA), ("C", *C), ("O", *place(next_n, CA, C, 1.23, 120.5, 180)),
                                        ("CB", *place(N, C, CA, 1.53, 110, -123))]))
        next_ca = place(CA, C, next_n, 1.46, 121.5, 180)
        N, CA, C = next_n, next_ca, place(C, next_n, next_ca, 1.52, 111, -60)
    return out


@tools
def test_all_atom_analysis_with_the_official_programs():
    helix = _helix()
    ca, cb = (np.array(next(a[1:4] for a in helix[3][3] if a[0] == name)) for name in ("CA", "CB"))
    st = _model(*helix, ("B", 1, "LEU", [("CB", *(cb + 2.6 * (cb - ca) / np.linalg.norm(cb - ca)))]))
    before = st.make_pdb_string()
    rows, info = _run_all_atom(st)
    assert st.make_pdb_string() == before  # the structure is never changed
    assert info["engine"] == "probe" and info["hydrogens"]["added"] > 30 and info["hydrogens"]["flipped"] == []
    assert info["clashscore"] == 1000 * info["clashscore_clashes"] / info["clashscore_atoms"] and rows
    assert info["clashscore_clashes"] == len(rows) and all(r["overlap"] >= 0.4 for r in rows)
    added = [e for r in rows for e in (r["a"], r["b"]) if e.get("added")]
    assert added and all(e["name"].startswith("H") for e in added)
    # A selection narrows the rows, not the score.
    scene = AtomScene({"s": st})
    only = np.array([s.chain == "B" for s in scene.sites])
    some, part = detect_clashes(scene, only, only, method="all_atom")
    assert len(some) < len(rows) and part["clashscore"] == info["clashscore"]


@tools
def test_existing_hydrogens_can_be_kept():
    st = _model(("A", 1, "ALA", [("CA", 0, 0, 0), ("CB", 1.5, 0, 0), ("HB1", 1.9, 1.0, 0)]), ("A", 9, "ALA", [("CB", 1.9, 3.0, 0)]))
    _, kept = _run_all_atom(st, hydrogens="keep")
    assert kept["hydrogens"]["source"] == "file" and kept["hydrogens"]["added"] == 0 and kept["without_hydrogens"] == ["ALA"]
    _, rebuilt = _run_all_atom(st)
    assert rebuilt["hydrogens"]["source"] == "reduce" and rebuilt["hydrogens"]["removed"] == 1


ETHANOL = """\
RESIDUE   ZZZ      9
CONECT      C1     4 C2   O    H11  H12
CONECT      C2     4 C1   H21  H22  H23
CONECT      O      2 C1   HO
CONECT      H11    1 C1
CONECT      H12    1 C1
CONECT      H21    1 C2
CONECT      H22    1 C2
CONECT      H23    1 C2
CONECT      HO     1 O
END
"""
_ETHANOL_ATOMS = ("A", 1, "ZZZ", [("C1", 0, 0, 0), ("C2", 1.53, 0, 0), ("O", -0.5, 1.3, 0)])


@tools
def test_dictionary_is_found_below_a_path_that_reduce_cannot_open_itself(tmp_path):
    # Reduce opens files with the ANSI code page on Windows, so a path outside of it must not be passed on.
    folder = tmp_path / "Şükrü 構造"
    folder.mkdir()
    exe = mp.Path(mp.shutil.copy(mp.REDUCE_ENGINE.find_executable()[0], folder))
    (folder / mp.HET_DICT).write_text(ETHANOL)
    text, _, _ = mp.to_tool_pdb(_model(_ETHANOL_ATOMS)[0])
    _, done = mp.add_hydrogens(exe, text)
    assert done["added"] == 6 and done["het_dictionary"]


@tools
def test_unreadable_dictionary_is_an_error(monkeypatch, tmp_path):
    # Reduce only prints a message and exits with 0. The ligand would silently stay without hydrogens.
    monkeypatch.setattr(mp, "_dictionary", lambda exe: tmp_path / "missing.txt")
    text, _, _ = mp.to_tool_pdb(_model(_ETHANOL_ATOMS)[0])
    with pytest.raises(mp.MolProbityError) as err:
        mp.add_hydrogens(mp.REDUCE_ENGINE.find_executable()[0], text)
    assert err.value.code == "tool_failed" and "dictionary" in str(err.value)


@tools
def test_only_waters_give_no_score():
    _, info = _run_all_atom([("W", 1, "HOH", [("O", 0, 0, 0)])])
    assert info["clashscore"] is None and info["fallback_code"] == "no_atoms"


# -- Formats and API --------------------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["pdb", "cif"])
def test_api_reports_method_and_numbers(fmt):
    st = _model(*_pair("CB", "CB", 2.6))
    st.setup_entities()
    text = st.make_pdb_string() if fmt == "pdb" else st.make_mmcif_document().as_string()
    sid = SESSIONS.open_text("s", text, fmt)["session_id"]
    try:
        with TestClient(create_app()) as client:
            url = f"/api/analysis/{sid}/clashes"
            body = client.post(url, json={}).json()
            assert len(body["pairs"]) == 1 and body["summary"]["method"] == "heavy" and body["summary"]["clashscore"] is None
            assert body["pairs"][0]["overlap"] == pytest.approx(0.8, abs=2e-3)
            for bad in ({"method": "probe"}, {"hydrogens": "maybe"}, {"method": "all_atom", "overlap": 0.2}):
                assert client.post(url, json=bad).status_code == 400
    finally:
        SESSIONS.delete_session(sid)


def test_pqr_sessions_stay_view_only():
    sid = SESSIONS.open_text("s", "ATOM   1 CB LEU A 1 0 0 0 0.1 1.7\nATOM   2 CB LEU A 9 2 0 0 0.1 1.7\n", "pqr")["session_id"]
    try:
        with TestClient(create_app()) as client:
            assert client.post(f"/api/analysis/{sid}/clashes", json={}).status_code == 400
    finally:
        SESSIONS.delete_session(sid)


def test_detect_interactions_still_returns_heavy_atom_rows():
    scene = AtomScene({"s": _model(*_pair("CB", "CB", 2.6))})
    every = np.ones(2, dtype=bool)
    row, = detect_interactions(scene, "clashes", every, every)
    assert row["severity"] == "severe" and clash_module.OVERLAP == 0.4
