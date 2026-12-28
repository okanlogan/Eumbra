"""USalign structural alignment and TM-score engine."""

from __future__ import annotations

import hashlib
import io
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import gemmi
import httpx
import numpy as np
from scipy.optimize import linear_sum_assignment

from ..config import AppConfig, get_bin_dir, get_bundled_bin_dir, load_config
from ..core.structure_io import (
    LoadedStructure,
    StructureError,
    ensure_pdb,
    extract_single_chain_pdb,
    coords_fit_pdb,
    pdb_text_is_lossless,
)
from .base import Engine, ToolStatus, subprocess_hidden_kwargs

_RE_TM_REF = re.compile(
    r"TM-score\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*\(normalized\s+by\s+length\s+of\s+Structure_2\b",
    re.IGNORECASE,
)
_RE_ALIGNED = re.compile(r"Aligned length=\s*(\d+),\s*RMSD=\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)

# Multimer mode: -mm 1 aligns whole complexes with optimal chain assignment; -ter 1 uses every chain of
# the first model only (Eumbra analyses first models; extra NMR/AF models never leak into the score).
COMPLEX_ARGS = ("-mm", "1", "-ter", "1")


@dataclass
class ChainTMInfo:
    model_chain: str
    native_chain: str
    tm_score: float
    auto_paired: bool = False  # not part of USalign's complex alignment, see completed_by
    completed_by: str = ""  # "position" (after USalign's superposition) or "monomer_tm"
    aligned_len: int = 0  # residues USalign structurally aligned for this chain pair
    core_rmsd: float | None = None  # USalign RMSD over those aligned residues (not all residues)


@dataclass
class USalignResult:
    complex_tm: float
    chain_pairs: list[ChainTMInfo] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    complex_transform: tuple[np.ndarray, np.ndarray] | None = None
    chain_transforms: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)


def _parse_chain_tokens(line: str, expected_path: Path) -> list[str]:
    """Extract ordered chain IDs from a USalign 'Name of Structure_N:' output line."""
    text = line.split(":", 1)[1].strip() if ":" in line else line.strip()
    text = re.sub(r"\s*\(to be superimposed onto Structure_2\)\s*$", "", text)

    path_str = str(expected_path)
    suffix = ""
    if text.lower().startswith(path_str.lower()):
        suffix = text[len(path_str) :]
    else:
        # Fallback: match up to known structure extension followed by ':' or end
        m = re.search(r"\.(?:pdb\d*|ent|cif|mmcif)(:.*)?$", text, re.IGNORECASE)
        if m:
            suffix = m.group(1) or ""
        else:
            # Windows drive letter safe split
            idx = text.find(":", 2 if len(text) > 2 and text[1] == ":" else 0)
            suffix = text[idx:] if idx != -1 else ""

    if not suffix.startswith(":"):
        return []
    raw_tokens = suffix[1:].split(":")
    chains: list[str] = []
    for tok in raw_tokens:
        tok = tok.strip()
        if not tok:
            chains.append("")
        elif "," in tok:
            chains.append(tok.split(",", 1)[1].strip())
        else:
            chains.append(tok)
    return chains


def _parse_tm_norm_ref(stdout: str) -> float:
    """Always extract TM-score normalized by Structure_2 (the native reference)."""
    scores = {float(value) for value in _RE_TM_REF.findall(stdout)}
    if len(scores) != 1 or not 0.0 <= next(iter(scores)) <= 1.0:
        raise RuntimeError("USalign did not report an unambiguous Structure_2-normalized TM-score in [0, 1]")
    return scores.pop()


