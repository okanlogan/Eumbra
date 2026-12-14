"""Unified structure reading, sanitization, Biopython conversion, and PDB bridge."""

from __future__ import annotations

import gzip
import io
import re
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import gemmi
from Bio.PDB import MMCIFParser, PDBParser
from Bio.PDB.Structure import Structure as BioStructure

from .rcsb_formats import (
    StructureError,
    check_non_coordinate_payload,
    has_pdbml_atom_site,
    is_bcif_bytes,
    parse_bcif_bytes,
    parse_pdbml_bytes,
)

ANALYSIS_EXTENSIONS = {
    ".pdb",
    ".ent",
    *(f".pdb{i}" for i in range(1, 10)),
    ".cif",
    ".mmcif",
    ".bcif",
    ".xml",
}
VIEWER_EXTRA_EXTENSIONS = {".sdf", ".mol2", ".pdbqt", ".pqr", ".gro", ".xyz"}
MD_PLACEHOLDER_EXTENSIONS = {".psf", ".dcd", ".xtc"}
ALL_SUPPORTED_VIEWER_EXTENSIONS = (
    ANALYSIS_EXTENSIONS | VIEWER_EXTRA_EXTENSIONS | MD_PLACEHOLDER_EXTENSIONS
)

_RE_PDB_EXT = re.compile(r"^\.(?:pdb\d*|ent)$", re.IGNORECASE)
_RE_PDB_ASSEMBLY_EXT = re.compile(r"^\.pdb\d+$", re.IGNORECASE)
_RE_CIF_ASSEMBLY_NAME = re.compile(r"(?:^|[-_])assembly\d+$", re.IGNORECASE)
_RE_STRIP_STRUCTURE_EXT = re.compile(
    r"\.(?:cif|mmcif|bcif|xml|pdb\d*|ent|sdf|mol2|pdbqt|pqr|gro|xyz)$",
    re.IGNORECASE,
)

SUPPORTED_ANALYSIS_FORMATS_LABEL = ".pdb, .pdb1-.pdb9, .ent, .cif, .mmcif, .bcif, .xml, and .gz"

_CHAIN_POOL = list(string.ascii_uppercase + string.ascii_lowercase + string.digits)
_RE_CIF_DATA = re.compile(r"^\s*data_\S*", re.IGNORECASE)
_RE_CIF_KEY = re.compile(r"^\s*_(?:atom_site|entry|cell|audit_author)\b", re.IGNORECASE)


# PDB fixed columns hold coordinates as %8.3f: anything outside [-999.999, 9999.999] loses decimals
# (gemmi squeezes e.g. -50000.5 into 8 chars, i.e. 0.1 A precision). Use mmCIF for such structures.
PDB_COORD_MIN = -999.9995
PDB_COORD_MAX = 9999.9995


def coords_fit_pdb(st: gemmi.Structure) -> bool:
    """True when every coordinate of every model can be written to PDB at full 0.001 A precision."""
    for model in st:
        for ch in model:
            for res in ch:
                for a in res:
                    p = a.pos
                    if not (
                        PDB_COORD_MIN < p.x < PDB_COORD_MAX
                        and PDB_COORD_MIN < p.y < PDB_COORD_MAX
                        and PDB_COORD_MIN < p.z < PDB_COORD_MAX
                    ):
                        return False
    return True


def pdb_text_is_lossless(st: gemmi.Structure, max_atoms: int = 99999) -> bool:
    """PDB text is a faithful serialization: 1-char chain IDs, <= 99,999 atoms, coordinates in range."""
    if len(st) == 0:
        return True
    model = st[0]
    if any(len(ch.name.strip()) != 1 for ch in model):
        return False
    if sum(len(res) for ch in model for res in ch) > max_atoms:
        return False
    return coords_fit_pdb(st)


@dataclass
class LoadedStructure:
    """Container for a sanitized and parsed macromolecular structure."""

    path: Path
    detected_format: Literal["pdb", "cif"]
    raw_clean_text: str
    gemmi_structure: gemmi.Structure
    analysis_structure: gemmi.Structure
    warnings: list[str] = field(default_factory=list)


@dataclass
class PdbBridgeResult:
    """Result of ensuring a legacy-compatible temporary PDB file."""

    pdb_path: Path
    chain_map_to_orig: dict[str, str]
    orig_to_pdb_chain: dict[str, str]
    warnings: list[str] = field(default_factory=list)


