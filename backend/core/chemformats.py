"""Native readers/writers for small-molecule, docking and MD coordinate formats.

Formats: Tripos MOL2, MDL MOL/SDF (V2000 + V3000 read, V2000/V3000 write), AutoDock PDBQT,
PQR (PDB2PQR/APBS), GROMACS GRO and XYZ. Everything is converted through :class:`MolRecord`,
a format-neutral atom table that keeps coordinates, names, elements, residue/chain labels,
formal + partial charges, radii, atom types, bonds (with orders when known) and periodic boxes.

The module has no dependency beyond numpy/scipy/gemmi; RDKit / Open Babel are not required.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Iterable

import gemmi
import numpy as np


class ChemFormatError(ValueError):
    """Raised for malformed or unsupported small-molecule / MD coordinate input."""


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class MolAtom:
    name: str
    element: str
    x: float
    y: float
    z: float
    resname: str = "UNL"
    resseq: int = 1
    icode: str = ""
    chain: str = ""
    het: bool = True
    altloc: str = ""
    occupancy: float = 1.0
    b_iso: float = 0.0
    formal_charge: int = 0
    partial_charge: float | None = None
    radius: float | None = None
    atom_type: str = ""  # atom type as read from the source
    type_scheme: str = ""  # "sybyl" (MOL2) | "ad" (PDBQT) | ""
    serial: int = 0


@dataclass
class MolRecord:
    title: str = ""
    atoms: list[MolAtom] = field(default_factory=list)
    # (i, j, order) with 0-based atom indices; order 1/2/3, 4 = aromatic, 5 = amide
    bonds: list[tuple[int, int, int]] = field(default_factory=list)
    bond_orders_known: bool = False
    # Unit cell (a, b, c in Angstrom; alpha, beta, gamma in degrees) or None
    cell: tuple[float, float, float, float, float, float] | None = None
    properties: dict[str, str] = field(default_factory=dict)
    source_kind: str = ""  # "macromolecule" | "small_molecule" | "md"

    @property
    def has_partial_charges(self) -> bool:
        return bool(self.atoms) and all(a.partial_charge is not None for a in self.atoms)

    @property
    def has_bonds(self) -> bool:
        return bool(self.bonds)

    def coords(self) -> np.ndarray:
        return np.array([[a.x, a.y, a.z] for a in self.atoms], dtype=np.float64).reshape(-1, 3)


# ---------------------------------------------------------------------------
# Element helpers
# ---------------------------------------------------------------------------

_VALID_ELEMENTS: set[str] = set()
for _z in range(1, 119):
    try:
        _VALID_ELEMENTS.add(gemmi.Element(_z).name.upper())
    except Exception:  # pragma: no cover - gemmi always knows 1..118
        pass

_ION_RESNAMES = {
    "NA", "K", "CL", "CA", "MG", "ZN", "FE", "FE2", "MN", "CU", "CU1", "CO", "NI", "CD", "HG",
    "SR", "BA", "CS", "LI", "RB", "BR", "IOD", "F", "AL", "PB", "PT", "AU", "AG",
}


def normalize_element(sym: str) -> str:
    """Return canonical element symbol ('C', 'Cl', ...) or '' when unknown."""
    s = re.sub(r"[^A-Za-z]", "", sym or "")
    if not s:
        return ""
    s2 = s[:2].upper()
    if len(s) >= 2 and s2 in _VALID_ELEMENTS:
        return s2[0] + s2[1].lower()
    s1 = s[:1].upper()
    return s1 if s1 in _VALID_ELEMENTS else ""


def element_from_atom_name(name: str, resname: str = "") -> str:
    """Best-effort element from a PDB/GRO-style atom name (used when a format has no element column)."""
    raw = (name or "").strip()
    letters = re.sub(r"[^A-Za-z]", "", raw)
    if not letters:
        return "X"
    res = (resname or "").strip().upper()
    # Ions / single-atom residues: residue name is the element (CA calcium vs C-alpha).
    if res in _ION_RESNAMES and len(letters) <= 2:
        el = normalize_element(res if res not in {"IOD", "FE2", "CU1"} else res[:2])
        if res == "IOD":
            el = "I"
        if el:
            return el
    # Leading digit names like 1HB / 2HG are hydrogens.
    if raw[:1].isdigit():
        return "H"
    two = letters[:2].upper()
    if two in {"CL", "BR"} and res not in {"", "ALA"}:
        return two[0] + two[1].lower()
    first = letters[0].upper()
    if first in {"C", "N", "O", "S", "P", "H"}:
        return first
    el = normalize_element(letters[:2])
    return el or (first if first in _VALID_ELEMENTS else "X")


def covalent_radius(el: str) -> float:
    try:
        r = gemmi.Element(el or "C").covalent_r
        return float(r) if r and r > 0 else 0.77
    except Exception:
        return 0.77


def vdw_radius(el: str) -> float:
    try:
        r = gemmi.Element(el or "C").vdw_r
        return float(r) if r and r > 0 else 1.7
    except Exception:
        return 1.7


# ---------------------------------------------------------------------------
# Bond perception (distance based, Open Babel "ConnectTheDots" style)
# ---------------------------------------------------------------------------


def perceive_bonds(rec: MolRecord, tolerance: float = 0.45) -> None:
    """Fill ``rec.bonds`` with single bonds from covalent radii when the source had no connectivity."""
    n = len(rec.atoms)
    if n < 2:
        return
    from scipy.spatial import cKDTree

    xyz = rec.coords()
    radii = np.array([covalent_radius(a.element) for a in rec.atoms])
    max_cut = 2.0 * float(radii.max()) + tolerance
    tree = cKDTree(xyz)
    pairs = tree.query_pairs(r=max_cut, output_type="ndarray")
    bonds: list[tuple[int, int, int]] = []
    if len(pairs):
        d = np.linalg.norm(xyz[pairs[:, 0]] - xyz[pairs[:, 1]], axis=1)
        cut = radii[pairs[:, 0]] + radii[pairs[:, 1]] + tolerance
        ok = (d > 0.4) & (d <= cut)
        for (i, j), keep in zip(pairs.tolist(), ok.tolist()):
            if not keep:
                continue
            ai, aj = rec.atoms[i], rec.atoms[j]
            if ai.altloc and aj.altloc and ai.altloc != aj.altloc:
                continue
            if ai.element == "H" and aj.element == "H":
                continue
            bonds.append((min(i, j), max(i, j), 1))
    bonds.sort()
    rec.bonds = bonds
    rec.bond_orders_known = False


def _neighbors(rec: MolRecord) -> list[list[tuple[int, int]]]:
    nb: list[list[tuple[int, int]]] = [[] for _ in rec.atoms]
    for i, j, o in rec.bonds:
        nb[i].append((j, o))
        nb[j].append((i, o))
    return nb


# ---------------------------------------------------------------------------
# Atom typing (SYBYL for MOL2, AutoDock 4 for PDBQT)
# ---------------------------------------------------------------------------

_SYBYL_PLAIN = {
    "H": "H", "F": "F", "Cl": "Cl", "Br": "Br", "I": "I", "Na": "Na", "K": "K", "Ca": "Ca",
    "Mg": "Mg", "Zn": "Zn", "Fe": "Fe", "Mn": "Mn", "Cu": "Cu", "Co": "Co.oh", "Li": "Li",
    "Al": "Al", "Si": "Si", "Cr": "Cr.oh", "Se": "Se", "Sn": "Sn", "Mo": "Mo",
}


def sybyl_types(rec: MolRecord) -> tuple[list[str], bool]:
    """Return SYBYL atom types and whether any type had to be assigned heuristically."""
    nb = _neighbors(rec)
    out: list[str] = []
    guessed = False
    for idx, a in enumerate(rec.atoms):
        if a.type_scheme == "sybyl" and a.atom_type.strip():
            out.append(a.atom_type.strip())
            continue
        guessed = True
        el = a.element or "Du"
        deg = len(nb[idx])
        orders = [o for _, o in nb[idx]]
        if el == "C":
            if 4 in orders:
                out.append("C.ar")
            elif 3 in orders:
                out.append("C.1")
            elif 2 in orders or 5 in orders:
                out.append("C.2")
            elif not rec.bond_orders_known and any(
                rec.atoms[j].element == "O" and len(nb[j]) == 1 for j, _ in nb[idx]
            ):
                out.append("C.2")  # carbonyl / carboxyl carbon
            elif deg == 2 and not rec.bond_orders_known and any(
                rec.atoms[j].element == "N" and len(nb[j]) == 1 for j, _ in nb[idx]
            ):
                out.append("C.1")  # nitrile
            else:
                out.append("C.3")
        elif el == "N":
            if 4 in orders:
                out.append("N.ar")
            elif 3 in orders or (deg == 1 and not rec.bond_orders_known):
                out.append("N.1")
            elif 5 in orders or any(
                rec.atoms[j].element == "C"
                and any(rec.atoms[k].element == "O" and len(nb[k]) == 1 for k, _ in nb[j])
                for j, _ in nb[idx]
            ):
                out.append("N.am")
            elif 2 in orders:
                out.append("N.2")
            elif deg == 4:
                out.append("N.4")
            else:
                out.append("N.3")
        elif el == "O":
            if deg == 1:
                j = nb[idx][0][0]
                o_sibs = [k for k, _ in nb[j] if rec.atoms[k].element == "O" and len(nb[k]) == 1]
                if rec.atoms[j].element in {"C", "P"} and len(o_sibs) >= 2 and rec.atoms[j].element == "C":
                    out.append("O.co2")
                elif rec.atoms[j].element == "P" and len(o_sibs) >= 2:
                    out.append("O.co2")
                else:
                    out.append("O.2" if (2 in orders or not rec.bond_orders_known) else "O.3")
            elif deg == 0 and a.resname.upper() in {"HOH", "WAT", "SOL", "H2O", "DOD"}:
                out.append("O.t3p")
            else:
                out.append("O.3")
        elif el == "S":
            n_o = sum(1 for j, _ in nb[idx] if rec.atoms[j].element == "O" and len(nb[j]) == 1)
            out.append("S.o2" if n_o >= 2 else "S.o" if n_o == 1 else "S.2" if 2 in orders else "S.3")
        elif el == "P":
            out.append("P.3")
        else:
            out.append(_SYBYL_PLAIN.get(el, el if el else "Du"))
    return out, guessed


_AD_TO_ELEMENT = {
    "A": "C", "C": "C", "N": "N", "NA": "N", "NS": "N", "OA": "O", "OS": "O", "O": "O",
    "SA": "S", "S": "S", "HD": "H", "HS": "H", "H": "H", "P": "P", "F": "F", "CL": "Cl",
    "CL1": "Cl", "BR": "Br", "I": "I", "MG": "Mg", "MN": "Mn", "ZN": "Zn", "CA": "Ca",
    "FE": "Fe", "CU": "Cu", "NA+": "Na", "K": "K", "G": "C", "G0": "C", "G1": "C", "CG0": "C",
    "CG1": "C", "W": "O", "SI": "Si", "SE": "Se", "B": "B",
}


def autodock_types(rec: MolRecord) -> tuple[list[str], bool]:
    """Return AutoDock4 atom types (keeps source types) and whether any were assigned heuristically."""
    nb = _neighbors(rec)
    out: list[str] = []
    guessed = False
    for idx, a in enumerate(rec.atoms):
        if a.type_scheme == "ad" and a.atom_type.strip():
            out.append(a.atom_type.strip())
            continue
        guessed = True
        el = a.element
        sy = a.atom_type.upper() if a.type_scheme == "sybyl" else ""
        if el == "C":
            out.append("A" if (4 in [o for _, o in nb[idx]] or sy == "C.AR") else "C")
        elif el == "N":
            # Acceptor unless it carries H or is amide/4-coordinate.
            has_h = any(rec.atoms[j].element == "H" for j, _ in nb[idx])
            deg = len(nb[idx])
            is_amide = sy in {"N.AM", "N.PL3", "N.4"}
            out.append("N" if (has_h or deg >= 3 or is_amide) else "NA")
        elif el == "O":
            out.append("OA")
        elif el == "S":
            out.append("SA")
        elif el == "H":
            polar = any(rec.atoms[j].element in {"N", "O", "S"} for j, _ in nb[idx])
            out.append("HD" if polar else "H")
        else:
            out.append((el or "C").capitalize() if len(el) == 2 else (el or "C"))
    return out, guessed


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------


def _f(tok: str, what: str, line_no: int) -> float:
    try:
        val = float(tok)
    except ValueError as exc:
        raise ChemFormatError(f"line {line_no}: invalid {what} '{tok}'") from exc
    if not math.isfinite(val):
        raise ChemFormatError(f"line {line_no}: non-finite {what} '{tok}'")
    return val


def _i(tok: str, what: str, line_no: int) -> int:
    try:
        return int(tok)
    except ValueError as exc:
        raise ChemFormatError(f"line {line_no}: invalid {what} '{tok}'") from exc


def read_mol2(text: str) -> list[MolRecord]:
    records: list[MolRecord] = []
    lines = text.splitlines()
    i = 0
    n = len(lines)
    while i < n:
        if lines[i].strip().upper() != "@<TRIPOS>MOLECULE":
            i += 1
            continue
        rec = MolRecord(source_kind="small_molecule")
        rec.title = lines[i + 1].strip() if i + 1 < n else ""
        counts = lines[i + 2].split() if i + 2 < n else []
        n_atoms = int(counts[0]) if counts and counts[0].isdigit() else -1
        n_bonds = int(counts[1]) if len(counts) > 1 and counts[1].isdigit() else -1
        mol_type = lines[i + 3].strip().upper() if i + 3 < n else ""
        if mol_type in {"BIOPOLYMER", "PROTEIN", "NUCLEIC_ACID"}:
            rec.source_kind = "macromolecule"
        charge_type = lines[i + 4].strip().upper() if i + 4 < n else ""
        has_charges = charge_type not in {"", "NO_CHARGES"}
        i += 5
        section = ""
        id_to_idx: dict[int, int] = {}
        subst_chain: dict[int, str] = {}
        atom_subst: list[int] = []
        while i < n and lines[i].strip().upper() != "@<TRIPOS>MOLECULE":
            raw = lines[i]
            s = raw.strip()
            if s.startswith("@<TRIPOS>"):
                section = s.upper()
            elif s and not s.startswith("#"):
                parts = s.split()
                if section == "@<TRIPOS>ATOM":
                    if len(parts) < 6:
                        raise ChemFormatError(f"line {i + 1}: MOL2 ATOM record needs >= 6 fields")
                    aid = _i(parts[0], "atom id", i + 1)
                    atype = parts[5]
                    el = normalize_element(atype.split(".")[0]) or element_from_atom_name(parts[1])
                    subst_id = _i(parts[6], "subst_id", i + 1) if len(parts) > 6 and parts[6].lstrip("-").isdigit() else 1
                    subst_name = parts[7] if len(parts) > 7 else "UNL"
                    resname, resseq = _split_subst_name(subst_name, subst_id)
                    charge = _f(parts[8], "charge", i + 1) if len(parts) > 8 and has_charges else None
                    id_to_idx[aid] = len(rec.atoms)
                    atom_subst.append(subst_id)
                    rec.atoms.append(
                        MolAtom(
                            name=parts[1], element=el or "X",
                            x=_f(parts[2], "x", i + 1), y=_f(parts[3], "y", i + 1), z=_f(parts[4], "z", i + 1),
                            resname=resname, resseq=resseq, het=not _is_polymer_res(resname),
                            partial_charge=charge, atom_type=atype, type_scheme="sybyl", serial=aid,
                        )
                    )
                elif section == "@<TRIPOS>BOND":
                    if len(parts) < 4:
                        raise ChemFormatError(f"line {i + 1}: MOL2 BOND record needs 4 fields")
                    a1, a2 = _i(parts[1], "bond atom", i + 1), _i(parts[2], "bond atom", i + 1)
                    if a1 not in id_to_idx or a2 not in id_to_idx:
                        raise ChemFormatError(f"line {i + 1}: MOL2 bond references unknown atom id")
                    bt = parts[3].lower()
                    order = {"1": 1, "2": 2, "3": 3, "ar": 4, "am": 5}.get(bt, 1)
                    x, y = id_to_idx[a1], id_to_idx[a2]
                    rec.bonds.append((min(x, y), max(x, y), order))
                elif section == "@<TRIPOS>SUBSTRUCTURE" and len(parts) >= 6:
                    # subst_id subst_name root_atom subst_type dict_type chain ...
                    if parts[0].isdigit():
                        subst_chain[int(parts[0])] = parts[5]
                elif section == "@<TRIPOS>CRYSIN" and len(parts) >= 6:
                    rec.cell = tuple(float(v) for v in parts[:6])  # type: ignore[assignment]
            i += 1
        if n_atoms >= 0 and n_atoms != len(rec.atoms):
            raise ChemFormatError(
                f"MOL2 '{rec.title}': header declares {n_atoms} atoms but {len(rec.atoms)} were read"
            )
        if n_bonds > 0 and n_bonds != len(rec.bonds):
            raise ChemFormatError(
                f"MOL2 '{rec.title}': header declares {n_bonds} bonds but {len(rec.bonds)} were read"
            )
        rec.bond_orders_known = bool(rec.bonds)
        for a, sid in zip(rec.atoms, atom_subst):
            ch = subst_chain.get(sid, "")
            if ch and ch != "****" and len(ch) <= 4:
                a.chain = ch
        _assign_chain_from_subst(rec)
        records.append(rec)
    if not records:
        raise ChemFormatError("no @<TRIPOS>MOLECULE record found")
    return records


def _split_subst_name(subst: str, subst_id: int) -> tuple[str, int]:
    m = re.match(r"^([A-Za-z]{1,4}?)(-?\d+)$", subst)
    if m and len(m.group(1)) >= 2:
        return m.group(1).upper(), int(m.group(2))
    return (subst[:4] or "UNL").upper(), subst_id


def _assign_chain_from_subst(rec: MolRecord) -> None:
    for a in rec.atoms:
        if not a.chain:
            a.chain = "A"


def _is_polymer_res(resname: str) -> bool:
    try:
        info = gemmi.find_tabulated_residue(resname.strip().upper())
    except Exception:
        return False
    return bool(info and (info.is_amino_acid() or info.is_nucleic_acid()))


_SDF_CHG_CODE = {1: 3, 2: 2, 3: 1, 4: 0, 5: -1, 6: -2, 7: -3}  # code -> formal charge


def read_sdf(text: str) -> list[MolRecord]:
    blocks: list[list[str]] = []
    cur: list[str] = []
    for ln in text.splitlines():
        if ln.strip() == "$$$$":
            blocks.append(cur)
            cur = []
        else:
            cur.append(ln)
    if any(x.strip() for x in cur):
        blocks.append(cur)
    records: list[MolRecord] = []
    for bi, lines in enumerate(blocks):
        if not any(x.strip() for x in lines):
            continue
        if len(lines) < 4:
            raise ChemFormatError(f"SDF record {bi + 1}: truncated header")
        rec = MolRecord(source_kind="small_molecule", title=lines[0].strip())
        counts = lines[3]
        if "V3000" in counts:
            end = _read_v3000(lines, rec)
        elif "V2000" in counts or counts[:6].replace(" ", "").isdigit():
            end = _read_v2000(lines, rec)
        else:
            raise ChemFormatError(f"SDF record {bi + 1}: counts line is neither V2000 nor V3000")
        _read_sdf_props(lines[end:], rec)
        pc = rec.properties.get("atom.dprop.PartialCharge")
        if pc:
            vals = pc.split()
            if len(vals) == len(rec.atoms):
                for a, v in zip(rec.atoms, vals):
                    a.partial_charge = float(v)
        rec.bond_orders_known = True
        for a in rec.atoms:
            a.chain = a.chain or "A"
        records.append(rec)
    if not records:
        raise ChemFormatError("no MOL/SDF record found")
    return records


def _read_v2000(lines: list[str], rec: MolRecord) -> int:
    counts = lines[3]
    try:
        n_atoms = int(counts[0:3])
        n_bonds = int(counts[3:6])
    except ValueError as exc:
        raise ChemFormatError(f"invalid V2000 counts line: '{counts.rstrip()}'") from exc
    if len(lines) < 4 + n_atoms + n_bonds:
        raise ChemFormatError(f"V2000 record '{rec.title}' truncated: expected {n_atoms} atoms and {n_bonds} bonds")
    for k in range(n_atoms):
        ln = lines[4 + k]
        sym = ln[31:34].strip()
        chg_code = int(ln[36:39]) if len(ln) >= 39 and ln[36:39].strip().lstrip("-").isdigit() else 0
        el = normalize_element(sym)
        rec.atoms.append(
            MolAtom(
                name=f"{sym}{k + 1}", element=el or "X",
                x=_f(ln[0:10], "x", 5 + k), y=_f(ln[10:20], "y", 5 + k), z=_f(ln[20:30], "z", 5 + k),
                formal_charge=_SDF_CHG_CODE.get(chg_code, 0), serial=k + 1,
            )
        )
    for k in range(n_bonds):
        ln = lines[4 + n_atoms + k]
        a1 = _i(ln[0:3], "bond atom", 5 + n_atoms + k) - 1
        a2 = _i(ln[3:6], "bond atom", 5 + n_atoms + k) - 1
        bt = _i(ln[6:9], "bond type", 5 + n_atoms + k)
        if not (0 <= a1 < n_atoms and 0 <= a2 < n_atoms):
            raise ChemFormatError(f"V2000 bond {k + 1} references an atom outside 1..{n_atoms}")
        rec.bonds.append((min(a1, a2), max(a1, a2), bt if bt in (1, 2, 3, 4) else 1))
    idx = 4 + n_atoms + n_bonds
    charges_from_m: dict[int, int] = {}
    while idx < len(lines):
        ln = lines[idx]
        if ln.startswith("M  END"):
            idx += 1
            break
        if ln.startswith("M  CHG"):
            toks = ln.split()[3:]
            for a, c in zip(toks[0::2], toks[1::2]):
                charges_from_m[int(a) - 1] = int(c)
        idx += 1
    if charges_from_m:  # M  CHG supersedes atom-block charge codes
        for a in rec.atoms:
            a.formal_charge = 0
        for ai, c in charges_from_m.items():
            if 0 <= ai < len(rec.atoms):
                rec.atoms[ai].formal_charge = c
    return idx


def _read_v3000(lines: list[str], rec: MolRecord) -> int:
    idx = 4
    section = ""
    while idx < len(lines):
        ln = lines[idx].strip()
        idx += 1
        if ln.startswith("M  END"):
            break
        if not ln.startswith("M  V30"):
            continue
        body = ln[6:].strip()
        up = body.upper()
        if up.startswith("BEGIN "):
            section = up.split()[1]
            continue
        if up.startswith("END "):
            section = ""
            continue
        parts = body.split()
        if section == "ATOM" and len(parts) >= 6:
            el = normalize_element(parts[1])
            chg = 0
            for kv in parts[6:]:
                if kv.upper().startswith("CHG="):
                    chg = int(kv.split("=", 1)[1])
            rec.atoms.append(
                MolAtom(
                    name=f"{parts[1]}{len(rec.atoms) + 1}", element=el or "X",
                    x=_f(parts[2], "x", idx), y=_f(parts[3], "y", idx), z=_f(parts[4], "z", idx),
                    formal_charge=chg, serial=int(parts[0]),
                )
            )
        elif section == "BOND" and len(parts) >= 4:
            bt, a1, a2 = int(parts[1]), int(parts[2]) - 1, int(parts[3]) - 1
            if not (0 <= a1 < len(rec.atoms) and 0 <= a2 < len(rec.atoms)):
                raise ChemFormatError("V3000 bond references an unknown atom")
            rec.bonds.append((min(a1, a2), max(a1, a2), bt if bt in (1, 2, 3, 4) else 1))
    if not rec.atoms:
        raise ChemFormatError(f"V3000 record '{rec.title}' has no atoms")
    return idx


def _read_sdf_props(lines: list[str], rec: MolRecord) -> None:
    key = None
    buf: list[str] = []
    for ln in lines:
        m = re.match(r"^>\s*.*<([^>]+)>", ln)
        if m:
            if key is not None:
                rec.properties[key] = "\n".join(buf).strip()
            key, buf = m.group(1), []
        elif key is not None:
            if not ln.strip():
                rec.properties[key] = "\n".join(buf).strip()
                key, buf = None, []
            else:
                buf.append(ln)
    if key is not None:
        rec.properties[key] = "\n".join(buf).strip()


def _split_models(lines: list[str]) -> list[list[str]]:
    models: list[list[str]] = []
    cur: list[str] = []
    in_model = False
    for ln in lines:
        tag = ln[:6].strip().upper()
        if tag == "MODEL":
            if cur:
                models.append(cur)
            cur, in_model = [], True
        elif tag == "ENDMDL":
            models.append(cur)
            cur, in_model = [], False
        else:
            cur.append(ln)
    if cur and (in_model or not models or any(c[:6].strip() in {"ATOM", "HETATM"} for c in cur)):
        models.append(cur)
    return [m for m in models if any(c[:6].strip() in {"ATOM", "HETATM"} for c in m)]


def _parse_cryst1(lines: Iterable[str]) -> tuple[float, float, float, float, float, float] | None:
    for ln in lines:
        if ln.startswith("CRYST1"):
            try:
                vals = tuple(float(ln[s:e]) for s, e in ((6, 15), (15, 24), (24, 33), (33, 40), (40, 47), (47, 54)))
            except ValueError:
                return None
            if vals[0] > 1.0 and vals[1] > 1.0 and vals[2] > 1.0:
                return vals  # type: ignore[return-value]
    return None


def read_pdbqt(text: str) -> list[MolRecord]:
    lines = text.splitlines()
    cell = _parse_cryst1(lines)
    out: list[MolRecord] = []
    for mi, mlines in enumerate(_split_models(lines)):
        rec = MolRecord(source_kind="small_molecule", cell=cell, title=f"model {mi + 1}")
        for ln_no, ln in enumerate(mlines, 1):
            tag = ln[:6].strip().upper()
            if tag not in {"ATOM", "HETATM"}:
                continue
            if len(ln) < 54:
                raise ChemFormatError(f"PDBQT line {ln_no}: ATOM record shorter than 54 columns")
            ad_type = ln[77:79].strip() if len(ln) >= 78 else ""
            charge_tok = ln[70:76].strip() if len(ln) >= 76 else ""
            resname = ln[17:21].strip() or "UNL"
            name = ln[12:16].strip()
            el = _AD_TO_ELEMENT.get(ad_type.upper(), "") or element_from_atom_name(name, resname)
            rec.atoms.append(
                MolAtom(
                    name=name, element=el, x=_f(ln[30:38], "x", ln_no), y=_f(ln[38:46], "y", ln_no),
                    z=_f(ln[46:54], "z", ln_no), resname=resname,
                    resseq=_i(ln[22:26].strip() or "1", "resSeq", ln_no), icode=ln[26:27].strip(),
                    chain=ln[21:22].strip() or "A", het=(tag == "HETATM") or not _is_polymer_res(resname),
                    altloc=ln[16:17].strip(),
                    occupancy=float(ln[54:60]) if ln[54:60].strip() else 1.0,
                    b_iso=float(ln[60:66]) if ln[60:66].strip() else 0.0,
                    partial_charge=float(charge_tok) if charge_tok else None,
                    atom_type=ad_type, type_scheme="ad" if ad_type else "",
                    serial=int(ln[6:11]) if ln[6:11].strip().isdigit() else 0,
                )
            )
        if rec.atoms:
            out.append(rec)
    if not out:
        raise ChemFormatError("no ATOM/HETATM records found in PDBQT")
    return out


def read_pqr(text: str) -> list[MolRecord]:
    lines = text.splitlines()
    cell = _parse_cryst1(lines)
    out: list[MolRecord] = []
    for mi, mlines in enumerate(_split_models(lines)):
        rec = MolRecord(source_kind="macromolecule", cell=cell, title=f"model {mi + 1}")
        for ln_no, ln in enumerate(mlines, 1):
            parts = ln.split()
            if not parts or parts[0].upper() not in {"ATOM", "HETATM"}:
                continue
            # ATOM serial name resName [chainID] resSeq[icode] x y z charge radius
            if len(parts) < 10:
                raise ChemFormatError(f"PQR line {ln_no}: expected >= 10 whitespace-separated fields")
            tail = parts[-5:]
            head = parts[1:-5]
            if len(head) == 4:
                serial, name, resname, resseq_tok = head
                chain = ""
            elif len(head) == 5:
                serial, name, resname, chain, resseq_tok = head
            else:
                raise ChemFormatError(f"PQR line {ln_no}: cannot split fields")
            m = re.match(r"^(-?\d+)([A-Za-z]?)$", resseq_tok)
            if not m:
                raise ChemFormatError(f"PQR line {ln_no}: invalid residue number '{resseq_tok}'")
            rec.atoms.append(
                MolAtom(
                    name=name, element=element_from_atom_name(name, resname),
                    x=_f(tail[0], "x", ln_no), y=_f(tail[1], "y", ln_no), z=_f(tail[2], "z", ln_no),
                    resname=resname, resseq=int(m.group(1)), icode=m.group(2), chain=chain or "A",
                    het=parts[0].upper() == "HETATM" or not _is_polymer_res(resname),
                    partial_charge=_f(tail[3], "charge", ln_no), radius=_f(tail[4], "radius", ln_no),
                    serial=int(serial) if serial.lstrip("-").isdigit() else 0,
                )
            )
        if rec.atoms:
            out.append(rec)
    if not out:
        raise ChemFormatError("no ATOM/HETATM records found in PQR")
    return out


def _box_to_cell(vals: list[float]) -> tuple[float, float, float, float, float, float]:
    """GRO box (nm; 3 or 9 values) -> unit cell (Angstrom, degrees)."""
    if len(vals) == 3:
        return (vals[0] * 10, vals[1] * 10, vals[2] * 10, 90.0, 90.0, 90.0)
    v1 = np.array([vals[0], vals[3], vals[4]])
    v2 = np.array([vals[5], vals[1], vals[6]])
    v3 = np.array([vals[7], vals[8], vals[2]])
    a, b, c = (float(np.linalg.norm(v)) for v in (v1, v2, v3))

    def ang(u: np.ndarray, w: np.ndarray) -> float:
        return float(np.degrees(np.arccos(np.clip(np.dot(u, w) / (np.linalg.norm(u) * np.linalg.norm(w)), -1, 1))))

    return (a * 10, b * 10, c * 10, ang(v2, v3), ang(v1, v3), ang(v1, v2))


def _cell_to_box(cell: tuple[float, float, float, float, float, float]) -> list[float]:
    """Unit cell (Angstrom, degrees) -> GRO box vectors (nm), GROMACS lower-triangular convention."""
    a, b, c, al, be, ga = cell
    if abs(al - 90) < 1e-3 and abs(be - 90) < 1e-3 and abs(ga - 90) < 1e-3:
        return [a / 10, b / 10, c / 10]
    al, be, ga = (math.radians(v) for v in (al, be, ga))
    v1 = (a, 0.0, 0.0)
    v2 = (b * math.cos(ga), b * math.sin(ga), 0.0)
    cx = c * math.cos(be)
    cy = c * (math.cos(al) - math.cos(be) * math.cos(ga)) / math.sin(ga)
    cz = math.sqrt(max(c * c - cx * cx - cy * cy, 0.0))
    v3 = (cx, cy, cz)
    # v1(x) v2(y) v3(z) v1(y) v1(z) v2(x) v2(z) v3(x) v3(y)
    return [x / 10 for x in (v1[0], v2[1], v3[2], v1[1], v1[2], v2[0], v2[2], v3[0], v3[1])]


def read_gro(text: str) -> list[MolRecord]:
    lines = text.splitlines()
    out: list[MolRecord] = []
    i = 0
    while i < len(lines):
        if not lines[i].strip() and i == len(lines) - 1:
            break
        title = lines[i].strip()
        if i + 1 >= len(lines):
            raise ChemFormatError("GRO: missing atom count line")
        try:
            n = int(lines[i + 1].strip())
        except ValueError as exc:
            raise ChemFormatError(f"GRO line {i + 2}: invalid atom count '{lines[i + 1].strip()}'") from exc
        if i + 2 + n >= len(lines):
            raise ChemFormatError(f"GRO frame '{title}' truncated: expected {n} atoms + box line")
        rec = MolRecord(source_kind="md", title=title)
        # Precision: decimal places are inferred from the x field (default 3).
        first = lines[i + 2] if n else ""
        dot = first.find(".", 20)
        ndec = 3
        if dot >= 0:
            nxt = first.find(".", dot + 1)
            if nxt > dot:
                ndec = max(1, nxt - dot - 5)
        w = ndec + 5
        for k in range(n):
            ln = lines[i + 2 + k]
            ln_no = i + 3 + k
            if len(ln) < 20 + 3 * w:
                raise ChemFormatError(f"GRO line {ln_no}: shorter than {20 + 3 * w} columns")
            resnr = ln[0:5].strip()
            resname = ln[5:10].strip() or "UNL"
            name = ln[10:15].strip()
            x = _f(ln[20:20 + w], "x", ln_no) * 10
            y = _f(ln[20 + w:20 + 2 * w], "y", ln_no) * 10
            z = _f(ln[20 + 2 * w:20 + 3 * w], "z", ln_no) * 10
            rec.atoms.append(
                MolAtom(
                    name=name, element=element_from_atom_name(name, resname), x=x, y=y, z=z,
                    resname=resname, resseq=int(resnr) if resnr.lstrip("-").isdigit() else 1,
                    chain="A", het=not _is_polymer_res(resname),
                    serial=int(ln[15:20]) if ln[15:20].strip().isdigit() else k + 1,
                )
            )
        _infer_chains_from_numbering(rec)
        box_line = lines[i + 2 + n].split()
        try:
            box_vals = [float(v) for v in box_line]
        except ValueError as exc:
            raise ChemFormatError(f"GRO frame '{title}': invalid box line") from exc
        if len(box_vals) not in (3, 9):
            raise ChemFormatError(f"GRO frame '{title}': box line needs 3 or 9 values, got {len(box_vals)}")
        if any(v > 0 for v in box_vals[:3]):
            rec.cell = _box_to_cell(box_vals)
        out.append(rec)
        i += 3 + n
    if not out:
        raise ChemFormatError("no GRO frame found")
    return out


_CHAIN_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def _infer_chains_from_numbering(rec: MolRecord) -> None:
    """GRO has no chain IDs: start a new chain whenever polymer residue numbering restarts, so
    multi-chain systems never collapse residues that share a number (e.g. A:33 and B:33)."""
    k = 0
    prev: int | None = None
    prev_key = None
    for a in rec.atoms:
        key = (a.resseq, a.resname)
        if key != prev_key:
            if prev is not None and a.resseq < prev and not a.het:
                k += 1
            prev = a.resseq
            prev_key = key
        a.chain = _CHAIN_LETTERS[k % len(_CHAIN_LETTERS)] if k < len(_CHAIN_LETTERS) else f"C{k}"


def read_xyz(text: str) -> list[MolRecord]:
    lines = text.splitlines()
    out: list[MolRecord] = []
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        try:
            n = int(lines[i].split()[0])
        except (ValueError, IndexError) as exc:
            raise ChemFormatError(f"XYZ line {i + 1}: expected atom count") from exc
        if i + 1 + n >= len(lines) + 1:
            raise ChemFormatError(f"XYZ frame at line {i + 1} truncated: expected {n} atoms")
        rec = MolRecord(source_kind="small_molecule", title=lines[i + 1].strip() if i + 1 < len(lines) else "")
        m = re.search(r'Lattice="([^"]+)"', rec.title)
        for k in range(n):
            ln_no = i + 3 + k
            if i + 2 + k >= len(lines):
                raise ChemFormatError(f"XYZ frame truncated at line {ln_no}")
            parts = lines[i + 2 + k].split()
            if len(parts) < 4:
                raise ChemFormatError(f"XYZ line {ln_no}: expected 'element x y z'")
            sym = parts[0]
            el = normalize_element(sym) if not sym.isdigit() else gemmi.Element(int(sym)).name
            if not el:
                raise ChemFormatError(f"XYZ line {ln_no}: unknown element '{sym}'")
            rec.atoms.append(
                MolAtom(
                    name=f"{el}{k + 1}", element=el, x=_f(parts[1], "x", ln_no),
                    y=_f(parts[2], "y", ln_no), z=_f(parts[3], "z", ln_no), chain="A", serial=k + 1,
                )
            )
        if m:
            try:
                v = [float(t) for t in m.group(1).split()]
                if len(v) == 9:
                    a, b, c = (np.array(v[0:3]), np.array(v[3:6]), np.array(v[6:9]))
                    la, lb, lc = (float(np.linalg.norm(t)) for t in (a, b, c))
                    rec.cell = (
                        la, lb, lc,
                        float(np.degrees(np.arccos(np.dot(b, c) / (lb * lc)))),
                        float(np.degrees(np.arccos(np.dot(a, c) / (la * lc)))),
                        float(np.degrees(np.arccos(np.dot(a, b) / (la * lb)))),
                    )
            except Exception:
                pass
        out.append(rec)
        i += 2 + n
    if not out:
        raise ChemFormatError("no XYZ frame found")
    return out


# ---------------------------------------------------------------------------
# gemmi <-> MolRecord
# ---------------------------------------------------------------------------


def records_from_gemmi(st: gemmi.Structure, conect: dict[int, list[int]] | None = None) -> list[MolRecord]:
    """One MolRecord per model. ``conect`` (serial -> partner serials, duplicates = bond order) is used
    for connectivity when given; otherwise bonds are perceived from distances on demand."""
    out: list[MolRecord] = []
    cell = None
    if st.cell.is_crystal() and st.cell.a > 1.0:
        cell = (st.cell.a, st.cell.b, st.cell.c, st.cell.alpha, st.cell.beta, st.cell.gamma)
    for mi, model in enumerate(st):
        rec = MolRecord(title=st.name or f"model {mi + 1}", cell=cell, source_kind="macromolecule")
        serial_to_idx: dict[int, int] = {}
        for ch in model:
            for res in ch:
                het = res.het_flag == "H" or not _is_polymer_res(res.name)
                for at in res:
                    serial_to_idx[at.serial] = len(rec.atoms)
                    rec.atoms.append(
                        MolAtom(
                            name=at.name, element=at.element.name if at.element.name != "X" else element_from_atom_name(at.name, res.name),
                            x=at.pos.x, y=at.pos.y, z=at.pos.z, resname=res.name, resseq=res.seqid.num,
                            icode=(res.seqid.icode or "").strip(), chain=ch.name, het=het,
                            altloc=(at.altloc or "\0").replace("\0", "").strip(), occupancy=at.occ,
                            b_iso=at.b_iso, formal_charge=int(at.charge), serial=at.serial,
                        )
                    )
        if conect and mi == 0:
            counts: dict[tuple[int, int], int] = {}
            for s1, partners in conect.items():
                for s2 in partners:
                    if s1 in serial_to_idx and s2 in serial_to_idx and s1 != s2:
                        a, b = sorted((serial_to_idx[s1], serial_to_idx[s2]))
                        counts[(a, b)] = counts.get((a, b), 0) + 1
            if counts:
                # Most writers list each bond from both ends; repeated entries encode bond order.
                bidirectional = all(v >= 2 for v in counts.values())
                rec.bonds = sorted(
                    (a, b, max(1, min(3, v // 2 if bidirectional else v))) for (a, b), v in counts.items()
                )
                rec.bond_orders_known = any(o > 1 for _, _, o in rec.bonds)
        out.append(rec)
    return out


def parse_conect(text: str) -> dict[int, list[int]]:
    con: dict[int, list[int]] = {}
    for ln in text.splitlines():
        if not ln.startswith("CONECT"):
            continue
        try:
            src = int(ln[6:11])
        except ValueError:
            continue
        for s, e in ((11, 16), (16, 21), (21, 26), (26, 31)):
            tok = ln[s:e].strip()
            if tok.isdigit():
                con.setdefault(src, []).append(int(tok))
    return con


def records_to_gemmi(records: list[MolRecord], name: str) -> tuple[gemmi.Structure, list[list[int]]]:
    """Build a gemmi Structure (one model per record). Returns the structure and, per record, the
    atom order of the written structure (index into ``record.atoms``) for CONECT/serial mapping."""
    st = gemmi.Structure()
    st.name = name or "structure"
    orders: list[list[int]] = []
    for mi, rec in enumerate(records):
        model = gemmi.Model(mi + 1)
        # Group only *contiguous* atoms into residues/chains so the written atom order equals the
        # source order (GRO/XYZ/MOL2 often repeat residue numbers without distinct chain IDs).
        blocks: list[tuple[str, list[list[int]]]] = []
        prev_key = None
        for idx, a in enumerate(rec.atoms):
            cid = a.chain or "A"
            key = (cid, a.resseq, a.icode, a.resname)
            if not blocks or blocks[-1][0] != cid:
                blocks.append((cid, []))
                prev_key = None
            if key != prev_key:
                blocks[-1][1].append([])
                prev_key = key
            blocks[-1][1][-1].append(idx)
        order: list[int] = []
        for cid, res_lists in blocks:
            ch = gemmi.Chain(cid)
            for idxs in res_lists:
                first = rec.atoms[idxs[0]]
                res = gemmi.Residue()
                res.name = first.resname[:5] or "UNL"
                res.seqid = gemmi.SeqId(first.resseq, first.icode[:1] if first.icode else " ")
                res.het_flag = "H" if first.het else "A"
                for i in idxs:
                    a = rec.atoms[i]
                    at = gemmi.Atom()
                    at.name = a.name[:4] if len(a.name) <= 4 else a.name
                    at.element = gemmi.Element(a.element or "X")
                    at.pos = gemmi.Position(a.x, a.y, a.z)
                    at.occ = float(a.occupancy)
                    at.b_iso = float(a.b_iso)
                    at.charge = int(a.formal_charge)
                    if a.altloc:
                        at.altloc = a.altloc[0]
                    res.add_atom(at)
                    order.append(i)
                ch.add_residue(res)
            model.add_chain(ch)
        st.add_model(model)
        orders.append(order)
    cell = next((r.cell for r in records if r.cell), None)
    if cell:
        st.cell = gemmi.UnitCell(*cell)
        st.spacegroup_hm = "P 1"
    st.setup_entities()
    return st, orders


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def _pdb_atom_name(name: str, element: str) -> str:
    n = name[:4]
    if len(n) < 4 and len(element) == 1 and not n[:1].isdigit():
        return f" {n:<3}"
    return f"{n:<4}"


def _pdb_line(rec_tag: str, serial: int, a: MolAtom, chain: str, tail: str) -> str:
    return (
        f"{rec_tag:<6}{serial % 100000:5d} {_pdb_atom_name(a.name, a.element)}{(a.altloc or ' ')[:1]}"
        f"{a.resname[:4]:<4}{chain[:1]:1}{a.resseq % 10000:4d}{(a.icode or ' ')[:1]}   "
        f"{a.x:8.3f}{a.y:8.3f}{a.z:8.3f}{tail}"
    )


def _cryst1(cell) -> str:
    a, b, c, al, be, ga = cell
    return f"CRYST1{a:9.3f}{b:9.3f}{c:9.3f}{al:7.2f}{be:7.2f}{ga:7.2f} P 1           1"


def write_pqr(records: list[MolRecord]) -> tuple[str, list[str]]:
    warnings: list[str] = []
    out: list[str] = ["REMARK   1 PQR written by Eumbra (charge in e, radius in Angstrom)"]
    if records and records[0].cell:
        out.append(_cryst1(records[0].cell))
    multi = len(records) > 1
    no_q = any(not r.has_partial_charges for r in records)
    no_r = any(any(a.radius is None for a in r.atoms) for r in records)
    if no_q:
        warnings.append("Source has no partial charges: PQR charges written as 0.0000 (assign them with PDB2PQR/AMBER/CHARMM before electrostatics).")
    if no_r:
        warnings.append("Source has no atomic radii: PQR radii taken from element van der Waals radii.")
    for mi, rec in enumerate(records):
        if multi:
            out.append(f"MODEL     {mi + 1:4d}")
        for k, a in enumerate(rec.atoms, 1):
            q = a.partial_charge if a.partial_charge is not None else 0.0
            r = a.radius if a.radius is not None else vdw_radius(a.element)
            tag = "HETATM" if a.het else "ATOM"
            # Whitespace-delimited (APBS / PDB2PQR): every field is space-separated so wide
            # residue numbers or coordinates never merge.
            out.append(
                f"{tag:<6} {k:6d} {a.name[:4]:<4} {a.resname[:4]:<4} {(a.chain or 'A')[:1]} "
                f"{a.resseq:5d}{(a.icode or '')[:1]} {a.x:9.3f} {a.y:9.3f} {a.z:9.3f} {q:8.4f} {r:7.4f}"
            )
        out.append("TER")
        if multi:
            out.append("ENDMDL")
    out.append("END")
    return "\n".join(out) + "\n", warnings


def write_pdbqt(records: list[MolRecord]) -> tuple[str, list[str]]:
    warnings: list[str] = []
    out: list[str] = ["REMARK  Name = written by Eumbra (rigid PDBQT: no ROOT/BRANCH torsion tree)"]
    multi = len(records) > 1
    any_guess = False
    for mi, rec in enumerate(records):
        if not rec.bonds:
            perceive_bonds(rec)
        types, guessed = autodock_types(rec)
        any_guess = any_guess or guessed
        if not rec.has_partial_charges:
            warnings.append("Source has no partial charges: PDBQT charges written as +0.000 (compute Gasteiger charges with Meeko/ADFR before docking).")
        if multi:
            out.append(f"MODEL     {mi + 1:4d}")
        for k, (a, t) in enumerate(zip(rec.atoms, types), 1):
            q = a.partial_charge if a.partial_charge is not None else 0.0
            tag = "HETATM" if a.het else "ATOM"
            line = _pdb_line(tag, k, a, a.chain or "A", f"{a.occupancy:6.2f}{a.b_iso:6.2f}    {q:+6.3f} {t:<2}")
            out.append(line)
        out.append("TER")
        if multi:
            out.append("ENDMDL")
    if any_guess:
        warnings.append("AutoDock atom types assigned from elements/connectivity (aromatic carbons need bond orders; verify with Meeko/ADFR for docking).")
    warnings.append("PDBQT written as a rigid structure (receptor-style); ligand torsion trees are not generated.")
    return "\n".join(out) + "\n", list(dict.fromkeys(warnings))


def write_mol2(records: list[MolRecord]) -> tuple[str, list[str]]:
    warnings: list[str] = []
    out: list[str] = []
    any_guess = False
    for rec in records:
        if not rec.bonds:
            perceive_bonds(rec)
            if len(rec.atoms) > 1:
                warnings.append("Source has no bonds: connectivity perceived from interatomic distances (all single bonds).")
        elif not rec.bond_orders_known:
            warnings.append("Source bond orders unknown: bonds written as single bonds.")
        types, guessed = sybyl_types(rec)
        any_guess = any_guess or guessed
        has_q = rec.has_partial_charges
        if not has_q:
            warnings.append("Source has no partial charges: MOL2 written with NO_CHARGES.")
        is_bio = rec.source_kind == "macromolecule" and any(not a.het for a in rec.atoms)
        # substructures = residues
        subst_ids: dict[tuple[str, int, str, str], int] = {}
        for a in rec.atoms:
            subst_ids.setdefault((a.chain, a.resseq, a.icode, a.resname), len(subst_ids) + 1)
        out.append("@<TRIPOS>MOLECULE")
        out.append(rec.title or "molecule")
        out.append(f"{len(rec.atoms):5d} {len(rec.bonds):5d} {len(subst_ids):5d} 0 0")
        out.append("BIOPOLYMER" if is_bio else "SMALL")
        out.append("USER_CHARGES" if has_q else "NO_CHARGES")
        out.append("")
        out.append("@<TRIPOS>ATOM")
        for k, (a, t) in enumerate(zip(rec.atoms, types), 1):
            sid = subst_ids[(a.chain, a.resseq, a.icode, a.resname)]
            sname = f"{a.resname}{a.resseq}{a.icode}" if a.resname else "UNL1"
            q = a.partial_charge if a.partial_charge is not None else 0.0
            out.append(f"{k:7d} {a.name or a.element:<8s}{a.x:10.4f}{a.y:10.4f}{a.z:10.4f} {t:<6s}{sid:5d} {sname:<8s}{q:10.4f}")
        out.append("@<TRIPOS>BOND")
        for k, (i, j, o) in enumerate(rec.bonds, 1):
            bt = {1: "1", 2: "2", 3: "3", 4: "ar", 5: "am"}.get(o, "1")
            out.append(f"{k:6d}{i + 1:6d}{j + 1:6d} {bt}")
        out.append("@<TRIPOS>SUBSTRUCTURE")
        first_atom: dict[int, int] = {}
        for k, a in enumerate(rec.atoms, 1):
            first_atom.setdefault(subst_ids[(a.chain, a.resseq, a.icode, a.resname)], k)
        for (chain, resseq, icode, resname), sid in subst_ids.items():
            stype = "RESIDUE" if is_bio else "GROUP"
            out.append(f"{sid:6d} {resname}{resseq}{icode:<6s} {first_atom[sid]:6d} {stype} 1 {chain or 'A'} {resname}")
        if rec.cell:
            out.append("@<TRIPOS>CRYSIN")
            out.append("   " + " ".join(f"{v:.4f}" for v in rec.cell) + " 1 1")
        out.append("")
    if any_guess:
        warnings.append("SYBYL atom types assigned heuristically from elements and connectivity.")
    return "\n".join(out), list(dict.fromkeys(warnings))


_CHG_TO_CODE = {3: 1, 2: 2, 1: 3, 0: 0, -1: 5, -2: 6, -3: 7}


def write_sdf(records: list[MolRecord], single: bool = False) -> tuple[str, list[str]]:
    warnings: list[str] = []
    blocks: list[str] = []
    for rec in (records[:1] if single else records):
        if not rec.bonds:
            perceive_bonds(rec)
            if len(rec.atoms) > 1:
                warnings.append("Source has no bonds: connectivity perceived from interatomic distances (all single bonds).")
        elif not rec.bond_orders_known:
            warnings.append("Source bond orders unknown: bonds written as single bonds.")
        if rec.source_kind == "macromolecule" and any(not a.het for a in rec.atoms):
            warnings.append("Residue names/numbers and chain IDs are not representable in MOL/SDF and were dropped.")
        lines = [rec.title[:80] or "molecule", "  Eumbra          3D", ""]
        n_a, n_b = len(rec.atoms), len(rec.bonds)
        use_v3000 = n_a > 999 or n_b > 999
        if not use_v3000:
            lines.append(f"{n_a:3d}{n_b:3d}  0  0  0  0  0  0  0  0999 V2000")
            for a in rec.atoms:
                sym = a.element if a.element and a.element != "X" else "*"
                lines.append(
                    f"{a.x:10.4f}{a.y:10.4f}{a.z:10.4f} {sym:<3} 0{_CHG_TO_CODE.get(a.formal_charge, 0):3d}  0  0  0  0  0  0  0  0  0  0"
                )
            for i, j, o in rec.bonds:
                lines.append(f"{i + 1:3d}{j + 1:3d}{(o if o in (1, 2, 3, 4) else 1):3d}  0  0  0  0")
            chg = [(k + 1, a.formal_charge) for k, a in enumerate(rec.atoms) if a.formal_charge]
            for s in range(0, len(chg), 8):
                chunk = chg[s:s + 8]
                lines.append(f"M  CHG{len(chunk):3d}" + "".join(f" {i:3d} {c:3d}" for i, c in chunk))
        else:
            lines.append("  0  0  0     0  0            999 V3000")
            lines.append("M  V30 BEGIN CTAB")
            lines.append(f"M  V30 COUNTS {n_a} {n_b} 0 0 0")
            lines.append("M  V30 BEGIN ATOM")
            for k, a in enumerate(rec.atoms, 1):
                sym = a.element if a.element and a.element != "X" else "*"
                chg = f" CHG={a.formal_charge}" if a.formal_charge else ""
                lines.append(f"M  V30 {k} {sym} {a.x:.4f} {a.y:.4f} {a.z:.4f} 0{chg}")
            lines.append("M  V30 END ATOM")
            lines.append("M  V30 BEGIN BOND")
            for k, (i, j, o) in enumerate(rec.bonds, 1):
                lines.append(f"M  V30 {k} {(o if o in (1, 2, 3, 4) else 1)} {i + 1} {j + 1}")
            lines.append("M  V30 END BOND")
            lines.append("M  V30 END CTAB")
        lines.append("M  END")
        if not single:
            props = dict(rec.properties)
            if rec.has_partial_charges:
                props["atom.dprop.PartialCharge"] = " ".join(f"{a.partial_charge:.4f}" for a in rec.atoms)
            for k, v in props.items():
                lines.append(f">  <{k}>")
                lines.append(v)
                lines.append("")
            lines.append("$$$$")
        blocks.append("\n".join(lines))
    if single and any(r.has_partial_charges for r in records):
        warnings.append("Partial charges are not stored in a .mol file (use .sdf to keep them as an atom property).")
    return "\n".join(blocks) + "\n", list(dict.fromkeys(warnings))


def write_gro(records: list[MolRecord]) -> tuple[str, list[str]]:
    warnings: list[str] = []
    out: list[str] = []
    for rec in records:
        out.append((rec.title or "Generated by Eumbra")[:80])
        out.append(f"{len(rec.atoms):5d}")
        # GROMACS numbers residues per contiguous block.
        prev_key = None
        resnr = 0
        for k, a in enumerate(rec.atoms, 1):
            key = (a.chain, a.resseq, a.icode, a.resname)
            if key != prev_key:
                resnr = a.resseq if a.resseq > 0 else resnr + 1
                prev_key = key
            out.append(
                f"{resnr % 100000:5d}{a.resname[:5]:<5}{a.name[:5]:>5}{k % 100000:5d}"
                f"{a.x / 10:8.3f}{a.y / 10:8.3f}{a.z / 10:8.3f}"
            )
        if rec.cell:
            box = _cell_to_box(rec.cell)
        else:
            xyz = rec.coords()
            ext = (xyz.max(axis=0) - xyz.min(axis=0)) / 10 + 2.0 if len(xyz) else np.array([1.0, 1.0, 1.0])
            box = [float(v) for v in ext]
            warnings.append("Source has no periodic box: GRO box set to the coordinate extent + 2.0 nm (atoms not re-centred).")
        out.append("".join(f"{v:10.5f}" for v in box))
    if any(len(r.atoms) > 99999 for r in records):
        warnings.append("More than 99,999 atoms: GRO atom/residue numbers wrap modulo 100,000 (GROMACS convention).")
    if any(r.has_partial_charges for r in records):
        warnings.append("Partial charges are not stored in GRO (they belong to the topology .top/.itp).")
    if len({a.chain for r in records for a in r.atoms}) > 1:
        warnings.append("Chain IDs are not stored in GRO; residue numbering is kept.")
    return "\n".join(out) + "\n", warnings


def write_xyz(records: list[MolRecord]) -> tuple[str, list[str]]:
    warnings: list[str] = []
    out: list[str] = []
    for rec in records:
        out.append(str(len(rec.atoms)))
        comment = (rec.title or "Generated by Eumbra").replace("\n", " ")
        if rec.cell:
            a, b, c, al, be, ga = rec.cell
            uc = gemmi.UnitCell(a, b, c, al, be, ga)
            m = uc.orth.mat.tolist()
            vecs = [m[0][0], m[1][0], m[2][0], m[0][1], m[1][1], m[2][1], m[0][2], m[1][2], m[2][2]]
            comment = f'Lattice="{" ".join(f"{v:.6f}" for v in vecs)}" Properties=species:S:1:pos:R:3 {comment}'
        out.append(comment)
        for a in rec.atoms:
            out.append(f"{(a.element if a.element and a.element != 'X' else 'X'):<2s} {a.x:15.8f} {a.y:15.8f} {a.z:15.8f}")
    warnings.append("XYZ keeps only elements and coordinates (names, residues, charges and bonds are dropped).")
    return "\n".join(out) + "\n", warnings


READERS = {
    ".mol2": read_mol2,
    ".sdf": read_sdf,
    ".mol": read_sdf,
    ".pdbqt": read_pdbqt,
    ".pqr": read_pqr,
    ".gro": read_gro,
    ".xyz": read_xyz,
}
