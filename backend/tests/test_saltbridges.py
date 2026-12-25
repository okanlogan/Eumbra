"""Salt bridges: charged groups, protonation evidence, geometry classes and edge cases."""

import math

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core.converter import convert_file
from backend.core.editor import SESSIONS
from backend.core.interactions import AtomScene, detect_interactions, summarize_interactions


def _model(*residues):
    """Residues are (chain, seq, name, atoms[, icode]); atoms are (name, x, y, z[, altloc[, charge]])."""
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
            atom.element = gemmi.Element(name if name in ("ZN", "NA") else name.lstrip("123")[0])
            if rest and rest[0]:
                atom.altloc, atom.occ = rest[0], 0.5
            if len(rest) > 1:
                atom.charge = rest[1]
            res.add_atom(atom)
        model[-1].add_residue(res)
    st.add_model(model)
    return st


def _bridges(*residues, **options):
    scene = AtomScene({"s": residues[0] if isinstance(residues[0], gemmi.Structure) else _model(*residues)})
    everything = scene.selection("s", {})
    options = {"include_his": True, "include_unverified": True, **options}
    return detect_interactions(scene, "saltbridges", everything, everything, **options)


# A carboxylate in the xy plane: OD2 at the origin, OD1 at (0, 2.2, 0), group centroid (0, 1.1, 0).
def _asp(seq=1, chain="A", resname="ASP", extra=(), dx=0.0):
    return chain, seq, resname, [("CB", dx - 2.1, 1.1, 0), ("CG", dx - 0.6, 1.1, 0), ("OD1", dx, 2.2, 0),
                                 ("OD2", dx, 0, 0), *extra]


def _lys(x=3.0, y=0.0, protons=0, chain="B", seq=5, resname="LYS", extra=()):
    h = [("HZ1", x - 1, y, 0), ("HZ2", x + 0.3, y + 0.9, 0.3), ("HZ3", x + 0.3, y - 0.5, 0.8)][:protons]
    return chain, seq, resname, [("CD", x + 2.2, y + 1.0, 0), ("CE", x + 1.4, y, 0), ("NZ", x, y, 0), *h, *extra]


def _arg(x=3.0, chain="B", seq=5, hydrogens=()):
    # NH1 and NH2 face OD1 and OD2.
    return chain, seq, "ARG", [("CD", x + 3.4, -0.9, 0), ("NE", x + 2.0, -0.05, 0), ("CZ", x + 0.67, 0.0 + 1.1, 0),
                               ("NH1", x, 2.25, 0), ("NH2", x, -0.05, 0), *hydrogens]


# -- One row per pair of groups -------------------------------------------------------------------------


def test_bidentate_pair_is_one_bridge_with_both_distances():
    row, = _bridges(_asp(), _arg())
    assert row["atom_contacts"] == 4  # NH1 and NH2, each to OD1 and OD2
    assert row["distance"] == pytest.approx(math.hypot(3, 0.05))
    assert row["centroid_distance"] != pytest.approx(row["distance"])
    assert (row["a_group"], row["b_group"]) == ("carboxylate", "guanidinium")
    assert row["state"] == "standard" and row["assumptions"] == []
    summary = summarize_interactions("saltbridges", [row])
    assert (summary["count"], summary["atom_contacts"], summary["residue_pairs"]) == (1, 4, 1)


def test_one_group_with_two_partners_gives_two_bridges():
    rows = _bridges(_asp(), _lys(3), _lys(3, 2.2, seq=9))
    assert len(rows) == 2 and {r["b"]["seq"] for r in rows} == {5, 9}


def test_atom_limit_is_inclusive_and_not_replaced_by_the_centroid():
    assert _bridges(_asp(), _lys(4.0))
    assert not _bridges(_asp(), _lys(4.001))
    # Centroid 3.9 A away, but no atom pair within 3.7 A: the atom rule alone decides.
    assert not _bridges(_asp(), _lys(3.8, 1.1), cutoff=3.7)