def strip_gz_suffix(filename: str) -> tuple[str, bool]:
    """Return (inner_filename, is_gzipped).

    Compound compressed archives (e.g. ``.tar.gz``) are checked first so they are
    never misclassified as single gzip-compressed structure files.
    """
    from .archives import is_archive_file

    if is_archive_file(filename):
        return filename, False
    lower = filename.lower()
    if lower.endswith(".gz"):
        return filename[:-3], True
    return filename, False


def is_pdb_like_ext(ext: str) -> bool:
    """True for .pdb, .ent, and biological assembly extensions .pdb1-.pdb9+ (case-insensitive)."""
    return bool(_RE_PDB_EXT.match(ext.strip()))


def is_analysis_ext(ext: str) -> bool:
    """True for RCSB coordinate extensions supported across analysis, editing, and conversion."""
    low = ext.strip().lower()
    return is_pdb_like_ext(low) or low in {".cif", ".mmcif", ".bcif", ".xml"}


def structure_stem(filename: str) -> str:
    """Return base filename stem after stripping optional .gz and recognized structure extension."""
    inner, _ = strip_gz_suffix(Path(filename).name)
    return _RE_STRIP_STRUCTURE_EXT.sub("", inner)


def is_biological_assembly_filename(filename: str) -> bool:
    """True for biological assembly filenames such as 1abc.pdb1, 1abc.pdb1.gz, or 1abc-assembly1.cif."""
    inner, _ = strip_gz_suffix(Path(filename).name)
    p = Path(inner)
    if _RE_PDB_ASSEMBLY_EXT.match(p.suffix):
        return True
    return bool(_RE_CIF_ASSEMBLY_NAME.search(p.stem))


def is_analysis_structure_file(path: Path) -> bool:
    """Return True if filename matches supported structural analysis formats (including PDBML XML)."""
    from .archives import is_archive_file

    if is_archive_file(path.name):
        return False
    inner, _ = strip_gz_suffix(path.name)
    ext = Path(inner).suffix.lower()
    if not is_analysis_ext(ext):
        return False
    if ext == ".xml" and path.exists() and path.is_file():
        return has_pdbml_atom_site(path)
    return True


def classify_viewer_file(path: Path) -> Literal["analysis", "viewer_extra", "md_placeholder", "unsupported"]:
    """Classify a file extension for the 3D Viewer."""
    from .archives import is_archive_file

    if is_archive_file(path.name):
        return "unsupported"
    inner, _ = strip_gz_suffix(path.name)
    ext = Path(inner).suffix.lower()
    if is_analysis_ext(ext):
        return "analysis"
    if ext in VIEWER_EXTRA_EXTENSIONS:
        return "viewer_extra"
    if ext in MD_PLACEHOLDER_EXTENSIONS:
        return "md_placeholder"
    return "unsupported"


def read_decompressed_bytes(path: Path) -> tuple[bytes, bool]:
    """Read raw file bytes, transparently decompressing gzip archives and validating non-empty content."""
    if not path.exists() or not path.is_file():
        raise StructureError(f"File not found: {path}")

    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise StructureError(f"Could not read {path.name}: {exc}") from exc

    if len(raw_bytes) == 0:
        raise StructureError(f"Empty (0-byte) file: {path.name}")

    _, has_gz_ext = strip_gz_suffix(path.name)
    has_gz_magic = raw_bytes[:2] == b"\x1f\x8b"
    is_gz = has_gz_ext or has_gz_magic
    if is_gz:
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except Exception as exc:
            raise StructureError(f"Corrupted gzip archive {path.name}: {exc}") from exc
        if len(raw_bytes) == 0:
            raise StructureError(f"Empty (0-byte) decompressed content in {path.name}")

    return raw_bytes, is_gz


def decode_structure_bytes(raw_bytes: bytes, filename: str) -> tuple[str, list[str]]:
    """Decode text payload with UTF-8 BOM stripping and latin-1 fallback."""
    warnings: list[str] = []
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1", errors="replace")
        warnings.append(f"{filename}: decoded with latin-1 fallback")

    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
        warnings.append(f"{filename}: stripped UTF-8 BOM")

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise StructureError(f"File contains only whitespace: {filename}")
    return text, warnings


