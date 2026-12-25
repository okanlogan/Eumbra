"""Read-only atom geometry and non-covalent contacts in the displayed Cartesian frame."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
import math
from typing import Any

import gemmi
import numpy as np

from .chemformats import covalent_radius, vdw_radius
from .geometry import bond_angle, dihedral_angle, mass_properties


def _blank(value: str) -> str:
    return value.strip(" \0")


@dataclass(frozen=True, slots=True)
class _Site:
    sid: str
    chain: str
    seq: int
    icode: str
    resname: str
    name: str
    altloc: str
    element: str
    residue: tuple[int, int]
    atom: gemmi.Atom

    @property
    def key(self):
        return self.sid, self.chain, self.seq, self.name

    @property
    def label(self) -> str:
        suffix = f"/{self.altloc}" if self.altloc else ""
        return f"{self.chain}:{self.resname}{self.seq}{self.icode}.{self.name}{suffix}"

    def point(self) -> dict[str, Any]:
        pos = self.atom.pos
        return dict(x=pos.x, y=pos.y, z=pos.z, label=self.label)

    def describe(self) -> dict[str, Any]:
        return dict(**self.point(), sid=self.sid, chain=self.chain, seq=self.seq,
                    icode=self.icode, name=self.name, resname=self.resname, altloc=self.altloc)


class AtomScene:
    """Index the first model of each selected session without coordinate round trips."""

    def __init__(self, structures: dict[str, gemmi.Structure]):
        self.structures = structures
        self.model = gemmi.Model(1)
        owners = []
        for sid, st in structures.items():
            if not len(st):
                raise ValueError("The selected structure is empty.")
            src = st
            if any(res.entity_type == gemmi.EntityType.Unknown for ch in st[0] for res in ch):
                src = st.clone()
                src.setup_entities()
            for chain in src[0]:
                self.model.add_chain(chain)
                owners.append(sid)
        self.sites: list[_Site] = []
        self.index = defaultdict(list)
        self.offsets = []
        self.n_termini: set[tuple[int, int]] = set()
        for ci, chain in enumerate(self.model):
            self.offsets.append([])
            first_amino = next((ri for ri, res in enumerate(chain)
                                if gemmi.find_tabulated_residue(res.name).is_amino_acid()), None)
            if first_amino is not None:
                self.n_termini.add((ci, first_amino))
            for ri, residue in enumerate(chain):
                self.offsets[ci].append(len(self.sites))
                for atom in residue:
                    site = _Site(owners[ci], chain.name, residue.seqid.num,
                                 _blank(residue.seqid.icode), residue.name.strip().upper(),
                                 atom.name.strip(), _blank(atom.altloc), atom.element.name.upper(),
                                 (ci, ri), atom)
                    self.index[site.key].append(len(self.sites))
                    self.sites.append(site)
        self.xyz = np.array([s.atom.pos.tolist() for s in self.sites], dtype=np.float64)
        if not self.sites or not np.isfinite(self.xyz).all():
            raise ValueError("Analysis requires finite coordinates and at least one atom.")

    def resolve(self, sid: str, ref: dict) -> int:
        key = (sid, ref["chain"], ref["seq"], ref["name"].strip())
        matches = self.index.get(key, ())
        # Some CIF viewers omit insertion/alternate codes. Coordinates may
        # disambiguate candidates, but never override explicitly specified codes.
        if "icode" in ref or "xyz" not in ref:
            icode = _blank(ref.get("icode", ""))
            matches = [i for i in matches if self.sites[i].icode == icode]
        if "altloc" in ref:
            matches = [i for i in matches if self.sites[i].altloc == _blank(ref["altloc"])]
        if "xyz" in ref:
            matches = [i for i in matches if np.max(np.abs(self.xyz[i] - ref["xyz"])) <= 0.002]
        if len(matches) != 1:
            reason = "is ambiguous" if matches else "matched no atoms"
            raise ValueError(f"Selection {key[1]}:{key[2]}{ref.get('icode', '')}.{key[3]} {reason}. "
                             "Specify a unique chain, residue, atom name and alternate location.")
        return matches[0]

    def selection(self, sid: str, spec: dict) -> np.ndarray:
        sid = spec.get("sid", sid)
        if "atoms" not in spec:
            return np.array([s.sid == sid for s in self.sites])
        if not spec["atoms"]:
            raise ValueError("Selection matched no atoms.")
        selected = np.zeros(len(self.sites), dtype=bool)
        for ref in spec["atoms"]:
            if ref.get("sid", sid) != sid:
                raise ValueError("Atoms in a selection must belong to the same object.")
            selected[self.resolve(sid, ref)] = True
        return selected

    def measure(self, sid: str, refs: list[dict]) -> dict:
        ids = [self.resolve(ref.get("sid", sid), ref) for ref in refs]
        if len(set(ids)) != len(ids):
            raise ValueError("Each measurement selection must identify a different atom.")
        compute = bond_angle if len(ids) == 3 else dihedral_angle
        return {"value": compute(*self.xyz[ids]), "points": [self.sites[i].point() for i in ids]}

    def neighbors(self, radius: float, left: np.ndarray, right: np.ndarray
                  ) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
        """Stream only requested pairs. Overlapping selections visit each pair once."""
        if np.count_nonzero(left) > np.count_nonzero(right):
            left, right = right, left
        # A dense grid is inefficient for very sparse structures or long cutoffs.
        # Bound the search radius by the box diagonal even for huge finite input.
        span = np.ptp(self.xyz, axis=0)
        radius = min(radius, math.hypot(*span) + 1)
        width = max(4.0, radius)
        if width > 32 or np.prod(1 + span / width) > 2_000_000:
            from scipy.spatial import cKDTree
            indices = np.flatnonzero(right)
            tree = cKDTree(self.xyz[indices])

            def candidates(i):
                return (indices[k] for k in tree.query_ball_point(self.xyz[i], radius + 1e-6))
        else:
            # Empty cell disables crystallographic images.
            search = gemmi.NeighborSearch(self.model, gemmi.UnitCell(), width + 0.001).populate()

            def candidates(i):
                atom = self.sites[i].atom
                for mark in search.find_atoms(atom.pos, atom.altloc, radius=radius + 0.0001):
                    yield self.offsets[mark.chain_idx][mark.residue_idx] + mark.atom_idx

        def distances(hits):
            i, j = np.asarray(hits, dtype=np.intp).T
            return i, j, np.linalg.norm(self.xyz[i] - self.xyz[j], axis=1)

        hits = []
        for i in np.flatnonzero(left):
            for j in candidates(i):
                if not right[j] or i == j or (j < i and left[j] and right[i]):
                    continue
                hits.append((i, j))
                if len(hits) == 16384:
                    yield distances(hits)
                    hits.clear()
        if hits:
            yield distances(hits)


# Bondi radii, with Mantina values for additional main-group elements (Angstrom).
_VDW = {"H": 1.20, "D": 1.20, "B": 1.92, "C": 1.70, "N": 1.55, "O": 1.52,
        "F": 1.47, "SI": 2.10, "P": 1.80, "S": 1.80, "CL": 1.75, "SE": 1.90,
        "BR": 1.85, "I": 1.98}
_POLAR = {"N", "O", "S", "F"}
_ACID = {"ASP": {"OD1", "OD2"}, "GLU": {"OE1", "OE2"}}
# HIS plus the Amber/CHARMM names for its protonated form. HID/HIE/HSD/HSE are explicitly neutral.
_HIS = {"HIS", "HIP", "HSP"}
_BASE = {"LYS": {"NZ"}, "ARG": {"NH1", "NH2", "NE"}}


@lru_cache(maxsize=128)
def _radii(element: str) -> tuple[float, float]:
    vdw = _VDW[element] if element in _VDW else vdw_radius(element)
    return covalent_radius(element), vdw


def _compatible(a: _Site, b: _Site) -> bool:
    return not (a.altloc and b.altloc and a.altloc != b.altloc)


def _linked(a: _Site, b: _Site) -> bool:
    """Limit distance-based inference to chemically plausible residue links."""
    if a.sid != b.sid:
        return False
    if a.residue == b.residue:
        return not (a.atom.is_hydrogen() and b.atom.is_hydrogen())
    if a.name == b.name == "SG" and a.resname == b.resname == "CYS":
        return True
    return (a.residue[0] == b.residue[0] and b.residue[1] == a.residue[1] + 1
            and (a.name, b.name) in {("C", "N"), ("O3'", "P"), ("O3*", "P")})


def _bond_graph(scene: AtomScene, radii) -> list[set[int]]:
    """Build topology before selection filtering so hidden intermediates still count."""
    sites = scene.sites
    graph = [set() for _ in sites]

    def connect(x, y):
        if x != y and _compatible(sites[x], sites[y]):
            graph[x].add(y)
            graph[y].add(x)

    all_atoms = np.ones(len(sites), dtype=bool)
    for i, j, distance in scene.neighbors(2 * radii.max() + 0.35, all_atoms, all_atoms):
        close = (distance > 0.4) & (distance <= radii[i] + radii[j] + 0.35)
        for x, y in zip(i[close], j[close]):
            if _linked(sites[x], sites[y]):
                connect(x, y)

    # CONECT uses serials local to a structure. LINK/SSBOND and mmCIF struct_conn
    # instead identify atoms by residue key and optional alternate location.
    serials = defaultdict(list)
    for k, site in enumerate(sites):
        serials[site.sid, site.atom.serial].append(k)
    for sid, st in scene.structures.items():
        for src, targets in st.conect_map.items():
            for dst in targets:
                a, b = serials[sid, src], serials[sid, dst]
                if len(a) == len(b) == 1:
                    connect(a[0], b[0])
        for link in st.connections:
            if link.type not in (gemmi.ConnectionType.Covale, gemmi.ConnectionType.Disulf):
                continue
            ends = []
            for addr in (link.partner1, link.partner2):
                seq = addr.res_id.seqid
                key = sid, addr.chain_name, seq.num, addr.atom_name
                alt = _blank(addr.altloc)
                ends.append([k for k in scene.index[key] if sites[k].icode == _blank(seq.icode)
                             and (not alt or sites[k].altloc == alt)])
            for x in ends[0]:
                for y in ends[1]:
                    connect(x, y)
    return graph


def _near_bond(graph, i, j, exclude_14):
    if j in graph[i] or not graph[i].isdisjoint(graph[j]):
        return True
    return exclude_14 and any(not graph[k].isdisjoint(graph[j]) for k in graph[i])


def _acid(s: _Site) -> bool:
    return s.name == "OXT" or s.name in _ACID.get(s.resname, ())


def _base(s: _Site, include_his: bool) -> bool:
    return (s.name in _BASE.get(s.resname, ())
            or (include_his and s.resname == "HIS" and s.name in {"ND1", "NE2"}))


def _salt_roles(sites: list[_Site], include_his: bool) -> tuple[list[bool], list[bool]]:
    """Mark acidic and basic salt-bridge sites. H-bond roles keep using _acid and _base."""
    terminal = {s.residue for s in sites if s.name == "OXT"}
    # The PDB component HIP is phosphohistidine, while Amber uses HIP for protonated HIS.
    phosphorylated = {s.residue for s in sites if s.element == "P"}
    # Both oxygens of a terminal (or acetate-like) carboxylate share the charge.
    acid = [_acid(s) or (s.name == "O" and s.residue in terminal) for s in sites]
    base = [_base(s, False) or (include_his and s.resname in _HIS and s.name in {"ND1", "NE2"}
                                and s.residue not in phosphorylated) for s in sites]
    return acid, base


def _can_accept(s: _Site) -> bool:
    if s.atom.charge > 0 or _base(s, False):
        return False
    if s.element == "N":
        if s.name == "N" and gemmi.find_tabulated_residue(s.resname).is_amino_acid():
            return False
        return (s.resname, s.name) not in {("ASN", "ND2"), ("GLN", "NE2"), ("TRP", "NE1")}
    return True


def _can_infer_donor(s: _Site) -> bool:
    if s.element == "F" or _acid(s) or s.atom.charge < 0:
        return False
    if s.element == "O":
        if s.name == "O" and gemmi.find_tabulated_residue(s.resname).is_amino_acid():
            return False
        return (s.resname, s.name) not in {("ASN", "OD1"), ("GLN", "OE1")}
    return True


def _hbond(scene, graph, i, j, min_angle):
    """Prefer observed D-H geometry. Infer heavy-atom roles only without explicit H."""
    sites = scene.sites
    observed = []
    inferred = []
    for donor, acceptor in ((i, j), (j, i)):
        d, a = sites[donor], sites[acceptor]
        if not _can_accept(a):
            continue
        hydrogens = [k for k in graph[donor] if sites[k].atom.is_hydrogen() and _compatible(sites[k], a)]
        if hydrogens:
            for h in hydrogens:
                if not np.array_equal(scene.xyz[h], scene.xyz[acceptor]):
                    observed.append((bond_angle(scene.xyz[donor], scene.xyz[h], scene.xyz[acceptor]),
                                     donor, acceptor))
        elif d.resname == "PRO" and d.name == "N" and d.residue not in scene.n_termini:
            # Internal proline has no backbone amide H. Explicit H takes precedence above.
            continue
        elif _can_infer_donor(d):
            inferred.append((donor, acceptor))
    if observed:
        angle, donor, acceptor = max(observed)
        return (donor, acceptor, angle) if angle >= min_angle else None
    if inferred:
        donor, acceptor = min(inferred, key=lambda pair: sites[pair[0]].element != "N")
        return donor, acceptor, None
    return None


def detect_interactions(scene: AtomScene, mode: str, left: np.ndarray, right: np.ndarray, *,
                        cutoff: float | None = None, angle: float = 120.0, overlap: float = 0.4,
                        inter_chain: bool = False, exclude_14: bool | None = None,
                        include_his: bool = False) -> list[dict]:
    sites = scene.sites
    if exclude_14 is None:
        exclude_14 = mode in ("hbonds", "clashes")
    if cutoff is None:
        cutoff = 4.0 if mode == "saltbridges" else 3.5
    if mode == "hbonds":
        eligible = np.array([s.element in _POLAR for s in sites])
    elif mode == "saltbridges":
        acid, base = _salt_roles(sites, include_his)
        eligible = np.logical_or(acid, base)
    elif mode == "clashes":
        eligible = np.ones(len(sites), dtype=bool)
    else:
        raise ValueError(f"Unsupported contact analysis: {mode}")
    left, right = left & eligible, right & eligible
    if not left.any() or not right.any():
        return []

    cov, vdw = np.array([_radii(s.element) for s in sites]).T
    radius = 2 * vdw.max() if mode == "clashes" else cutoff
    graph = _bond_graph(scene, cov)
    pairs = []
    for i, j, dist in scene.neighbors(radius, left, right):
        if mode == "clashes":
            overlaps = vdw[i] + vdw[j] - dist
            selected = overlaps >= overlap - 1e-12
        else:
            selected = dist <= cutoff

        for k in np.flatnonzero(selected):
            x, y = i[k], j[k]
            a, b = sites[x], sites[y]
            if (not _compatible(a, b) or (inter_chain and a.sid == b.sid and a.chain == b.chain)
                    or _near_bond(graph, x, y, exclude_14)):
                continue
            row = {"distance": float(dist[k])}
            if mode == "clashes":
                row.update(overlap=float(overlaps[k]),
                           severity="severe" if overlaps[k] >= 0.60 - 1e-12 else "moderate")
            elif mode == "saltbridges":
                if acid[y]:
                    x, y, a, b = y, x, b, a
                # A bridge joins two residues, so skip a side chain near its own carboxylate.
                if not (acid[x] and base[y]) or a.residue == b.residue:
                    continue
            else:
                match = _hbond(scene, graph, x, y, angle)
                if match is None:
                    continue
                donor, acceptor, row["angle"] = match
                a, b = sites[donor], sites[acceptor]
            pairs.append(dict(a=a.describe(), b=b.describe(), **row))
    return pairs


def summarize_interactions(mode: str, pairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute concise summary statistics for detected interaction pairs."""
    count = len(pairs)
    inter = sum(1 for p in pairs if p["a"]["sid"] != p["b"]["sid"] or p["a"]["chain"] != p["b"]["chain"])
    distances = [float(p["distance"]) for p in pairs]
    summary: dict[str, Any] = {
        "count": count,
        "inter_chain": inter,
        "intra_chain": count - inter,
        "min_distance": round(min(distances), 3) if distances else None,
        "mean_distance": round(sum(distances) / count, 3) if distances else None,
    }
    if mode == "clashes":
        severe = sum(1 for p in pairs if p.get("severity") == "severe")
        overlaps = [float(p["overlap"]) for p in pairs if p.get("overlap") is not None]
        summary.update(
            severe=severe,
            moderate=count - severe,
            max_overlap=round(max(overlaps), 3) if overlaps else None,
        )
    elif mode == "hbonds":
        with_angle = sum(1 for p in pairs if p.get("angle") is not None)
        summary.update(with_angle=with_angle, heavy_only=count - with_angle)
    elif mode == "saltbridges":
        def _res_key(atom: dict[str, Any]):
            return (atom["sid"], atom["chain"], atom["seq"], atom.get("icode", ""))

        summary.update(
            # One ASP-ARG bridge can hold up to four atom pairs.
            residue_pairs=len({(_res_key(p["a"]), _res_key(p["b"])) for p in pairs}),
            his_pairs=sum(1 for p in pairs if p["b"].get("resname") in _HIS),
            acidic_residues=len({_res_key(p["a"]) for p in pairs}),
            basic_residues=len({_res_key(p["b"]) for p in pairs}),
        )
    return summary


