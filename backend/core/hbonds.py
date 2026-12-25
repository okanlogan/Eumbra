"""Hydrogen-bond chemistry and geometry for `core.interactions`.

Hydrogens present in the file are used as they are, whether they were determined experimentally or modelled:
the file does not say which. A missing hydrogen is placed only where the heavy atoms fix its
position (amide, guanidinium, indole, ring N-H). Rotatable (hydroxyl, thiol, ammonium) and water
hydrogens stay undetermined: such a pair is kept as a candidate, without an angle, if some
allowed hydrogen position satisfies the criteria. Structure coordinates are never modified.

Criteria: H...A <= 2.5 A and D-H...A >= 120 deg (Baker & Hubbard 1984, Prog. Biophys. Mol. Biol. 44:97)
within D...A <= 3.5 A, and an angle of at least 90 deg at the acceptor (McDonald & Thornton 1994,
J. Mol. Biol. 238:777). Charge states are the usual ones at neutral pH unless residue names or explicit
hydrogens say otherwise. Everything that rests on such a choice is listed in `assumptions`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math

import gemmi

CUTOFF = 3.5
H_DISTANCE = 2.5
ANGLE = 120.0
ACCEPTOR_ANGLE = 90.0
# Shorter than any known strong hydrogen bond (O...O about 2.4 A): a clash or overlapping models.
MIN_DISTANCE = 2.2
METAL_DISTANCE = 2.8

_BOND = {"N": 1.01, "O": 0.97, "S": 1.34}  # nuclear D-H lengths, Angstrom
_TETRA = math.radians(109.5)

# Donor kinds. The number of heavy neighbours decides whether the hydrogen can still be present.
PLANAR = "planar"    # one H on the outer bisector of two neighbours
AMINO = "amino"      # sp2 NH2: two H in the plane of the neighbouring group
ROTOR = "rotor"      # freely rotating OH, SH, NH3+
AMMONIUM = "ammonium"  # sp3 N+ with two or three heavy neighbours
WATER = "water"

_STANDARD_DONORS = {
    ("ARG", "NE"): PLANAR, ("ARG", "NH1"): AMINO, ("ARG", "NH2"): AMINO,
    ("ASN", "ND2"): AMINO, ("GLN", "NE2"): AMINO, ("TRP", "NE1"): PLANAR, ("LYS", "NZ"): ROTOR,
    ("SER", "OG"): ROTOR, ("THR", "OG1"): ROTOR, ("TYR", "OH"): ROTOR, ("CYS", "SG"): ROTOR,
    # Protonation states named explicitly by force fields.
    ("ASH", "OD2"): ROTOR, ("GLH", "OE2"): ROTOR, ("LYN", "NZ"): ROTOR,
}
_STANDARD_ACCEPTORS = {
    "ASN": "OD1", "GLN": "OE1", "ASP": "OD1 OD2", "GLU": "OE1 OE2", "SER": "OG", "THR": "OG1",
    "TYR": "OH", "CYS": "SG", "MET": "SD", "ASH": "OD1 OD2", "GLH": "OE1 OE2", "LYN": "NZ",
    "CYM": "SG", "CYX": "SG", "TYM": "OH",
}
_HIS_DONORS = {"HID": {"ND1"}, "HSD": {"ND1"}, "HIE": {"NE2"}, "HSE": {"NE2"},
               "HIP": {"ND1", "NE2"}, "HSP": {"ND1", "NE2"}}
_HIS = {"HIS", *_HIS_DONORS}

# Modified residues and small molecules whose chemistry was checked against the CCP4 monomer library
# (benchmarks/audit/p1_3). Anything else needs explicit hydrogens or stays unverified.
_CHECKED_DONORS = {
    "HYP": {"OD1": ROTOR}, "CSO": {"OD": ROTOR}, "KCX": {"NZ": PLANAR}, "ALY": {"NZ": PLANAR},
    "MLZ": {"NZ": AMMONIUM}, "MLY": {"NZ": AMMONIUM},
    "GOL": {"O1": ROTOR, "O2": ROTOR, "O3": ROTOR}, "EDO": {"O1": ROTOR, "O2": ROTOR},
    "NAG": {"N2": PLANAR, "O1": ROTOR, "O3": ROTOR, "O4": ROTOR, "O6": ROTOR},
}
_CHECKED_ACCEPTORS = {
    "SEP": "OG O1P O2P O3P", "TPO": "OG1 O1P O2P O3P", "PTR": "OH O1P O2P O3P", "TYS": "OH O1 O2 O3",
    "HYP": "OD1", "CSO": "OD", "OCS": "OD1 OD2 OD3", "CSD": "OD1 OD2", "KCX": "OQ1 OQ2", "ALY": "OH",
    "CGU": "OE11 OE12 OE21 OE22", "PCA": "OE", "MLZ": "", "MLY": "", "M3L": "", "MSE": "",
    "SO4": "O1 O2 O3 O4", "PO4": "O1 O2 O3 O4", "ACT": "O OXT", "GOL": "O1 O2 O3", "EDO": "O1 O2",
    "NAG": "O1 O3 O4 O5 O6 O7",
}
for _name in ("MAN", "BMA", "GLC", "BGC", "GAL", "GLA"):
    _CHECKED_DONORS[_name] = dict.fromkeys(("O1", "O2", "O3", "O4", "O6"), ROTOR)
    _CHECKED_ACCEPTORS[_name] = "O1 O2 O3 O4 O5 O6"

_BASES = {
    "A": ({"N6": AMINO}, "N1 N3 N7"), "G": ({"N1": PLANAR, "N2": AMINO}, "O6 N3 N7"),
    "C": ({"N4": AMINO}, "O2 N3"), "U": ({"N3": PLANAR}, "O2 O4"),
}
_BASES["T"] = _BASES["U"]
_SUGAR_ACCEPTORS = "OP1 OP2 OP3 O1P O2P O3P O2' O3' O4' O5' O2* O3* O4* O5*"
_SUGAR_DONORS = dict.fromkeys(("O2'", "O3'", "O5'", "O2*", "O3*", "O5*"), ROTOR)
_NUCLEOTIDES = {"A": "A", "G": "G", "C": "C", "U": "U", "DA": "A", "DG": "G", "DC": "C", "DT": "T", "DU": "U",
                "AMP": "A", "ADP": "A", "ATP": "A", "GMP": "G", "GDP": "G", "GTP": "G"}
_PHOSPHATES = " O1A O2A O3A O1B O2B O3B O1G O2G O3G"
for _name, _base in _NUCLEOTIDES.items():
    _donors, _acceptors = _BASES[_base]
    _CHECKED_DONORS[_name] = {**_SUGAR_DONORS, **_donors}
    _CHECKED_ACCEPTORS[_name] = f"{_acceptors} {_SUGAR_ACCEPTORS}" + (_PHOSPHATES if len(_name) == 3 else "")

_CHECKED_ACCEPTORS = {name: frozenset(atoms.split()) for name, atoms in _CHECKED_ACCEPTORS.items()}
_STANDARD_ACCEPTORS = {name: frozenset(atoms.split()) for name, atoms in _STANDARD_ACCEPTORS.items()}
_STANDARD_SIDE_CHAINS = {"ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "ILE", "LEU", "LYS", "MET",
                         "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL", *_STANDARD_ACCEPTORS, *_HIS}
_PROLINE = {"PRO", "HYP"}  # ring nitrogen: no amide hydrogen inside a chain

# explicit: hydrogen present in the file. calculated: placed from heavy atoms. candidate: position unknown.
# unverified: donor and acceptor not established. The same codes appear in the API, the panel and the CSV.
METHODS = ("explicit", "calculated", "candidate", "unverified")


@dataclass(frozen=True, slots=True)
class Role:
    """`verified` is False when the chemistry of the residue is unknown and it has no hydrogens."""

    kind: str = ""
    verified: bool = True
    assumptions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Match:
    donor: int
    acceptor: int
    method: str
    angle: float | None = None
    h_distance: float | None = None
    assumptions: tuple[str, ...] = field(default=())


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _unit(a):
    length = math.sqrt(_dot(a, a))
    return (a[0] / length, a[1] / length, a[2] / length) if length > 1e-6 else None


def _along(origin, direction, length):
    return tuple(o + length * d for o, d in zip(origin, direction))


def _angle(a, b, c):
    """Angle a-b-c in degrees, or None for coincident points."""
    u, v = _sub(a, b), _sub(c, b)
    if _dot(u, u) < 1e-12 or _dot(v, v) < 1e-12:
        return None
    w = _cross(u, v)
    return math.degrees(math.atan2(math.sqrt(_dot(w, w)), _dot(u, v)))


class HBondModel:
    """Donor and acceptor roles of one scene, evaluated on demand and cached per atom."""

    def __init__(self, scene, graph, *, angle=ANGLE, h_distance=H_DISTANCE, acceptor_angle=ACCEPTOR_ANGLE):
        self.scene, self.graph, self.sites = scene, graph, scene.sites
        self.xyz = [tuple(p) for p in scene.xyz.tolist()]
        self.min_angle, self.max_h, self.min_acceptor_angle = angle, h_distance, acceptor_angle
        self._donors: dict[int, Role | None] = {}
        self._acceptors: dict[int, Role | None] = {}
        self.has_hydrogen = {s.residue for s in self.sites if s.atom.is_hydrogen()}
        self.coordinated = self._metal_bound()
        self._peptide: dict[tuple[int, int], bool] = {}

    def _metal_bound(self) -> set[int]:
        metals = [k for k, s in enumerate(self.sites) if s.atom.element.is_metal]
        if not metals:
            return set()
        from scipy.spatial import cKDTree

        soft = [k for k, s in enumerate(self.sites) if s.element in ("N", "S")]
        if not soft:
            return set()
        hits = cKDTree(self.scene.xyz[soft]).query_ball_point(self.scene.xyz[metals], METAL_DISTANCE)
        return {soft[i] for near in hits for i in near}

    # -- Topology -----------------------------------------------------------------------------------------

    def _hydrogens(self, k):
        return [n for n in self.graph[k] if self.sites[n].atom.is_hydrogen()]

    def _heavy_neighbors(self, k, partner=None):
        """One conformer per bonded heavy atom, preferring those that coexist with `k` and `partner`."""
        wanted = {self.sites[k].altloc, self.sites[partner].altloc if partner is not None else ""} - {""}
        best = {}
        for n in self.graph[k]:
            s = self.sites[n]
            if s.atom.is_hydrogen() or s.atom.element.is_metal:
                continue
            rank = (bool(s.altloc) and bool(wanted) and s.altloc not in wanted, -s.atom.occ, s.altloc)
            key = s.residue[0], s.seq, s.icode, s.name
            if key not in best or rank < best[key][0]:
                best[key] = rank, n
        return [n for _, n in best.values()]

    def _is_peptide(self, site):
        """Amino acid, or an unlisted residue bonded into a chain through its backbone."""
        known = self._peptide.get(site.residue)
        if known is None:
            known = gemmi.find_tabulated_residue(site.resname).is_amino_acid() or site.resname in _STANDARD_SIDE_CHAINS
            if not known:
                start = self.scene.offsets[site.residue[0]][site.residue[1]]
                size = len(self.scene.model[site.residue[0]][site.residue[1]])
                for k in range(start, start + size):
                    end = {"N": "C", "C": "N"}.get(self.sites[k].name)
                    if end and any(self.sites[n].name == end and self.sites[n].residue != site.residue
                                   for n in self.graph[k]):
                        known = True
                        break
            self._peptide[site.residue] = known
        return known

    # -- Roles --------------------------------------------------------------------------------------------

    def donor(self, k: int) -> Role | None:
        if k not in self._donors:
            self._donors[k] = self._donor(k)
        return self._donors[k]

    def acceptor(self, k: int) -> Role | None:
        if k not in self._acceptors:
            self._acceptors[k] = self._acceptor(k)
        return self._acceptors[k]

    def _donor(self, k):
        s = self.sites[k]
        if self._hydrogens(k):
            return Role("explicit", assumptions=("sulfur",) if s.element == "S" else ())
        if s.element == "F" or s.atom.charge < 0 or k in self.coordinated:
            return None
        heavy = self._heavy_neighbors(k)
        notes = ["hydrogens_incomplete"] if s.residue in self.has_hydrogen else []
        if self.scene.is_water(k):
            return Role(WATER, assumptions=tuple(notes))
        peptide = self._is_peptide(s)
        if peptide and s.name == "N":
            return self._backbone_donor(k, heavy, notes)
        if peptide and s.name in ("O", "OXT"):
            return None
        if s.resname in _HIS and s.name in ("ND1", "NE2"):
            return self._histidine_donor(k, heavy, notes)
        kind = _STANDARD_DONORS.get((s.resname, s.name)) or _CHECKED_DONORS.get(s.resname, {}).get(s.name)
        if kind is None:
            if s.resname in _STANDARD_SIDE_CHAINS or s.resname in _CHECKED_ACCEPTORS:
                return None
            # Unknown chemistry. Explicit hydrogens elsewhere in the residue show that this atom has none.
            full = len(heavy) >= (4 if s.element == "N" else 2)
            return None if full or s.residue in self.has_hydrogen else Role(ROTOR, verified=False)
        # A substituted atom (disulfide, glycosidic or phosphate link, thioether) has no hydrogen left.
        if len(heavy) > {PLANAR: 2, AMINO: 1, ROTOR: 1, AMMONIUM: 3}[kind]:
            return None
        if s.element == "S":
            notes.append("sulfur")
        return Role(kind, assumptions=tuple(notes))

    def _backbone_donor(self, k, heavy, notes):
        s = self.sites[k]
        if len(heavy) >= 3:
            return None
        outside = any(self.sites[n].residue != s.residue for n in heavy)
        if s.resname in _PROLINE and (outside or s.residue not in self.scene.n_termini):
            return None
        if outside or (len(heavy) == 2 and s.resname not in _PROLINE):
            return Role(PLANAR, assumptions=tuple(notes))  # amide, including acetylated and lactam nitrogen
        if s.residue in self.scene.n_termini:
            kind = AMMONIUM if s.resname in _PROLINE else ROTOR
            return Role(kind, assumptions=(*notes, "terminal_amine"))
        return Role(PLANAR, assumptions=tuple(notes))  # the preceding residue is missing

    def _histidine_state(self, k):
        """Return (donor, acceptor, known) for a ring nitrogen without its own explicit hydrogen."""
        s = self.sites[k]
        ring = [n for n in self._residue_atoms(s) if self.sites[n].name in ("ND1", "NE2")
                and self.sites[n].name != s.name]
        if any(self._hydrogens(n) for n in ring):
            return False, True, True
        named = _HIS_DONORS.get(s.resname)
        if named and not self._phosphorylated(s):
            return s.name in named, s.name not in named, True
        if any(n in self.coordinated or len(self._heavy_neighbors(n)) > 2 for n in ring):
            return True, False, True  # the other nitrogen is bound to a metal or substituted
        return True, True, False

    def _residue_atoms(self, s):
        start = self.scene.offsets[s.residue[0]][s.residue[1]]
        return range(start, start + len(self.scene.model[s.residue[0]][s.residue[1]]))

    def _phosphorylated(self, s):
        # The PDB component HIP is phosphohistidine, while Amber uses HIP for protonated HIS.
        return any(self.sites[n].element == "P" for n in self._residue_atoms(s))

    def _histidine_donor(self, k, heavy, notes):
        donor, _, known = self._histidine_state(k)
        if not donor or len(heavy) > 2:
            return None
        return Role(PLANAR, assumptions=(*notes, *(() if known else ("his_tautomer",))))

    def _acceptor(self, k):
        s = self.sites[k]
        if s.atom.charge > 0 or (s.element == "N" and (self._hydrogens(k) or k in self.coordinated)):
            return None
        sulfur = ("sulfur",) if s.element == "S" else ()
        if self.scene.is_water(k):
            return Role()
        peptide = self._is_peptide(s)
        if peptide and s.name in ("N", "O", "OXT"):
            return None if s.name == "N" else Role()
        if s.resname in _HIS and s.name in ("ND1", "NE2"):
            _, acceptor, known = self._histidine_state(k)
            if not acceptor or len(self._heavy_neighbors(k)) > 2:
                return None
            return Role(assumptions=() if known else ("his_tautomer",))
        names = _STANDARD_ACCEPTORS.get(s.resname)
        if names is None:
            names = _CHECKED_ACCEPTORS.get(s.resname)
        if names is not None or s.resname in _STANDARD_SIDE_CHAINS:
            return Role(assumptions=sulfur) if s.name in (names or ()) else None
        if s.residue in self.has_hydrogen:
            # With explicit hydrogens the coordination number settles oxygen and two-coordinate nitrogen.
            bonds = len(self._heavy_neighbors(k)) + len(self._hydrogens(k))
            if s.element == "O" or (s.element == "N" and bonds <= 2):
                return Role()
        if s.element == "N" and len(self._heavy_neighbors(k)) >= 4:
            return None
        return Role(verified=False)

    # -- Geometry -----------------------------------------------------------------------------------------

    def _placed(self, k, kind, partner):
        """Positions of hydrogens fixed by the heavy atoms, or None if those atoms are missing."""
        origin = self.xyz[k]
        length = _BOND[self.sites[k].element]
        neighbors = self._heavy_neighbors(k, partner)
        units = [u for u in (_unit(_sub(self.xyz[n], origin)) for n in neighbors) if u]
        if kind == AMINO:
            if len(units) != 1:
                return None
            # In the plane of the sp2 carbon, 120 deg from the C-N bond.
            center = neighbors[0]
            for n in self._heavy_neighbors(center, partner):
                if n == k:
                    continue
                side = _sub(self.xyz[n], self.xyz[center])
                along = _dot(side, units[0])
                flat = _unit(tuple(x - along * u for x, u in zip(side, units[0])))
                if flat:
                    return [_along(origin, tuple(-0.5 * u + sign * math.sqrt(3) / 2 * f
                                                 for u, f in zip(units[0], flat)), length) for sign in (1, -1)]
            return None
        if len(units) < 2:
            return None
        away = _unit(tuple(-sum(c) for c in zip(*units)))
        if away is None:
            return None
        if kind == AMMONIUM and len(units) == 2:
            normal = _unit(_cross(*units))
            if normal is None:
                return None
            c, s = math.cos(_TETRA / 2), math.sin(_TETRA / 2)
            return [_along(origin, tuple(c * a + sign * s * n for a, n in zip(away, normal)), length)
                    for sign in (1, -1)]
        return [_along(origin, away, length)]

    def _acceptor_open(self, point, acceptor, donor):
        """Require the hydrogen (or donor) to approach the acceptor from its lone-pair side."""
        if self.min_acceptor_angle <= 0:
            return True
        for n in self._heavy_neighbors(acceptor, donor):
            angle = _angle(point, self.xyz[acceptor], self.xyz[n])
            if angle is not None and angle < self.min_acceptor_angle - 1e-9:
                return False
        return True

    def _best(self, donor, acceptor, hydrogens):
        a, best = self.xyz[acceptor], None
        for h in hydrogens:
            angle = _angle(self.xyz[donor], h, a)
            if angle is None or angle < self.min_angle - 1e-9:
                continue
            distance = math.dist(h, a)
            if distance <= self.max_h + 1e-9 and self._acceptor_open(h, acceptor, donor):
                if best is None or angle > best[0]:
                    best = angle, distance
        return best

    def _reachable(self, donor, acceptor):
        """Can a hydrogen on the donor's rotation cone meet the criteria? None if the cone is unknown."""
        neighbors = self._heavy_neighbors(donor, acceptor)
        if len(neighbors) != 1:
            return None
        apex = _angle(self.xyz[neighbors[0]], self.xyz[donor], self.xyz[acceptor])
        if apex is None:
            return None
        bond, reach = _BOND[self.sites[donor].element], math.dist(self.xyz[donor], self.xyz[acceptor])
        tilt = abs(math.radians(apex) - _TETRA)
        h_a = math.sqrt(max(0.0, bond * bond + reach * reach - 2 * bond * reach * math.cos(tilt)))
        if h_a < 1e-6:
            return False
        cosine = (bond * bond + h_a * h_a - reach * reach) / (2 * bond * h_a)
        angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
        return angle >= self.min_angle - 1e-9 and h_a <= self.max_h + 1e-9

    def _evaluate(self, donor, acceptor) -> Match | None:
        d, a = self.donor(donor), self.acceptor(acceptor)
        if d is None or a is None:
            return None
        notes = dict.fromkeys((*d.assumptions, *a.assumptions))
        verified = d.verified and a.verified
        if not verified:
            notes["ligand_chemistry"] = None

        def match(method, best=(None, None)):
            return Match(donor, acceptor, method if verified else "unverified", *best, tuple(notes))

        if d.kind == "explicit":
            hs = [self.xyz[h] for h in self._hydrogens(donor)
                  if not self.sites[h].altloc or not self.sites[acceptor].altloc
                  or self.sites[h].altloc == self.sites[acceptor].altloc]
            best = self._best(donor, acceptor, hs)
            return match("explicit", best) if best else None
        if d.kind in (PLANAR, AMINO, AMMONIUM) and d.verified:
            hs = self._placed(donor, d.kind, acceptor)
            if hs is not None:
                best = self._best(donor, acceptor, hs)
                return match("calculated", best) if best else None
            notes["missing_atoms"] = None
        elif d.kind == WATER:
            notes["water_orientation"] = None
        elif d.verified:
            reachable = self._reachable(donor, acceptor)
            if reachable is False:
                return None
            notes["missing_atoms" if reachable is None else "rotatable_hydrogen"] = None
        return match("candidate") if self._acceptor_open(self.xyz[donor], acceptor, donor) else None

    def match(self, i: int, j: int) -> Match | None:
        """Best description of the pair, or None. Each pair is reported once, in one direction."""
        found = [m for m in (self._evaluate(i, j), self._evaluate(j, i)) if m]
        if not found:
            return None
        best = min(found, key=lambda m: (METHODS.index(m.method), len(m.assumptions), -(m.angle or 0.0)))
        if len(found) == 2 and best.method != "explicit":
            # Either atom could donate, so the listed direction is a choice.
            best = Match(best.donor, best.acceptor, best.method, best.angle, best.h_distance,
                         (*best.assumptions, "direction"))
        return best

    def group(self, k: int) -> str:
        s = self.sites[k]
        if self.scene.is_water(k):
            return "water"
        if s.resname in _NUCLEOTIDES and len(s.resname) < 3:
            return "nucleic"
        if self._is_peptide(s):
            return "backbone" if s.name in ("N", "O", "OXT") else "sidechain"
        return "ligand"
