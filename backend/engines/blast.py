"""BLAST+ sequence similarity plugin stub (Phase 2)."""

from __future__ import annotations

from .base import Engine, register_engine


class BlastEngine(Engine):
    id = "blast"
    display_name = "BLAST+"
    phase = 2
    category = "Sequence Search"
    description = "NCBI BLAST+ (blastp / psiblast) for homolog detection and template search."
    executables_win = ("blastp.exe",)
    executables_posix = ("blastp",)
    common_dirs_win = (
        r"C:\Program Files\NCBI\blast-*\bin\blastp.exe",
        r"C:\NCBI\blast-*\bin\blastp.exe",
    )
    common_dirs_posix = ("/usr/bin/blastp", "/usr/local/bin/blastp")
    version_args = ("-version",)


BLAST_ENGINE = register_engine(BlastEngine())
