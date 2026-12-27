"""Superposition-free C-alpha Local Distance Difference Test (lDDT).

Mariani et al. 2013 (doi:10.1093/bioinformatics/btt473) with C-alpha atoms only. Reference implementation:
OpenStructure 2.12.0, ``ost.mol.alg.lddt.lDDTScorer(bb_only=True)``.

* Reference distances: every pair of C-alpha atoms of different residues closer than 15 A in the NATIVE, within and
  between all of its protein chains.
* A distance is conserved at a threshold if the model's distance differs by at most 0.5, 1, 2 or 4 A.
* Global score: conserved distances / reference distances, averaged over the four thresholds. A distance whose
  residue or chain is missing in the model is not conserved. It never leaves the denominator.
* Per residue: the same over the distances that involve this residue.
* Residues and chains that exist only in the model are reported, not penalised.

``comparable_lddt`` uses only the distances that exist in both structures. It says nothing about missing parts and is
never the headline score. None of this is pLDDT, which is a predicted confidence stored in a file.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

import gemmi
import numpy as np
from scipy.spatial import cKDTree

from .rmsd import _ALIGNER, _resname_to_aa1

DEFAULT_INCLUSION_RADIUS = 15.0
DEFAULT_THRESHOLDS: tuple[float, ...] = (0.5, 1.0, 2.0, 4.0)
# Coordinates carry 0.001 A. The margin only absorbs float64 rounding, so that a distance on a limit falls on the same
# side in every orientation and on every platform.
_ROUNDING = 1e-9


@dataclass
class ResidueLDDT:
    """One native residue with a C-alpha. ``lddt`` is None if it is missing in the model or has no reference pair."""

    chain: str
    seq: int
    icode: str
    resn: str
    status: str  # "matched" | "missing" (no model residue) | "no_model_ca" (model residue without C-alpha)
    model_chain: str | None = None
    model_seq: int | None = None
    model_icode: str | None = None
    model_resn: str | None = None
    lddt: float | None = None
    reference_pairs: int = 0
    comparable_pairs: int = 0
    conserved: tuple[int, ...] = ()


@dataclass
class ChainLDDT:
    """Intra-chain C-alpha lDDT of one mapped Model -> Native chain pair."""

    model_chain: str
    native_chain: str
    lddt: float | None
    residue_count: int  # matched residues
    pair_count: int  # reference pairs
    comparable_pairs: int = 0
    comparable_lddt: float | None = None
    reference_residues: int = 0
    model_residues: int = 0
    correspondence: str = ""  # "numbering" | "alignment"


@dataclass
class ComplexLDDTResult:
    """Global and per-chain C-alpha lDDT with the coverage behind it."""

    complex_lddt: float | None
    per_chain_lddt_mean: float | None
    per_chain_lddt_list: str
    per_chain: list[ChainLDDT] = field(default_factory=list)
    total_pairs: int = 0  # reference pairs
    aligned_ca: int = 0  # matched residues
    status: str = "ok"  # "ok" | "no_protein" | "no_reference_pairs" | "no_matched_residues"
    comparable_lddt: float | None = None
    comparable_pairs: int = 0
    inter_chain_pairs: int = 0
    conserved: tuple[int, ...] = ()
    reference_residues: int = 0
    model_residues: int = 0
    reference_residues_without_ca: int = 0
    model_residues_without_ca: int = 0
    unmapped_native_chains: list[str] = field(default_factory=list)
    unmapped_model_chains: list[str] = field(default_factory=list)
    duplicate_residues: int = 0
    inclusion_radius: float = DEFAULT_INCLUSION_RADIUS
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS
    residues: list[ResidueLDDT] = field(default_factory=list)

    @property
    def matched_residues(self) -> int:
        return self.aligned_ca

    @property
    def missing_residues(self) -> int:
        return self.reference_residues - self.aligned_ca

    @property
    def unmapped_model_residues(self) -> int:
        return self.model_residues - self.aligned_ca

    @property
    def missing_pairs(self) -> int:
        return self.total_pairs - self.comparable_pairs

    @property
    def residue_coverage(self) -> float | None:
        return self.aligned_ca / self.reference_residues if self.reference_residues else None

    @property
    def pair_coverage(self) -> float | None:
        return self.comparable_pairs / self.total_pairs if self.total_pairs else None

    def summary(self) -> dict[str, Any]:
        """Everything except the residue list, unrounded."""
        out = {k: v for k, v in vars(self).items() if k not in ("residues", "per_chain", "total_pairs", "aligned_ca")}
        out.update(
            reference_pairs=self.total_pairs,
            matched_residues=self.matched_residues,
            missing_residues=self.missing_residues,
            unmapped_model_residues=self.unmapped_model_residues,
            missing_pairs=self.missing_pairs,
            residue_coverage=self.residue_coverage,
            pair_coverage=self.pair_coverage,
            chains=[asdict(c) for c in self.per_chain],
        )
        return out


@dataclass
class _Residue:
    seq: int
    icode: str
    resn: str
    xyz: tuple[float, float, float] | None

    @property
    def key(self) -> tuple[int, str]:
        return self.seq, self.icode


# -- Scoring ----------------------------------------------------------------------------------------------


def _reference_pairs(xyz: np.ndarray, radius: float) -> tuple[np.ndarray, np.ndarray]:
    """Index pairs closer than ``radius`` and their distances. Sparse: memory grows with the pairs, not with N^2."""
    if len(xyz) < 2:
        return np.empty((0, 2), dtype=np.intp), np.empty(0)
    idx = cKDTree(xyz).query_pairs(r=radius, output_type="ndarray")
    dist = np.linalg.norm(xyz[idx[:, 0]] - xyz[idx[:, 1]], axis=1)
    keep = dist < radius - _ROUNDING
    return idx[keep], dist[keep]


def _conserved(mod_xyz: np.ndarray, idx: np.ndarray, dist: np.ndarray, thresholds: tuple[float, ...]) -> np.ndarray:
    """Boolean (pairs, thresholds)."""
    delta = np.abs(np.linalg.norm(mod_xyz[idx[:, 0]] - mod_xyz[idx[:, 1]], axis=1) - dist)
    return delta[:, None] <= np.asarray(thresholds, dtype=np.float64) + _ROUNDING


def _score_coords_ca_lddt(
    mod_xyz: np.ndarray,
    nat_xyz: np.ndarray,
    *,
    inclusion_radius: float = DEFAULT_INCLUSION_RADIUS,
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
) -> tuple[float | None, int]:
    """lDDT and number of reference pairs of two complete, already matched coordinate sets."""
    mod_xyz, nat_xyz = np.asarray(mod_xyz, dtype=np.float64), np.asarray(nat_xyz, dtype=np.float64)
    if len(mod_xyz) != len(nat_xyz):
        return None, 0
    idx, dist = _reference_pairs(nat_xyz, float(inclusion_radius))
    return _fraction(_conserved(mod_xyz, idx, dist, thresholds).sum(), len(idx), len(thresholds)), len(idx)


def _fraction(kept: int, pairs: int, n_thresholds: int) -> float | None:
    return int(kept) / (int(pairs) * n_thresholds) if pairs else None


# -- Residues ---------------------------------------------------------------------------------------------


def _protein_chains(st: gemmi.Structure, label: str) -> tuple[dict[str, list[_Residue]], int]:
    """{chain: residues} of the first model's protein chains, and the number of residues recorded twice.

    Coordinates stay in float64. A residue with alternatives counts once, with the C-alpha of highest occupancy
    (the first one on a tie).
    """
    clean = st.clone()
    if len(clean) > 1:
        del clean[1:]
    clean.merge_chain_parts()
    clean.setup_entities()
    clean.remove_ligands_and_waters()
    chains: dict[str, list[_Residue]] = {}
    duplicates = 0
    for ch in clean[0] if len(clean) else ():
        rows: list[_Residue] = []
        groups: list[list[gemmi.Residue]] = []
        for res in ch:
            # Alternatives of one position follow each other and carry altloc labels (microheterogeneity).
            if groups and groups[-1][0].seqid == res.seqid and any(a.has_altloc() for a in res):
                groups[-1].append(res)
            else:
                groups.append([res])
        for group in groups:
            alternatives = [(a.occ, r, a) for r in group for a in r if a.name == "CA" and a.element == gemmi.Element("C")]
            head = group[0]
            icode = head.seqid.icode.strip()
            if not alternatives:
                if not gemmi.find_tabulated_residue(head.name).is_nucleic_acid():
                    rows.append(_Residue(head.seqid.num, icode, head.name, None))
                continue
            _, res, atom = max(alternatives, key=lambda x: x[0])
            xyz = atom.pos.x, atom.pos.y, atom.pos.z
            if not np.all(np.isfinite(xyz)):
                raise ValueError(f"The {label} has a C-alpha without finite coordinates at {ch.name}/{head.seqid}")
            row = _Residue(head.seqid.num, icode, res.name, xyz)
            if any(r.key == row.key and r.xyz == xyz for r in rows[-1:]):
                duplicates += 1
                continue
            rows.append(row)
        if any(r.xyz for r in rows):
            chains[ch.name] = rows
    return chains, duplicates


def match_residues(model: list[_Residue], native: list[_Residue]) -> tuple[list[tuple[int, int]], str]:
    """Index pairs (model, native) of corresponding residues, and what they rest on.

    The BLOSUM62 alignment used for RMSD finds the register. If the residue numbers, up to one constant offset, match
    at least as many identical residues, they decide instead: an alignment cannot tell where a gap in a repeat lies.
    """
    m_ca = [i for i, r in enumerate(model) if r.xyz]
    n_ca = [i for i, r in enumerate(native) if r.xyz]
    if not m_ca or not n_ca:
        return [], "alignment"
    m_seq = "".join(_resname_to_aa1(model[i].resn) for i in m_ca)
    n_seq = "".join(_resname_to_aa1(native[i].resn) for i in n_ca)
    aligned = [
        (m_ca[ms + k], n_ca[ns + k])
        for (ms, me), (ns, _ne) in zip(*_ALIGNER.align(m_seq, n_seq)[0].aligned)
        for k in range(me - ms)
    ]

    def identical(pairs):
        return sum(_resname_to_aa1(model[i].resn) == _resname_to_aa1(native[j].resn) for i, j in pairs)

    m_keys, n_keys = {model[i].key: i for i in m_ca}, {native[j].key: j for j in n_ca}
    if not aligned or len(m_keys) != len(m_ca) or len(n_keys) != len(n_ca):
        return aligned, "alignment"
    common = Counter(model[i].seq - native[j].seq for i, j in aligned).most_common(1)[0][0]
    best = max(
        ([(i, n_keys[(seq - k, icode)]) for (seq, icode), i in m_keys.items() if (seq - k, icode) in n_keys] for k in dict.fromkeys((0, common))),
        key=identical,
    )
    return (sorted(best, key=lambda p: p[1]), "numbering") if identical(best) >= identical(aligned) else (aligned, "alignment")


def residues_csv(result: ComplexLDDTResult) -> str:
    """One line per native residue, unrounded."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        ["native_chain", "seq", "icode", "resn", "status", "model_chain", "model_seq", "model_icode", "model_resn", "lddt",
         "reference_pairs", "comparable_pairs", *(f"conserved_{t:g}A" for t in result.thresholds)]
    )
    for r in result.residues:
        writer.writerow(
            [r.chain, r.seq, r.icode, r.resn, r.status, r.model_chain, r.model_seq, r.model_icode, r.model_resn, r.lddt,
             r.reference_pairs, r.comparable_pairs, *r.conserved]
        )
    return out.getvalue()


