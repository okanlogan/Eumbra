"""Optional external VMD, used only to run user TCL scripts (source / vmd_run). Core metrics never use it."""

from __future__ import annotations

from .base import Engine, register_engine


class VmdEngine(Engine):
    id = "vmd"
    display_name = "VMD"
    phase = 1
    category = "Scripting (optional)"
    description = "Optional: run your own VMD TCL scripts (source / vmd_run). Not needed for SASA, which uses Eumbra's built-in Shrake-Rupley engine."
    executables_win = ("vmd.exe",)
    executables_posix = ("vmd",)
    common_dirs_win = (
        r"C:\Program Files\University of Illinois\VMD\vmd.exe",
        r"C:\Program Files (x86)\University of Illinois\VMD\vmd.exe",
        r"C:\VMD\vmd.exe",
    )
    common_dirs_posix = ("/usr/local/bin/vmd", "/usr/bin/vmd", "/usr/local/lib/vmd/vmd_LINUXAMD64")
    version_args = ()


VMD_ENGINE = register_engine(VmdEngine())
