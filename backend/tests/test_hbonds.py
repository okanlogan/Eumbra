"""Hydrogen-bond chemistry, hydrogen placement, criteria and reporting (synthetic geometry)."""

import math

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core.editor import SESSIONS
from backend.core.hbonds import _CHECKED_ACCEPTORS, _CHECKED_DONORS, METHODS
from backend.core.interactions import AtomScene, detect_interactions, summarize_interactions

AWAY = np.array([0.0, 0.0, 30.0])


def build(*residues):
    """Residues are (name, number, {atom: xyz or [(altloc, xyz), ...]}[, options]). Element is the first letter."""
    st = gemmi.Structure()
    model = gemmi.Model(1)
    chains = {}
    for name, number, atoms, *rest in residues:
        opts = rest[0] if rest else {}
        chain = chains.setdefault(opts.get("chain", "A"), gemmi.Chain(opts.get("chain", "A")))
        res = gemmi.Residue()
        res.name, res.seqid = name, gemmi.SeqId(number, opts.get("icode", " "))
        res.het_flag = "H" if opts.get("het") else "A"
        for atom_name, value in atoms.items():
            for alt, xyz in value if isinstance(value, list) else [("\0", value)]:
                atom = gemmi.Atom()
                atom.name, atom.altloc, atom.occ = atom_name, alt, opts.get("occ", 1.0)
                atom.element = gemmi.Element(opts.get("elements", {}).get(atom_name, atom_name[0]))
                atom.charge = opts.get("charges", {}).get(atom_name, 0)
                atom.pos = gemmi.Position(*map(float, xyz))
                res.add_atom(atom)
        chain.add_residue(res)
    for chain in chains.values():
        model.add_chain(chain)
    st.add_model(model)
    return st


def hbonds(st, **options):
    scene = AtomScene({"s": st})
    everything = scene.selection("s", {})
    return detect_interactions(scene, "hbonds", everything, everything, **options)


def names(pairs):
    return sorted((p["a"]["resname"] + "." + p["a"]["name"], p["b"]["resname"] + "." + p["b"]["name"]) for p in pairs)


def planar_donor(resname="ALA", number=5, atom="N", neighbors=("C", "CA"), **opts):
    """A donor at the origin with two neighbours, so that its hydrogen must point along +x."""
    left = (-0.7, 1.15, 0)
    right = (-0.7, -1.15, 0)
    if atom == "N":  # the carbonyl carbon belongs to the preceding residue
        return [("GLY", number - 1, {neighbors[0]: left}, opts), (resname, number, {"N": (0, 0, 0), neighbors[1]: right}, opts)]
    return [(resname, number, {atom: (0, 0, 0), neighbors[0]: left, neighbors[1]: right}, opts)]


def carbonyl(x, resname="GLY", number=20, y=0.0, atom="O", carbon="C", **opts):
    return resname, number, {atom: (x, y, 0), carbon: (x + 1.23, y, 0)}, opts


# -- Hydrogen placement ----------------------------------------------------------------------------------------


def test_backbone_amide_hydrogen_is_calculated_and_labelled():
    pair, = hbonds(build(*planar_donor(), carbonyl(2.9)))
    assert (pair["a"]["name"], pair["b"]["name"]) == ("N", "O")
    assert pair["method"] == "calculated" and pair["assumptions"] == []
    assert pair["angle"] == pytest.approx(180, abs=1e-4)
    assert pair["h_distance"] == pytest.approx(2.9 - 1.01, abs=1e-6)
    assert pair["category"] == "backbone-backbone"


def test_calculated_angle_rejects_a_close_but_misdirected_acceptor():
    # 2.9 A away but perpendicular to N-H: the previous distance-only rule accepted this.
    st = build(*planar_donor(), ("GLY", 20, {"O": (0, 0, 2.9), "C": (0, 0, 4.13)}))
    assert not hbonds(st)


def test_explicit_hydrogen_takes_precedence_over_calculated_geometry():
    donor = planar_donor()
    donor[1][2]["H"] = (0, 0, 1.01)  # explicit, pointing away from the oxygen
    assert not hbonds(build(*donor, carbonyl(2.9)))
    donor[1][2]["H"] = (1.01, 0, 0)
    pair, = hbonds(build(*donor, carbonyl(2.9)))
    assert pair["method"] == "explicit" and pair["angle"] == pytest.approx(180)


