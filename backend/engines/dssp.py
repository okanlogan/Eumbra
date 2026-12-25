"""PDB-REDO mkdssp integration and residue-level mmCIF mapping."""


from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import gemmi

from ..config import get_data_dir
from ..core.structure_io import prepare_mmcif
from .base import Engine, register_engine, subprocess_hidden_kwargs

DSSP_VERSION = "4.6.1"
DSSP_CODES = ("H", "G", "I", "E", "B", "T", "S", "P", "C", "?")
DSSP_MIN_PP_STRETCH = 3
ResidueKey = tuple[str, int, str]


class DsspEngine(Engine):
    id = "dssp"
    display_name = "mkdssp"
    phase = 1
    category = "Secondary Structure"
    description = "PDB-REDO mkdssp residue-level secondary structure."
    executables_win = ("mkdssp.exe", "dssp.exe")
    executables_posix = ("mkdssp", "dssp")
    common_dirs_win = (r"C:\Program Files\DSSP\mkdssp.exe",)
    common_dirs_posix = ("/usr/bin/mkdssp", "/usr/local/bin/mkdssp")
    version_args = ("--version",)

    def find_executable(self, cfg=None):
        explicit = os.environ.get("EUMBRA_DSSP_EXECUTABLE", "").strip()
        if explicit:
            return Path(explicit).expanduser().resolve(), "environment"
        executable, source = super().find_executable(cfg)
        local = dssp_executable_in(get_data_dir() / "tools" / "dssp")
        if source != "config" and local.is_file():
            return local, "bin"
        return executable, source


DSSP_ENGINE = register_engine(DsspEngine())


@dataclass(frozen=True)
class DsspRuntime:
    executable: Path | None
    data: Path | None
    identity: tuple[tuple[str, int, int], ...]

    def environment(self) -> dict[str, str]:
        env = os.environ.copy()
        if self.data is not None:
            env["LIBCIFPP_DATA_DIR"] = str(self.data)
        return env


def _file_identity(path: Path) -> tuple[str, int, int]:
    try:
        stat = path.stat()
        return str(path), stat.st_mtime_ns, stat.st_size
    except OSError:
        return str(path), 0, 0


def dssp_executable_in(prefix: Path) -> Path:
    return prefix / ("Library/bin/mkdssp.exe" if sys.platform == "win32" else "bin/mkdssp")


def resolve_dssp() -> DsspRuntime:
    """Resolve the configured executable or a platform-native local installation."""
    executable, _ = DSSP_ENGINE.find_executable()
    if executable is None:
        return DsspRuntime(None, None, ())
    executable = executable.resolve()
    data_setting = os.environ.get("LIBCIFPP_DATA_DIR", "").strip()
    data = Path(data_setting).expanduser().resolve() if data_setting else None
    if data is None:
        for prefix in (executable.parent.parent, executable.parent.parent.parent):
            directory = prefix / "share" / "libcifpp"
            if (directory / "components.cif").is_file() or (directory / "components.cif.gz").is_file():
                data = directory
                break
    files = [executable]
    if data is not None:
        files.extend(data / name for name in ("components.cif", "components.cif.gz", "mmcif_pdbx.dic", "dssp-extension.dic"))
    return DsspRuntime(executable, data, tuple(map(_file_identity, files)))


def dssp_method(st: gemmi.Structure, runtime: DsspRuntime, status: str, **details: object) -> dict:
    native = runtime.executable is not None
    return {
        "name": "mkdssp" if native else "eumbra_5state",
        "status": status,
        "model_id": str(st[0].num) if len(st) else None,
        "parameters": {
            "output_format": "mmcif",
            "min_pp_stretch": DSSP_MIN_PP_STRETCH,
            "accessibility": False,
            "altloc": "complete_backbone_then_occupancy",
        } if native else {},
        **details,
    }


