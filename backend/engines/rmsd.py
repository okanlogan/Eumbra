"""Built-in RMSD engine (sequence and residue number matching + Kabsch superposition); no external binaries."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from Bio.Align import PairwiseAligner, substitution_matrices
from Bio.Data.PDBData import protein_letters_3to1_extended
from Bio.PDB import Superimposer
from Bio.PDB.Atom import Atom as BioAtom
from Bio.PDB.Chain import Chain as BioChain

from ..config import AppConfig
from ..core.structure_io import LoadedStructure, to_biopython

_BLOSUM62 = substitution_matrices.load("BLOSUM62")
_ALLOWED_AA = set(_BLOSUM62.alphabet) - {"*"}

_ALIGNER = PairwiseAligner(
    mode="global",
    substitution_matrix=_BLOSUM62,
    open_gap_score=-10.0,
    extend_gap_score=-0.5,
)


@dataclass
class ChainRMSDInfo:
    model_chain: str
    native_chain: str
    rmsd: float
    aligned_ca: int


@dataclass
class RMSDResult:
    complex_rmsd: float
    per_chain: list[ChainRMSDInfo]
    engine_used: str
    warnings: list[str]


def _resname_to_aa1(resname: str) -> str:
    clean = resname.strip().upper()
    if clean == "MSE":
        return "M"
    aa = protein_letters_3to1_extended.get(clean, "X")
    if len(aa) != 1 or aa not in _ALLOWED_AA:
        return "X"
    return aa


def match_residues(
    model_seq: str, model_numbers: Sequence[tuple[int, str]], native_seq: str, native_numbers: Sequence[tuple[int, str]],
    aligned: list[tuple[int, int]] | None = None,
) -> tuple[list[tuple[int, int]], str]:
    """Index pairs (model, native) of corresponding residues, and what they rest on. Used for RMSD and lDDT alike.

    The BLOSUM62 alignment finds the register. If the residue numbers (number, insertion code), up to one constant
    offset, match at least as many identical residues, they decide instead: an alignment cannot tell where a gap in a
    repeat lies, nor which of two equal residues ends the chain.
    """
    if aligned is None:
        aligned = [
            (ms + k, ns + k)
            for (ms, me), (ns, _ne) in zip(*_ALIGNER.align(model_seq, native_seq)[0].aligned)
            for k in range(me - ms)
        ] if model_seq and native_seq else []

    def identical(pairs: list[tuple[int, int]]) -> int:
        return sum(model_seq[i] == native_seq[j] for i, j in pairs)

    m_at, n_at = {key: i for i, key in enumerate(model_numbers)}, {key: j for j, key in enumerate(native_numbers)}
    if not aligned or len(m_at) != len(model_seq) or len(n_at) != len(native_seq):
        return aligned, "alignment"
    common = Counter(model_numbers[i][0] - native_numbers[j][0] for i, j in aligned).most_common(1)[0][0]
    best = max(
        ([(i, n_at[(num - k, icode)]) for (num, icode), i in m_at.items() if (num - k, icode) in n_at] for k in dict.fromkeys((0, common))),
        key=identical,
    )
    return (sorted(best, key=lambda p: p[1]), "numbering") if identical(best) >= identical(aligned) else (aligned, "alignment")


def residue_number(res) -> tuple[int, str]:
    """(number, insertion code) of a Biopython residue."""
    return int(res.id[1]), str(res.id[2]).strip()


def _extract_ca_seq(chain: BioChain) -> tuple[str, list[BioAtom]]:
    letters: list[str] = []
    atoms: list[BioAtom] = []
    for res in chain:
        if "CA" not in res:
            continue
        letters.append(_resname_to_aa1(res.get_resname()))
        atoms.append(res["CA"])
    return "".join(letters), atoms


def _aligned_ca_pairs(
    m_chain: BioChain,
    n_chain: BioChain,
) -> tuple[list[BioAtom], list[BioAtom]]:
    seq_m, cas_m = _extract_ca_seq(m_chain)
    seq_n, cas_n = _extract_ca_seq(n_chain)
    if not seq_m or not seq_n:
        return [], []

    numbers_m, numbers_n = ([residue_number(a.get_parent()) for a in cas] for cas in (cas_m, cas_n))
    pairs, _ = match_residues(seq_m, numbers_m, seq_n, numbers_n)
    return [cas_m[i] for i, _ in pairs], [cas_n[j] for _, j in pairs]


def compute_rmsd(
    model_loaded: LoadedStructure,
    native_loaded: LoadedStructure,
    chain_pairs: list[tuple[str, str]],
    work_dir: Path | None = None,
    cfg: AppConfig | None = None,
) -> RMSDResult:
    """Compute Per-Chain and Complex C-alpha RMSD for mapped chains (built-in engine only).

    ``work_dir`` and ``cfg`` are accepted for backward compatibility and ignored.
    """
    warnings: list[str] = []

    m_bio = to_biopython(model_loaded.analysis_structure, "model")
    n_bio = to_biopython(native_loaded.analysis_structure, "native")
    m_model = m_bio[0]
    n_model = n_bio[0]

    all_native_cas: list[BioAtom] = []
    all_model_cas: list[BioAtom] = []
    per_chain_infos: list[ChainRMSDInfo] = []

    for m_ch_id, n_ch_id in chain_pairs:
        if m_ch_id not in m_model or n_ch_id not in n_model:
            raise ValueError(f"Mapped chain {m_ch_id}->{n_ch_id} missing from Biopython structure")

        cas_m, cas_n = _aligned_ca_pairs(m_model[m_ch_id], n_model[n_ch_id])
        if len(cas_m) < 3:
            raise ValueError(
                f"Insufficient aligned C-alpha atoms ({len(cas_m)}) for chain {m_ch_id}->{n_ch_id}"
            )
        sup = Superimposer()
        sup.set_atoms(cas_n, cas_m)
        per_chain_infos.append(
            ChainRMSDInfo(
                model_chain=m_ch_id,
                native_chain=n_ch_id,
                rmsd=float(sup.rms),
                aligned_ca=len(cas_m),
            )
        )
        all_native_cas.extend(cas_n)
        all_model_cas.extend(cas_m)

    if len(all_native_cas) < 3:
        raise ValueError("Insufficient aligned C-alpha atoms for complex RMSD")

    comp_sup = Superimposer()
    comp_sup.set_atoms(all_native_cas, all_model_cas)

    return RMSDResult(
        complex_rmsd=float(comp_sup.rms),
        per_chain=per_chain_infos,
        engine_used="biopython",
        warnings=warnings,
    )
