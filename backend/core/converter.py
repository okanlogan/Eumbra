"""Universal batch coordinate converter with output validation.

Macromolecular formats (PDB / mmCIF / BinaryCIF / PDBML) go through gemmi so everything gemmi
models is preserved; small-molecule, docking and MD formats (MOL2, SDF/MOL, PDBQT, PQR, GRO, XYZ)
go through :mod:`chemformats`. Every output is re-parsed and compared with the source (atom
count, coordinates within the target format's precision, elements and partial charges where
the target stores them) *before* it is written, so a malformed file is never left on disk.
"""

from __future__ import annotations

import gzip
import re
import xml.sax.saxutils as xml_escape
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import gemmi

from .chemformats import (
    READERS,
    ChemFormatError,
    MolRecord,
    parse_conect,
    records_from_gemmi,
    records_to_gemmi,
    write_gro,
    write_mol2,
    write_pdbqt,
    write_pqr,
    write_sdf,
    write_xyz,
)
from .rcsb_formats import encode_structure_to_bcif_bytes
from .structure_io import (
    StructureError,
    _merge_assembly_models,
    _normalize_chains_for_pdb,
    coords_fit_pdb,
    is_biological_assembly_filename,
    parse_coordinate_bytes,
    prepare_mmcif,
    read_decompressed_bytes,
    safe_block_name,
    strip_gz_suffix,
)

TargetFormat = Literal["pdb", "cif", "mmcif", "bcif", "xml", "mol2", "sdf", "mol", "pdbqt", "pqr", "gro", "xyz"]

TARGET_FORMATS: dict[str, dict[str, str]] = {
    "pdb": {"label": "PDB (.pdb)", "group": "Macromolecular"},
    "cif": {"label": "mmCIF (.cif)", "group": "Macromolecular"},
    "mmcif": {"label": "mmCIF (.mmcif)", "group": "Macromolecular"},
    "bcif": {"label": "BinaryCIF (.bcif)", "group": "Macromolecular"},
    "xml": {"label": "PDBML (.xml)", "group": "Macromolecular"},
    "mol2": {"label": "Tripos MOL2 (.mol2)", "group": "Small molecule / docking"},
    "sdf": {"label": "MDL SDF (.sdf)", "group": "Small molecule / docking"},
    "mol": {"label": "MDL Molfile (.mol)", "group": "Small molecule / docking"},
    "pdbqt": {"label": "AutoDock PDBQT (.pdbqt)", "group": "Small molecule / docking"},
    "pqr": {"label": "PQR (.pqr)", "group": "Electrostatics / MD"},
    "gro": {"label": "GROMACS (.gro)", "group": "Electrostatics / MD"},
    "xyz": {"label": "XYZ (.xyz)", "group": "Electrostatics / MD"},
}

MACRO_INPUT_RE = re.compile(r"^\.(?:pdb\d*|ent|cif|mmcif|bcif|xml)$", re.IGNORECASE)
CHEM_INPUT_EXTS = set(READERS)
CONVERTER_INPUT_LABEL = (
    ".pdb, .ent, .pdb1-.pdb9, .cif, .mmcif, .bcif, .xml, .mol2, .sdf, .mol, .pdbqt, .pqr, .gro, .xyz (and .gz)"
)

# Max per-axis coordinate difference (Angstrom) a written file may show after re-reading.
_COORD_TOL = {
    "pdb": 6e-4, "cif": 6e-4, "mmcif": 6e-4, "bcif": 6e-4, "xml": 6e-4, "pqr": 6e-4, "pdbqt": 6e-4,
    "mol2": 6e-5, "sdf": 6e-5, "mol": 6e-5, "xyz": 1e-6, "gro": 5.1e-3,
}
_STORES_ELEMENTS = {"pdb", "cif", "mmcif", "bcif", "xml", "mol2", "sdf", "mol", "xyz", "pdbqt"}
_STORES_PARTIAL = {"mol2": 6e-5, "pqr": 6e-5, "pdbqt": 6e-4, "sdf": 6e-5}
_MULTI_RECORD_TARGETS = {"pdb", "cif", "mmcif", "bcif", "xml", "mol2", "sdf", "pdbqt", "pqr", "gro", "xyz"}


