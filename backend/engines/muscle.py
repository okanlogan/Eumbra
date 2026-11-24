"""MUSCLE multiple sequence alignment plugin stub (Phase 2)."""

from __future__ import annotations

from .base import Engine, register_engine


class MuscleEngine(Engine):
    id = "muscle"
    display_name = "MUSCLE"
    phase = 2
    category = "Multiple Sequence Alignment"
    description = "MUSCLE v3/v5 high-accuracy multiple sequence alignment engine."
    executables_win = ("muscle.exe", "muscle5.exe")
    executables_posix = ("muscle", "muscle5")
    common_dirs_win = (r"C:\Program Files\MUSCLE\muscle.exe",)
    common_dirs_posix = ("/usr/bin/muscle", "/usr/local/bin/muscle")
    version_args = ("-version",)


MUSCLE_ENGINE = register_engine(MuscleEngine())