def test_deuterium_counts_as_an_explicit_hydrogen():
    donor = planar_donor()
    donor[1][2]["D"] = (1.0, 0, 0)
    pair, = hbonds(build(*donor, carbonyl(2.9)))
    assert pair["method"] == "explicit" and pair["h_distance"] == pytest.approx(1.9)


@pytest.mark.parametrize("sign", [1, -1])
def test_amide_and_guanidinium_nh2_hydrogens_lie_in_the_sp2_plane(sign):
    # C-N along +x from the carbon; each H is 120 deg from C-N in the plane of the carbon substituents.
    direction = np.array([0.5, sign * math.sqrt(3) / 2, 0])
    acceptor = 2.9 * direction
    for resname, atom, center, others in (("ASN", "ND2", "CG", ("OD1", "CB")), ("GLN", "NE2", "CD", ("OE1", "CG")),
                                          ("ARG", "NH1", "CZ", ("NE", "NH2"))):
        donor = (resname, 5, {atom: (0, 0, 0), center: (-1.33, 0, 0), others[0]: (-1.95, 1.07, 0), others[1]: (-1.95, -1.07, 0)})
        target = ("GLY", 20, {"O": acceptor, "C": acceptor + 1.23 * direction})
        pair, = [p for p in hbonds(build(donor, target)) if p["a"]["name"] == atom]
        assert pair["method"] == "calculated" and pair["angle"] == pytest.approx(180, abs=1e-3)
        above = ("GLY", 20, {"O": (0, 0, 2.9), "C": (0, 0, 4.13)})
        assert not [p for p in hbonds(build(donor, above)) if p["a"]["name"] == atom]


def test_calculated_hydrogens_never_enter_the_structure():
    st = build(*planar_donor(), carbonyl(2.9))
    before = st.make_pdb_string()
    assert hbonds(st)
    assert st.make_pdb_string() == before


def test_rotatable_donor_is_a_candidate_without_an_angle():
    # Best C-O-H...O geometry at the tetrahedral angle; 180 deg from CB can never satisfy 120 deg.
    def serine(degrees):
        t = math.radians(180 - degrees)
        o = 2.8 * np.array([math.cos(t), math.sin(t), 0])
        return build(("SER", 5, {"OG": (0, 0, 0), "CB": (-1.43, 0, 0)}),
                     ("GLY", 20, {"O": o, "C": o * (2.8 + 1.23) / 2.8}))

    pair, = hbonds(serine(110))
    assert pair["method"] == "candidate" and pair["angle"] is None and pair["h_distance"] is None
    assert pair["assumptions"] == ["rotatable_hydrogen"]
    assert not hbonds(serine(180))


# -- Residue chemistry -----------------------------------------------------------------------------------------


def test_proline():
    ring = {"N": (0, 0, 0), "CA": (-0.7, -1.15, 0), "CD": (0.75, -0.9, -0.9)}
    internal = [("GLY", 4, {"C": (-0.7, 1.15, 0)}), ("PRO", 5, ring)]
    assert not hbonds(build(*internal, carbonyl(2.9)), acceptor_angle=0)
    gap = [("GLY", 2, {"CA": (20, 20, 20)}), ("PRO", 5, ring)]  # residue before proline not modelled
    assert not hbonds(build(*gap, carbonyl(2.9)), acceptor_angle=0)
    # As the N-terminal residue it carries NH2+: both hydrogens follow from the ring atoms.
    along = 2.9 * np.array([-0.435, 0.800, -0.412])  # tetrahedral, away from CA and CD
    pair, = hbonds(build(("PRO", 5, ring), ("GLY", 20, {"O": along, "C": along * 1.42})))
    assert pair["angle"] > 175
    assert pair["method"] == "calculated" and pair["assumptions"] == ["terminal_amine"]


def histidine(resname="HIS", atom="NE2", other="ND1", extra=None):
    atoms = {atom: (0, 0, 0), "CE1": (-0.75, 1.1, 0), "CD2": (-0.75, -1.1, 0), other: (-2.05, 1.05, 0), "CG": (-2.1, -0.4, 0)}
    return resname, 5, {**atoms, **(extra or {})}


