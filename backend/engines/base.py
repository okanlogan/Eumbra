"""Base engine plugin interface and auto-detection registry."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
from abc import ABC
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from ..config import AppConfig, get_bin_dir, get_bundled_bin_dir, get_resource_root, is_frozen, load_config


def subprocess_hidden_kwargs(
    env: dict[str, str] | None = None, *, exe: str | Path | None = None
) -> dict[str, Any]:
    """Return the platform-specific subprocess kwargs for running an external program.

    Windows: suppress the console window. Frozen Linux: PyInstaller's bootloader points
    LD_LIBRARY_PATH at the bundle, which can make external tools load the wrong libraries, so
    the user's original value is restored. Pass ``exe`` for programs that may ship inside the
    bundle: those keep the bundled library path.
    """
    kwargs: dict[str, Any] = {} if env is None else {"env": env}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    elif is_frozen() and not (exe is not None and Path(exe).is_relative_to(get_resource_root())):
        clean = dict(os.environ if env is None else env)
        original = clean.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is not None:
            clean["LD_LIBRARY_PATH"] = original
        elif sys.platform != "darwin":  # the macOS bootloader leaves the variable alone
            clean.pop("LD_LIBRARY_PATH", None)
        kwargs["env"] = clean
    return kwargs


@dataclass
class ToolStatus:
    """Detected installation state of an external bioinformatics tool."""

    id: str
    display_name: str
    phase: int
    category: str
    description: str
    found: bool
    path: str = ""
    version: str = ""
    source: str = ""  # "config" | "bin" | "path" | "system" | ""
    installable: bool = False
    coming_soon: bool = False
    status_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Engine(ABC):
    """Base class for modular structural bioinformatics tool plugins."""

    id: str = ""
    display_name: str = ""
    phase: int = 1
    category: str = ""
    description: str = ""
    executables_win: tuple[str, ...] = ()
    executables_posix: tuple[str, ...] = ()
    common_dirs_win: tuple[str, ...] = ()
    common_dirs_posix: tuple[str, ...] = ()
    version_args: tuple[str, ...] = ("--version",)
    installable: bool = False

    @property
    def coming_soon(self) -> bool:
        return self.phase > 1

    def _candidate_names(self) -> tuple[str, ...]:
        return self.executables_win if sys.platform == "win32" else self.executables_posix

    def _common_dirs(self) -> tuple[str, ...]:
        return self.common_dirs_win if sys.platform == "win32" else self.common_dirs_posix

    def find_executable(self, cfg: AppConfig | None = None) -> tuple[Path | None, str]:
        """Locate the tool binary: config -> bin/ -> bundled bin/ -> PATH -> common dirs."""
        cfg = cfg or load_config()
        custom = cfg.tool_paths.get(self.id, "").strip()
        if custom:
            cp = Path(custom)
            if cp.is_file():
                return cp, "config"
            if cp.is_dir():
                for name in self._candidate_names():
                    cand = cp / name
                    if cand.is_file():
                        return cand, "config"

        for bin_dir in (get_bin_dir(), get_bundled_bin_dir()):
            if bin_dir.exists():
                for name in self._candidate_names():
                    cand = bin_dir / name
                    if cand.is_file():
                        return cand, "bin"

        for name in self._candidate_names():
            found = shutil.which(name)
            if found:
                return Path(found), "path"

        for pattern in self._common_dirs():
            expanded = os.path.expandvars(os.path.expanduser(pattern))
            matches = glob.glob(expanded)
            for match in matches:
                mp = Path(match)
                if mp.is_file():
                    return mp, "system"
                if mp.is_dir():
                    for name in self._candidate_names():
                        cand = mp / name
                        if cand.is_file():
                            return cand, "system"

        return None, ""

    def probe_version(self, exe_path: Path) -> str:
        """Query tool version string safely without crashing."""
        if not self.version_args:
            return "installed"
        try:
            proc = subprocess.run(
                [str(exe_path), *self.version_args],
                capture_output=True,
                text=True,
                timeout=6,
                **subprocess_hidden_kwargs(exe=exe_path),
            )
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            for line in combined.splitlines():
                clean = line.strip()
                if clean:
                    return clean[:120]
        except Exception:
            pass
        return "detected"

    def detect(self, cfg: AppConfig | None = None) -> ToolStatus:
        """Detect tool availability, path, and version."""
        cfg = cfg or load_config()
        custom_val = cfg.tool_paths.get(self.id, "").strip()
        exe, source = self.find_executable(cfg)
        if exe is not None:
            ver = self.probe_version(exe)
            note = ""
            if custom_val and source != "config":
                note = f"Configured path not found ({custom_val}); using {source} binary."
            return ToolStatus(
                id=self.id,
                display_name=self.display_name,
                phase=self.phase,
                category=self.category,
                description=self.description,
                found=True,
                path=str(exe),
                version=ver,
                source=source,
                installable=self.installable,
                coming_soon=self.coming_soon,
                status_note=note,
            )

        note = f"Configured path not found: {custom_val}" if custom_val else "Not detected on system."
        return ToolStatus(
            id=self.id,
            display_name=self.display_name,
            phase=self.phase,
            category=self.category,
            description=self.description,
            found=False,
            path=custom_val,
            version="",
            source="",
            installable=self.installable,
            coming_soon=self.coming_soon,
            status_note=note,
        )

    def install(self, progress_cb: Callable[[str], None] | None = None) -> ToolStatus:
        """Install or build this tool into bin/ if supported."""
        raise NotImplementedError(f"Auto-install is not implemented for {self.display_name}")


ENGINE_REGISTRY: dict[str, Engine] = {}


def register_engine(engine: Engine) -> Engine:
    """Register an engine singleton in the global registry."""
    ENGINE_REGISTRY[engine.id] = engine
    return engine


def get_engine(engine_id: str) -> Engine:
    """Retrieve a registered engine by ID."""
    if engine_id not in ENGINE_REGISTRY:
        raise KeyError(f"Unknown engine: {engine_id}")
    return ENGINE_REGISTRY[engine_id]


def list_engines() -> list[Engine]:
    """Return all registered engines in canonical registration order."""
    return list(ENGINE_REGISTRY.values())
