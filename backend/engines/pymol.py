"""Optional external PyMOL, used only to run user .pml/.py scripts (pymol_run). Core metrics never use it."""

from __future__ import annotations

from .base import Engine, register_engine

class PyMolEngine(Engine):
    id = "pymol"
    display_name = "PyMOL"
    phase = 1
    category = "Scripting (optional)"
    description = "Optional: run your own PyMOL scripts (pymol_run). Not needed for RMSD, which uses Eumbra's built-in float64 Kabsch engine."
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


PYMOL_ENGINE = register_engine(PyMolEngine())