def test_histidine_tautomer_is_an_assumption_unless_known():
    target = carbonyl(2.9)
    pair, = hbonds(build(histidine(), target))
    assert pair["method"] == "calculated" and pair["assumptions"] == ["his_tautomer"]
    for name in ("HIE", "HIP", "HSE", "HSP"):
        pair, = hbonds(build(histidine(name), target))
        assert pair["assumptions"] == [], name
    for name in ("HID", "HSD"):
        assert not hbonds(build(histidine(name), target)), name
    # An explicit hydrogen on ND1 makes NE2 the acceptor-only nitrogen.
    observed = histidine(extra={"HD1": (-2.6, 1.9, 0)})
    assert not hbonds(build(observed, target))
    amide = [("GLY", 19, {"C": (3.6, 1.15, 0)}), ("ALA", 20, {"N": (2.9, 0, 0), "CA": (3.6, -1.15, 0)})]
    pair, = hbonds(build(observed, *amide))
    assert (pair["a"]["resname"], pair["b"]["name"], pair["assumptions"]) == ("ALA", "NE2", [])
    # A metal on ND1 leaves the hydrogen on NE2; a metal on NE2 leaves neither role.
    zinc = lambda x, y: ("ZN", 90, {"ZN": (x, y, 0)}, dict(het=True, elements={"ZN": "Zn"}))
    pair, = hbonds(build(histidine(), target, zinc(-3.2, 2.7)))
    assert pair["assumptions"] == []
    assert not hbonds(build(histidine(), target, zinc(1.4, 1.5)))


def test_protonated_histidine_does_not_accept():
    amide = [("GLY", 19, {"C": (3.6, 1.15, 0)}), ("ALA", 20, {"N": (2.9, 0, 0), "CA": (3.6, -1.15, 0)})]
    assert hbonds(build(histidine("HID"), *amide))
    assert not hbonds(build(histidine("HIP"), *amide))


def test_asn_and_gln_side_chains_have_distinct_donor_and_acceptor_atoms():
    amide = [("GLY", 19, {"C": (3.6, 1.15, 0)}), ("ALA", 20, {"N": (2.9, 0, 0), "CA": (3.6, -1.15, 0)})]
    for resname, oxygen, nitrogen, carbon in (("ASN", "OD1", "ND2", "CG"), ("GLN", "OE1", "NE2", "CD")):
        assert names(hbonds(build((resname, 5, {oxygen: (0, 0, 0), carbon: (-1.23, 0, 0)}), *amide))) == [("ALA.N", f"{resname}.{oxygen}")]
        assert not hbonds(build((resname, 5, {nitrogen: (0, 0, 0), carbon: (-1.33, 0, 0)}), *amide))
        # Two carbonyl oxygens never bond, however close.
        assert not hbonds(build((resname, 5, {oxygen: (0, 0, 0), carbon: (-1.23, 0, 0)}), carbonyl(2.9)))


def test_lysine_and_arginine_donate_to_carboxylates_only_one_way():
    ammonium = ("LYS", 5, {"NZ": (0, 0, 0), "CE": (-0.5, -1.4, 0)})
    for resname, atom, carbon in (("ASP", "OD1", "CG"), ("ASP", "OD2", "CG"), ("GLU", "OE1", "CD"), ("GLU", "OE2", "CD")):
        pair, = hbonds(build(ammonium, carbonyl(2.8, resname, 20, atom=atom, carbon=carbon)))
        assert pair["a"]["name"] == "NZ" and pair["b"]["name"] == atom and pair["method"] == "candidate"
        assert "direction" not in pair["assumptions"]
    # Cations do not accept, and deprotonated carboxylates do not donate to each other.
    other = ("LYS", 6, {"NZ": (2.8, 0, 0), "CE": (3.3, 1.4, 0)})
    assert not hbonds(build(ammonium, other))
    acid = ("ASP", 5, {"OD1": (0, 0, 0), "CG": (-1.25, 0, 0)})
    assert not hbonds(build(acid, carbonyl(2.5, "GLU", 20, atom="OE1", carbon="CD")))
    # Unless a hydrogen is present, or the residue name states the protonation.
    acid[2]["HD1"] = (0.97, 0, 0)
    pair, = hbonds(build(acid, carbonyl(2.5, "GLU", 20, atom="OE1", carbon="CD")))
    assert pair["method"] == "explicit" and pair["a"]["resname"] == "ASP"
    named = ("ASH", 5, {"OD2": (0, 0, 0), "CG": (-0.6, -1.2, 0)})
    assert hbonds(build(named, carbonyl(2.6, "GLU", 20, atom="OE1", carbon="CD")))[0]["a"]["resname"] == "ASH"


