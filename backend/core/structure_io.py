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

ANALYSIS_EXTENSIONS = {".pdb", ".ent", ".cif", ".mmcif"}
VIEWER_EXTRA_EXTENSIONS = {".sdf", ".mol2", ".pdbqt", ".pqr", ".gro", ".xyz"}
MD_PLACEHOLDER_EXTENSIONS = {".psf", ".dcd", ".xtc"}
ALL_SUPPORTED_VIEWER_EXTENSIONS = (
    ANALYSIS_EXTENSIONS | VIEWER_EXTRA_EXTENSIONS | MD_PLACEHOLDER_EXTENSIONS
)

_CHAIN_POOL = list(string.ascii_uppercase + string.ascii_lowercase + string.digits)
_RE_CIF_DATA = re.compile(r"^\s*data_\S*", re.IGNORECASE)
_RE_CIF_KEY = re.compile(r"^\s*_(?:atom_site|entry|cell|audit_author)\b", re.IGNORECASE)


class StructureError(Exception):
    """Raised when a structure file is empty, corrupted, or unparseable."""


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
    """Return (inner_filename, is_gzipped)."""
    lower = filename.lower()
    if lower.endswith(".gz"):
        return filename[:-3], True
    return filename, False


def is_analysis_structure_file(path: Path) -> bool:
    """Return True if filename matches supported structural analysis formats."""
    inner, _ = strip_gz_suffix(path.name)
    return Path(inner).suffix.lower() in ANALYSIS_EXTENSIONS


def classify_viewer_file(path: Path) -> Literal["analysis", "viewer_extra", "md_placeholder", "unsupported"]:
    """Classify a file extension for the 3D Viewer."""
    inner, _ = strip_gz_suffix(path.name)
    ext = Path(inner).suffix.lower()
    if ext in ANALYSIS_EXTENSIONS:
        return "analysis"
    if ext in VIEWER_EXTRA_EXTENSIONS:
        return "viewer_extra"
    if ext in MD_PLACEHOLDER_EXTENSIONS:
        return "md_placeholder"
    return "unsupported"


def read_raw_text(path: Path) -> tuple[str, list[str]]:
    """Read a structure file, handling .gz decompression, 0-byte checks, and BOM stripping."""
    warnings: list[str] = []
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
    if has_gz_ext or has_gz_magic:
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except Exception as exc:
            raise StructureError(f"Corrupted gzip archive {path.name}: {exc}") from exc
        if len(raw_bytes) == 0:
            raise StructureError(f"Empty (0-byte) decompressed content in {path.name}")

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1", errors="replace")
        warnings.append(f"{path.name}: decoded with latin-1 fallback")

    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
        warnings.append(f"{path.name}: stripped UTF-8 BOM")

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise StructureError(f"File contains only whitespace: {path.name}")

    return text, warnings


def sniff_format(text: str, filename: str = "") -> Literal["pdb", "cif", "unknown"]:
    """Detect whether text is mmCIF or PDB by inspecting content rather than extension."""
    pdb_hits = 0
    cif_hits = 0
    checked = 0

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        checked += 1

        if _RE_CIF_DATA.match(stripped) or stripped.lower() == "loop_" or _RE_CIF_KEY.match(stripped):
            cif_hits += 1
        elif line.startswith(
            ("ATOM  ", "HETATM", "HEADER", "TITLE ", "COMPND", "REMARK", "MODEL ", "CRYST1", "SEQRES")
        ):
            pdb_hits += 1

        if checked >= 150:
            break

    if cif_hits > 0 and cif_hits >= pdb_hits:
        return "cif"
    if pdb_hits > 0:
        return "pdb"

    inner, _ = strip_gz_suffix(filename)
    ext = Path(inner).suffix.lower()
    if ext in {".cif", ".mmcif"}:
        return "cif"
    if ext in {".pdb", ".ent"}:
        return "pdb"
    return "unknown"


