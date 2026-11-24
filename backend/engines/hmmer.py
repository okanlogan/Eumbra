"""HMMER profile HMM search plugin stub (Phase 2)."""

from __future__ import annotations

from .base import Engine, register_engine


class HmmerEngine(Engine):
    id = "hmmer"
    display_name = "HMMER"
    phase = 2
    category = "Domain / Profile"
    description = "HMMER (hmmscan / hmmsearch) for sensitive profile HMM domain annotation."
    executables_win = ("hmmscan.exe", "hmmsearch.exe")
    executables_posix = ("hmmscan", "hmmsearch")
    common_dirs_win = (r"C:\Program Files\HMMER\hmmscan.exe",)
    common_dirs_posix = ("/usr/bin/hmmscan", "/usr/local/bin/hmmscan")
    version_args = ("-h",)


HMMER_ENGINE = register_engine(HmmerEngine())