_POLYMER_BACKBONE_ATOMS = ("CA", "P", "C4'", "C4*", "O3'", "O3*")


def _linked_to_polymer_neighbor(chain: gemmi.Chain, ri: int, res: gemmi.Residue) -> bool:
    """Check peptide (C-N) or phosphodiester (O3'-P) bond to an adjacent residue in `chain`."""
    pairs = (("C", "N"), ("O3'", "P"), ("O3*", "P"))
    if ri > 0:
        prev = chain[ri - 1]
        for prev_name, curr_name in pairs:
            a1 = prev.find_atom(prev_name, "*")
            a2 = res.find_atom(curr_name, "*")
            if a1 is not None and a2 is not None and a1.pos.dist(a2.pos) <= 2.2:
                return True
    if ri + 1 < len(chain):
        nxt = chain[ri + 1]
        for curr_name, next_name in pairs:
            a1 = res.find_atom(curr_name, "*")
            a2 = nxt.find_atom(next_name, "*")
            if a1 is not None and a2 is not None and a1.pos.dist(a2.pos) <= 2.2:
                return True
    return False


def _is_hetero_residue(
    chain: gemmi.Chain, ri: int, res: gemmi.Residue, poly_subchain: str | None
) -> bool:
    """True for non-water, non-polymer hetero ligands/ions; False for polymer residues (incl. MSE/SEP/TPO)."""
    if res.is_water():
        return False
    if res.entity_type == gemmi.EntityType.Polymer:
        if res.het_flag != "H":
            return False
        tr = gemmi.find_tabulated_residue(res.name.strip().upper())
        if tr.is_amino_acid() or tr.is_nucleic_acid():
            return False
        has_backbone = any(res.find_atom(a, "*") is not None for a in _POLYMER_BACKBONE_ATOMS) or (
            res.find_atom("N", "*") is not None and res.find_atom("C", "*") is not None
        )
        if has_backbone or _linked_to_polymer_neighbor(chain, ri, res):
            return False
        return True
    if res.entity_type == gemmi.EntityType.Unknown:
        return (res.het_flag == "H") and not (poly_subchain and res.subchain == poly_subchain)
    return True


