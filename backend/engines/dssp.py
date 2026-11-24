"""mkdssp secondary structure assignment plugin stub (Phase 2)."""

from __future__ import annotations

from .base import Engine, register_engine


class DsspEngine(Engine):
    id = "dssp"
    display_name = "mkdssp"
    phase = 2
    category = "Secondary Structure"
    description = "DSSP / mkdssp secondary structure and hydrogen-bond assignment."
    executables_win = ("mkdssp.exe", "dssp.exe")
    executables_posix = ("mkdssp", "dssp")
    common_dirs_win = (r"C:\Program Files\DSSP\mkdssp.exe",)
    common_dirs_posix = ("/usr/bin/mkdssp", "/usr/local/bin/mkdssp")
    version_args = ("--version",)


DSSP_ENGINE = register_engine(DsspEngine())