# -- Structures -------------------------------------------------------------------------------------------


def compute_ca_lddt(
    model_st: gemmi.Structure,
    native_st: gemmi.Structure,
    pairs: Iterable[tuple[str, str]],
    *,
    inclusion_radius: float = DEFAULT_INCLUSION_RADIUS,
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
) -> ComplexLDDTResult:
    """C-alpha lDDT of the first models for a given (model chain, native chain) mapping."""
    pair_list = list(pairs)
    for side, label in ((0, "Model"), (1, "Native")):
        twice = [c for c, n in Counter(p[side] for p in pair_list).items() if n > 1]
        if twice:
            raise ValueError(f"{label} chain {twice[0]} is mapped more than once")
    n_thr = len(thresholds)
    m_chains, m_dup = _protein_chains(model_st, "model")
    n_chains, n_dup = _protein_chains(native_st, "native")

    index: dict[tuple[str, int], int] = {}  # (native chain, residue index) -> scored index
    residues: list[ResidueLDDT] = []
    nat_xyz: list[tuple[float, float, float]] = []
    chain_no: list[int] = []
    for c_no, (name, rows) in enumerate(n_chains.items()):
        for j, r in enumerate(rows):
            if r.xyz:
                index[(name, j)] = len(residues)
                residues.append(ResidueLDDT(name, r.seq, r.icode, r.resn, "missing"))
                nat_xyz.append(r.xyz)
                chain_no.append(c_no)

    mod_xyz = np.full((len(residues), 3), np.nan)
    matched_in: dict[tuple[str, str], tuple[int, str]] = {}
    for m_id, n_id in pair_list:
        if m_id not in m_chains or n_id not in n_chains:
            matched_in[(m_id, n_id)] = (0, "")
            continue
        m_rows, n_rows = m_chains[m_id], n_chains[n_id]
        matches, basis = match_residues(m_rows, n_rows)
        for i, j in matches:
            k, r = index[(n_id, j)], m_rows[i]
            mod_xyz[k] = r.xyz
            out = residues[k]
            out.status, out.model_chain = "matched", m_id
            out.model_seq, out.model_icode, out.model_resn = r.seq, r.icode, r.resn
        if matches and basis == "numbering":
            i, j = matches[0]
            offset = m_rows[i].seq - n_rows[j].seq
            bare = {(r.seq - offset, r.icode) for r in m_rows if not r.xyz}
            for j, r in enumerate(n_rows):
                if r.xyz and residues[index[(n_id, j)]].status == "missing" and r.key in bare:
                    residues[index[(n_id, j)]].status = "no_model_ca"
        matched_in[(m_id, n_id)] = (len(matches), basis)

    xyz = np.array(nat_xyz, dtype=np.float64).reshape(-1, 3)
    if len(xyz):
        # Near the origin a float64 has more digits to spare. Distances do not depend on the shift.
        xyz -= np.round(xyz.mean(axis=0))
        present = ~np.isnan(mod_xyz[:, 0])
        if present.any():
            mod_xyz -= np.round(mod_xyz[present].mean(axis=0))
    present = ~np.isnan(mod_xyz[:, 0])
    idx, dist = _reference_pairs(xyz, float(inclusion_radius))
    comparable = present[idx[:, 0]] & present[idx[:, 1]]
    kept = np.zeros((len(idx), n_thr), dtype=bool)
    kept[comparable] = _conserved(mod_xyz, idx[comparable], dist[comparable], thresholds)

    n_res = len(residues)
    ends = idx.ravel()
    expected = np.bincount(ends, minlength=n_res)
    found = np.bincount(ends, weights=np.repeat(comparable, 2), minlength=n_res)
    kept_by_res = np.stack([np.bincount(ends, weights=np.repeat(kept[:, t], 2), minlength=n_res) for t in range(n_thr)], axis=1)
    any_match = bool(present.any())
    for k, r in enumerate(residues):
        r.reference_pairs, r.comparable_pairs = int(expected[k]), int(found[k])
        r.conserved = tuple(int(v) for v in kept_by_res[k])
        if r.status == "matched":
            r.lddt = _fraction(sum(r.conserved), r.reference_pairs, n_thr)

    chain_no_arr = np.array(chain_no, dtype=np.intp)
    intra = chain_no_arr[idx[:, 0]] == chain_no_arr[idx[:, 1]]
    n_order = {name: k for k, name in enumerate(n_chains)}
    per_chain: list[ChainLDDT] = []
    for (m_id, n_id), (n_matched, basis) in matched_in.items():
        mine = intra & (chain_no_arr[idx[:, 0]] == n_order.get(n_id, -1))
        ref, both, good = int(mine.sum()), int((mine & comparable).sum()), int(kept[mine].sum())
        per_chain.append(
            ChainLDDT(
                m_id, n_id, _fraction(good, ref, n_thr) if n_matched else None, n_matched, ref, both, _fraction(good, both, n_thr),
                sum(1 for r in n_chains.get(n_id, []) if r.xyz), sum(1 for r in m_chains.get(m_id, []) if r.xyz), basis,
            )
        )

    chain_scores = [c.lddt for c in per_chain if c.lddt is not None]
    status = (
        "no_protein" if not residues or not m_chains
        else "no_matched_residues" if not any_match
        else "ok" if len(idx) else "no_reference_pairs"
    )
    total_kept = int(kept.sum())
    n_mapped, m_mapped = {n for _, n in pair_list}, {m for m, _ in pair_list}
    return ComplexLDDTResult(
        complex_lddt=_fraction(total_kept, len(idx), n_thr) if status == "ok" else None,
        per_chain_lddt_mean=float(np.mean(chain_scores)) if chain_scores else None,
        per_chain_lddt_list="/".join(f"{c.lddt:.3f}" if c.lddt is not None else "—" for c in per_chain),
        per_chain=per_chain,
        total_pairs=len(idx),
        aligned_ca=int(present.sum()),
        status=status,
        comparable_lddt=_fraction(total_kept, int(comparable.sum()), n_thr),
        comparable_pairs=int(comparable.sum()),
        inter_chain_pairs=int((~intra).sum()),
        conserved=tuple(int(v) for v in kept.sum(axis=0)),
        reference_residues=n_res,
        model_residues=sum(1 for rows in m_chains.values() for r in rows if r.xyz),
        reference_residues_without_ca=sum(1 for rows in n_chains.values() for r in rows if not r.xyz),
        model_residues_without_ca=sum(1 for rows in m_chains.values() for r in rows if not r.xyz),
        unmapped_native_chains=[c for c in n_chains if c not in n_mapped],
        unmapped_model_chains=[c for c in m_chains if c not in m_mapped],
        duplicate_residues=m_dup + n_dup,
        inclusion_radius=float(inclusion_radius),
        thresholds=tuple(thresholds),
        residues=residues,
    )