def test_centroid_limit_separates_the_geometry_classes():
    def row(x, y, **kw):
        found, = _bridges(_asp(), _lys(x, y), **kw)
        return found

    at_limit = row(4.0, 1.1, cutoff=4.2)
    assert at_limit["centroid_distance"] == pytest.approx(4.0) and at_limit["distance"] > 4
    near = row(math.sqrt(16 - 1.1 ** 2), 0)
    assert near["centroid_distance"] == pytest.approx(4.0) and near["geometry"] == "salt_bridge"
    assert row(3.9, 0)["geometry"] == "n_o_bridge"
    assert row(5.0, 0, cutoff=6)["geometry"] == "ion_pair"


def test_distances_are_not_rounded():
    row, = _bridges(_asp(), _lys(3.1234567))
    assert row["distance"] == pytest.approx(3.1234567, abs=1e-12)


# -- Protonation ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("protons,state", [(0, "standard"), (1, "standard"), (2, None), (3, "explicit")])
def test_lysine_hydrogens(protons, state):
    acid = _asp(extra=[("HB2", -2.5, 0.1, 0.3), ("HB3", -2.5, 2.0, 0.3)])
    rows = _bridges(acid, _lys(protons=protons))
    assert [r["state"] for r in rows] == ([state] if state else [])
    if protons == 1:  # neither -NH2 nor -NH3+: the hydrogens are incomplete, not evidence
        assert rows[0]["assumptions"] == ["hydrogens_incomplete"]


@pytest.mark.parametrize("resname", ["LYN", "LSN"])
def test_neutral_lysine_names(resname):
    assert not _bridges(_asp(), _lys(resname=resname))


@pytest.mark.parametrize("resname,oxygens", [("ASP", "OD1 OD2"), ("GLU", "OE1 OE2")])
def test_protonated_carboxylic_acid_is_neutral(resname, oxygens):
    first, second = oxygens.split()
    atoms = [("CG", -0.6, 1.1, 0), (first, 0, 2.2, 0), (second, 0, 0, 0)]
    assert _bridges(("A", 1, resname, atoms), _lys())
    assert not _bridges(("A", 1, resname, [*atoms, ("HX", 0.3, -0.9, 0)]), _lys())


@pytest.mark.parametrize("resname", ["ASH", "GLH"])
def test_neutral_acid_names(resname):
    atoms = [("CG", -0.6, 1.1, 0), ("OD1" if resname == "ASH" else "OE1", 0, 2.2, 0),
             ("OD2" if resname == "ASH" else "OE2", 0, 0, 0)]
    assert not _bridges(("A", 1, resname, atoms), _lys())


def test_backbone_hydrogen_alone_does_not_prove_a_carboxylate():
    row, = _bridges(_asp(extra=[("N", -4, 3, 0), ("H", -4, 4, 0)]), _lys(protons=3))
    assert row["state"] == "standard"


@pytest.mark.parametrize("count,state", [(5, "explicit"), (4, None), (3, "standard")])
def test_arginine_hydrogens(count, state):
    x = 3.0
    hydrogens = [("HE", x + 2.0, -1.05, 0), ("HH11", x - 0.9, 2.6, 0), ("HH12", x + 0.5, 3.1, 0),
                 ("HH21", x - 0.9, -0.4, 0), ("HH22", x + 0.4, -0.9, 0)][:count]
    rows = _bridges(_asp(extra=[("HB2", -2.5, 0.1, 0.3)]), _arg(hydrogens=hydrogens))
    assert [r["state"] for r in rows] == ([state] if state else [])
    if count == 3:
        assert rows[0]["assumptions"] == ["hydrogens_incomplete"]


def _his(resname="HIS", hydrogens=(), extra=()):
    ring = [("CG", 4.3, 2.1, 0), ("ND1", 5.1, 1.0, 0), ("CD2", 3.0, 1.7, 0), ("CE1", 4.3, 0, 0), ("NE2", 3.0, 0.35, 0)]
    where = {"HD1": (6.1, 1.0, 0), "HE2": (2.2, -0.25, 0), "HE1": (4.6, -1.0, 0)}
    return "B", 5, resname, [*ring, *((h, *where[h]) for h in hydrogens), *extra]