class ConversionError(Exception):
    """Conversion or output validation failed; nothing was written."""


@dataclass
class ConvInput:
    structure: gemmi.Structure | None
    records: list[MolRecord]
    warnings: list[str] = field(default_factory=list)
    kind: str = "macro"  # "macro" | "chem"
    raw_bytes: bytes = b""
    inner_name: str = ""
    is_gz: bool = False


def is_convertible_file(path: Path) -> bool:
    from .archives import is_archive_file

    if is_archive_file(path.name):
        return False
    inner, _ = strip_gz_suffix(path.name)
    ext = Path(inner).suffix.lower()
    if ext == ".xml":
        from .rcsb_formats import has_pdbml_atom_site

        return path.is_file() and has_pdbml_atom_site(path)
    return bool(MACRO_INPUT_RE.match(ext)) or ext in CHEM_INPUT_EXTS


def _decode_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def read_input(path: Path) -> ConvInput:
    if not path.is_file():
        raise ConversionError(f"File not found: {path}")
    raw, _ = read_decompressed_bytes(path)
    inner, is_gz = strip_gz_suffix(path.name)
    ext = Path(inner).suffix.lower()
    if not raw.strip():
        raise ConversionError(f"'{path.name}' is empty")
    if ext in CHEM_INPUT_EXTS:
        try:
            records = READERS[ext](_decode_text(raw))
        except ChemFormatError as exc:
            raise ConversionError(f"'{path.name}': {exc}") from exc
        if not any(r.atoms for r in records):
            raise ConversionError(f"'{path.name}' contains no atoms")
        return ConvInput(None, records, [], "chem", raw, inner, is_gz)
    if MACRO_INPUT_RE.match(ext):
        try:
            st, warnings, fmt, text = parse_coordinate_bytes(raw, path.name, keep_all_models=True)
        except StructureError as exc:
            raise ConversionError(str(exc)) from exc
        if len(st) > 1 and is_biological_assembly_filename(path.name):
            warnings.extend(_merge_assembly_models(st, path.name))
        st.remove_empty_chains()
        if len(st) == 0 or sum(len(r) for ch in st[0] for r in ch) == 0:
            raise ConversionError(f"'{path.name}' does not contain 3D atomic coordinates (0 atoms)")
        conect = parse_conect(text) if fmt == "pdb" and "CONECT" in text else None
        records = records_from_gemmi(st, conect)
        return ConvInput(st, records, list(warnings), "macro", raw, inner, is_gz)
    raise ConversionError(f"Unsupported input format '{ext or path.name}'. Supported: {CONVERTER_INPUT_LABEL}")


# ---------------------------------------------------------------------------
# PDBML writer
# ---------------------------------------------------------------------------

_PDBML_NS = "http://pdbml.pdb.org/schema/pdbx-v50.xsd"


def _xml_name(tag: str) -> str:
    """mmCIF item name -> PDBML element name (e.g. fract_transf_matrix[1][2] -> fract_transf_matrix12)."""
    return re.sub(r"[^A-Za-z0-9_.-]", "", tag) or "item"