def test_sulfur_roles():
    methionine = ("MET", 5, {"SD": (0, 0, 0), "CG": (-1.0, 1.5, 0), "CE": (-1.0, -1.5, 0)})
    assert not hbonds(build(methionine, carbonyl(3.3)))  # a thioether has no hydrogen
    disulfide = [("CYS", 5, {"SG": (0, 0, 0), "CB": (-0.6, -1.7, 0)}), ("CYS", 9, {"SG": (-1.0, 1.8, 0), "CB": (-2.7, 1.8, 0)})]
    assert not hbonds(build(*disulfide, carbonyl(3.3)))
    thiol = ("CYS", 5, {"SG": (0, 0, 0), "CB": (-0.6, -1.7, 0)})
    pair, = hbonds(build(thiol, carbonyl(3.3)))
    assert set(pair["assumptions"]) == {"sulfur", "rotatable_hydrogen"}


@pytest.mark.parametrize("resname, bridge, carbon", [("SEP", "OG", "CB"), ("TPO", "OG1", "CB"), ("PTR", "OH", "CZ")])
def test_phosphorylated_side_chains_accept_but_do_not_donate(resname, bridge, carbon):
    modified = (resname, 5, {bridge: (0, 0, 0), carbon: (-0.8, 1.15, 0), "P": (-0.8, -1.4, 0)}, dict(het=True))
    assert not hbonds(build(modified, carbonyl(2.8)))
    amide = [("GLY", 19, {"C": (3.6, 1.15, 0)}), ("ALA", 20, {"N": (2.9, 0, 0), "CA": (3.6, -1.15, 0)})]
    assert names(hbonds(build(modified, *amide))) == [("ALA.N", f"{resname}.{bridge}")]


def test_unlisted_modified_residue_keeps_its_backbone_and_hides_its_side_chain():
    donor = [("GLY", 4, {"C": (-0.7, 1.15, 0)}),
             ("XYZ", 5, {"N": (0, 0, 0), "CA": (-0.7, -1.15, 0), "OX1": (0, -5, 0)}, dict(het=True))]
    side = ("GLY", 21, {"O": (2.8, -5, 0), "C": (4.03, -5, 0)})
    assert names(hbonds(build(*donor, carbonyl(2.9), side))) == [("XYZ.N", "GLY.O")]
    assert ("XYZ.OX1", "GLY.O") in names(hbonds(build(*donor, carbonyl(2.9), side), include_unverified=True))


def test_nucleotides_follow_base_chemistry():
    guanine_n1 = ("DG", 5, {"N1": (0, 0, 0), "C2": (-0.75, 1.15, 0), "C6": (-0.75, -1.15, 0)})
    cytosine_n3 = ("DC", 20, {"N3": (2.9, 0, 0), "C2": (3.6, 1.15, 0), "C4": (3.6, -1.15, 0)}, dict(chain="B"))
    pair, = hbonds(build(guanine_n1, cytosine_n3))
    assert (pair["a"]["name"], pair["b"]["name"], pair["method"]) == ("N1", "N3", "calculated")
    assert pair["category"] == "nucleic-nucleic"
    # Phosphate oxygens accept only: two of them never form a pair.
    phosphate = lambda n, x: ("DA", n, {"OP1": (x, 0, 0), "P": (x + (1.5 if x else -1.5), 0, 0)})
    assert not hbonds(build(phosphate(5, 0), phosphate(20, 2.8)))


def test_unknown_ligand_is_not_classified():
    ligand = ("LIG", 90, {"O1": (2.9, 0, 0), "C1": (4.1, 0, 0), "F1": (4.8, 1.2, 0)}, dict(het=True))
    st = build(*planar_donor(), ligand)
    assert not hbonds(st)
    pair, = hbonds(st, include_unverified=True)
    assert pair["method"] == "unverified" and "ligand_chemistry" in pair["assumptions"]
    # Explicit hydrogens settle the ligand: O1-H donates, and C-F stays out.
    known = ("LIG", 90, {"O1": (2.8, 0, 0), "C1": (3.4, 1.3, 0), "HO": (1.83, 0, 0)}, dict(het=True))
    pair, = hbonds(build(("GLY", 5, {"O": (0, 0, 0), "C": (-1.23, 0, 0)}), known))
    assert pair["a"]["resname"] == "LIG" and pair["method"] == "explicit"


