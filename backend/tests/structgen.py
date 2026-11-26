"""Deterministic synthetic protein builder for alignment / topology stress tests (gemmi-based).

Builds protein-like chains (3.8 A CA steps, non-overlapping walk) with N/CA/C/O/CB atoms, then places
copies of them as oligomers with arbitrary rigid transforms. Supports the messy features real files
have: shuffled atom order, altlocs with occupancies, insertion codes, negative numbering, modified
residues (MSE, SEP), missing/duplicate atoms, HETATM ligands, multiple models.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import gemmi
import numpy as np

AA3 = ["ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
       "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL"]
ELEMENT = {"N": "N", "CA": "C", "C": "C", "O": "O", "CB": "C", "SD": "S", "SE": "Se", "OG": "O", "P": "P"}


def rot(axis, deg) -> np.ndarray:
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    a = math.radians(deg)
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def ca_trace(n: int, rng: np.random.Generator) -> np.ndarray:
    pts = [np.zeros(3), np.array([3.8, 0, 0]), np.array([5.0, 3.6, 0])]
    guard = 0
    while len(pts) < n:
        guard += 1
        if guard > 200 * n:
            raise RuntimeError("trace generation stuck")
        p1, p2, p3 = pts[-3], pts[-2], pts[-1]
        bc = (p3 - p2) / np.linalg.norm(p3 - p2)
        nrm = np.cross(p2 - p1, bc)
        nrm /= np.linalg.norm(nrm)
        m = np.cross(nrm, bc)
        theta = math.radians(70)
        tors = math.radians(rng.uniform(-170, 170) if rng.random() < 0.35 else 50 + rng.normal(0, 8))
        cand = p3 + 3.8 * (bc * math.cos(theta) + m * math.sin(theta) * math.cos(tors) + nrm * math.sin(theta) * math.sin(tors))
        if len(pts) < 4 or min(np.linalg.norm(np.array(pts[:-2]) - cand, axis=1)) > 4.0:
            pts.append(cand)
            fails = 0
        else:
            fails = locals().get("fails", 0) + 1
            if fails > 60 and len(pts) > 8:  # trapped: back-track a few residues and re-grow
                del pts[-5:]
                fails = 0
    out = np.array(pts[:n])
    return out - out.mean(axis=0)


def backbone(trace: np.ndarray) -> list[dict[str, np.ndarray]]:
    """N, CA, C, O, CB per residue placed deterministically from the local CA frame (L-chirality)."""
    out = []
    n = len(trace)
    for i in range(n):
        prev_ca = trace[i - 1] if i > 0 else trace[0] - (trace[1] - trace[0])
        next_ca = trace[i + 1] if i + 1 < n else trace[-1] + (trace[-1] - trace[-2])
        u = next_ca - prev_ca
        u /= np.linalg.norm(u)
        v = np.cross(u, [0.3, 0.5, 0.8])
        v /= np.linalg.norm(v)
        w = np.cross(u, v)
        ca = trace[i]
        out.append({"N": ca - 1.2 * u + 0.6 * v, "CA": ca.copy(), "C": ca + 1.2 * u + 0.6 * v, "O": ca + 1.6 * u + 1.7 * v, "CB": ca - 0.5 * v + 1.4 * w})
    return out


@dataclass
class Res:
    name: str
    num: int
    atoms: list[tuple[str, np.ndarray, str, float]]  # (atom name, xyz, altloc or "", occupancy)
    icode: str = " "
    het: bool = False


@dataclass
class Chain:
    name: str
    residues: list[Res] = field(default_factory=list)


def protein_residues(trace: np.ndarray, seq: list[str], start: int = 1) -> list[Res]:
    out = []
    for i, atoms in enumerate(backbone(trace)):
        names = ["N", "CA", "C", "O"] + ([] if seq[i] == "GLY" else ["CB"])
        out.append(Res(seq[i], start + i, [(nm, atoms[nm], "", 1.0) for nm in names]))
    return out


def transform_chain(ch: Chain, R: np.ndarray, t: np.ndarray, name: str | None = None) -> Chain:
    return Chain(
        name or ch.name,
        [Res(r.name, r.num, [(a, xyz @ R.T + t, alt, occ) for a, xyz, alt, occ in r.atoms], r.icode, r.het) for r in ch.residues],
    )


def build(models: list[list[Chain]]) -> gemmi.Structure:
    st = gemmi.Structure()
    st.name = "synthetic"
    for mi, chains in enumerate(models, start=1):
        model = gemmi.Model(str(mi))
        for ch in chains:
            gch = gemmi.Chain(ch.name)
            for r in ch.residues:
                gr = gemmi.Residue()
                gr.name = r.name
                gr.seqid = gemmi.SeqId(r.num, r.icode)
                gr.het_flag = "H" if r.het else "A"
                for nm, xyz, alt, occ in r.atoms:
                    a = gemmi.Atom()
                    a.name = nm
                    el = ELEMENT.get(nm, nm[:2] if len(nm) > 1 and nm[:2].title() in ("Zn", "Mg", "Fe") else nm[0])
                    a.element = gemmi.Element(el)
                    a.pos = gemmi.Position(float(xyz[0]), float(xyz[1]), float(xyz[2]))
                    a.occ = occ
                    a.b_iso = 20.0
                    if alt:
                        a.altloc = alt
                    gr.add_atom(a)
                gch.add_residue(gr)
            model.add_chain(gch)
        st.add_model(model)
    st.setup_entities()
    return st


def write(st: gemmi.Structure, path: Path) -> Path:
    if path.suffix.lower() == ".cif":
        doc = st.make_mmcif_document()
        doc.write_file(str(path))
    else:
        st.write_pdb(str(path))
    return path


def oligomer(n_chains: int, length: int, seed: int, symmetric: bool = False, spacing: float = 30.0):
    """Homo-oligomer native: one conformation placed n times (asymmetric placements unless symmetric)."""
    rng = np.random.default_rng(seed)
    seq = [AA3[i] for i in rng.integers(0, 20, size=length)]
    base = Chain("A", protein_residues(ca_trace(length, rng), seq))
    ids = [chr(ord("A") + i) for i in range(n_chains)]
    chains, placements = [], {}
    for i, cid in enumerate(ids):
        if symmetric:
            R = rot([0, 0, 1], 360.0 * i / n_chains)
            t = R @ np.array([spacing, 0, 0])
        else:
            R = rot(rng.normal(size=3), rng.uniform(20, 340))
            ring = 2 * math.pi * i / n_chains
            t = np.array([spacing * 1.2 * math.cos(ring), spacing * 1.2 * math.sin(ring), rng.uniform(-15, 15)])
        placements[cid] = (R, t)
        chains.append(transform_chain(base, R, t, cid))
    return chains, seq, placements


def ca_coords(st: gemmi.Structure, chain: str, model: int = 0) -> dict[tuple[int, str], np.ndarray]:
    out = {}
    for r in st[model][chain]:
        a = r.find_atom("CA", "*")
        if a is not None:
            out[(r.seqid.num, r.seqid.icode)] = np.array(a.pos.tolist())
    return out


def signed_volume(r: gemmi.Residue) -> float | None:
    """Chirality probe: (N-CA) x (C-CA) . (CB-CA); sign flips under reflection."""
    try:
        n, ca, c, cb = (np.array(r.find_atom(nm, "*").pos.tolist()) for nm in ("N", "CA", "C", "CB"))
    except AttributeError:
        return None
    return float(np.dot(np.cross(n - ca, c - ca), cb - ca))
