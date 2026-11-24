"""RMSD engine using Biopython (BLOSUM62 global alignment + Kabsch Superimposer) or optional PyMOL."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Bio.Align import PairwiseAligner, substitution_matrices
from Bio.Data.PDBData import protein_letters_3to1_extended
from Bio.PDB import Superimposer
from Bio.PDB.Atom import Atom as BioAtom
from Bio.PDB.Chain import Chain as BioChain

from ..config import AppConfig, load_config
from ..core.structure_io import LoadedStructure, ensure_pdb, to_biopython
from .pymol import PYMOL_ENGINE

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

    aln = _ALIGNER.align(seq_m, seq_n)[0]
    blocks_m, blocks_n = aln.aligned
    aligned_m: list[BioAtom] = []
    aligned_n: list[BioAtom] = []
    for (ms, me), (ns, ne) in zip(blocks_m, blocks_n):
        span = min(me - ms, ne - ns)
        for offset in range(span):
            aligned_m.append(cas_m[ms + offset])
            aligned_n.append(cas_n[ns + offset])
    return aligned_m, aligned_n


def compute_rmsd(
    model_loaded: LoadedStructure,
    native_loaded: LoadedStructure,
    chain_pairs: list[tuple[str, str]],
    work_dir: Path,
    cfg: AppConfig | None = None,
) -> RMSDResult:
    """Compute Per-Chain and Complex C-alpha RMSD for mapped chains."""
    cfg = cfg or load_config()
    warnings: list[str] = []

    if cfg.use_pymol_rmsd:
        pymol_status = PYMOL_ENGINE.detect(cfg)
        if pymol_status.found:
            try:
                py_dir = work_dir / "pymol_rmsd"
                mb = ensure_pdb(model_loaded, py_dir, analysis_only=True, filename_prefix="m")
                nb = ensure_pdb(native_loaded, py_dir, analysis_only=True, filename_prefix="n")
                mapped_pdb_pairs = [
                    (mb.orig_to_pdb_chain[m_ch], nb.orig_to_pdb_chain[n_ch])
                    for m_ch, n_ch in chain_pairs
                ]
                comp_rmsd, ch_rmsds = PYMOL_ENGINE.compute_rmsd(
                    mb.pdb_path, nb.pdb_path, mapped_pdb_pairs, py_dir, cfg
                )
                per_chain = [
                    ChainRMSDInfo(model_chain=m_ch, native_chain=n_ch, rmsd=r, aligned_ca=0)
                    for (m_ch, n_ch), r in zip(chain_pairs, ch_rmsds)
                ]
                return RMSDResult(
                    complex_rmsd=comp_rmsd,
                    per_chain=per_chain,
                    engine_used="pymol",
                    warnings=warnings,
                )
            except Exception as exc:
                warnings.append(f"PyMOL RMSD failed ({exc}); fell back to Biopython.")
        else:
            warnings.append("PyMOL RMSD enabled in settings, but PyMOL was not found; used Biopython.")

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
