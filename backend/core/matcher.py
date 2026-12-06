"""Smart dataset matcher for pairing Native and Model structures across archives, folders, or pairs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .archives import safe_extract_archive
from .structure_io import is_analysis_structure_file, structure_stem

MODEL_PATTERN = re.compile(
    r"(?:fold_|model_\d|pred|af_|ranked_\d|unrelaxed|relaxed)",
    re.IGNORECASE,
)
PDB_ID_TOKEN_PATTERN = re.compile(r"^[0-9][a-z0-9]{3}$")
PDB_ID_SEARCH_PATTERN = re.compile(r"(?<![a-z0-9])([0-9][a-z0-9]{3})(?![a-z0-9])")
_RE_ARCHIVE_PDB_PREFIX = re.compile(r"^pdb(?=[0-9][a-z0-9]{3}(?:$|[^a-z0-9]))", re.IGNORECASE)


@dataclass
class StructurePair:
    """A matched (or single-pair) Native vs Model complex with category metadata."""

    pair_id: str
    category: str
    pdb_id: str
    native_path: Path
    model_path: Path


@dataclass
class MatchReport:
    """Output of scanning a ZIP, folder, or pair of files."""

    pairs: list[StructurePair] = field(default_factory=list)
    unpaired: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    root_dir: Path | None = None


def is_model_filename(path: Path) -> bool:
    """Return True if filename matches model naming conventions (fold_, model_0, pred, af_, etc.)."""
    stem = structure_stem(path.name)
    return bool(MODEL_PATTERN.search(stem))


def extract_pdb_id(path: Path) -> str:
    """Extract a 4-char PDB ID (preserving stem casing) or fall back to cleaned stem."""
    stem = structure_stem(path.name)
    cleaned_stem = _RE_ARCHIVE_PDB_PREFIX.sub("", stem)
    tokens = [t for t in re.split(r"[_\-.]+", cleaned_stem) if t]
    for tok in tokens:
        if PDB_ID_TOKEN_PATTERN.match(tok.lower()):
            return tok

    m = PDB_ID_SEARCH_PATTERN.search(cleaned_stem.lower())
    if m:
        start, end = m.span(1)
        return cleaned_stem[start:end]

    # Non-4-char custom ID fallback: strip model/native/assembly markers
    cleaned = re.sub(
        r"(?:^fold_|^af_|_af_model_\d+|_model_\d+|_pred|_native|_ref|_unrelaxed.*|_relaxed.*|_ranked_\d+|[-_]assembly\d+)",
        "",
        stem,
        flags=re.IGNORECASE,
    ).strip("_-.")
    return cleaned or stem


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> Path:
    """Safely extract a supported archive preventing zip-slip path traversal."""
    return safe_extract_archive(
        zip_path, dest_dir, is_structure_fn=is_analysis_structure_file
    )


def match_folder(root_dir: Path) -> MatchReport:
    """Walk a directory tree and match Native vs Model structures per category."""
    report = MatchReport(root_dir=root_dir)
    if not root_dir.exists() or not root_dir.is_dir():
        return report

    buckets: dict[tuple[str, str], dict[str, list[Path]]] = {}
    valid_items: list[Path] = []

    for item in sorted(root_dir.rglob("*")):
        if not item.is_file():
            continue
        if any(part.startswith("__MACOSX") or part.startswith(".") for part in item.relative_to(root_dir).parts):
            continue
        if not is_analysis_structure_file(item):
            report.ignored.append(str(item.relative_to(root_dir)))
            continue

        valid_items.append(item)
        rel = item.relative_to(root_dir)
        category = rel.parts[0] if len(rel.parts) >= 2 else "Uncategorized"
        pdb_id_raw = extract_pdb_id(item)
        key = (category, pdb_id_raw.lower())

        slot = buckets.setdefault(key, {"native": [], "model": []})
        if is_model_filename(item):
            slot["model"].append(item)
        else:
            slot["native"].append(item)

    idx = 0
    for (category, _id_lower), slot in sorted(buckets.items()):
        natives = slot["native"]
        models = slot["model"]
        if natives and models:
            # Pair 1:1 (normally 1 native + 1 model; if multiple, pair deterministically)
            count = min(len(natives), len(models))
            for i in range(count):
                idx += 1
                nat = natives[i]
                mod = models[i]
                display_id = extract_pdb_id(nat)
                report.pairs.append(
                    StructurePair(
                        pair_id=f"{category}__{display_id}__{idx}",
                        category=category,
                        pdb_id=display_id,
                        native_path=nat,
                        model_path=mod,
                    )
                )
            for extra in natives[count:] + models[count:]:
                report.unpaired.append(str(extra.relative_to(root_dir)))
        else:
            for orphan in natives + models:
                report.unpaired.append(str(orphan.relative_to(root_dir)))

    # Fallback: if an archive/folder contains exactly 2 structure files in the same bucket or differently named, pair them directly.
    if not report.pairs and len(valid_items) == 2:
        a, b = valid_items[0], valid_items[1]
        if is_model_filename(a) and not is_model_filename(b):
            nat, mod = b, a
        else:
            nat, mod = a, b
        report.unpaired.clear()
        rel = nat.relative_to(root_dir)
        category = rel.parts[0] if len(rel.parts) >= 2 else "Uncategorized"
        report.pairs.append(
            StructurePair(
                pair_id=f"Pair__{extract_pdb_id(nat)}__1",
                category=category,
                pdb_id=extract_pdb_id(nat),
                native_path=nat,
                model_path=mod,
            )
        )

    return report


def match_archive(archive_path: Path, extract_dir: Path) -> MatchReport:
    """Extract a compressed archive and match Native vs Model pairs."""
    effective_root = safe_extract_archive(
        archive_path, extract_dir, is_structure_fn=is_analysis_structure_file
    )
    return match_folder(effective_root)


def match_zip(zip_path: Path, extract_dir: Path) -> MatchReport:
    """Extract a compressed archive and match Native vs Model pairs (backward-compatible alias)."""
    return match_archive(zip_path, extract_dir)


def match_file_list(files: Iterable[Path]) -> MatchReport:
    """Match a list of individual files (2 files directly, or N flat files)."""
    file_list = [f for f in files if f.is_file()]
    report = MatchReport()
    valid = []
    for f in file_list:
        if is_analysis_structure_file(f):
            valid.append(f)
        else:
            report.ignored.append(f.name)

    if len(valid) == 2:
        f1, f2 = valid
        m1, m2 = is_model_filename(f1), is_model_filename(f2)
        if m1 and not m2:
            native_path, model_path = f2, f1
        elif m2 and not m1:
            native_path, model_path = f1, f2
        else:
            # Ambiguous pair: convention is Native first, Model second
            native_path, model_path = f1, f2
        display_id = extract_pdb_id(native_path)
        report.pairs.append(
            StructurePair(
                pair_id=f"Pair__{display_id}__1",
                category="Single Pair",
                pdb_id=display_id,
                native_path=native_path,
                model_path=model_path,
            )
        )
        return report

    buckets: dict[str, dict[str, list[Path]]] = {}
    for f in sorted(valid):
        id_raw = extract_pdb_id(f)
        slot = buckets.setdefault(id_raw.lower(), {"native": [], "model": []})
        if is_model_filename(f):
            slot["model"].append(f)
        else:
            slot["native"].append(f)

    idx = 0
    for _id_lower, slot in sorted(buckets.items()):
        natives = slot["native"]
        models = slot["model"]
        if natives and models:
            count = min(len(natives), len(models))
            for i in range(count):
                idx += 1
                nat, mod = natives[i], models[i]
                display_id = extract_pdb_id(nat)
                report.pairs.append(
                    StructurePair(
                        pair_id=f"Uncategorized__{display_id}__{idx}",
                        category="Uncategorized",
                        pdb_id=display_id,
                        native_path=nat,
                        model_path=mod,
                    )
                )
            for extra in natives[count:] + models[count:]:
                report.unpaired.append(extra.name)
        else:
            for orphan in natives + models:
                report.unpaired.append(orphan.name)

    return report