def parse_rotation_matrix(matrix_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Parse USalign -m matrix file into (t[3], U[3,3]) so X = U @ x + t."""
    rows: dict[int, tuple[float, float, float, float]] = {}
    for line in matrix_path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) == 5 and parts[0] in {"0", "1", "2"}:
            idx = int(parts[0])
            t_val = float(parts[1])
            u_vals = (float(parts[2]), float(parts[3]), float(parts[4]))
            rows[idx] = (t_val, *u_vals)
    if len(rows) != 3:
        raise RuntimeError(f"Invalid USalign rotation matrix in {matrix_path}")
    t = np.array([rows[0][0], rows[1][0], rows[2][0]], dtype=float)
    U = np.array(
        [
            [rows[0][1], rows[0][2], rows[0][3]],
            [rows[1][1], rows[1][2], rows[1][3]],
            [rows[2][1], rows[2][2], rows[2][3]],
        ],
        dtype=float,
    )
    return t, U


def apply_transform_to_structure(st: gemmi.Structure, t: np.ndarray, U: np.ndarray) -> gemmi.Structure:
    """Return a cloned gemmi Structure with coordinates transformed by X = U @ x + t."""
    out = st.clone()
    tr = gemmi.Transform(
        gemmi.Mat33(np.asarray(U, dtype=float).tolist()),
        gemmi.Vec3(float(t[0]), float(t[1]), float(t[2])),
    )
    for model in out:
        model.transform_pos_and_adp(tr)
    return out


def serialize_for_viewer(st: gemmi.Structure) -> tuple[str, str]:
    """Serialize a gemmi Structure as PDB when lossless, else mmCIF."""
    from ..core.plots import pdb_drops_plddt_metadata

    if pdb_text_is_lossless(st) and not pdb_drops_plddt_metadata(st):
        return st.make_pdb_string(), "pdb"
    return st.make_mmcif_document().as_string(), "cif"


def recentered_for_pdb(loaded: LoadedStructure) -> tuple[LoadedStructure, np.ndarray]:
    """USalign reads PDB text, whose columns lose precision outside -999.999..9999.999 A.

    If the analysis structure is out of range, return a copy translated so its centroid is at the
    origin, plus the shift ``s`` that was subtracted (``x_copy = x - s``). TM-scores and chain mapping
    are translation-invariant; superposition matrices are corrected with ``correct_matrix_for_shifts``.
    """
    st = loaded.analysis_structure
    if coords_fit_pdb(st):
        return loaded, np.zeros(3)
    xyz = np.array([a.pos.tolist() for m in st for ch in m for r in ch for a in r], dtype=float)
    shift = np.round(xyz.mean(axis=0), 3)
    moved = st.clone()
    for m in moved:
        for ch in m:
            for r in ch:
                for a in r:
                    a.pos = gemmi.Position(a.pos.x - shift[0], a.pos.y - shift[1], a.pos.z - shift[2])
    return replace(loaded, analysis_structure=moved), shift


def correct_matrix_for_shifts(t: np.ndarray, U: np.ndarray, s_model: np.ndarray, s_native: np.ndarray) -> np.ndarray:
    """USalign fitted (x_m - s_m) -> (x_n - s_n) as U x + t; return t' so that x_n = U x_m + t'."""
    return t - U @ s_model + s_native


def complete_chain_map(
    model_st: gemmi.Structure,
    native_st: gemmi.Structure,
    left_model: list[str],
    left_native: list[str],
    transform: tuple[np.ndarray, np.ndarray] | None,
    monomer_tm: Callable[[str, str], float],
) -> list[tuple[str, str, str]]:
    """Partners for the chains USalign did not align: [(model chain, native chain, how)].

    Protein chains are paired by their distance after USalign's superposition of the complex, and only if the sequences
    match. Without a superposition, and for other polymers, the single-chain TM-score decides.
    """
    from ..core.chain_mapping import chain_compatibility, trace
    from ..core.structure_io import to_biopython

    bio_m, bio_n = to_biopython(model_st, "m")[0], to_biopython(native_st, "n")[0]
    traces_m = {c: trace(bio_m[c]) for c in left_model if c in bio_m}
    traces_n = {c: trace(bio_n[c]) for c in left_native if c in bio_n}
    prot_m = [c for c in left_model if c in traces_m and traces_m[c].letters]
    prot_n = [c for c in left_native if c in traces_n and traces_n[c].letters]
    out: list[tuple[str, str, str]] = []

    def assign(rows: list[str], cols: list[str], cost: np.ndarray, how: str) -> None:
        possible = np.isfinite(cost)
        if not possible.any():
            return
        limit = (np.abs(cost[possible]).max() + 1.0) * (len(rows) + 1)
        for i, j in zip(*linear_sum_assignment(np.where(possible, cost, limit))):
            if possible[i, j]:
                out.append((rows[i], cols[j], how))

    if prot_m and prot_n:
        compat = chain_compatibility([traces_m[c] for c in prot_m], [traces_n[c] for c in prot_n])
        cost = np.full(compat.allowed.shape, np.inf)
        for (i, j), match in compat.matches.items():
            if transform is not None:
                t, U = transform
                moved = traces_m[prot_m[i]].xyz[match.model_index] @ U.T + t
                cost[i, j] = np.mean(np.sum((moved - traces_n[prot_n[j]].xyz[match.native_index]) ** 2, axis=1))
            else:
                cost[i, j] = -monomer_tm(prot_m[i], prot_n[j])
        assign(prot_m, prot_n, cost, "position" if transform is not None else "monomer_tm")
    other_m = [c for c in left_model if c not in prot_m]
    other_n = [c for c in left_native if c not in prot_n]
    if other_m and other_n:
        assign(other_m, other_n, np.array([[-monomer_tm(m, n) for n in other_n] for m in other_m]), "monomer_tm")
    return out


class USalignEngine(Engine):
    id = "usalign"
    display_name = "USalign"
    phase = 1
    category = "Structure Alignment"
    description = "Universal macromolecular and multimeric structure alignment (Complex & Per-Chain TM-score)."
    executables_win = ("USalign.exe", "usalign.exe")
    executables_posix = ("USalign", "usalign")
    common_dirs_win = (r"C:\Program Files\USalign\USalign.exe",)
    common_dirs_posix = ("/usr/local/bin/USalign", "/usr/bin/USalign")
    version_args = ("-v",)
    installable = False

    def find_executable(self, cfg: AppConfig | None = None) -> tuple[Path | None, str]:
        """Locate built-in USalign binary: bundled bin/ -> writable bin/ -> PATH -> system dirs."""
        import glob
        import os

        bundled_dir = get_bundled_bin_dir()
        if bundled_dir.exists():
            for name in self._candidate_names():
                cand = bundled_dir / name
                if cand.is_file():
                    return cand, "bundled"

        writable_dir = get_bin_dir()
        if writable_dir.exists() and writable_dir != bundled_dir:
            for name in self._candidate_names():
                cand = writable_dir / name
                if cand.is_file():
                    return cand, "bin"

        for name in self._candidate_names():
            found = shutil.which(name)
            if found:
                return Path(found), "path"

        for pattern in self._common_dirs():
            expanded = os.path.expandvars(os.path.expanduser(pattern))
            for match in glob.glob(expanded):
                mp = Path(match)
                if mp.is_file():
                    return mp, "system"
                if mp.is_dir():
                    for name in self._candidate_names():
                        cand = mp / name
                        if cand.is_file():
                            return cand, "system"

        return None, ""

    def probe_version(self, exe_path: Path) -> str:
        try:
            proc = subprocess.run(
                [str(exe_path), "-v"],
                capture_output=True,
                text=True,
                timeout=6,
                **subprocess_hidden_kwargs(exe=exe_path),
            )
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            m = re.search(r"US-align\s*\(([^)]+)\)", combined)
            if m:
                return f"US-align ({m.group(1)})"
        except Exception:
            pass
        return "detected"

    def install(self, progress_cb: Callable[[str], None] | None = None) -> "ToolStatus":
        """Build the pinned release from verified upstream sources."""
        from . import usalign_distribution as distribution

        compiler = shutil.which("g++") or (
            shutil.which("x86_64-w64-mingw32-g++") if sys.platform == "win32" else None
        )
        if not compiler:
            raise RuntimeError("Building USalign requires g++ on PATH (MinGW-w64 on Windows).")
        if progress_cb:
            progress_cb(f"Downloading USalign {distribution.REVISION}...")
        response = httpx.get(distribution.SOURCE_URL, follow_redirects=True, timeout=60)
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != distribution.SOURCE_SHA256:
            raise RuntimeError("USalign source archive SHA-256 mismatch")

        bin_dir = get_bin_dir()
        target_name = "USalign.exe" if sys.platform == "win32" else "USalign"
        with tempfile.TemporaryDirectory(dir=bin_dir, prefix=".usalign-") as td:
            work = Path(td)
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                archive.extractall(work)
            source = work / f"USalign-{distribution.REVISION}"
            output = work / target_name
            if progress_cb:
                progress_cb(f"Compiling USalign with {Path(compiler).name}...")
            cmd = [compiler, "-O3", "-ffast-math"]
            if sys.platform == "win32":
                cmd.extend(["-static", "-Wl,--no-insert-timestamp"])
            cmd.extend([str(source / "USalign.cpp"), "-o", str(output), "-lm"])
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=180, **subprocess_hidden_kwargs(),
            )
            if proc.returncode or not output.is_file():
                raise RuntimeError(f"USalign compilation failed (exit {proc.returncode}): {proc.stderr[:500]}")
            if sys.platform != "win32":
                output.chmod(0o755)
            if self.probe_version(output) != distribution.VERSION:
                raise RuntimeError("Compiled USalign does not report the pinned release version")
            shutil.copyfile(source / "LICENSE", work / distribution.LICENSE_NAME)
            (work / distribution.MANIFEST_NAME).write_text(distribution.build_manifest(output), encoding="ascii")
            distribution.publish_build(output, bin_dir)
        return self.detect()

    def _run_usalign(self, args: list[str], timeout: int = 180) -> str:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            **subprocess_hidden_kwargs(exe=args[0]),
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"USalign failed (exit {proc.returncode}): {(proc.stderr or proc.stdout)[:400]}"
            )
        return proc.stdout

    def run_monomer_detail(
        self,
        exe: Path,
        model_chain_pdb: Path,
        native_chain_pdb: Path,
        matrix_path: Path | None = None,
    ) -> tuple[float, int, float | None]:
        """Monomer USalign (model = Structure_1, native = Structure_2).

        Returns (TM-score normalised by the native length, aligned length, RMSD over aligned residues).
        """
        cmd = [str(exe), str(model_chain_pdb), str(native_chain_pdb)]
        if matrix_path is not None:
            cmd.extend(["-m", str(matrix_path)])
        stdout = self._run_usalign(cmd, timeout=90)
        m = _RE_ALIGNED.search(stdout)
        aligned = int(m.group(1)) if m else 0
        core = float(m.group(2)) if m else None
        return _parse_tm_norm_ref(stdout), aligned, core

    def run_monomer_tm(
        self,
        exe: Path,
        model_chain_pdb: Path,
        native_chain_pdb: Path,
        matrix_path: Path | None = None,
    ) -> float:
        """Run monomer USalign (model as Structure_1, native as Structure_2)."""
        return self.run_monomer_detail(exe, model_chain_pdb, native_chain_pdb, matrix_path)[0]

    def analyze_complex(
        self,
        model_loaded: LoadedStructure,
        native_loaded: LoadedStructure,
        work_dir: Path,
        cfg: AppConfig | None = None,
    ) -> USalignResult:
        """Compute Complex TM (-mm 1 -ter 1), its chain map (completed if partial), and Per-Chain TMs."""
        cfg = cfg or load_config()
        exe, _ = self.find_executable(cfg)
        if exe is None:
            raise RuntimeError("Bundled USalign binary not found (expected in bin/).")

        # TM-scores / chain mapping are translation-invariant: re-centre far-from-origin inputs so the
        # PDB files USalign reads keep full 0.001 A precision; preserve shifts so cached transforms map
        # back to the original coordinate frame.
        model_loaded, s_model = recentered_for_pdb(model_loaded)
        native_loaded, s_native = recentered_for_pdb(native_loaded)

        pdb_dir = work_dir / "usalign_pdb"
        m_bridge = ensure_pdb(model_loaded, pdb_dir, analysis_only=True, filename_prefix="m")
        n_bridge = ensure_pdb(native_loaded, pdb_dir, analysis_only=True, filename_prefix="n")
        warnings = list(dict.fromkeys(m_bridge.warnings + n_bridge.warnings))

        m_orig_chains = [ch.name for ch in model_loaded.analysis_structure[0]]
        n_orig_chains = [ch.name for ch in native_loaded.analysis_structure[0]]
        if not m_orig_chains or not n_orig_chains:
            raise StructureError("Structure has no polymer chains for TM-score calculation")

        # Run complex alignment: model = Structure_1, native = Structure_2 (also write -m matrix)
        complex_matrix_path = pdb_dir / "complex_matrix.txt"
        cmd = [str(exe), str(m_bridge.pdb_path), str(n_bridge.pdb_path), *COMPLEX_ARGS, "-m", str(complex_matrix_path)]
        stdout = self._run_usalign(cmd, timeout=240)
        complex_tm = _parse_tm_norm_ref(stdout)
        complex_transform: tuple[np.ndarray, np.ndarray] | None = None
        if complex_matrix_path.is_file():
            try:
                t_c, U_c = parse_rotation_matrix(complex_matrix_path)
                complex_transform = (correct_matrix_for_shifts(t_c, U_c, s_model, s_native), U_c)
            except Exception:
                complex_transform = None

        s1_line = next((ln for ln in stdout.splitlines() if ln.startswith("Name of Structure_1:")), "")
        s2_line = next((ln for ln in stdout.splitlines() if ln.startswith("Name of Structure_2:")), "")
        s1_tokens = _parse_chain_tokens(s1_line, m_bridge.pdb_path)
        s2_tokens = _parse_chain_tokens(s2_line, n_bridge.pdb_path)

        mapped_pdb_pairs: list[tuple[str, str]] = []
        used_m_pdb: set[str] = set()
        used_n_pdb: set[str] = set()

        if s1_tokens or s2_tokens:
            max_len = max(len(s1_tokens), len(s2_tokens))
            s1_padded = s1_tokens + [""] * (max_len - len(s1_tokens))
            s2_padded = s2_tokens + [""] * (max_len - len(s2_tokens))
            for m_tok, n_tok in zip(s1_padded, s2_padded):
                if (
                    m_tok
                    and n_tok
                    and m_tok in m_bridge.chain_map_to_orig
                    and n_tok in n_bridge.chain_map_to_orig
                    and m_tok not in used_m_pdb
                    and n_tok not in used_n_pdb
                ):
                    mapped_pdb_pairs.append((m_tok, n_tok))
                    used_m_pdb.add(m_tok)
                    used_n_pdb.add(n_tok)
        elif len(m_orig_chains) == 1 and len(n_orig_chains) == 1:
            m_pdb = m_bridge.orig_to_pdb_chain[m_orig_chains[0]]
            n_pdb = n_bridge.orig_to_pdb_chain[n_orig_chains[0]]
            mapped_pdb_pairs.append((m_pdb, n_pdb))
            used_m_pdb.add(m_pdb)
            used_n_pdb.add(n_pdb)

        # Prepare single-chain PDB files on demand
        chains_dir = work_dir / "usalign_chains"
        m_chain_files: dict[str, Path] = {}
        n_chain_files: dict[str, Path] = {}

        def get_m_chain_file(orig_ch: str) -> Path:
            if orig_ch not in m_chain_files:
                safe = re.sub(r"[^A-Za-z0-9_]", "_", orig_ch)
                m_chain_files[orig_ch] = extract_single_chain_pdb(
                    model_loaded.analysis_structure, orig_ch, chains_dir / f"m_{safe}.pdb"
                )
            return m_chain_files[orig_ch]

        def get_n_chain_file(orig_ch: str) -> Path:
            if orig_ch not in n_chain_files:
                safe = re.sub(r"[^A-Za-z0-9_]", "_", orig_ch)
                n_chain_files[orig_ch] = extract_single_chain_pdb(
                    native_loaded.analysis_structure, orig_ch, chains_dir / f"n_{safe}.pdb"
                )
            return n_chain_files[orig_ch]

        chain_infos: list[ChainTMInfo] = []
        chain_transforms: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}

        # Compute per-chain TM (and cache monomer transform) for USalign-mapped pairs
        for idx, (m_pdb, n_pdb) in enumerate(mapped_pdb_pairs):
            m_orig = m_bridge.chain_map_to_orig[m_pdb]
            n_orig = n_bridge.chain_map_to_orig[n_pdb]
            mat_path = chains_dir / f"mat_{idx}.txt"
            tm_val, aln_len, core = self.run_monomer_detail(
                exe, get_m_chain_file(m_orig), get_n_chain_file(n_orig), matrix_path=mat_path
            )
            if mat_path.is_file():
                try:
                    t_m, U_m = parse_rotation_matrix(mat_path)
                    chain_transforms[(m_orig, n_orig)] = (
                        correct_matrix_for_shifts(t_m, U_m, s_model, s_native),
                        U_m,
                    )
                except Exception:
                    pass
            chain_infos.append(
                ChainTMInfo(
                    model_chain=m_orig,
                    native_chain=n_orig,
                    tm_score=tm_val,
                    auto_paired=False,
                    aligned_len=aln_len,
                    core_rmsd=core,
                )
            )

        # Chains that USalign left out of the complex alignment
        unmapped_m = [
            m_bridge.chain_map_to_orig[c]
            for c in m_bridge.chain_map_to_orig
            if c not in used_m_pdb
        ]
        unmapped_n = [
            n_bridge.chain_map_to_orig[c]
            for c in n_bridge.chain_map_to_orig
            if c not in used_n_pdb
        ]
        paired: list[tuple[str, str, str]] = []
        if unmapped_m and unmapped_n:
            paired = complete_chain_map(
                model_loaded.analysis_structure,
                native_loaded.analysis_structure,
                unmapped_m,
                unmapped_n,
                (t_c, U_c) if complex_transform is not None else None,
                lambda m, n: self.run_monomer_tm(exe, get_m_chain_file(m), get_n_chain_file(n)),
            )
        for idx, (m_orig, n_orig, how) in enumerate(paired):
            mat_path = chains_dir / f"umat_{idx}.txt"
            tm_v, aln_len, core = self.run_monomer_detail(
                exe, get_m_chain_file(m_orig), get_n_chain_file(n_orig), matrix_path=mat_path
            )
            if mat_path.is_file():
                try:
                    t_u, U_u = parse_rotation_matrix(mat_path)
                    chain_transforms[(m_orig, n_orig)] = (correct_matrix_for_shifts(t_u, U_u, s_model, s_native), U_u)
                except Exception:
                    pass
            chain_infos.append(
                ChainTMInfo(
                    model_chain=m_orig,
                    native_chain=n_orig,
                    tm_score=tm_v,
                    auto_paired=True,
                    completed_by=how,
                    aligned_len=aln_len,
                    core_rmsd=core,
                )
            )
        for how, text in (
            ("position", "by position after its superposition, among chains of matching sequence"),
            ("monomer_tm", "by single-chain TM-score"),
        ):
            names = ", ".join(f"{m}->{n}" for m, n, h in paired if h == how)
            if names:
                warnings.append(f"USalign left chains out of the complex alignment. Eumbra paired {names} {text}. Complex TM is unchanged.")
        left_m = [m for m in unmapped_m if m not in {p[0] for p in paired}]
        left_n = [n for n in unmapped_n if n not in {p[1] for p in paired}]
        if left_m and left_n:
            warnings.append(f"No partner of matching sequence in the TM map: model {', '.join(left_m)}; native {', '.join(left_n)}.")

        if len(unmapped_m) != len(unmapped_n):
            warnings.append(
                f"Chain count mismatch: model has {len(m_orig_chains)} chains, native has {len(n_orig_chains)} chains."
            )

        n_order = {ch: idx for idx, ch in enumerate(n_orig_chains)}
        chain_infos.sort(key=lambda item: n_order.get(item.native_chain, 999))

        return USalignResult(
            complex_tm=complex_tm,
            chain_pairs=chain_infos,
            warnings=warnings,
            complex_transform=complex_transform,
            chain_transforms=chain_transforms,
        )

    def superpose_structures(
        self,
        model_loaded: LoadedStructure,
        native_loaded: LoadedStructure,
        work_dir: Path,
        *,
        mode: str = "complex",
        model_chain: str | None = None,
        native_chain: str | None = None,
        cfg: AppConfig | None = None,
    ) -> dict[str, str]:
        """Return native and USalign-superposed model coordinate text for the 3D viewer."""
        cfg = cfg or load_config()
        exe, _ = self.find_executable(cfg)
        if exe is None:
            raise RuntimeError("Bundled USalign binary not found (expected in bin/).")

        pdb_dir = work_dir / "viewer_sup"
        pdb_dir.mkdir(parents=True, exist_ok=True)
        matrix_path = pdb_dir / "matrix.txt"
        original_model = model_loaded
        model_loaded, s_model = recentered_for_pdb(model_loaded)
        native_loaded_for_pdb, s_native = recentered_for_pdb(native_loaded)

        if mode == "chain":
            m_chains = [ch.name for ch in model_loaded.analysis_structure[0]]
            n_chains = [ch.name for ch in native_loaded.analysis_structure[0]]
            m_ch = model_chain if model_chain in m_chains else m_chains[0]
            n_ch = native_chain if native_chain in n_chains else n_chains[0]
            mp = extract_single_chain_pdb(model_loaded.analysis_structure, m_ch, pdb_dir / f"m_{m_ch}.pdb")
            np_ = extract_single_chain_pdb(native_loaded_for_pdb.analysis_structure, n_ch, pdb_dir / f"n_{n_ch}.pdb")
            tm_val = self.run_monomer_tm(exe, mp, np_, matrix_path=matrix_path)
            used_desc = f"Chain {m_ch} -> {n_ch} (monomer TM={tm_val:.3f})"
        else:
            mb = ensure_pdb(model_loaded, pdb_dir, analysis_only=True, filename_prefix="m")
            nb = ensure_pdb(native_loaded_for_pdb, pdb_dir, analysis_only=True, filename_prefix="n")
            stdout = self._run_usalign(
                [str(exe), str(mb.pdb_path), str(nb.pdb_path), *COMPLEX_ARGS, "-m", str(matrix_path)],
                timeout=240,
            )
            tm_val = _parse_tm_norm_ref(stdout)
            used_desc = f"Complex (TM={tm_val:.3f})"

        t, U = parse_rotation_matrix(matrix_path)
        t = correct_matrix_for_shifts(t, U, s_model, s_native)
        sup_model = apply_transform_to_structure(original_model.gemmi_structure, t, U)

        nat_text, nat_fmt = serialize_for_viewer(native_loaded.gemmi_structure)
        mod_text, mod_fmt = serialize_for_viewer(sup_model)

        return {
            "native_data": nat_text,
            "native_format": nat_fmt,
            "model_data": mod_text,
            "model_format": mod_fmt,
            "mode": mode,
            "alignment_info": used_desc,
        }


# Built-in core engine (bundled with Eumbra; intentionally excluded from Tool Manager plugin registry).
USALIGN_ENGINE = USalignEngine()
