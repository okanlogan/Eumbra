"""MODELLER homology modeling plugin stub (Phase 3)."""

from __future__ import annotations

from .base import Engine, register_engine


class ModellerEngine(Engine):
    id = "modeller"
    display_name = "MODELLER"
    phase = 3
    category = "Homology Modeling"
    description = "Comparative protein structure modeling via spatial restraints."
    executables_win = ("mod10.5.bat", "mod10.4.bat", "modeller.exe")
    executables_posix = ("mod10.5", "mod10.4", "modpy.sh")
    common_dirs_win = (r"C:\Program Files\Modeller*\bin\mod*.bat",)
    common_dirs_posix = ("/usr/lib/modeller*/bin/mod*", "/opt/modeller*/bin/mod*")
    version_args = ()


MODELLER_ENGINE = register_engine(ModellerEngine())