def _mean_occupancy(atoms) -> float:
    occs = [a.occ if math.isfinite(a.occ) else 0.0 for a in atoms]
    return sum(occs) / len(occs)


def _deduplicate_altlocs(scene: AtomScene, selected: np.ndarray) -> list[int]:
    """Keep one residue variant per site, then one conformer per logical atom.

    Ranking is by mean occupancy (ties: first altloc). Atoms missing from the preferred
    conformer fall back to their next-best one, so no logical atom is lost.
    """
    residues: dict[tuple, list[int]] = defaultdict(list)
    for raw_idx in np.flatnonzero(selected):
        idx = int(raw_idx)
        site = scene.sites[idx]
        ci, ri = site.residue
        sub_key: str | int = scene.model[ci][ri].subchain or ri
        residues[(ci, site.seq, site.icode, sub_key, site.resname)].append(idx)

    # Microheterogeneity (e.g. SER/THR): fully alternate residues with disjoint altlocs at one
    # site. Anything else sharing a number (a ligand, a water) is a separate residue.
    variants: dict[tuple, list[tuple]] = defaultdict(list)
    for key, group in residues.items():
        ris = {scene.sites[i].residue for i in group}
        atoms = [a for ci, ri in ris for a in scene.model[ci][ri]]
        altlocs = {_blank(a.altloc) for a in atoms}
        if "" not in altlocs:
            variants[key[:3]].append((-_mean_occupancy(atoms), min(altlocs), altlocs, key))
    for options in variants.values():
        winners: list[set[str]] = []
        for _, _, altlocs, key in sorted(options, key=lambda o: o[:2]):
            if any(altlocs.isdisjoint(w) for w in winners):
                del residues[key]
            else:
                winners.append(altlocs)

    deduped: list[int] = []
    for group in residues.values():
        conformers: dict[str, list[gemmi.Atom]] = defaultdict(list)
        names: dict[str, list[int]] = defaultdict(list)
        for i in group:
            conformers[scene.sites[i].altloc].append(scene.sites[i].atom)
            names[scene.sites[i].name].append(i)
        rank = {alt: (-_mean_occupancy(atoms), alt) for alt, atoms in conformers.items()}
        for same in names.values():
            if len(same) > 1 and any(scene.sites[i].altloc for i in same):
                deduped.append(min(same, key=lambda i: (rank[scene.sites[i].altloc], i)))
            else:
                deduped.extend(same)
    return sorted(deduped)


