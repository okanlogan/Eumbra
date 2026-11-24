"""Clustal Omega / ClustalW alignment plugin stub (Phase 2)."""

from __future__ import annotations

from .base import Engine, register_engine


class ClustalEngine(Engine):
    id = "clustal"
    display_name = "Clustal Omega / W"
    phase = 2
    category = "Multiple Sequence Alignment"
    description = "Clustal Omega and ClustalW multiple sequence alignment tools."
    executables_win = ("clustalo.exe", "clustalw2.exe")
    executables_posix = ("clustalo", "clustalw2", "clustalw")
    common_dirs_win = (r"C:\Program Files\Clustal*\clustal*.exe",)
    common_dirs_posix = ("/usr/bin/clustalo", "/usr/local/bin/clustalo", "/usr/bin/clustalw")
    version_args = ("--version",)


CLUSTAL_ENGINE = register_engine(ClustalEngine())