@pytest.mark.parametrize("resname,hydrogens,state", [
    ("HIS", (), "ambiguous"), ("HIS", ("HD1", "HE2"), "explicit"), ("HIS", ("HD1",), None), ("HIS", ("HE2",), None),
    ("HIP", (), "explicit"), ("HSP", (), "explicit"), ("HID", (), None), ("HIE", (), None), ("HSD", (), None), ("HSE", (), None),
    ("HIS", ("HE1",), "ambiguous"),
])
def test_histidine_states(resname, hydrogens, state):
    rows = _bridges(_asp(), _his(resname, hydrogens))
    expected = {"explicit": "standard"}.get(state, state)  # the acid has no hydrogens here
    assert [r["state"] for r in rows] == ([expected] if state else [])
    assert bool(_bridges(_asp(), _his(resname, hydrogens), include_his=False)) is (state == "explicit")
    if state == "ambiguous":
        assert "his_protonation" in rows[0]["assumptions"]


def test_metal_bound_histidine_and_lysine_are_neutral():
    assert not _bridges(_asp(), _his(), ("C", 1, "ZN", [("ZN", 7.1, 1.0, 0)]))
    assert not _bridges(_asp(), _lys(), ("C", 1, "ZN", [("ZN", 3.0, 0, 2.1)]))


def test_template_formal_charges_of_amino_acids_are_no_evidence():
    # Refinement programs write the same charge on every residue of a type, as in PDB 1K32.
    acid = "A", 1, "ASP", [("OD1", 0, 2.2, 0), ("OD2", 0, 0, 0, "", -1)]
    row, = _bridges(acid, ("B", 5, "LYS", [("NZ", 3, 0, 0, "", 1)]))
    assert row["state"] == "standard"
    histidine = "B", 5, "HIS", [("ND1", 3, 0, 0, "", 1), ("NE2", 5.1, 0, 0)]
    assert not _bridges(acid, histidine, include_his=False)


def test_ligand_formal_charge_counts_as_evidence():
    acid = "A", 1, "LIG", [("C1", -2.1, 1.1, 0), ("C2", -0.6, 1.1, 0), ("O1", 0, 2.2, 0), ("O2", 0, 0, 0, "", -1)]
    row, = _bridges(acid, _lys(protons=3), include_unverified=False)
    assert row["state"] == "explicit"


# -- Termini and chain breaks ----------------------------------------------------------------------------


def _terminal_amine(label=None, extra=(), protons=0, resname="ALA"):
    h = [("H1", 2.1, 0.4, 0), ("H2", 3.2, -0.9, 0.4), ("H3", 3.2, 0.3, -0.95)][:protons]
    return "B", 5, resname, [("N", 3, 0, 0), ("CA", 4.4, 0.4, 0), ("C", 5.0, 1.8, 0), ("O", 4.4, 2.8, 0), *h, *extra]


@pytest.mark.parametrize("protons,state", [(0, "ambiguous"), (2, None), (3, "standard")])
def test_n_terminus(protons, state):
    rows = _bridges(_asp(), _terminal_amine(protons=protons))
    assert [r["state"] for r in rows] == ([state] if state else [])
    if state == "ambiguous":
        assert rows[0]["assumptions"] == ["terminal_protonation"] and rows[0]["b_group"] == "n_terminus"
        assert not _bridges(_asp(), _terminal_amine(), include_unverified=False)


def test_capped_n_terminus_is_neutral():
    cap = "B", 4, "ACE", [("CH3", 1.6, -2.1, 0), ("C", 2.4, -1.2, 0), ("O", 2.6, -1.4, 1.2)]
    assert not _bridges(_asp(), cap, _terminal_amine())


def test_missing_leading_residues_are_not_a_terminus():
    st = _model(_asp(), _terminal_amine())
    st[0]["B"][0].label_seq = 12
    assert not _bridges(st)
    st[0]["B"][0].label_seq = 1
    assert _bridges(st)


