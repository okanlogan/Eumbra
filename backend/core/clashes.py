"""Built-in steric clash detection for `core.interactions`.

overlap = r(a) + r(b) - distance. A pair is listed from 0.4 A, the limit of a "serious clash" in MolProbity
(Word et al. 1999, J. Mol. Biol. 285:1711; Williams et al. 2018, Protein Sci. 27:293).

Radii, bond exclusions and hydrogen-bond limits follow Probe (rlabduke/probe f3e0fad, atomprops.h and probe.c):
- radii depend on element and surroundings: C 1.70, aromatic C 1.75, carbonyl C 1.65, H 1.22, polar or aromatic H 1.05, ionic metals;
- pairs up to three bonds apart are left out, up to four if one of the atoms is a hydrogen;
- water-water contacts and atoms with an occupancy below 0.02 are left out;
- a contact counts only where the two surfaces meet in the open. Where a bonded neighbour covers the spot, or a third
  atom reaches deeper into it, nothing is reported (Probe's dots, here Fibonacci points at the same density);
- a hydrogen bond may overlap by 0.6 A, or 0.8 A between opposite charges, before the rest counts as a clash.

`heavy` compares heavy atoms only. Most real clashes involve hydrogens, so it finds few of them and has no
Clashscore. `all_atom` applies the rules to the hydrogens of the file. It is an approximation of Probe and has no
Clashscore either. The Clashscore comes from Probe itself (`engines.molprobity`).
"""

from __future__ import annotations

from itertools import groupby

import gemmi
import numpy as np

from .hbonds import HBondModel

OVERLAP = 0.4
SEVERE = 0.6
METHODS = ("heavy", "all_atom")
HBOND_LIMIT, CHARGED_HBOND_LIMIT = 0.6, 0.8
HBOND_HEAVY = 2.4  # shortest strong hydrogen bonds between heavy atoms, Angstrom
MIN_OCCUPANCY = 0.02
_EPS = 1e-9

RADII = {
    "H": 1.22, "D": 1.22, "C": 1.70, "N": 1.55, "O": 1.40, "P": 1.80, "S": 1.80, "AS": 2.00, "SE": 1.90, "F": 1.30,
    "CL": 1.77, "BR": 1.95, "I": 2.10, "B": 0.20, "SI": 2.10, "HE": 1.60, "NE": 1.60, "AR": 1.89, "KR": 2.01, "XE": 2.18,
    # Metals as ions (Pauling, Shannon).
    "LI": 0.60, "NA": 0.95, "AL": 0.50, "K": 1.33, "MG": 0.65, "CA": 0.99, "MN": 0.80, "FE": 0.74, "CO": 0.70, "NI": 0.66,
    "CU": 0.72, "ZN": 0.71, "RB": 1.48, "SR": 1.10, "MO": 0.93, "AG": 1.26, "CD": 0.91, "IN": 0.81, "CS": 1.69, "BA": 1.29,
    "AU": 1.10, "HG": 1.00, "TL": 1.44, "PB": 0.84, "V": 0.79, "CR": 0.73, "TE": 0.97, "SM": 1.08, "GD": 1.05, "YB": 1.14,
    "W": 0.66, "PT": 0.63, "U": 1.03, "BE": 0.31, "SC": 0.68, "TI": 0.75, "GA": 0.53, "GE": 0.60, "Y": 0.90, "ZR": 0.77,
    "SN": 0.71, "SB": 2.20, "LA": 1.03, "CE": 0.87, "NB": 0.86, "TC": 0.71, "RU": 0.82, "RH": 0.76, "PD": 1.05, "PR": 1.11,
    "ND": 1.10, "EU": 1.31, "TB": 1.05, "DY": 1.05, "HO": 1.04, "ER": 1.03, "TM": 1.02, "LU": 1.02, "HF": 0.85, "TA": 0.86,
    "RE": 0.77, "OS": 0.78, "IR": 0.80, "BI": 1.17,
}
CARBONYL_C, AROMATIC_C = 1.65, 1.75
DOT_DENSITY = 16.0  # points per square Angstrom
POLAR_H = 1.05  # also aromatic
NUCLEAR_H, NUCLEAR_POLAR_H = 1.17, 1.00  # for hydrogens at nuclear positions (neutron structures)