def read_raw_text(path: Path) -> tuple[str, list[str]]:
    """Read a structure file, handling .gz decompression, 0-byte checks, and BOM stripping."""
    raw_bytes, _ = read_decompressed_bytes(path)
    return decode_structure_bytes(raw_bytes, path.name)


def sniff_format(text: str, filename: str = "") -> Literal["pdb", "cif", "xml", "unknown"]:
    """Detect whether text is mmCIF, PDB, or PDBML XML by inspecting content rather than extension."""
    pdb_hits = 0
    cif_hits = 0
    xml_hits = 0
    checked = 0

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or (checked == 0 and stripped.startswith("#")):
            continue
        checked += 1
        # An mmCIF file starts with its data block header. Decide here: ligand-rich mmCIF has
        # many "HETATM ..." rows in the first lines, which must not be counted as PDB records.
        if checked == 1 and _RE_CIF_DATA.match(stripped):
            return "cif"

        if stripped.startswith("<?xml") or "<PDBx:datablock" in stripped or "<datablock" in stripped or "<PDBx:atom_site" in stripped or "<atom_site" in stripped:
            xml_hits += 1
        elif _RE_CIF_DATA.match(stripped) or stripped.lower() == "loop_" or _RE_CIF_KEY.match(stripped):
            cif_hits += 1
        elif line.startswith(
            ("ATOM  ", "HETATM", "HEADER", "TITLE ", "COMPND", "REMARK", "MODEL ", "CRYST1", "SEQRES")
        ):
            pdb_hits += 1

        if checked >= 150:
            break

    if xml_hits > 0 and cif_hits == 0 and pdb_hits == 0:
        return "xml"
    if cif_hits > 0 and cif_hits >= pdb_hits:
        return "cif"
    if pdb_hits > 0:
        return "pdb"

    inner, _ = strip_gz_suffix(filename)
    ext = Path(inner).suffix.lower()
    if ext in {".cif", ".mmcif"}:
        return "cif"
    if is_pdb_like_ext(ext):
        return "pdb"
    if ext == ".xml":
        return "xml"
    return "unknown"


def sanitize_pdb_text(
    text: str,
    filename: str = "structure.pdb",
    *,
    keep_all_models: bool = False,
) -> tuple[str, list[str]]:
    """Clean concatenated HEADER/END/MASTER records, optionally keeping all MODEL blocks (assemblies)."""
    warnings: list[str] = []
    out_lines: list[str] = []
    saw_header = False
    dropped_headers = 0
    dropped_ends = 0
    model_count = 0
    skipping_extra_model = False
    atom_lines = 0

    for line in text.splitlines():
        if line.startswith("MODEL ") or line.strip() == "MODEL":
            model_count += 1
            if not keep_all_models and model_count > 1:
                skipping_extra_model = True
                continue
            out_lines.append(line)
            continue

        if skipping_extra_model:
            if line.startswith("ENDMDL"):
                skipping_extra_model = False
            continue

        if line.startswith("HEADER"):
            if saw_header:
                dropped_headers += 1
                continue
            saw_header = True
            out_lines.append(line)
            continue

        if line.startswith(("END   ", "MASTER")) or line.strip() == "END":
            dropped_ends += 1
            continue

        if line.startswith(("ATOM  ", "HETATM")):
            atom_lines += 1

        out_lines.append(line)

    if atom_lines == 0:
        raise StructureError(f"'{filename}' does not contain 3D atomic coordinates (no ATOM or HETATM records found).")

    if dropped_headers > 0:
        warnings.append(f"{filename}: removed {dropped_headers} duplicate mid-file HEADER record(s)")
    if not keep_all_models and model_count > 1:
        warnings.append(f"{filename}: kept first MODEL out of {model_count}")

    while out_lines and not out_lines[-1].strip():
        out_lines.pop()
    out_lines.append("END")
    return "\n".join(out_lines) + "\n", warnings


def _build_analysis_copy(st: gemmi.Structure, filename: str) -> gemmi.Structure:
    """Create a protein-only single-model copy for TM/RMSD/SASA computations."""
    ana = st.clone()
    if len(ana) > 1:
        del ana[1:]
    ana.setup_entities()
    ana.remove_hydrogens()
    ana.remove_ligands_and_waters()
    ana.remove_empty_chains()

    if len(ana) == 0:
        raise StructureError(f"{filename}: no models remain after cleanup")
    atom_count = sum(len(res) for ch in ana[0] for res in ch)
    if atom_count == 0:
        raise StructureError(f"{filename}: no polymer atoms remain after removing waters/ligands")
    return ana