def test_chain_break_creates_no_terminal_charges():
    # Residues 1 and 9 of one chain, with 2-8 missing. Neither end of the gap is a real terminus.
    left = "B", 1, "ALA", [("N", 30, 0, 0), ("CA", 31, 1, 0), ("C", 32, 0, 0), ("O", 3, 0.2, 0.2)]
    right = "B", 9, "ALA", _terminal_amine()[3]
    assert not _bridges(_asp(), left, right)


def test_c_terminus_needs_oxt_and_can_be_protonated():
    end = [("CA", -2.1, 1.1, 0), ("C", -0.6, 1.1, 0), ("O", 0, 0, 0)]
    oxt = ("OXT", 0, 2.2, 0)
    assert not _bridges(("A", 9, "GLY", end), _lys())
    row, = _bridges(("A", 9, "GLY", [*end, oxt]), _lys())
    assert row["a_group"] == "c_terminus" and row["state"] == "standard" and row["atom_contacts"] == 2
    assert not _bridges(("A", 9, "GLY", [*end, oxt, ("HXT", 0.3, 3.1, 0)]), _lys())


def test_side_chain_and_terminus_of_one_residue_are_two_groups():
    asp = _asp(extra=[("C", 6.6, 1.1, 0), ("O", 6.0, 0, 0), ("OXT", 6.0, 2.2, 0)])
    rows = _bridges(asp, ("B", 5, "LYS", [("NZ", 3, 0, 0)]))
    assert sorted(r["a_group"] for r in rows) == ["c_terminus", "carboxylate"]
    assert summarize_interactions("saltbridges", rows)["residue_pairs"] == 1


# -- Coordinates -----------------------------------------------------------------------------------------


def test_missing_atoms_leave_the_centroid_undefined():
    row, = _bridges(("A", 1, "ASP", [("CG", -0.6, 1.1, 0), ("OD2", 0, 0, 0)]), _lys())
    assert row["centroid_distance"] is None and row["geometry"] is None and row["assumptions"] == ["missing_atoms"]
    row, = _bridges(_asp(), ("B", 5, "ARG", [("NE", 3, 0, 0)]))
    assert row["centroid_distance"] is None


def test_altlocs_pair_only_with_coexisting_conformers():
    def asp(alt, dx):
        return [("OD1", dx, 2.2, 0, alt), ("OD2", dx, 0, 0, alt)]

    both = "A", 1, "ASP", [*asp("A", 0), *asp("B", -0.5)]
    row, = _bridges(both, _lys())  # one group pair, however many conformers
    assert row["a"]["altloc"] == "A" and row["distance"] == pytest.approx(3) and row["atom_contacts"] == 2
    assert row["centroid_distance"] == pytest.approx(math.hypot(3, 1.1))
    lys_b = "B", 5, "LYS", [("NZ", 3, 0, 0, "B")]
    row, = _bridges(both, lys_b)
    assert row["a"]["altloc"] == "B" and row["distance"] == pytest.approx(3.5)
    assert row["centroid_distance"] == pytest.approx(math.hypot(3.5, 1.1))
    assert not _bridges(("A", 1, "ASP", asp("A", 0)), lys_b)


def test_insertion_codes_are_separate_residues():
    rows = _bridges(_asp(), _lys(3), ("B", 5, "LYS", [("NZ", 0, -3, 0)], "A"))
    assert {r["b"]["icode"] for r in rows} == {"", "A"}


def test_only_the_first_model_is_used():
    st = _model(_asp(), _lys(3))
    second = _model(_asp(), _lys(3), _lys(3, 2.2, seq=9))[0]
    second.num = 2
    st.add_model(second)
    assert len(_bridges(st)) == 1