_CARBONYL = {("ASP", "CG"), ("ASN", "CG"), ("GLU", "CD"), ("GLN", "CD")}
_BASE_H = {"A": "H2 H8", "G": "H8", "C": "H5 H6", "U": "H5 H6", "T": "H6", "I": "H2 H8"}
_AROMATIC_H = {
    "PHE": "HD1 HD2 HE1 HE2 HZ", "TYR": "HD1 HD2 HE1 HE2", "TRP": "HD1 HE3 HZ2 HZ3 HH2", "HIS": "HD2 HE1",
    **_BASE_H, **{"D" + base: names for base, names in _BASE_H.items()},
}
_AROMATIC_H = {(res, name) for res, names in _AROMATIC_H.items() for name in names.split()}
_BASE_RING = "N1 C2 N3 C4 C5 C6"
_RINGS = {  # faces that accept a hydrogen bond
    "PHE": "CG CD1 CD2 CE1 CE2 CZ", "TYR": "CG CD1 CD2 CE1 CE2 CZ", "TRP": "CD2 CE2 CE3 CZ2 CZ3 CH2",
    **{p + b: _BASE_RING + (" N7 C8 N9" if b in "AGI" else "") for p in ("", "D") for b in "ACGUTI"},
}
_RINGS = {(res, name) for res, names in _RINGS.items() for name in names.split()}
_AROMATIC_C = {pair for pair in _RINGS if pair[1].startswith("C")} | {
    ("HIS", "CG"), ("HIS", "CD2"), ("HIS", "CE1"), ("TRP", "CG"), ("TRP", "CD1")}
_POSITIVE_H = {("LYS", "NZ"), ("ARG", "NE"), ("ARG", "NH1"), ("ARG", "NH2"), ("HIS", "ND1"), ("HIS", "NE2")}
_NEGATIVE = {("ASP", "OD1"), ("ASP", "OD2"), ("GLU", "OE1"), ("GLU", "OE2")}
_PHOSPHATE = {"OP1", "OP2", "O1P", "O2P", "O1A", "O2A", "O3A", "O1B", "O2B", "O3B", "O1G", "O2G", "O3G", "OXT"}


def _parent(sites, graph, k):
    return next((n for n in graph[k] if not sites[n].atom.is_hydrogen()), None)


def atom_radii(scene, graph=None, nuclear=False) -> np.ndarray:
    """Radius of every atom. NaN if the element is not in Probe's table. Hydrogens need the bond graph."""
    known, out = {}, np.empty(len(scene.sites))
    for k, s in enumerate(scene.sites):
        key = s.resname, s.name, s.element
        if s.atom.is_hydrogen():
            heavy = _parent(scene.sites, graph, k) if graph is not None else None
            polar = heavy is not None and scene.sites[heavy].element in ("N", "O", "S")
            small = polar or (s.resname, "H" + s.name[1:]) in _AROMATIC_H
            out[k] = (NUCLEAR_POLAR_H if small else NUCLEAR_H) if nuclear else (POLAR_H if small else RADII["H"])
            continue
        if key not in known:
            carbonyl = s.element == "C" and (key[:2] in _CARBONYL or (
                s.name == "C" and gemmi.find_tabulated_residue(s.resname).is_amino_acid()))
            known[key] = (CARBONYL_C if carbonyl else AROMATIC_C if key[:2] in _AROMATIC_C and s.element == "C"
                          else RADII.get(s.element, np.nan))
        out[k] = known[key]
    return out


