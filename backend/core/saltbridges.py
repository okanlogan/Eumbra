"""Charged groups and their pairing for `core.interactions`.

A salt bridge joins two oppositely charged *groups*. It is listed once, however many atom contacts it has:
- `distance` is the shortest N...O distance between the groups, limited to 4.0 A (Barlow & Thornton 1983,
  J. Mol. Biol. 168:867);
- `centroid_distance` is the distance between the centroids of the charged N or O atoms. It never decides whether
  a pair is listed. It separates `salt_bridge` (centroids within 4.0 A as well) from `n_o_bridge` (Kumar &
  Nussinov 2002, Biophys. J. 83:1595).

Coordinates alone do not show protonation, so every pair carries the state of its less certain group:
- explicit: the charge follows from hydrogens in the file, the residue name, the bonds, or a ligand formal charge;
- standard: ASP, GLU, LYS, ARG, C-termini and listed groups are taken as charged at pH 7, without evidence;
- ambiguous: histidine without hydrogens, or an N-terminus as modelled. Not counted as charged;
- unverified: a ligand group that only looks ionisable.
Formal charges on amino acids are ignored: refinement programs write one template charge on every ASP, GLU, LYS and
ARG of a file (3KBP, 5JJI, 1K32), which is no evidence of protonation. Partial charges (PQR, MOL2) are never read.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import gemmi

from .hbonds import _HIS, _HIS_DONORS, _PROLINE, _STANDARD_SIDE_CHAINS, HBondModel

CUTOFF = 4.0
CENTROID_LIMIT = 4.0
SHORT_CONTACT = 2.2  # closer than any real N...O contact: overlapping atoms
STATES = ("explicit", "standard", "ambiguous", "unverified")
GEOMETRIES = ("salt_bridge", "n_o_bridge", "ion_pair")
_EPS = 1e-9

_CARBOXYLATES = {"ASP": "OD1 OD2", "GLU": "OE1 OE2"}
_C_TERMINI = (("O", "OXT"), ("OT1", "OT2"))
_BACKBONE = {"N", "CA", "C", "O", "OXT", "OT1", "OT2"}
# Residue names that state a neutral side chain (Amber, CHARMM).
_NEUTRAL = {"ASH", "GLH", "ASPP", "GLUP", "LYN", "LSN", "ARN"}

# Groups of modified residues and small molecules, checked against the CCP4 monomer library
# (benchmarks/audit/p1_4). Only oxygens that carry no further bond are part of an acidic group.
_PHOSPHATE = "O1P O2P O3P"
_LISTED: dict[str, tuple[tuple[str, str], ...]] = {
    "SEP": (("phosphate", _PHOSPHATE),), "TPO": (("phosphate", _PHOSPHATE),), "PTR": (("phosphate", _PHOSPHATE),),
    "TYS": (("sulfonate", "O1 O2 O3"),), "OCS": (("sulfonate", "OD1 OD2 OD3"),), "CSD": (("sulfinate", "OD1 OD2"),),
    "KCX": (("carboxylate", "OQ1 OQ2"),), "CGU": (("carboxylate", "OE11 OE12"), ("carboxylate", "OE21 OE22")),
    "MLY": (("ammonium", "NZ"),), "MLZ": (("ammonium", "NZ"),), "M3L": (("ammonium", "NZ"),),
    "SO4": (("sulfate", "O1 O2 O3 O4"),), "PO4": (("phosphate", "O1 O2 O3 O4"),),
    "ACT": (("carboxylate", "O OXT"),), "FMT": (("carboxylate", "O1 O2"),),
    "CIT": (("carboxylate", "O1 O2"), ("carboxylate", "O3 O4"), ("carboxylate", "O5 O6")),
    "FLC": (("carboxylate", "OA1 OA2"), ("carboxylate", "OB1 OB2"), ("carboxylate", "OG1 OG2")),
    "HEM": (("carboxylate", "O1A O2A"), ("carboxylate", "O1D O2D")),
    "MES": (("sulfonate", "O1S O2S O3S"),), "EPE": (("sulfonate", "O1S O2S O3S"),),
    "AMP": (("phosphate", _PHOSPHATE),), "GMP": (("phosphate", _PHOSPHATE),),
    "NAD": (("phosphate", "O1A O2A"), ("phosphate", "O1N O2N")), "FMN": (("phosphate", _PHOSPHATE),),
    "NAP": (("phosphate", "O1A O2A"), ("phosphate", "O1N O2N"), ("phosphate", "O1X O2X O3X")),
    "FAD": (("phosphate", "O1A O2A"), ("phosphate", "O1P O2P")),
}
for _name in ("ADP", "GDP", "ATP", "GTP"):
    _LISTED[_name] = (("phosphate", "O1A O2A"),
                      *((("phosphate", "O1B O2B O3B"),) if _name[1] == "D"
                        else (("phosphate", "O1B O2B"), ("phosphate", "O1G O2G O3G"))))
for _name in ("A", "C", "G", "U", "I", "DA", "DC", "DG", "DT", "DU", "DI"):
    _LISTED[_name] = (("phosphate", "OP1 OP2"), ("phosphate", "O1P O2P"))
_LISTED["NAI"], _LISTED["NDP"] = _LISTED["NAD"], _LISTED["NAP"]
# Oxygens drawn with a double bond to the central atom. The remaining bare oxygens carry the charge.
_DOUBLE_BONDS = {"carboxylate": 1, "c_terminus": 1, "phosphate": 1, "sulfinate": 1, "sulfonate": 2, "sulfate": 2}


@dataclass(frozen=True, slots=True)
class ChargedGroup:
    sign: int
    kind: str
    names: tuple[str, ...]
    atoms: tuple[int, ...]  # every conformer
    state: str
    assumptions: tuple[str, ...] = ()
    complete: bool = True


class ChargeModel:
    """Charged groups of one scene. Residue topology and metal contacts come from the H-bond model."""

    def __init__(self, scene, graph):
        self.scene, self.sites = scene, scene.sites
        self.chem = HBondModel(scene, graph)
        self.groups: list[ChargedGroup] = []
        for ci, chain in enumerate(scene.model):
            for ri, residue in enumerate(chain):
                if not residue.is_water() and len(residue):
                    self._add_residue((ci, ri), residue)

    # -- Helpers ------------------------------------------------------------------------------------------

    def _protons(self, k):
        """Distinct hydrogens bonded to an atom (conformers of one hydrogen count once)."""
        return len({self.sites[h].name for h in self.chem._hydrogens(k)})

    def _degree(self, k):
        return len(self.chem._heavy_neighbors(k))

    def _formal(self, atoms):
        return sum({self.sites[k].name: self.sites[k].atom.charge for k in atoms}.values())

    def _add(self, sign, kind, names, atoms, state, notes=()):
        found = tuple(k for name in names for k in atoms.get(name, ()))
        complete = all(name in atoms for name in names)
        if found:
            notes = (*notes, *(() if complete else ("missing_atoms",)))
            self.groups.append(ChargedGroup(sign, kind, tuple(names), found, state, notes, complete))

    def _add_residue(self, where, residue):
        start = self.scene.offsets[where[0]][where[1]]
        atoms: dict[str, list[int]] = {}
        for k in range(start, start + len(residue)):
            atoms.setdefault(self.sites[k].name, []).append(k)
        site = self.sites[start]
        name, hydrogens = site.resname, where in self.chem.has_hydrogen
        # Files with polar hydrogens only, or backbone N-H only, do not show that an oxygen has none.
        full = hydrogens and any(self.sites[k].element == "C" and self._protons(k) for ks in atoms.values() for k in ks)
        listed = _LISTED.get(name)
        if name in _CARBOXYLATES:
            self._acid("carboxylate", _CARBOXYLATES[name].split(), atoms, full)
        elif name == "LYS":
            self._ammonium("ammonium", "NZ", atoms, hydrogens, most_bonds=1)
        elif name == "ARG":
            self._guanidinium(atoms, hydrogens)
        elif name in _HIS:
            self._imidazolium(site, atoms, hydrogens)
        elif listed:
            for kind, names in listed:
                names = names.split()
                if kind == "ammonium":
                    self._ammonium(kind, names[0], atoms, hydrogens, most_bonds=4)
                elif any(n in atoms for n in names):
                    self._acid(kind, names, atoms, full)
        if self.chem._is_peptide(site) or name in _NEUTRAL:
            self._termini(where, residue, atoms, hydrogens, full)
            atoms = {n: ks for n, ks in atoms.items() if n not in _BACKBONE}
        if not listed and name not in _NEUTRAL and name not in _STANDARD_SIDE_CHAINS:
            self._unlisted(atoms, hydrogens, full)

    # -- Groups -------------------------------------------------------------------------------------------

    def _acid(self, kind, names, atoms, full, state="standard"):
        """Bare oxygens on one central atom. Bonded or protonated ones carry no charge."""
        # An oxygen that gained a bond (ester, glycosidic or phosphodiester link) has left the group.
        names = [n for n in names if n not in atoms or not any(self._degree(k) > 1 for k in atoms[n])]
        bare = [n for n in names if n not in atoms or not any(self._protons(k) for k in atoms[n])]
        if len(bare) <= _DOUBLE_BONDS[kind]:
            return
        complete = all(n in atoms for n in names)
        charged = state == "unverified" and self._formal([k for n in bare for k in atoms.get(n, ())]) < 0
        if complete and (full or charged):
            state = "explicit"
        self._add(-1, kind, bare, atoms, state)

    def _ammonium(self, kind, name, atoms, hydrogens, most_bonds, state="standard", notes=()):
        ks = atoms.get(name)
        if not ks:
            return
        k = ks[0]
        # The bond to carbon exists even when that atom was not modelled.
        heavy, protons = max(self._degree(k), 1), max(self._protons(n) for n in ks)
        if heavy > most_bonds or any(n in self.chem.coordinated for n in ks):
            return  # acylated or otherwise substituted, or bound to a metal through its lone pair
        if heavy + protons >= 4:
            state, notes = "explicit", ()
        elif protons and heavy + protons == 3:
            return  # neutral amine
        elif hydrogens:
            notes = (*notes, "hydrogens_incomplete")
        self._add(1, kind, [name], atoms, state, notes)

    def _guanidinium(self, atoms, hydrogens):
        names = ["NE", "NH1", "NH2"]
        ks = [k for n in names for k in atoms.get(n, ())]
        if any(self._degree(k) > (2 if self.sites[k].name == "NE" else 1) for k in ks):
            return
        protons = sum(max(self._protons(k) for k in atoms[n]) for n in names if n in atoms)
        if protons >= 5:
            self._add(1, "guanidinium", names, atoms, "explicit")
        elif protons != 4 or not all(n in atoms for n in names):  # four hydrogens: neutral guanidine
            self._add(1, "guanidinium", names, atoms, "standard", ("hydrogens_incomplete",) if hydrogens else ())

    def _imidazolium(self, site, atoms, hydrogens):
        names = ["ND1", "NE2"]
        ks = [k for n in names for k in atoms.get(n, ())]
        # A ring nitrogen bound to a metal, a phosphate or carbon uses the lone pair the proton would need.
        if any(k in self.chem.coordinated or self._degree(k) > 2 for k in ks) or self.chem._phosphorylated(site):
            return
        protonated = [n for n in names if n in atoms and any(self._protons(k) for k in atoms[n])]
        named = _HIS_DONORS.get(site.resname)
        if len(protonated) == 2 or (named and len(named) == 2):
            self._add(1, "imidazolium", names, atoms, "explicit")
        elif not protonated and not named:
            self._add(1, "imidazolium", names, atoms, "ambiguous",
                      ("his_protonation", *(("hydrogens_incomplete",) if hydrogens else ())))

    def _termini(self, where, residue, atoms, hydrogens, full):
        for names in _C_TERMINI:
            if names[1] in atoms:
                self._acid("c_terminus", list(names), atoms, full)
        # A label number above 1 shows that earlier residues exist but were not modelled.
        if where not in self.scene.n_termini or "N" not in atoms or (residue.label_seq or 1) > 1:
            return
        proline = self.sites[atoms["N"][0]].resname in _PROLINE
        if self._degree(atoms["N"][0]) > (2 if proline else 1):
            return  # acetylated or cyclised
        self._ammonium("n_terminus", "N", atoms, hydrogens, 2, "ambiguous", ("terminal_protonation",))

    def _unlisted(self, atoms, hydrogens, full):
        """Groups of an unknown residue: charged if the file says so, otherwise only possibly ionisable."""
        members = {k for ks in atoms.values() for k in ks}
        used: set[str] = set()
        for name, ks in atoms.items():
            k = ks[0]
            element, near = self.sites[k].element, self.chem._heavy_neighbors(k)
            if element in ("C", "P", "S"):
                bare = [self.sites[n].name for n in near
                        if n in members and self.sites[n].element == "O" and self._degree(n) == 1]
                kind = {("C", 2): "carboxylate", ("P", 2): "phosphate", ("P", 3): "phosphate", ("P", 4): "phosphate",
                        ("S", 3): "sulfonate", ("S", 4): "sulfate"}.get((element, len(bare)))
                if kind and (element != "C" or len(near) == 3):  # not carbon dioxide
                    used.update(bare)
                    self._acid(kind, bare, atoms, full, "unverified")
                nitrogens = [n for n in near if self.sites[n].element == "N"]
                if element == "C" and len(nitrogens) == 3 and len(near) == 3 and any(self._degree(n) == 1 for n in nitrogens):
                    names = [self.sites[n].name for n in nitrogens]
                    used.update(names)
                    # Guanidines are strong bases, but nitro- and acylguanidines are not. Never assumed.
                    charged = self._formal(nitrogens) > 0
                    self._add(1, "guanidinium", names, atoms, "explicit" if charged else "unverified")
        for name, ks in atoms.items():
            k = ks[0]
            near = self.chem._heavy_neighbors(k)
            if self.sites[k].element != "N" or name in used or any(self.sites[n].element != "C" for n in near):
                continue  # also leaves out nitro groups and N-oxides, whose formal charges cancel
            if self._degree(k) + self._protons(k) >= 4 or self._formal(ks) > 0:
                self._add(1, "ammonium", [name], atoms, "explicit")
            elif not self._protons(k) and not hydrogens and near and k not in self.chem.coordinated and all(
                    math.dist(self.chem.xyz[k], self.chem.xyz[n]) >= 1.43 for n in near):
                # Single C-N bonds only: amides (1.33 A) and anilines (1.40 A) are shorter.
                self._add(1, "ammonium", [name], atoms, "unverified")

    # -- Pairs --------------------------------------------------------------------------------------------

    def centroid(self, group: ChargedGroup, k: int):
        """Centroid of the group in the conformer of atom `k`, or None if an atom is missing."""
        if not group.complete:
            return None
        wanted, points = self.sites[k].altloc, []
        for name in group.names:
            same = [n for n in group.atoms if self.sites[n].name == name]
            best = min(same, key=lambda n: (self.sites[n].altloc != wanted, bool(self.sites[n].altloc), -self.sites[n].atom.occ, n))
            if self.sites[best].altloc not in ("", wanted) and wanted:
                return None
            points.append(self.chem.xyz[best])
        return tuple(sum(c) / len(points) for c in zip(*points))

    def describe(self, acid: ChargedGroup, base: ChargedGroup, x: int, y: int, distance: float, contacts: int) -> dict:
        ends = self.centroid(acid, x), self.centroid(base, y)
        centroid = math.dist(*ends) if None not in ends else None
        notes = list(dict.fromkeys((*acid.assumptions, *base.assumptions)))
        if distance < SHORT_CONTACT:
            notes.append("short_contact")
        if distance > CUTOFF + _EPS:
            geometry = "ion_pair"
        elif centroid is None:
            geometry = None
        else:
            geometry = "salt_bridge" if centroid <= CENTROID_LIMIT + _EPS else "n_o_bridge"
        return dict(a=self.sites[x].describe(), b=self.sites[y].describe(), distance=distance,
                    centroid_distance=centroid, atom_contacts=contacts, geometry=geometry,
                    state=max(acid.state, base.state, key=STATES.index), a_group=acid.kind, b_group=base.kind,
                    assumptions=notes)


def options_needed(pair: dict) -> set[str]:
    """Request options without which a pair of uncertain charge is not listed."""
    needed = set()
    if "his_protonation" in pair["assumptions"]:
        needed.add("include_his")
    if pair["state"] == "unverified" or "terminal_protonation" in pair["assumptions"]:
        needed.add("include_unverified")
    return needed


def find_salt_bridges(scene, graph, left, right, *, cutoff, excluded, include_his, include_unverified) -> list[dict]:
    """One row per pair of oppositely charged groups. `excluded(x, y)` rejects single atom pairs."""
    model = ChargeModel(scene, graph)
    sites, owner = scene.sites, {}
    for g, group in enumerate(model.groups):
        shown = group.state in ("explicit", "standard") or (
            include_his if group.kind == "imidazolium" else include_unverified)
        if shown:
            owner.update(dict.fromkeys(group.atoms, g))
    if not owner:
        return []
    eligible = left * False
    eligible[list(owner)] = True
    left, right = left & eligible, right & eligible
    if not left.any() or not right.any():
        return []
    best: dict[tuple[int, int], tuple[float, int, int]] = {}
    contacts: dict[tuple[int, int], set] = {}
    for i, j, dist in scene.neighbors(cutoff + _EPS, left, right):
        for x, y, d in zip(i.tolist(), j.tolist(), dist.tolist()):
            if d > cutoff + _EPS or model.groups[owner[x]].sign == model.groups[owner[y]].sign:
                continue
            if model.groups[owner[x]].sign > 0:
                x, y = y, x
            # A bridge joins two residues, so skip a side chain near its own carboxylate.
            if sites[x].residue == sites[y].residue or excluded(x, y):
                continue
            pair = owner[x], owner[y]
            contacts.setdefault(pair, set()).add((sites[x].name, sites[y].name))
            if pair not in best or (d, x, y) < best[pair]:
                best[pair] = d, x, y
    return [model.describe(model.groups[p], model.groups[q], x, y, d, len(contacts[p, q]))
            for (p, q), (d, x, y) in sorted(best.items())]