def test_chain_filter_and_summary():
    rows = _bridges(_asp(), _lys(3, chain="A"), _lys(3, 2.2, chain="B"))
    summary = summarize_interactions("saltbridges", rows)
    assert (summary["intra_chain"], summary["inter_chain"]) == (1, 1)
    row, = _bridges(_asp(), _lys(3, chain="A"), _lys(3, 2.2, chain="B"), inter_chain=True)
    assert row["b"]["chain"] == "B"


def test_overlapping_atoms_are_flagged():
    row, = _bridges(_asp(), _lys(1.9))
    assert "short_contact" in row["assumptions"]


# -- Modified residues and ligands -----------------------------------------------------------------------


def test_modified_lysines():
    def lys(resname, *carbons):
        methyl = [("CM1", 3.0, -1.4, 0.4), ("CM2", 2.8, 0.7, -1.3), ("CM3", 2.6, 0.6, 1.3)][:len(carbons)]
        return _lys(resname=resname, extra=methyl)

    for resname, n in (("MLZ", 1), ("MLY", 2)):
        row, = _bridges(_asp(), lys(resname, *range(n)), include_unverified=False)
        assert row["state"] == "standard"
    acetyl = _lys(resname="ALY", extra=[("CH", 2.4, -1.2, 0.2), ("OH", 1.9, -1.6, 1.3), ("CH3", 2.4, -2.1, -1.0)])
    assert not _bridges(_asp(), acetyl)
    linked = _lys(extra=[("C1", 2.6, -1.2, 0.2)])  # any substituent: isopeptide, Schiff base
    assert not _bridges(_asp(), linked)


def test_phosphoserine_and_sulfate():
    sep = "A", 1, "SEP", [("OG", -1.0, 1.2, 1.1), ("P", -0.6, 1.1, -0.3), ("O1P", 0, 0, 0), ("O2P", 0.2, 2.3, -0.5), ("O3P", -1.7, 1.0, -1.3)]
    row, = _bridges(sep, _lys(), include_unverified=False)
    assert row["a_group"] == "phosphate" and row["state"] == "standard"
    so4 = "C", 1, "SO4", [("S", -0.8, 1.2, 0), ("O1", 0, 0, 0), ("O2", 0, 2.4, 0), ("O3", -1.6, 1.2, 1.2), ("O4", -1.6, 1.2, -1.2)]
    row, = _bridges(so4, _lys(), include_unverified=False)
    assert row["a_group"] == "sulfate"


def test_unknown_ligand_groups_are_unverified_and_opt_in():
    acid = "C", 1, "LIG", [("C1", -2.1, 1.1, 0), ("C2", -0.6, 1.1, 0), ("O1", 0, 2.2, 0), ("O2", 0, 0, 0)]
    row, = _bridges(acid, _lys())
    assert row["state"] == "unverified" and not _bridges(acid, _lys(), include_unverified=False)
    amine = "C", 1, "LIG", [("C1", 4.47, 0, 0), ("N1", 3, 0, 0)]
    amide = "C", 1, "LIG", [("C1", 4.33, 0, 0), ("N1", 3, 0, 0), ("O1", 4.9, 1.1, 0)]
    assert [r["state"] for r in _bridges(_asp(), amine)] == ["unverified"]
    assert not _bridges(_asp(), amide)
    ester = acid[:3] + ([*acid[3], ("C9", 0.9, -1.1, 0)],)
    assert not _bridges(ester, _lys())


def test_quaternary_amine_is_charged_by_its_bonds():
    n = [("C1", 4.5, 0, 0), ("C2", 2.5, 1.0, 1.0), ("C3", 2.5, -1.4, 0.2), ("C4", 2.5, 0.4, -1.4), ("N1", 3, 0, 0)]
    row, = _bridges(_asp(), ("C", 1, "LIG", n), include_unverified=False)
    assert row["b_group"] == "ammonium"


# -- File formats and API --------------------------------------------------------------------------------


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


def _open(st, fmt):
    st.setup_entities()
    if fmt == "pdb":
        return SESSIONS.open_text("s", st.make_pdb_string(), "pdb")
    return SESSIONS.open_text("s", st.make_mmcif_document().as_string(), "cif")