def extend_graph(scene, graph) -> None:
    """Add the bonds that the shared topology leaves out: metal coordination and links across residue variants."""
    sites, xyz = scene.sites, scene.xyz

    def connect(x, y):
        a, b = sites[x].altloc, sites[y].altloc
        if x != y and not (a and b and a != b):
            graph[x].add(y)
            graph[y].add(x)

    metals = [k for k, s in enumerate(sites) if s.atom.element.is_metal and s.element in RADII]
    if metals:
        from scipy.spatial import cKDTree

        # Ionic radius + 0.74, the covalent radius of the ligand atom, and 0.2 A of tolerance, as in Probe.
        single = {"C": 0.77, "N": 0.70, "O": 0.66, "S": 1.04, "P": 1.10, "SE": 1.17, "F": 0.58, "CL": 0.99, "BR": 1.14, "I": 1.33}
        ligands = [k for k, s in enumerate(sites) if s.element in single]
        if ligands:
            tree = cKDTree(xyz[ligands])
            for m in metals:
                reach = RADII[sites[m].element] + 0.74 + 0.2
                for n in tree.query_ball_point(xyz[m], reach + 1.33):
                    k = ligands[n]
                    if np.linalg.norm(xyz[k] - xyz[m]) <= reach + single[sites[k].element]:
                        connect(m, k)
    # Two residue types at one position are two entries, so the chain neighbour is not always the next entry.
    for ci, chain in enumerate(scene.model):
        groups = [list(g) for _, g in groupby(range(len(chain)), key=lambda ri: str(chain[ri].seqid))]
        for here, after in zip(groups, [*groups[1:], []]):
            if len(here) > 1:
                # An atom without altloc is written once and shared, as the N of PRO/SER 22 in PDB 1EJG.
                members = [k for ri in here for k in range(scene.offsets[ci][ri], scene.offsets[ci][ri] + len(chain[ri]))]
                for n, x in enumerate(members):
                    for y in members[n + 1:]:
                        if sites[x].residue != sites[y].residue and 0.4 < np.linalg.norm(xyz[x] - xyz[y]) <= _bond_reach(sites[x], sites[y]):
                            connect(x, y)
            if len(here) == len(after) == 1:
                continue
            for p, q, limit in (("C", "N", 1.9), ("O3'", "P", 2.1)):
                for x in (k for ri in here for k in _named(scene, ci, ri, p)):
                    for y in (k for ri in after for k in _named(scene, ci, ri, q)):
                        if 1.0 <= np.linalg.norm(xyz[x] - xyz[y]) <= limit:  # closer: altloc letters that do not belong together
                            connect(x, y)


def _named(scene, ci, ri, name):
    start = scene.offsets[ci][ri]
    return [k for k in range(start, start + len(scene.model[ci][ri])) if scene.sites[k].name == name]


def bonded(graph, i, j, bonds) -> bool:
    """Whether two atoms are at most `bonds` (1 to 4) bonds apart."""
    if j in graph[i]:
        return True
    if bonds >= 2 and not graph[i].isdisjoint(graph[j]):
        return True
    if bonds >= 3 and any(not graph[k].isdisjoint(graph[j]) for k in graph[i]):
        return True
    if bonds >= 4:
        near = set().union(*(graph[k] for k in graph[i])) if graph[i] else set()
        return any(not graph[k].isdisjoint(near) for k in graph[j])
    return False


class _Surface:
    """Where the surface of an atom meets other atoms: the deepest visible point for every neighbour."""

    def __init__(self, scene, graph, radii, use, hydrogen):
        from scipy.spatial import cKDTree

        self.scene, self.graph, self.radii, self.hydrogen = scene, graph, radii, hydrogen
        self.members = np.flatnonzero(use)
        self.tree, self.reach = cKDTree(scene.xyz[self.members]), float(radii[use].max())
        self.spheres: dict[float, np.ndarray] = {}
        self.depths: dict[int, dict[int, float]] = {}

    def _sphere(self, radius):
        if radius not in self.spheres:
            n = max(int(4 * np.pi * radius ** 2 * DOT_DENSITY), 32)
            z = 1 - (2 * np.arange(n) + 1) / n
            turn = np.pi * (3 - 5 ** 0.5) * np.arange(n)
            ring = np.sqrt(1 - z * z)
            self.spheres[radius] = radius * np.column_stack((ring * np.cos(turn), ring * np.sin(turn), z))
        return self.spheres[radius]

    def _bonded(self, k):
        """Atoms within three bonds, or four if one end is a hydrogen."""
        seen, edge = {k}, {k}
        for step in range(4):
            edge = {n for e in edge for n in self.graph[e]} - seen
            seen |= edge if step < 3 or self.hydrogen[k] else {n for n in edge if self.hydrogen[n]}
        return seen

    def visible(self, x, y, overlap):
        """Whether the two surfaces cross by `overlap` at a spot that belongs to this pair, seen from either side."""
        return self._depth(x, y) >= overlap - _EPS or self._depth(y, x) >= overlap - _EPS

    def _depth(self, x, y):
        if x not in self.depths:
            self.depths[x] = {}
            sites, xyz, alt = self.scene.sites, self.scene.xyz, self.scene.sites[x].altloc
            near = self.members[self.tree.query_ball_point(xyz[x], self.radii[x] + self.reach)]
            near = near[[k != x and not (alt and sites[k].altloc and sites[k].altloc != alt) for k in near.tolist()]]
            if len(near):
                offset, bonded_to = xyz[near] - xyz[x], self._bonded(x)
                covering = np.array([k in bonded_to for k in near.tolist()])
                length = np.linalg.norm(offset, axis=1)
                # The spot on the line between the centres is always tried, so a free contact keeps its full overlap.
                direct = offset[length > 1e-6] / length[length > 1e-6, None] * self.radii[x]
                points = np.vstack((self._sphere(float(self.radii[x])), direct))
                gaps = np.linalg.norm(points[:, None] - offset[None], axis=2) - self.radii[near]
                open_ = ~(gaps[:, covering] < 0).any(axis=1)
                gaps = np.where(covering, np.inf, gaps)
                owner = gaps.argmin(axis=1)
                depth = -gaps[np.arange(len(points)), owner]
                for n in np.unique(owner[open_]).tolist():
                    self.depths[x][int(near[n])] = float(depth[open_ & (owner == n)].max())
        return self.depths[x].get(y, -np.inf)