def _run(runtime: DsspRuntime, args: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    if runtime.executable is None:
        raise ValueError("mkdssp is unavailable")
    return subprocess.run(
        [str(runtime.executable), *args], capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
        **subprocess_hidden_kwargs(runtime.environment()),
    )


@lru_cache(maxsize=8)
def dssp_version(runtime: DsspRuntime) -> str:
    process = _run(runtime, ["--version"], timeout=10)
    match = re.search(r"(?im)^mkdssp(?:\s+version)?\s+(\d+\.\d+\.\d+)\s*$", process.stdout + "\n" + process.stderr)
    if process.returncode or match is None:
        raise ValueError("Configured executable did not report a mkdssp version")
    return match.group(1)


def _select_altloc(residue: gemmi.Residue) -> None:
    labels = sorted({a.altloc for a in residue if a.altloc not in ("\0", " ", "")})
    if not labels:
        return
    backbone = {"N", "CA", "C", "O"}
    blank = {a.name for a in residue if a.altloc not in labels}

    def rank(label: str) -> tuple[int, float]:
        variant = [a for a in residue if a.altloc == label]
        atoms = [a for a in variant if a.name in backbone] or variant
        return len(backbone & (blank | {a.name for a in atoms})), sum(a.occ for a in atoms) / len(atoms)

    selected = max(labels, key=rank)
    selected_names = {a.name for a in residue if a.altloc == selected}
    for index in range(len(residue) - 1, -1, -1):
        atom = residue[index]
        if atom.altloc == selected:
            atom.altloc = "\0"
        elif atom.altloc in labels or atom.name in selected_names:
            del residue[index]


def _input_document(st: gemmi.Structure) -> gemmi.cif.Document:
    single = st.clone()
    while len(single) > 1:
        del single[-1]
    single[0].num = 1
    for chain in single[0]:
        # Gemmi's conformer iterator chooses one residue at a microheterogeneous position.
        for residue in chain:
            _select_altloc(residue)
    single.remove_alternative_conformations()
    return prepare_mmcif(single, "eumbra_dssp")


def _site_keys(block: gemmi.cif.Block) -> dict[tuple[str, int], ResidueKey]:
    keys = {}
    sites = block.find("_atom_site.", [
        "label_asym_id", "label_seq_id", "auth_asym_id", "auth_seq_id", "?pdbx_PDB_ins_code",
    ])
    for row in sites:
        seq = gemmi.cif.as_string(row[1])
        if not seq:
            continue
        label = (gemmi.cif.as_string(row[0]), int(seq))
        key = (gemmi.cif.as_string(row[2]), int(row[3]), gemmi.cif.as_string(row[4]) if row.has(4) else "")
        if keys.setdefault(label, key) != key:
            raise ValueError(f"Ambiguous DSSP input label: {label}")
    return keys


def _parse_assignments(block: gemmi.cif.Block, keys: dict[tuple[str, int], ResidueKey]) -> dict[ResidueKey, str]:
    rows = block.find("_dssp_struct_summary.", ["label_asym_id", "label_seq_id", "secondary_structure"])
    if not rows:
        raise ValueError("mkdssp did not produce a residue assignment table")
    assignments = {}
    for row in rows:
        label = (gemmi.cif.as_string(row[0]), int(row[1]))
        if label not in keys:
            raise ValueError(f"Unmapped DSSP output label: {label}")
        key = keys[label]
        code = "C" if row[2] == "." else gemmi.cif.as_string(row[2])
        if code not in DSSP_CODES[:-1] or key in assignments:
            raise ValueError(f"Invalid or duplicate DSSP assignment: {label}")
        assignments[key] = code
    return assignments


def run_dssp(st: gemmi.Structure, runtime: DsspRuntime) -> dict[ResidueKey, str]:
    """Analyze the first model, matching the model displayed by Workbench."""
    doc = _input_document(st)
    keys = _site_keys(doc.sole_block())
    with tempfile.TemporaryDirectory(prefix="eumbra-dssp-") as directory:
        source = Path(directory) / "structure.cif"
        target = Path(directory) / "dssp.cif"
        doc.write_file(str(source))
        process = _run(runtime, [
            "--output-format=mmcif", f"--min-pp-stretch={DSSP_MIN_PP_STRETCH}",
            str(source), str(target),
        ], timeout=60)
        if process.returncode or not target.is_file():
            raise ValueError(f"mkdssp calculation failed (exit {process.returncode})")
        return _parse_assignments(gemmi.cif.read_file(str(target)).sole_block(), keys)