def sanitize_pdb_text(text: str, filename: str = "structure.pdb") -> tuple[str, list[str]]:
    """Clean concatenated HEADER/END/MASTER records and keep only the first MODEL."""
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
            if model_count > 1:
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
        raise StructureError(f"No ATOM or HETATM records found in {filename}")

    if dropped_headers > 0:
        warnings.append(f"{filename}: removed {dropped_headers} duplicate mid-file HEADER record(s)")
    if model_count > 1:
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


def load_structure(path: Path) -> LoadedStructure:
    """Read, sniff, sanitize, and parse a PDB or mmCIF structure file."""
    text, warnings = read_raw_text(path)
    fmt = sniff_format(text, path.name)
    if fmt == "unknown":
        raise StructureError(f"Unrecognized structure format: {path.name}")

    inner, _ = strip_gz_suffix(path.name)
    ext = Path(inner).suffix.lower()
    if fmt == "pdb" and ext in {".cif", ".mmcif"}:
        warnings.append(f"{path.name}: detected PDB content inside {ext} file")
    elif fmt == "cif" and ext in {".pdb", ".ent"}:
        warnings.append(f"{path.name}: detected mmCIF content inside {ext} file")

    if fmt == "pdb":
        clean_text, san_warnings = sanitize_pdb_text(text, path.name)
        warnings.extend(san_warnings)
        try:
            st = gemmi.read_pdb_string(clean_text)
        except Exception as exc:
            raise StructureError(f"Failed to parse PDB {path.name}: {exc}") from exc
        if len(st) == 0 or sum(len(r) for c in st[0] for r in c) == 0:
            raise StructureError(f"{path.name}: PDB parsed with 0 atoms")
    else:
        clean_text = text
        st, cif_warnings = _parse_cif_with_fallback(text, path.name)
        warnings.extend(cif_warnings)

    if len(st) > 1:
        del st[1:]

    analysis_st = _build_analysis_copy(st, path.name)
    return LoadedStructure(
        path=path,
        detected_format=fmt,
        raw_clean_text=clean_text,
        gemmi_structure=st,
        analysis_structure=analysis_st,
        warnings=warnings,
    )


def _normalize_chains_for_pdb(st: gemmi.Structure) -> tuple[gemmi.Structure, dict[str, str], dict[str, str], list[str]]:
    """Clone a gemmi Structure and ensure chain IDs and atom count warnings for legacy PDB."""
    warnings: list[str] = []
    out = st.clone()
    if len(out) > 1:
        del out[1:]
    model = out[0]

    total_atoms = sum(len(res) for ch in model for res in ch)
    if total_atoms > 99999:
        warnings.append(
            f"Structure has {total_atoms} atoms (>99,999 legacy PDB limit); serial numbers will wrap."
        )

    orig_names = [ch.name for ch in model]
    needs_rename = any(len(name.strip()) != 1 for name in orig_names)

    chain_map_to_orig: dict[str, str] = {}
    orig_to_pdb_chain: dict[str, str] = {}

    if needs_rename:
        used: set[str] = set()
        # Preserve already-valid 1-char unique chain IDs first
        for ch in model:
            if len(ch.name.strip()) == 1 and ch.name not in used:
                used.add(ch.name)
                chain_map_to_orig[ch.name] = ch.name
                orig_to_pdb_chain[ch.name] = ch.name

        pool_iter = (c for c in _CHAIN_POOL if c not in used)
        renamed_notes: list[str] = []
        for ch in model:
            orig = ch.name
            if orig in orig_to_pdb_chain:
                continue
            try:
                new_id = next(pool_iter)
            except StopIteration as exc:
                raise StructureError("Too many chains (>62) to represent in legacy PDB format") from exc
            used.add(new_id)
            ch.name = new_id
            chain_map_to_orig[new_id] = orig
            orig_to_pdb_chain[orig] = new_id
            renamed_notes.append(f"{orig}->{new_id}")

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
        if not is_gz:
            loaded = load_structure(src_path)
            out_path = out_dir / inner_name
            out_path.write_text(loaded.raw_clean_text, encoding="utf-8")
            return out_path, loaded.warnings
        text, warnings = read_raw_text(src_path)
        out_path = out_dir / inner_name
        out_path.write_text(text, encoding="utf-8")
        return out_path, warnings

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