def write_pdbml(st: gemmi.Structure, name: str) -> str:
    doc = prepare_mmcif(st, name)
    blk = doc[0]
    q = xml_escape.quoteattr
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<PDBx:datablock datablockName={q(blk.name)} xmlns:PDBx="{_PDBML_NS}" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">',
    ]
    for cat in blk.get_mmcif_category_names():
        table = blk.find_mmcif_category(cat)
        cname = _xml_name(cat.strip("_").rstrip("."))
        tags = [_xml_name(t.split(".", 1)[1]) for t in table.tags]
        out.append(f"  <PDBx:{cname}Category>")
        key = "id" if "id" in tags else None
        for row in table:
            vals = [gemmi.cif.as_string(row[i]) if row.has(i) else "?" for i in range(len(tags))]
            raws = [row[i] if row.has(i) else "?" for i in range(len(tags))]
            attr = ""
            if key is not None:
                attr = f" {key}={q(vals[tags.index(key)])}"
            out.append(f"    <PDBx:{cname}{attr}>")
            for t, v, rv in zip(tags, vals, raws):
                if t == key or rv == "?":
                    continue
                if rv == ".":
                    out.append(f'      <PDBx:{t} xsi:nil="true"/>')
                else:
                    out.append(f"      <PDBx:{t}>{xml_escape.escape(v)}</PDBx:{t}>")
            out.append(f"    </PDBx:{cname}>")
        out.append(f"  </PDBx:{cname}Category>")
    out.append("</PDBx:datablock>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _bridge_chains(st: gemmi.Structure, warnings: list[str]) -> gemmi.Structure:
    try:
        out, _, _, bridge_warnings = _normalize_chains_for_pdb(st, keep_all_models=True)
    except StructureError as exc:
        raise ConversionError(str(exc)) from exc
    warnings.extend(bridge_warnings)
    return out


def _needs_bridge(records: list[MolRecord]) -> bool:
    return any(len(a.chain) > 1 for r in records for a in r.atoms)


def _apply_chain_map(records: list[MolRecord], bridged: gemmi.Structure, src: gemmi.Structure) -> None:
    """Copy bridged single-character chain IDs back onto the records (atom order is identical)."""
    del src  # atom order of ``bridged`` matches the source structure and the records
    for rec, m_dst in zip(records, bridged):
        names = [ch.name for ch in m_dst for r in ch for _ in r]
        if len(names) == len(rec.atoms):
            for a, n in zip(rec.atoms, names):
                a.chain = n


def _pdb_with_conect(st: gemmi.Structure, records: list[MolRecord], orders: list[list[int]] | None) -> str:
    text = st.make_pdb_string()
    rec = records[0] if records else None
    if rec is None or not rec.bonds:
        return text
    # Only ligands / small molecules get CONECT (standard residues are implied by the PDB dictionary).
    if not any(a.het for a in rec.atoms):
        return text
    lines = text.splitlines()
    serials: list[int] = []
    for ln in lines:
        if ln.startswith(("ENDMDL",)):
            break
        if ln.startswith(("ATOM  ", "HETATM")):
            try:
                serials.append(int(ln[6:11]))
            except ValueError:
                return text
    order = orders[0] if orders else list(range(len(rec.atoms)))
    if len(serials) != len(order):
        return text
    idx_to_serial = {atom_idx: serials[pos] for pos, atom_idx in enumerate(order)}
    partners: dict[int, list[int]] = {}
    for i, j, o in rec.bonds:
        if not (rec.atoms[i].het or rec.atoms[j].het):
            continue
        reps = o if o in (1, 2, 3) else 1
        for _ in range(reps):
            partners.setdefault(idx_to_serial[i], []).append(idx_to_serial[j])
            partners.setdefault(idx_to_serial[j], []).append(idx_to_serial[i])
    conect: list[str] = []
    for s in sorted(partners):
        ps = partners[s]
        for k in range(0, len(ps), 4):
            conect.append("CONECT" + f"{s:5d}" + "".join(f"{p:5d}" for p in ps[k:k + 4]))
    out = [ln for ln in lines if ln.strip() != "END"]
    return "\n".join(out + conect + ["END"]) + "\n"


def render(inp: ConvInput, target: str, stem: str) -> tuple[list[tuple[str, bytes]], list[str]]:
    """Return [(file_suffix, bytes)] (more than one only for multi-record .mol) and warnings."""
    warnings: list[str] = []
    records = inp.records
    has_q = any(r.has_partial_charges for r in records)

    if target in {"pdb", "cif", "mmcif", "bcif", "xml"}:
        orders = None
        if inp.structure is not None:
            st = inp.structure
        else:
            st, orders = records_to_gemmi(records, stem)
        if has_q:
            warnings.append(f"Partial charges are not stored in {target.upper()} and were dropped (use .mol2, .pqr or .pdbqt to keep them).")
        if target == "pdb":
            st_out = _bridge_chains(st, warnings)
            if not coords_fit_pdb(st_out):
                warnings.append("Coordinates exceed the PDB column range and lose precision; use mmCIF instead.")
            n_atoms = sum(len(r) for ch in st_out[0] for r in ch)
            if n_atoms > 99999:
                warnings.append("More than 99,999 atoms: PDB serial numbers overflow; mmCIF is recommended.")
            return [("", _pdb_with_conect(st_out, records, orders).encode("utf-8"))], warnings
        if target in {"cif", "mmcif"}:
            return [("", prepare_mmcif(st, stem).as_string().encode("utf-8"))], warnings
        if target == "bcif":
            if any(a.formal_charge for r in records for a in r.atoms):
                warnings.append("Formal charges are not encoded in the BinaryCIF writer and were dropped.")
            return [("", encode_structure_to_bcif_bytes(st, block_name=safe_block_name(stem)))], warnings
        return [("", write_pdbml(st, stem).encode("utf-8"))], warnings

    # Small-molecule / MD targets need one-character chains for column formats.
    if target in {"pdbqt", "pqr"} and _needs_bridge(records):
        src_st = inp.structure if inp.structure is not None else records_to_gemmi(records, stem)[0]
        bridged = _bridge_chains(src_st, warnings)
        _apply_chain_map(records, bridged, src_st)

    if target == "mol2":
        text, w = write_mol2(records)
    elif target == "sdf":
        text, w = write_sdf(records)
    elif target == "mol":
        files: list[tuple[str, bytes]] = []
        w_all: list[str] = []
        for k, rec in enumerate(records):
            t, w = write_sdf([rec], single=True)
            w_all.extend(w)
            files.append(("" if k == 0 else f"_{k + 1}", t.encode("utf-8")))
        if len(records) > 1:
            w_all.append(f"Molfile holds one molecule: {len(records)} records written to separate .mol files.")
        return files, warnings + list(dict.fromkeys(w_all))
    elif target == "pdbqt":
        text, w = write_pdbqt(records)
    elif target == "pqr":
        text, w = write_pqr(records)
    elif target == "gro":
        text, w = write_gro(records)
    elif target == "xyz":
        text, w = write_xyz(records)
    else:
        raise ConversionError(f"Unsupported target format '{target}'")
    return [("", text.encode("utf-8"))], warnings + w


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _reparse(data: bytes, target: str, name: str) -> list[MolRecord]:
    if target in {"pdb", "cif", "mmcif", "bcif", "xml"}:
        st, _, fmt, text = parse_coordinate_bytes(data, name, keep_all_models=True)
        return records_from_gemmi(st)
    reader = READERS["." + target]
    return reader(_decode_text(data))


def validate_output(data: bytes, target: str, name: str, expected: list[MolRecord]) -> None:
    try:
        got = _reparse(data, target, name)
    except Exception as exc:
        raise ConversionError(f"Output validation failed: written {target.upper()} could not be re-read ({exc})") from exc
    if len(got) != len(expected):
        raise ConversionError(
            f"Output validation failed: expected {len(expected)} model(s)/record(s), re-read {len(got)}"
        )
    tol = _COORD_TOL.get(target, 1e-3)
    fits = True
    for exp in expected:
        xyz = exp.coords()
        if len(xyz) and (xyz.min() < -999.9995 or xyz.max() > 9999.9995):
            fits = False
    if target in {"pdb", "pqr", "pdbqt"} and not fits:
        tol = 0.051
    for k, (e, g) in enumerate(zip(expected, got), 1):
        if len(e.atoms) != len(g.atoms):
            raise ConversionError(
                f"Output validation failed (record {k}): {len(e.atoms)} atoms in source, {len(g.atoms)} re-read"
            )
        if not e.atoms:
            continue
        diff = float(abs(e.coords() - g.coords()).max())
        if diff > tol:
            raise ConversionError(
                f"Output validation failed (record {k}): coordinates deviate by {diff:.4g} Å (> {tol:g} Å)"
            )
        if target in _STORES_ELEMENTS:
            bad = [
                (a.element, b.element)
                for a, b in zip(e.atoms, g.atoms)
                if a.element not in {"", "X"} and a.element.upper() != b.element.upper()
            ]
            if bad:
                raise ConversionError(
                    f"Output validation failed (record {k}): {len(bad)} element(s) changed, e.g. {bad[0][0]}->{bad[0][1]}"
                )
        if target in _STORES_PARTIAL and e.has_partial_charges:
            qtol = _STORES_PARTIAL[target]
            dq = max(abs((a.partial_charge or 0.0) - (b.partial_charge or 0.0)) for a, b in zip(e.atoms, g.atoms))
            if dq > qtol:
                raise ConversionError(f"Output validation failed (record {k}): partial charges deviate by {dq:.4g} e")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


@dataclass
class ConversionResult:
    source: str
    outputs: list[str]
    warnings: list[str]
    atoms: int
    records: int
    source_format: str
    target_format: str


def _target_ext(target: str) -> str:
    return "." + target


def _path_key(path: Path) -> str:
    return str(path.parent.resolve() / path.name).casefold()


def reserved_paths(inputs: list[Path], out_dir: Path) -> set[str]:
    """Reserve the entire batch before converting the first input."""
    taken = {_path_key(src) for src in inputs}
    if out_dir.is_dir():
        root = out_dir.resolve()
        taken.update(str(root / entry.name).casefold() for entry in out_dir.iterdir())
    return taken


def _write_unique(path: Path, data: bytes, taken: set[str], warnings: list[str]) -> Path:
    inner = path.with_suffix("") if path.suffix.lower() == ".gz" else path
    suffix = path.name[len(inner.stem):]
    root = path.parent.resolve()
    index = 0
    while True:
        candidate = path if not index else path.with_name(f"{inner.stem}_{index}{suffix}")
        index += 1
        key = str(root / candidate.name).casefold()
        if key in taken:
            continue
        taken.add(key)
        try:
            # Another conversion may have claimed this name after the directory scan.
            stream = candidate.open("xb")
        except FileExistsError:
            continue
        try:
            with stream:
                stream.write(data)
        except OSError:
            candidate.unlink(missing_ok=True)
            raise
        if candidate != path:
            warnings.append(f"Kept existing or reserved name '{path.name}'. Wrote '{candidate.name}' instead.")
        return candidate


def convert_file(
    src: Path,
    out_dir: Path,
    target: str,
    *,
    compress: bool = False,
    decompress_only: bool = False,
    taken: set[str] | None = None,
) -> ConversionResult:
    taken = taken if taken is not None else reserved_paths([src], out_dir)
    target = target.lower().lstrip(".")
    inp = read_input(src)
    src_fmt = Path(inp.inner_name).suffix.lower().lstrip(".")
    out_dir.mkdir(parents=True, exist_ok=True)
    n_atoms = sum(len(r.atoms) for r in inp.records)

    if decompress_only:
        warnings = list(inp.warnings)
        if not inp.is_gz:
            warnings.append("Input is not gzip-compressed: copied unchanged after validation.")
        out_path = _write_unique(out_dir / inp.inner_name, inp.raw_bytes, taken, warnings)
        return ConversionResult(str(src), [str(out_path)], warnings, n_atoms, len(inp.records), src_fmt, src_fmt)

    if target not in TARGET_FORMATS:
        raise ConversionError(f"Unsupported target format '{target}'. Choose one of: {', '.join(TARGET_FORMATS)}")

    stem = re.sub(r"\.(?:pdb\d*|ent|cif|mmcif|bcif|xml|mol2|sdf|mol|pdbqt|pqr|gro|xyz)$", "", inp.inner_name, flags=re.I)
    stem = stem or "structure"
    files, warnings = render(inp, target, stem)
    warnings = list(dict.fromkeys(list(inp.warnings) + warnings))

    # Validate every file in memory before anything touches the disk.
    if target == "mol":
        for (_, data), rec in zip(files, inp.records):
            validate_output(data, target, f"{stem}.mol", [rec])
    else:
        validate_output(files[0][1], target, f"{stem}.{target}", inp.records)

    written: list[str] = []
    for suffix, data in files:
        name = f"{stem}{suffix}{_target_ext(target)}" + (".gz" if compress else "")
        payload = gzip.compress(data, mtime=0) if compress else data
        out_path = _write_unique(out_dir / name, payload, taken, warnings)
        written.append(str(out_path))
    return ConversionResult(str(src), written, warnings, n_atoms, len(inp.records), src_fmt, target)