def test_ligand_quaternary_nitrogen_has_no_role_and_checked_ligands_do():
    methyls = {"N1": (2.9, 0, 0), "C1": (3.4, 1.4, 0), "C2": (3.4, -1.4, 0), "C3": (3.4, 0, 1.4), "C4": (3.4, 0, -1.4)}
    st = build(*planar_donor(), ("NQ4", 90, methyls, dict(het=True)))
    assert not hbonds(st, include_unverified=True)
    sulfate = ("SO4", 90, {"O1": (2.9, 0, 0), "S": (4.4, 0, 0)}, dict(het=True))
    pair, = hbonds(build(*planar_donor(), sulfate))
    assert pair["method"] == "calculated" and pair["category"] == "backbone-ligand"
    assert set(_CHECKED_DONORS) <= set(_CHECKED_ACCEPTORS)


def test_substituted_hydroxyl_of_a_glycan_is_no_longer_a_donor():
    free = ("NAG", 90, {"O4": (0, 0, 0), "C4": (-0.6, -1.3, 0)}, dict(het=True))
    assert hbonds(build(free, carbonyl(2.8)))[0]["a"]["name"] == "O4"
    linked = build(free, ("NAG", 91, {"C1": (-0.6, 1.3, 0)}, dict(het=True)), carbonyl(2.8))
    link = gemmi.Connection()
    link.type = gemmi.ConnectionType.Covale
    for end, number, atom in ((link.partner1, 90, "O4"), (link.partner2, 91, "C1")):
        end.chain_name, end.atom_name = "A", atom
        end.res_id.name, end.res_id.seqid = "NAG", gemmi.SeqId(number, " ")
    linked.connections.append(link)
    assert not hbonds(linked)


# -- Structure edge cases --------------------------------------------------------------------------------------


def test_water_bonds_are_candidates():
    water = ("HOH", 90, {"O": (2.8, 0, 0)}, dict(het=True))
    pair, = hbonds(build(("GLY", 5, {"O": (0, 0, 0), "C": (-1.23, 0, 0)}), water))
    assert pair["a"]["resname"] == "HOH" and pair["method"] == "candidate"
    assert pair["assumptions"] == ["water_orientation"] and pair["category"] == "backbone-water"
    pair, = hbonds(build(*planar_donor(), water))
    assert pair["a"]["name"] == "N" and pair["method"] == "calculated"
    pair, = hbonds(build(water, ("HOH", 91, {"O": (5.6, 0, 0)}, dict(het=True))))
    assert "direction" in pair["assumptions"]  # reported once, in one direction


def test_missing_atoms_are_stated():
    lone = ("ALA", 5, {"N": (0, 0, 0)})
    before = ("GLY", 2, {"CA": (20, 20, 20)})
    pair, = hbonds(build(before, lone, carbonyl(2.9)))
    assert pair["method"] == "candidate" and pair["angle"] is None and pair["assumptions"] == ["missing_atoms"]


def test_partial_hydrogens_are_stated():
    serine = ("SER", 5, {"OG": (0, 0, 0), "CB": (-0.6, -1.3, 0), "HB2": (-1.7, -1.3, 0)})
    pair, = hbonds(build(serine, carbonyl(2.8)))
    assert set(pair["assumptions"]) == {"hydrogens_incomplete", "rotatable_hydrogen"}


def test_alternate_locations_are_not_mixed():
    st = build(*planar_donor(), ("GLY", 20, {"O": [("A", (2.9, 0, 0)), ("B", (0, 0, 2.9))], "C": (4.13, 0, 0)}))
    pair, = hbonds(st)
    assert pair["b"]["altloc"] == "A"
    # Conformers A and B do not coexist.
    donor = [("GLY", 4, {"C": (-0.7, 1.15, 0)}), ("ALA", 5, {"N": [("A", (0, 0, 0))], "CA": [("A", (-0.7, -1.15, 0))]})]
    other = lambda alt: ("GLY", 20, {"O": [(alt, (2.9, 0, 0))], "C": [(alt, (4.13, 0, 0))]})
    assert not hbonds(build(*donor, other("B")))
    assert len(hbonds(build(*donor, other("A")))) == 1
    # The hydrogen follows the neighbour that belongs to the same conformer as the donor.
    split = [("GLY", 4, {"C": (-0.7, 1.15, 0)}),
             ("ALA", 5, {"N": [("B", (0, 0, 0))], "CA": [("A", (-0.7, 0, -1.15)), ("B", (-0.7, -1.15, 0))]})]
    assert hbonds(build(*split, carbonyl(2.9)))[0]["angle"] == pytest.approx(180, abs=1e-3)