def _parse_cif_with_fallback(text: str, filename: str) -> tuple[gemmi.Structure, list[str]]:
    """Parse mmCIF via gemmi, falling back to Biopython MMCIFParser if needed."""
    warnings: list[str] = []
    try:
        doc = gemmi.cif.read_string(text)
        block = None
        if len(doc) == 1:
            block = doc.sole_block()
        else:
            for candidate in doc:
                if candidate.find_loop("_atom_site.id") or candidate.find_loop("_atom_site.Cartn_x"):
                    block = candidate
                    break
            if block is None and len(doc) > 0:
                block = doc[0]
        if block is None:
            raise StructureError(f"{filename}: empty mmCIF document")
        st = gemmi.make_structure_from_block(block)
        if len(st) > 0 and sum(len(r) for c in st[0] for r in c) > 0:
            return st, warnings
        raise ValueError("gemmi parsed 0 atoms from mmCIF")
    except Exception as gemmi_exc:
        # Fallback: Biopython MMCIFParser -> PDB string -> gemmi
        try:
            parser = MMCIFParser(QUIET=True)
            bio_st = parser.get_structure("fallback", io.StringIO(text))
            from Bio.PDB import PDBIO

            buf = io.StringIO()
            pdbio = PDBIO()
            pdbio.set_structure(bio_st[0])
            pdbio.save(buf)
            st = gemmi.read_pdb_string(buf.getvalue())
            if len(st) == 0 or sum(len(r) for c in st[0] for r in c) == 0:
                raise StructureError(f"{filename}: parsed 0 atoms via fallback")
            warnings.append(f"{filename}: parsed via Biopython MMCIFParser fallback")
            return st, warnings
        except Exception as bio_exc:
            raise StructureError(
                f"Failed to parse mmCIF {filename}: {gemmi_exc}; fallback error: {bio_exc}"
            ) from bio_exc


def _merge_assembly_models(st: gemmi.Structure, filename: str) -> list[str]:
    """Flatten multi-MODEL biological assembly into a single model while preserving symmetry mates."""
    if len(st) <= 1:
        return []
    n_models = len(st)
    merged = st[0].clone()
    used_ids: set[str] = {ch.name for ch in merged}
    renamed_notes: list[str] = []

    def _alloc_chain_id(orig: str, model_idx: int) -> str:
        if orig not in used_ids:
            return orig
        for cand in _CHAIN_POOL:
            if cand not in used_ids:
                return cand
        base = orig.strip() or "X"
        k = model_idx + 1
        while f"{base}_{k}" in used_ids:
            k += 1
        return f"{base}_{k}"

    for m_idx in range(1, n_models):
        for ch in st[m_idx]:
            new_ch = ch.clone()
            orig_id = new_ch.name
            new_id = _alloc_chain_id(orig_id, m_idx)
            new_ch.name = new_id
            used_ids.add(new_id)
            merged.add_chain(new_ch)
            if new_id != orig_id:
                renamed_notes.append(f"M{m_idx + 1}:{orig_id}->{new_id}")

    del st[1:]
    # Replace model 0 chains in place with merged model's chains
    while len(st[0]) > 0:
        del st[0][0]
    for ch in merged:
        st[0].add_chain(ch.clone())
    st.entities.clear()
    st.assign_subchains(force=True)
    st.setup_entities()

    msg = f"{filename}: merged {n_models} biological assembly MODELs into {len(st[0])} chain(s)"
    if renamed_notes:
        sample = ", ".join(renamed_notes[:12])
        if len(renamed_notes) > 12:
            sample += f", ... (+{len(renamed_notes) - 12} more)"
        msg += f" (symmetry chains assigned: {sample})"
    return [msg]


def _decompress_bytes_if_needed(raw_bytes: bytes, filename: str) -> tuple[bytes, bool]:
    """Transparently gunzip compressed payloads (detected by header or .gz extension)."""
    if len(raw_bytes) == 0:
        raise StructureError(f"'{filename}' is empty (0 bytes).")
    _inner, is_gz_name = strip_gz_suffix(filename)
    is_gz_magic = raw_bytes[:2] == b"\x1f\x8b"
    if not (is_gz_name or is_gz_magic):
        return raw_bytes, False
    try:
        out = gzip.decompress(raw_bytes)
    except Exception as exc:
        raise StructureError(f"Failed to decompress gzip file '{filename}': {exc}") from exc
    if not out:
        raise StructureError(f"Decompressed '{filename}' is empty (0 bytes).")
    return out, True


