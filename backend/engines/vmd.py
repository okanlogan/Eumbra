"""VMD optional headless SASA engine (plus Phase 2/3 MD scaffolding)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ..config import AppConfig, get_scripts_dir, load_config
from .base import Engine, register_engine, subprocess_hidden_kwargs


class VmdEngine(Engine):
    id = "vmd"
    display_name = "VMD"
    phase = 1
    category = "MD & SASA"
    description = "Optional headless VMD ('vmd -dispdev text') SASA calculation; Phase 2/3 MD trajectory tools."
    executables_win = ("vmd.exe",)
    executables_posix = ("vmd",)
    common_dirs_win = (
        r"C:\Program Files\University of Illinois\VMD\vmd.exe",
        r"C:\Program Files (x86)\University of Illinois\VMD\vmd.exe",
        r"C:\VMD\vmd.exe",
    )
    common_dirs_posix = ("/usr/local/bin/vmd", "/usr/bin/vmd", "/usr/local/lib/vmd/vmd_LINUXAMD64")
    version_args = ()

    def compute_sasa(
        self,
        pdb_path: Path,
        cfg: AppConfig | None = None,
    ) -> tuple[float, dict[str, float]]:
        """Run headless VMD sasa.tcl on a clean PDB file."""
        cfg = cfg or load_config()
        exe, _ = self.find_executable(cfg)
        if exe is None:
            raise RuntimeError("VMD executable not configured or detected")

        tcl_path = get_scripts_dir() / "sasa.tcl"
        if not tcl_path.exists():
            raise RuntimeError(f"Missing VMD TCL script: {tcl_path}")

        proc = subprocess.run(
            [str(exe), "-dispdev", "text", "-eofexit", "-e", str(tcl_path), "-args", str(pdb_path)],
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        m_complex = re.search(r"CHERRY_COMPLEX_SASA:([0-9]+(?:\.[0-9]+)?)", out)
        if not m_complex:
            raise RuntimeError(f"VMD SASA failed (code {proc.returncode}): {out[:400]}")
        complex_sasa = float(m_complex.group(1))
        per_chain: dict[str, float] = {}
        for m in re.finditer(r"CHERRY_CHAIN_SASA:([^:\s]+):([0-9]+(?:\.[0-9]+)?)", out):
            per_chain[m.group(1)] = float(m.group(2))
        return complex_sasa, per_chain


VMD_ENGINE = register_engine(VmdEngine())