def find_clashes(scene, graph, left, right, *, method="heavy", overlap=OVERLAP, inter_chain=False, exclude_14=True,
                 hbonds=True, nuclear=False) -> tuple[list[dict], dict]:
    """Rows and the numbers of atoms and contacts that were left out, by reason. `graph` is extended in place."""
    sites = scene.sites
    extend_graph(scene, graph)
    radii = atom_radii(scene, graph, nuclear)
    hydrogen = np.array([s.atom.is_hydrogen() for s in sites])
    unknown = np.isnan(radii) & ~hydrogen
    empty = np.array([s.atom.occ < MIN_OCCUPANCY for s in sites])
    use = ~unknown & ~empty
    if method == "heavy":
        use &= ~hydrogen
    chosen = left | right
    info = dict(atoms_checked=int(np.count_nonzero(chosen & use)), unknown_radius=int(np.count_nonzero(chosen & unknown)),
                unknown_elements=sorted({sites[k].element for k in np.flatnonzero(chosen & unknown)}),
                zero_occupancy=int(np.count_nonzero(chosen & empty)), hydrogens_ignored=int(np.count_nonzero(chosen & hydrogen))
                if method == "heavy" else 0, hbond_contacts=0, covered_contacts=0, duplicate_atoms=0)
    left, right = left & use, right & use
    if not left.any() or not right.any():
        return [], info
    water = np.array([scene.is_water(k) for k in range(len(sites))])
    chem = HBondModel(scene, graph)
    surface = _Surface(scene, graph, radii, use, hydrogen)
    rows, listed = [], {}
    for i, j, dist in scene.neighbors(max(2 * float(radii[use].max()) - overlap, 0.0) + _EPS, left, right):
        overlaps = radii[i] + radii[j] - dist
        for k in np.flatnonzero((overlaps >= overlap - _EPS) & ~(water[i] & water[j])):
            x, y, amount = int(i[k]), int(j[k]), float(overlaps[k])
            a, b = sites[x], sites[y]
            if a.altloc and b.altloc and a.altloc != b.altloc:
                continue
            if inter_chain and a.sid == b.sid and a.chain == b.chain:
                continue
            if a.residue == b.residue and a.name == b.name and a.altloc == b.altloc:
                info["duplicate_atoms"] += 1  # one atom recorded twice
                continue
            if bonded(graph, x, y, (4 if hydrogen[x] or hydrogen[y] else 3) if exclude_14 else 2):
                continue
            if exclude_14 and dist[k] >= 0.01 and not surface.visible(x, y, overlap):
                info["covered_contacts"] += 1
                continue
            if hbonds:
                spare = _hbond_allowance(chem, x, y, hydrogen, float(dist[k]), amount, method == "all_atom")
                if amount - spare < overlap - _EPS:
                    info["hbond_contacts"] += 1
                    continue
                amount -= spare
            notes = []
            if dist[k] < 0.01:
                notes.append("coincident_atoms")
            elif not (hydrogen[x] or hydrogen[y]) and a.residue != b.residue and dist[k] <= _bond_reach(a, b):
                notes.append("bond_distance")
            if not (a.altloc or b.altloc) and a.residue != b.residue and a.atom.occ + b.atom.occ <= 1 + 1e-3:
                notes.append("partial_occupancy")
            row = dict(a=a.describe(), b=b.describe(), distance=float(dist[k]), overlap=amount,
                       severity="severe" if amount >= SEVERE - _EPS else "moderate", assumptions=notes)
            pair = frozenset((s.residue, s.name, s.altloc) for s in (a, b))
            known = listed.setdefault(pair, len(rows))
            if known < len(rows):
                rows[known] = max(rows[known], row, key=lambda r: r["overlap"])
            else:
                rows.append(row)
    return rows, info