@pytest.mark.parametrize("fmt", ["pdb", "mmcif"])
def test_formats_agree_and_hidden_pairs_are_counted(client, fmt):
    st = _model(_asp(), _asp(2, dx=40), _lys(3), ("B", 6, "HIS", [("ND1", 42.8, 1, 0), ("NE2", 42.8, -1.1, 0)]))
    sid = _open(st, fmt)["session_id"]
    url = f"/api/analysis/{sid}/saltbridges"
    try:
        body = client.post(url, json={}).json()
        assert len(body["pairs"]) == 1 and body["summary"]["his_hidden"] == 1 and body["summary"]["unverified_hidden"] == 0
        assert body["pairs"][0]["centroid_distance"] == pytest.approx(math.hypot(3, 1.1), abs=2e-3)
        body = client.post(url, json={"include_his": True}).json()
        assert body["summary"]["count"] == 2 and body["summary"]["ambiguous"] == 1 and body["summary"]["his_hidden"] == 0
        assert client.post(url, json={"include_unverified": "yes"}).status_code == 400
    finally:
        SESSIONS.delete_session(sid)


def test_pqr_partial_charges_are_not_formal_charges(client, tmp_path):
    # Partial charges that would mislead: a "positive" carboxylate and a "negative" ammonium.
    lines = [f"ATOM   {n} {name} {res} {chain} {seq} {x} {y} {z} {q} 1.5"
             for n, (name, res, chain, seq, x, y, z, q) in enumerate([
                 ("CG", "ASP", "A", 1, -0.6, 1.1, 0.0, -0.9), ("OD1", "ASP", "A", 1, 0.0, 2.2, 0.0, 1.0),
                 ("OD2", "ASP", "A", 1, 0.0, 0.0, 0.0, 1.0), ("CE", "LYS", "B", 5, 4.4, 0.0, 0.0, 0.1),
                 ("NZ", "LYS", "B", 5, 3.0, 0.0, 0.0, -1.0)], 1)]
    text = "\n".join(lines) + "\n"
    sid = SESSIONS.open_text("s", text, "pqr")["session_id"]
    try:  # PQR sessions are view-only, as before
        assert client.post(f"/api/analysis/{sid}/saltbridges", json={}).status_code == 400
    finally:
        SESSIONS.delete_session(sid)
    source = tmp_path / "s.pqr"
    source.write_text(text)
    convert_file(source, tmp_path / "out", "pdb")
    st = gemmi.read_structure(str(next((tmp_path / "out").glob("*.pdb"))))
    assert {a.charge for ch in st[0] for r in ch for a in r} == {0}
    row, = _bridges(st)
    assert row["state"] == "standard" and row["a"]["resname"] == "ASP" and row["b"]["resname"] == "LYS"


def test_random_groups_match_a_direct_calculation():
    rng = np.random.default_rng(4)
    residues, acids, bases = [], [], []
    for n in range(60):
        centre = rng.uniform(0, 22, 3)
        if n % 2:
            residues.append(("A", n * 3 + 1, "GLU", [("OE1", *centre), ("OE2", *(centre + (0, 2.2, 0)))]))
            acids.append((n * 3 + 1, np.array([centre, centre + (0, 2.2, 0)])))
        else:
            residues.append(("A", n * 3 + 1, "LYS", [("NZ", *centre)]))
            bases.append((n * 3 + 1, centre[None]))
    expected = {}
    for p, a in acids:
        for q, b in bases:
            d = np.linalg.norm(a[:, None] - b[None], axis=2)
            if d.min() <= 4:
                expected[p, q] = d.min(), np.linalg.norm(a.mean(0) - b.mean(0)), (d <= 4).sum()
    found = {(r["a"]["seq"], r["b"]["seq"]): (r["distance"], r["centroid_distance"], r["atom_contacts"])
             for r in _bridges(*residues)}
    assert len(expected) > 5 and found.keys() == expected.keys()
    for key, values in expected.items():
        assert found[key] == pytest.approx(values, abs=1e-9)
