"""Configuration and path management for Eumbra."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

APP_VERSION = "0.3.2"

TOOL_IDS = (
    "usalign",
    "pymol",
    "vmd",
    "blast",
    "muscle",
    "clustal",
    "hmmer",
    "dssp",
    "modeller",
)

_CONFIG_LOCK = threading.RLock()


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def get_resource_root() -> Path:
    """Return directory containing bundled read-only resources."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """Return directory for writable user data (config.json, bin/, jobs/)."""
    env_dir = (os.environ.get("EUMBRA_DATA_DIR") or os.environ.get("CHERRY_DATA_DIR") or "").strip()
    if env_dir:
        d = Path(env_dir)
        d.mkdir(parents=True, exist_ok=True)
        return d
    if is_frozen():
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA")
            base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            xdg = os.environ.get("XDG_DATA_HOME")
            base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
        data_dir = base / "Eumbra"
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            return data_dir
        except OSError:
            fallback = Path(tempfile.gettempdir()) / "Eumbra"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback
    return Path(__file__).resolve().parent.parent


def get_bin_dir() -> Path:
    """Return writable bin directory for downloaded/compiled tools."""
    d = get_data_dir() / "bin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_bundled_bin_dir() -> Path:
    """Return read-only bundled bin directory (same as get_bin_dir in dev)."""
    return get_resource_root() / "bin"


def get_jobs_dir() -> Path:
    """Return directory for temporary job workspaces."""
    d = get_data_dir() / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_config_path() -> Path:
    """Return path to config.json."""
    return get_data_dir() / "config.json"


def get_sample_zip_path() -> Path:
    """Return path to bundled sample dataset Part III.zip."""
    return get_resource_root() / "sample_data" / "Part III.zip"


def get_frontend_dist_dir() -> Path:
    """Return path to built React frontend dist directory."""
    return get_resource_root() / "frontend" / "dist"


def get_scripts_dir() -> Path:
    """Return path to bundled engine helper scripts (TCL, PyMOL)."""
    return get_resource_root() / "backend" / "engines" / "scripts"


def get_docs_dir() -> Path:
    """Return path to bundled documentation directory."""
    return get_resource_root() / "docs"


@dataclass
class AppConfig:
    """Persistent application configuration stored in config.json."""

    tool_paths: dict[str, str] = field(
        default_factory=lambda: {tool_id: "" for tool_id in TOOL_IDS}
    )
    use_pymol_rmsd: bool = False
    use_vmd_sasa: bool = False
    worker_count: int = 0  # 0 means auto: max(1, cpu_count - 1)
    recent_sessions: list[str] = field(default_factory=list)

    def resolved_worker_count(self) -> int:
        if self.worker_count and self.worker_count > 0:
            return min(self.worker_count, 32)
        return max(1, (os.cpu_count() or 4) - 1)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_config() -> AppConfig:
    """Load config.json safely, returning defaults if missing or invalid."""
    with _CONFIG_LOCK:
        path = get_config_path()
        default_paths = {tool_id: "" for tool_id in TOOL_IDS}
        if not path.exists():
            return AppConfig(tool_paths=default_paths)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return AppConfig(tool_paths=default_paths)

        merged_paths = dict(default_paths)
        raw_paths = raw.get("tool_paths")
        if isinstance(raw_paths, dict):
            for k, v in raw_paths.items():
                if k in merged_paths and isinstance(v, str):
                    merged_paths[k] = v

        raw_recent = raw.get("recent_sessions")
        recent_list: list[str] = []
        if isinstance(raw_recent, list):
            for entry in raw_recent:
                if isinstance(entry, str) and entry.strip():
                    recent_list.append(entry.strip())
                    if len(recent_list) >= 5:
                        break

        return AppConfig(
            tool_paths=merged_paths,
            use_pymol_rmsd=bool(raw.get("use_pymol_rmsd", False)),
            use_vmd_sasa=bool(raw.get("use_vmd_sasa", False)),
            worker_count=int(raw.get("worker_count", 0) or 0),
            recent_sessions=recent_list,
        )


def save_config(cfg: AppConfig) -> AppConfig:
    """Persist AppConfig atomically to config.json."""
    with _CONFIG_LOCK:
        path = get_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(cfg.to_dict(), indent=2, sort_keys=False) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(path)
        return cfg


def update_config(
    *,
    tool_paths: dict[str, str] | None = None,
    use_pymol_rmsd: bool | None = None,
    use_vmd_sasa: bool | None = None,
    worker_count: int | None = None,
) -> AppConfig:
    """Update specific configuration fields and save."""
    with _CONFIG_LOCK:
        cfg = load_config()
        if tool_paths is not None:
            for k, v in tool_paths.items():
                if k in cfg.tool_paths:
                    cfg.tool_paths[k] = (v or "").strip()
        if use_pymol_rmsd is not None:
            cfg.use_pymol_rmsd = bool(use_pymol_rmsd)
        if use_vmd_sasa is not None:
            cfg.use_vmd_sasa = bool(use_vmd_sasa)
        if worker_count is not None:
            cfg.worker_count = max(0, int(worker_count))
        return save_config(cfg)


def get_recent_sessions() -> list[dict[str, Any]]:
    """Return up to 5 recent .eumbra session entries with existence metadata."""
    with _CONFIG_LOCK:
        cfg = load_config()
        out: list[dict[str, Any]] = []
        for raw_p in cfg.recent_sessions[:5]:
            p = Path(raw_p)
            out.append({"path": str(p), "name": p.name, "exists": p.is_file()})
        return out


def record_recent_session(session_path: Path | str) -> list[dict[str, Any]]:
    """Prepend a session file path to recent_sessions (max 5) and persist config.json."""
    resolved = str(Path(session_path).expanduser().resolve())
    norm_target = os.path.normcase(resolved)
    with _CONFIG_LOCK:
        cfg = load_config()
        deduped = [resolved]
        for item in cfg.recent_sessions:
            if os.path.normcase(str(Path(item))) != norm_target:
                deduped.append(item)
            if len(deduped) >= 5:
                break
        cfg.recent_sessions = deduped
        save_config(cfg)
        return get_recent_sessions()