def compute_mass_properties(
    scene: AtomScene,
    selected: np.ndarray,
    *,
    include_solvent: bool = False,
    include_hetero: bool = False,
) -> dict[str, Any]:
    """Compute mass-weighted CoM, Rg, and inertia tensor with altloc dedup and solvent/hetero filtering."""
    poly_subchains: list[str | None] = []
    for ch in scene.model:
        poly = ch.get_polymer()
        poly_subchains.append(poly.subchain_id() if len(poly) > 0 else None)

    kept: list[int] = []
    masses: list[float] = []
    excluded_solvent = 0
    excluded_hetero = 0
    for idx in _deduplicate_altlocs(scene, selected):
        site = scene.sites[idx]
        ci, ri = site.residue
        chain = scene.model[ci]
        res = chain[ri]
        is_water = res.is_water()
        is_het = _is_hetero_residue(chain, ri, res, poly_subchains[ci])
        if is_water and not include_solvent:
            excluded_solvent += 1
            continue
        if is_het and not include_hetero:
            excluded_hetero += 1
            continue
        kept.append(idx)
        el = site.atom.element
        masses.append(float(el.weight) if el.atomic_number > 0 and el.weight > 0 else 0.0)
    if not kept:
        raise ValueError(
            "No atoms matched after filtering"
            f" (excluded {excluded_solvent} solvent, {excluded_hetero} hetero atom(s))."
        )
    result = mass_properties(scene.xyz[kept], np.asarray(masses, dtype=np.float64))
    result.update(
        include_solvent=include_solvent,
        include_hetero=include_hetero,
        excluded_solvent=excluded_solvent,
        excluded_hetero=excluded_hetero,
    )
    return result
