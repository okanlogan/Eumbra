"""PyMOL optional headless RMSD engine."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ..config import AppConfig, load_config
from .base import Engine, register_engine, subprocess_hidden_kwargs

_RE_PYMOL_RMSD = re.compile(r"CHERRY_PYMOL_RMSD:([0-9]+(?:\.[0-9]+)?)")


class PyMolEngine(Engine):
    id = "pymol"
    display_name = "PyMOL"
    phase = 1
    category = "Visualization & RMSD"
    description = "Optional headless PyMOL ('pymol -ckq') structural alignment and RMSD engine."
    executables_win = ("pymol.exe", "PyMOLWin.exe")
    executables_posix = ("pymol",)
    common_dirs_win = (
        r"C:\ProgramData\PyMOL\PyMOLWin.exe",
        r"C:\Program Files\PyMOL\PyMOLWin.exe",
        r"%LOCALAPPDATA%\Schrodinger\PyMOL2\PyMOLWin.exe",
        r"C:\Users\*\PyMOL\PyMOLWin.exe",
    )
    common_dirs_posix = ("/usr/bin/pymol", "/usr/local/bin/pymol", "/opt/pymol/pymol")
    version_args = ("-c", "-q", "-d", "print('PyMOL')")

    def compute_rmsd(
        self,
        model_pdb: Path,
        native_pdb: Path,
        chain_pairs: list[tuple[str, str]],
        work_dir: Path,
        cfg: AppConfig | None = None,
    ) -> tuple[float, list[float]]:
        """Run headless PyMOL alignment for complex and mapped chains."""
        cfg = cfg or load_config()
        exe, _ = self.find_executable(cfg)
        if exe is None:
            raise RuntimeError("PyMOL executable not configured or detected")

        pml_lines = [
            f'load "{model_pdb.as_posix()}", cherry_model',
            f'load "{native_pdb.as_posix()}", cherry_native',
            "python",
            "from pymol import cmd",
            "res_all = cmd.align('cherry_model and name CA', 'cherry_native and name CA')",
            "print(f'CHERRY_COMPLEX_RMSD:{res_all[0]:.6f}')",
        ]
        for idx, (m_ch, n_ch) in enumerate(chain_pairs):
            pml_lines.append(
                f"res_{idx} = cmd.align('cherry_model and chain {m_ch} and name CA', "
                f"'cherry_native and chain {n_ch} and name CA')"
            )
            pml_lines.append(f"print(f'CHERRY_CHAIN_RMSD_{idx}:{{res_{idx}[0]:.6f}}')")
        pml_lines.append("python end")
        pml_lines.append("quit")

        script_path = work_dir / "pymol_rmsd.pml"
        script_path.write_text("\n".join(pml_lines) + "\n", encoding="utf-8")

        proc = subprocess.run(
            [str(exe), "-ckq", str(script_path)],
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        m_complex = re.search(r"CHERRY_COMPLEX_RMSD:([0-9]+(?:\.[0-9]+)?)", out)
        if not m_complex:
            raise RuntimeError(f"PyMOL RMSD failed (code {proc.returncode}): {out[:400]}")

        complex_rmsd = float(m_complex.group(1))
        chain_rmsds: list[float] = []
        for idx in range(len(chain_pairs)):
            mc = re.search(rf"CHERRY_CHAIN_RMSD_{idx}:([0-9]+(?:\.[0-9]+)?)", out)
            if not mc:
                raise RuntimeError(f"PyMOL missing chain {idx} RMSD")
            chain_rmsds.append(float(mc.group(1)))
        return complex_rmsd, chain_rmsds


PYMOL_ENGINE = register_engine(PyMolEngine())