def test_insertion_codes_identify_separate_residues():
    st = build(*planar_donor(), carbonyl(2.9, number=20, icode="A"),
               ("GLY", 20, {"O": (2.9, 30, 0), "C": (4.1, 30, 0)}))
    pair, = hbonds(st)
    assert (pair["b"]["seq"], pair["b"]["icode"]) == (20, "A")


def test_chains_and_models():
    st = build(*planar_donor(), carbonyl(2.9, chain="B"))
    assert len(hbonds(st, inter_chain=True)) == 1
    second = gemmi.Model(2)
    for chain in build(*planar_donor(number=8), carbonyl(2.9, number=30))[0]:
        second.add_chain(chain)
    st.add_model(second)
    pair, = hbonds(st)  # only the displayed first model
    assert pair["b"]["seq"] == 20
    assert not hbonds(build(*planar_donor(), carbonyl(2.9)), inter_chain=True)


def test_covalently_bound_atoms_are_excluded():
    # LYS NZ bound to a C-terminal carbonyl carbon (isopeptide): N, C, O are 1-3 neighbours.
    st = build(("LYS", 5, {"NZ": (0, 0, 0), "CE": (-0.6, -1.3, 0)}), ("GLY", 76, {"C": (1.33, 0, 0), "O": (1.95, 1.06, 0)}, dict(chain="B")))
    st[0]["A"][0]["NZ"][0].serial, st[0]["B"][0]["C"][0].serial = 1, 3
    st.add_conect(1, 3, 1)
    assert not hbonds(st, acceptor_angle=0, exclude_14=False)


def test_each_pair_is_reported_once():
    # Both hydrogens of an explicit NH2 reach the same oxygen, and both selections contain both atoms.
    donor = ("ASN", 5, {"ND2": (0, 0, 0), "CG": (-1.33, 0, 0), "HD21": (0.8, 0.6, 0), "HD22": (0.8, -0.6, 0)})
    pairs = hbonds(build(donor, carbonyl(2.9)))
    assert len(pairs) == 1
    # Some files record the same atom twice without alternate-location labels.
    twice = planar_donor()
    twice[1][2]["N"] = [("\0", (0, 0, 0)), ("\0", (0.004, 0.002, 0))]
    assert len(hbonds(build(*twice, carbonyl(2.9)))) == 1
    # Two waters sharing a number are still two waters.
    waters = [("HOH", 90, {"O": (2.8 * c, 2.8 * s, 0)}, dict(het=True)) for c, s in ((0.5, 0.8660254), (0.5, -0.8660254))]
    assert len(hbonds(build(("GLY", 5, {"O": (0, 0, 0), "C": (-1.23, 0, 0)}), *waters), cutoff=3.0)) == 2


# -- Criteria --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("delta, found", [(0.0, True), (1e-3, False)])
def test_distance_limits_are_inclusive(delta, found):
    donor = planar_donor()
    donor[1][2]["H"] = (1.0, 0, 0)
    st = build(*donor, carbonyl(3.5 + delta))
    assert bool(hbonds(st)) is found
    near = build(*donor, carbonyl(3.0 + delta))
    assert bool(hbonds(near, h_distance=2.0)) is found
    assert not hbonds(build(*donor, carbonyl(2.19)))  # shorter than any hydrogen bond


@pytest.mark.parametrize("degrees, found", [(119.99, False), (120.0, True), (120.01, True)])
def test_donor_angle_limit(degrees, found):
    t = math.radians(degrees)
    donor = planar_donor()
    donor[1][2]["H"] = (1.0, 0, 0)
    direction = np.array([-math.cos(t), math.sin(t), 0])
    oxygen = np.array([1.0, 0, 0]) + 2.0 * direction
    pairs = hbonds(build(*donor, ("GLY", 20, {"O": oxygen, "C": oxygen + 1.23 * direction})))
    assert bool(pairs) is found
    if found:
        assert pairs[0]["angle"] == pytest.approx(degrees, abs=1e-6)