def _bond_reach(a, b):
    return a.atom.element.covalent_r + b.atom.element.covalent_r + 0.2


def _hbond_allowance(chem, x, y, hydrogen, distance, overlap, all_atom):
    """Part of an overlap that a hydrogen bond explains."""
    sites, graph = chem.sites, chem.graph
    if not (hydrogen[x] or hydrogen[y]):
        # Probe gives a water without hydrogens one that points to the acceptor.
        water = all_atom and (chem.scene.is_water(x) or chem.scene.is_water(y))
        compatible = (overlap <= HBOND_LIMIT + _EPS if water else distance >= HBOND_HEAVY) and {sites[x].element, sites[y].element} <= {"N", "O"} and any(
            chem.donor(d) is not None and chem.acceptor(c) is not None
            and not (all_atom and any(hydrogen[n] for n in graph[d]))  # its hydrogen is checked on its own
            for d, c in ((x, y), (y, x)))
        return overlap if compatible else 0.0
    if hydrogen[x] and hydrogen[y]:
        return 0.0
    h, other = (x, y) if hydrogen[x] else (y, x)
    parent, s = _parent(sites, graph, h), sites[other]
    if parent is None or sites[parent].element not in ("N", "O", "S"):
        return 0.0
    if (s.resname, s.name) not in _RINGS and (s.element not in ("N", "O", "S") or chem.acceptor(other) is None):
        return 0.0
    p = sites[parent]
    opposite = (p.resname, p.name) in _POSITIVE_H and ((s.resname, s.name) in _NEGATIVE or s.name in _PHOSPHATE)
    limit = CHARGED_HBOND_LIMIT if opposite else HBOND_LIMIT
    return overlap if overlap <= limit + _EPS else limit


# -- Method selection ---------------------------------------------------------------------------------------