def parse_coordinate_bytes(
    raw_bytes: bytes, filename: str, *, keep_all_models: bool = False
) -> tuple[gemmi.Structure, list[str], Literal["pdb", "cif"], str]:
    """Sniff and parse PDB / mmCIF / BinaryCIF / PDBML bytes into a gemmi Structure.

    Returns ``(structure, warnings, detected_format, clean_text)``. Unlike :func:`load_structure`
    this does not require polymer atoms (ligand-only files are fine) and, with
    ``keep_all_models=True``, keeps every MODEL of PDB input (NMR ensembles, trajectories).
    Split chain blocks are merged; multi-model biological assemblies are *not* merged here.
    """
    warnings: list[str] = []

    inner, _ = strip_gz_suffix(filename)
    ext = Path(inner).suffix.lower()

    if raw_bytes[:5] == b"%PDF-" or ext == ".pdf":
        raise StructureError(
            f"'{filename}' is a PDF validation/report document and does not contain 3D atomic coordinates."
        )

    clean_text = ""
    detected_format: Literal["pdb", "cif"] = "cif"

    if ext == ".bcif" or is_bcif_bytes(raw_bytes):
        st = parse_bcif_bytes(raw_bytes, filename)
        detected_format = "cif"
    else:
        text, dec_warnings = decode_structure_bytes(raw_bytes, filename)
        warnings.extend(dec_warnings)
        fmt = sniff_format(text, filename)

        if fmt == "xml" or ext == ".xml":
            st = parse_pdbml_bytes(raw_bytes, filename)
            detected_format = "cif"
        else:
            non_coord_msg = check_non_coordinate_payload(raw_bytes, text, filename)
            if non_coord_msg is not None:
                raise StructureError(non_coord_msg)

            if fmt == "unknown":
                raise StructureError(
                    f"'{filename}' does not contain recognizable 3D atomic coordinates (unsupported or non-coordinate file)."
                )

            if fmt == "pdb" and ext in {".cif", ".mmcif"}:
                warnings.append(f"{filename}: detected PDB content inside {ext} file")
            elif fmt == "cif" and is_pdb_like_ext(ext):
                warnings.append(f"{filename}: detected mmCIF content inside {ext} file")

            if fmt == "pdb":
                clean_text, san_warnings = sanitize_pdb_text(
                    text, filename, keep_all_models=keep_all_models
                )
                warnings.extend(san_warnings)
                try:
                    st = gemmi.read_pdb_string(clean_text)
                except Exception as exc:
                    raise StructureError(f"Failed to parse PDB {filename}: {exc}") from exc
                if len(st) == 0 or sum(len(r) for c in st[0] for r in c) == 0:
                    raise StructureError(
                        f"'{filename}' does not contain 3D atomic coordinates (0 atoms parsed)."
                    )
                detected_format = "pdb"
            else:
                clean_text = text
                st, cif_warnings = _parse_cif_with_fallback(text, filename)
                warnings.extend(cif_warnings)
                detected_format = "cif"

    if not st.name or not st.name.strip():
        st.name = safe_block_name(structure_stem(filename))

    # Merge split polymer + HETATM/solvent blocks that share the same chain ID within each model
    # (e.g. mmCIF/PDB files like 6PYU where auth_asym_id repeats A, B, A, B).
    st.merge_chain_parts()
    return st, warnings, detected_format, clean_text


def _load_from_raw_bytes(
    raw_bytes: bytes, filename: str, source_path: Path
) -> LoadedStructure:
    """Sniff, sanitize, merge biological assemblies, and build analysis copy from bytes."""
    inner, _ = strip_gz_suffix(filename)
    ext = Path(inner).suffix.lower()
    is_assembly = is_biological_assembly_filename(filename)
    st, warnings, detected_format, clean_text = parse_coordinate_bytes(
        raw_bytes, filename, keep_all_models=is_assembly
    )

    if len(st) > 1:
        if is_assembly:
            warnings.extend(_merge_assembly_models(st, filename))
        else:
            del st[1:]

    if ext in {".bcif", ".xml"} or (is_assembly and len(st) == 1 and warnings):
        if detected_format == "pdb" and pdb_text_is_lossless(st):
            clean_text = st.make_pdb_string()
        else:
            detected_format = "cif"
            clean_text = prepare_mmcif(st, st.name).as_string()
    elif not clean_text:
        if detected_format == "pdb" and pdb_text_is_lossless(st):
            clean_text = st.make_pdb_string()
        else:
            detected_format = "cif"
            clean_text = prepare_mmcif(st, st.name).as_string()

    analysis_st = _build_analysis_copy(st, filename)
    return LoadedStructure(
        path=source_path,
        detected_format=detected_format,
        raw_clean_text=clean_text,
        gemmi_structure=st,
        analysis_structure=analysis_st,
        warnings=warnings,
    )