@pytest.mark.parametrize("degrees, found", [(89.9, False), (90.0, True), (120.0, True)])
def test_acceptor_angle_limit(degrees, found):
    t = math.radians(degrees)
    donor = planar_donor()
    donor[1][2]["H"] = (1.0, 0, 0)
    st = build(*donor, ("GLY", 20, {"O": (3.0, 0, 0), "C": (3.0 - 1.23 * math.cos(t), 1.23 * math.sin(t), 0)}))
    assert bool(hbonds(st)) is found
    assert hbonds(st, acceptor_angle=0)


def test_result_does_not_depend_on_position_or_orientation():
    residues = [*planar_donor(), carbonyl(2.9, y=0.4), histidine()[:1] + (40,) + ({k: np.add(v, AWAY) for k, v in histidine()[2].items()},),
                ("GLY", 60, {"O": AWAY + (2.9, 0.3, 0), "C": AWAY + (4.1, 0.3, 0)})]
    reference = hbonds(build(*residues))
    assert len(reference) == 2
    c, s = math.cos(0.7), math.sin(0.7)
    rotation = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]) @ np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    moved = [(r[0], r[1], {k: rotation @ np.asarray(v, float) + (120, -45, 300) for k, v in r[2].items()}, *r[3:]) for r in residues]
    for a, b in zip(reference, hbonds(build(*moved))):
        assert a["method"] == b["method"]
        assert (a["angle"], a["h_distance"]) == pytest.approx((b["angle"], b["h_distance"]), abs=1e-6)


# -- Reporting -------------------------------------------------------------------------------------------------


def test_every_row_uses_a_documented_method_and_only_placed_hydrogens_have_angles():
    st = build(*planar_donor(), carbonyl(2.9), ("SER", 30, {"OG": (0, 30, 0), "CB": (1.3, 30.6, 0)}),
               ("GLY", 40, {"O": (-1.6, 32.3, 0), "C": (-2.3, 33.3, 0)}), ("LIG", 90, {"O1": (0, 27.1, 0), "C1": (0, 25.9, 0)}, dict(het=True)))
    pairs = hbonds(st, include_unverified=True)
    assert {p["method"] for p in pairs} == {"calculated", "candidate", "unverified"} <= set(METHODS)
    for p in pairs:
        if p["method"] == "candidate":
            assert p["angle"] is None and p["h_distance"] is None and p["assumptions"]
        if p["method"] == "unverified":
            assert "ligand_chemistry" in p["assumptions"]
    summary = summarize_interactions("hbonds", pairs)
    assert sum(summary[m] for m in METHODS) == summary["count"] == len(pairs)


def test_summary_and_api_separate_methods_and_count_hidden_contacts():
    ligand = ("LIG", 90, {"O1": (0, 27.1, 0), "C1": (0, 25.9, 0)}, dict(het=True))
    st = build(*planar_donor(), carbonyl(2.9), ("SER", 30, {"OG": (0, 30, 0), "CB": (1.3, 30.6, 0)}), ligand,
               ("GLY", 40, {"O": (-1.6, 32.3, 0), "C": (-2.3, 33.3, 0)}))
    pairs = hbonds(st)
    summary = summarize_interactions("hbonds", pairs)
    assert (summary["count"], summary["calculated"], summary["candidate"], summary["explicit"], summary["unverified"]) == (2, 1, 1, 0, 0)
    assert (summary["with_angle"], summary["heavy_only"], summary["assumed"]) == (1, 1, 1)
    assert summary["categories"] == {"backbone-backbone": 1, "backbone-sidechain": 1}
    client = TestClient(create_app())
    sid = SESSIONS.open_structure("hb", st)["session_id"]
    try:
        url = f"/api/analysis/{sid}/hbonds"
        default = client.post(url, json={}).json()
        shown = client.post(url, json={"include_unverified": True}).json()
        assert default["summary"]["unverified_hidden"] == 1 and len(default["pairs"]) == 2
        assert shown["summary"]["unverified_hidden"] == 0 and shown["summary"]["unverified"] == 1
        for bad in ({"h_distance": 0}, {"acceptor_angle": 181}, {"include_unverified": "yes"}):
            assert client.post(url, json=bad).status_code == 400
        assert client.post(f"/api/analysis/{sid}/saltbridges", json={"h_distance": 2}).status_code == 400
    finally:
        SESSIONS.delete_session(sid)
        client.close()