def analyze_clashes(scene, graph, left, right, *, method="heavy", overlap=OVERLAP, inter_chain=False, exclude_14=True,
                    hydrogens="rebuild", flips=False, nuclear=False) -> tuple[list[dict], dict]:
    """Rows and a summary that states what was really computed.

    `all_atom` needs Probe and Reduce. If they cannot run, the result is a fallback with `fallback_code` set and
    without a Clashscore: the built-in all-atom approximation if the file has hydrogens, else heavy atoms only.
    """
    if method == "heavy":
        rows, info = find_clashes(scene, graph, left, right, overlap=overlap, inter_chain=inter_chain, exclude_14=exclude_14)
        return rows, dict(info, method="heavy", engine="built-in", clashscore=None)
    from ..engines.molprobity import MolProbityError, analyze

    if len(scene.structures) > 1:
        raise ValueError("All-atom analysis works on one object. Use method=heavy to compare two objects.")
    if overlap < OVERLAP:
        raise ValueError(f"All-atom analysis lists overlaps from {OVERLAP} A. Use method=heavy for a lower limit.")
    if not exclude_14:
        raise ValueError("exclude_14=off is available for method=heavy only.")
    try:
        result = analyze(scene.model, hydrogens=hydrogens, flips=flips, nuclear=nuclear)
    except MolProbityError as exc:
        found = sum(s.atom.is_hydrogen() for s in scene.sites)
        carbons = sum(s.element == "C" for s in scene.sites)
        fallback = "all_atom" if found >= 0.5 * carbons and found else "heavy"
        rows, info = find_clashes(scene, graph, left, right, method=fallback, overlap=overlap, inter_chain=inter_chain, nuclear=nuclear)
        return rows, dict(info, method=fallback, engine="built-in", clashscore=None, fallback_code=exc.code, fallback_message=str(exc))
    rows = _probe_rows(scene, result, left, right, overlap, inter_chain)
    # Probe reads heavy atoms at bonding distance as bonded and skips coincident atoms. Say so instead of hiding them.
    everything = np.ones(len(scene.sites), dtype=bool)
    heavy, info = find_clashes(scene, graph, everything, everything)
    skipped = sum(bool({"bond_distance", "coincident_atoms"} & set(r["assumptions"])) for r in heavy)
    return rows, dict(
        method="all_atom", engine="probe", clashscore=result["clashscore"], clashscore_clashes=len(result["clashes"]), clashscore_uncounted=len(result["uncounted"]),
        clashscore_atoms=result["atoms"], hydrogens=result["hydrogens"], tools=result["tools"], nuclear=nuclear,
        without_hydrogens=result["without_hydrogens"], treated_as_bonded=skipped, duplicate_atoms=result["duplicate_atoms"],
        zero_occupancy=info["zero_occupancy"], unknown_radius=info["unknown_radius"], unknown_elements=info["unknown_elements"])


def _probe_rows(scene, result, left, right, overlap, inter_chain):
    """Probe's clashes as rows. Hydrogens that Reduce placed are described through their residue."""
    labels, places = result["labels"], result["places"]
    rebuilt = result["hydrogens"]["source"] == "reduce"
    residues = {label[:10]: place[:2] for label, place in labels.items()}
    # Probe names all atoms of one position after its first residue type. Number, atom and altloc still identify them.
    unnamed = {label[:7] + label[10:]: label for label in places}
    rows = []

    def end(label):
        """(description, heavy atom or own site used for the selection)"""
        label = label if label in places else unnamed[label[:7] + label[10:]]
        place = labels.get(label)
        if place is not None:
            k = scene.offsets[place[0]][place[1]] + place[2]
            if not (rebuilt and scene.sites[k].atom.is_hydrogen()):
                return scene.sites[k].describe(), k
        ci, ri = residues[label[:10]]
        start, xyz = scene.offsets[ci][ri], np.array(places[label])
        name, alt = label[11:15].strip(), label[15].strip()
        heavy = [k for k in range(start, start + len(scene.model[ci][ri])) if not scene.sites[k].atom.is_hydrogen()]
        parent = min(heavy, key=lambda k: (scene.sites[k].altloc not in ("", alt), float(np.linalg.norm(scene.xyz[k] - xyz))))
        base = scene.sites[parent].describe()
        base.update(x=float(xyz[0]), y=float(xyz[1]), z=float(xyz[2]), name=name, altloc=alt, added=True,
                    label=f"{base['chain']}:{base['resname']}{base['seq']}{base['icode']}.{name}" + (f"/{alt}" if alt else ""))
        return base, parent

    counted = result["clashes"]
    for (p, q), amount in [*counted.items(), *result["uncounted"].items()]:
        (a, x), (b, y) = sorted((end(p), end(q)), key=lambda e: e[1])
        if amount < overlap - _EPS or not ((left[x] and right[y]) or (left[y] and right[x])):
            continue
        if inter_chain and scene.sites[x].chain == scene.sites[y].chain:
            continue
        distance = float(np.linalg.norm(np.array([a[c] - b[c] for c in "xyz"])))
        rows.append(dict(a=a, b=b, distance=distance, overlap=amount, severity="severe" if amount >= SEVERE - _EPS else "moderate",
                         assumptions=[*(["not_in_clashscore"] if (p, q) not in counted else []),
                                      *(["partial_occupancy"] if not (a["altloc"] or b["altloc"])
                                        and scene.sites[x].residue != scene.sites[y].residue
                                        and scene.sites[x].atom.occ + scene.sites[y].atom.occ <= 1 + 1e-3 else [])]))
    return sorted(rows, key=lambda r: -r["overlap"])