def load_structure_bytes(raw_bytes: bytes, filename: str) -> LoadedStructure:
    """Decompress (.gz if needed), sniff, sanitize, and parse any RCSB 3D format from bytes."""
    decompressed, _ = _decompress_bytes_if_needed(raw_bytes, filename)
    return _load_from_raw_bytes(decompressed, filename, Path(filename))


def load_structure(path: Path) -> LoadedStructure:
    """Read, decompress (.gz), sniff, sanitize, and parse any supported RCSB 3D structure format."""
    raw_bytes, _is_gz = read_decompressed_bytes(path)
    return _load_from_raw_bytes(raw_bytes, path.name, path)


def _normalize_chains_for_pdb(
    st: gemmi.Structure, *, keep_all_models: bool = False
) -> tuple[gemmi.Structure, dict[str, str], dict[str, str], list[str]]:
    """Clone a gemmi Structure and ensure chain IDs and atom count warnings for legacy PDB.

    By default only the first model is kept (analysis / editor export). With
    ``keep_all_models=True`` every model is kept and renamed with one consistent chain map.
    """
    warnings: list[str] = []
    out = st.clone()
    if len(out) > 1 and not keep_all_models:
        del out[1:]
    model = out[0]

    total_atoms = sum(len(res) for ch in model for res in ch)
    if total_atoms > 99999:
        warnings.append(
            f"Structure has {total_atoms} atoms (>99,999 legacy PDB limit); serial numbers will wrap."
        )

    all_chains = [ch for m in out for ch in m]
    orig_names = list(dict.fromkeys(ch.name for ch in all_chains))
    needs_rename = any(len(name.strip()) != 1 for name in orig_names)

    chain_map_to_orig: dict[str, str] = {}
    orig_to_pdb_chain: dict[str, str] = {}

    if needs_rename:
        used: set[str] = set()
        # Preserve already-valid 1-char unique chain IDs first
        for name in orig_names:
            if len(name.strip()) == 1 and name not in used:
                used.add(name)
                chain_map_to_orig[name] = name
                orig_to_pdb_chain[name] = name

        pool_iter = (c for c in _CHAIN_POOL if c not in used)
        renamed_notes: list[str] = []
        for orig in orig_names:
            if orig in orig_to_pdb_chain:
                continue
            try:
                new_id = next(pool_iter)
            except StopIteration as exc:
                raise StructureError("Too many chains (>62) to represent in legacy PDB format") from exc
            used.add(new_id)
            chain_map_to_orig[new_id] = orig
            orig_to_pdb_chain[orig] = new_id
            renamed_notes.append(f"{orig}->{new_id}")
        for ch in all_chains:
            ch.name = orig_to_pdb_chain[ch.name]

        warnings.append(
            "Multi-character chain IDs renamed for legacy PDB compatibility: "
            + ", ".join(renamed_notes)
        )
    else:
        for name in orig_names:
            chain_map_to_orig[name] = name
            orig_to_pdb_chain[name] = name

    return out, chain_map_to_orig, orig_to_pdb_chain, warnings


def ensure_pdb(
    source: Path | LoadedStructure,
    out_dir: Path,
    *,
    analysis_only: bool = True,
    filename_prefix: str = "",
) -> PdbBridgeResult:
    """Write a clean temporary PDB file for legacy tools (USalign, VMD, PyMOL)."""
    loaded = load_structure(source) if isinstance(source, Path) else source
    st = loaded.analysis_structure if analysis_only else loaded.gemmi_structure
    pdb_st, to_orig, to_pdb, bridge_warnings = _normalize_chains_for_pdb(st)

    out_dir.mkdir(parents=True, exist_ok=True)
    inner, _ = strip_gz_suffix(loaded.path.name)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(inner).stem)
    prefix = f"{filename_prefix}_" if filename_prefix else ""
    out_path = out_dir / f"{prefix}{stem}.pdb"
    out_path.write_text(pdb_st.make_pdb_string(), encoding="utf-8")

    return PdbBridgeResult(
        pdb_path=out_path,
        chain_map_to_orig=to_orig,
        orig_to_pdb_chain=to_pdb,
        warnings=list(loaded.warnings) + bridge_warnings,
    )


def extract_single_chain_pdb(
    st: gemmi.Structure,
    chain_name: str,
    out_path: Path,
) -> Path:
    """Write a PDB containing only the specified chain from model 0."""
    single = st.clone()
    if len(single) > 1:
        del single[1:]
    model = single[0]
    for idx in range(len(model) - 1, -1, -1):
        if model[idx].name != chain_name:
            del model[idx]
    if len(model) == 0:
        raise StructureError(f"Chain '{chain_name}' not found in structure")
    if len(model[0].name) != 1:
        model[0].name = "A"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(single.make_pdb_string(), encoding="utf-8")
    return out_path


def safe_block_name(name: str) -> str:
    """Return a clean mmCIF data_ block identifier."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip()).strip("_")
    return cleaned or "structure"


def prepare_mmcif(st: gemmi.Structure, name: str) -> gemmi.cif.Document:
    """Produce a valid mmCIF Document with block name, entities, and numeric label_seq_id."""
    out = st.clone()
    out.name = safe_block_name(name)
    out.remove_empty_chains()
    out.setup_entities()

    if len(out) > 0:
        stale = False
        for ch in out[0]:
            poly = ch.get_polymer()
            if poly and out.get_entity_of(poly) is None:
                stale = True
                break
        if stale:
            out.entities.clear()
            out.assign_subchains(force=True)
            out.setup_entities()

        for ent in out.entities:
            if ent.entity_type == gemmi.EntityType.Polymer and not ent.full_sequence:
                for ch in out[0]:
                    poly = ch.get_polymer()
                    if poly and poly.subchain_id() in ent.subchains:
                        ent.full_sequence = [res.name for res in poly]
                        break

    out.assign_label_seq_id(force=True)
    return out.make_mmcif_document()


def to_biopython(st: gemmi.Structure, struct_id: str = "struct") -> BioStructure:
    """Convert a gemmi Structure (model 0) to a Biopython Structure."""
    if pdb_text_is_lossless(st):
        pdb_text = st.make_pdb_string()
        parser = PDBParser(QUIET=True)
        return parser.get_structure(struct_id, io.StringIO(pdb_text))
    doc = prepare_mmcif(st, struct_id)
    parser = MMCIFParser(QUIET=True)
    return parser.get_structure(struct_id, io.StringIO(doc.as_string()))


def convert_structure_file(
    src_path: Path,
    out_dir: Path,
    target_format: Literal["pdb", "cif"],
    *,
    decompress_only: bool = False,
) -> tuple[Path, list[str]]:
    """Convert a structure file between PDB/mmCIF or decompress a .gz file cleanly."""
    out_dir.mkdir(parents=True, exist_ok=True)
    inner_name, is_gz = strip_gz_suffix(src_path.name)

    if decompress_only:
        loaded = load_structure(src_path)
        if not is_gz:
            out_path = out_dir / inner_name
            out_path.write_text(loaded.raw_clean_text, encoding="utf-8")
            return out_path, loaded.warnings
        raw_bytes, _ = read_decompressed_bytes(src_path)
        out_path = out_dir / inner_name
        out_path.write_bytes(raw_bytes)
        return out_path, loaded.warnings

    loaded = load_structure(src_path)
    warnings = list(loaded.warnings)
    stem = Path(inner_name).stem

    if target_format == "pdb":
        pdb_st, _, _, bridge_warnings = _normalize_chains_for_pdb(loaded.gemmi_structure)
        warnings.extend(bridge_warnings)
        out_path = out_dir / f"{stem}.pdb"
        out_path.write_text(pdb_st.make_pdb_string(), encoding="utf-8")
        return out_path, warnings

    out_path = out_dir / f"{stem}.cif"
    doc = prepare_mmcif(loaded.gemmi_structure, stem)
    out_path.write_text(doc.as_string(), encoding="utf-8")
    return out_path, warnings
