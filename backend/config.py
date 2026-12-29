"""Configuration and path management for Eumbra."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, ClassVar

APP_VERSION = "0.3.6"

TOOL_IDS = (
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


def _frozen_data_base() -> Path:
    """Per-user, machine-local base for frozen-build data (never the install directory)."""
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        return Path(local) if local else (Path.home() / "AppData" / "Local")
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    # XDG Base Directory spec: relative values are invalid and must be ignored.
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    return Path(xdg) if xdg and os.path.isabs(xdg) else (Path.home() / ".local" / "share")


def _frozen_data_dir_name() -> str:
    """Folder name under the data base: lowercase `eumbra` on Linux (XDG convention), `Eumbra` elsewhere."""
    return "eumbra" if sys.platform.startswith("linux") else "Eumbra"


def _legacy_data_dirs() -> list[Path]:
    """Data folders used by earlier releases, oldest layout first."""
    if sys.platform == "win32":
        roaming = os.environ.get("APPDATA")
        return [Path(roaming) / "Eumbra"] if roaming else []
    if sys.platform.startswith("linux"):
        return [_frozen_data_base() / "Eumbra"]
    return []


def _is_other_folder(legacy: Path, data_dir: Path) -> bool:
    """Whether `legacy` exists and is not `data_dir` itself.

    Case-insensitive filesystems (default macOS/Windows) see `Eumbra` == `eumbra`: the settings are in place.
    """
    try:
        return legacy.is_dir() and legacy.resolve() != data_dir.resolve() and not legacy.samefile(data_dir)
    except OSError:
        return False


def _copy_if_absent(source: Path, target: Path) -> None:
    """Copy a file so that `target` is either complete or absent, and never replaces one that is there."""
    tmp = target.with_name(f"{target.name}.{os.getpid()}.migrating")
    try:
        shutil.copy2(source, tmp)
        try:
            os.link(tmp, target)  # fails if another process has saved its settings meanwhile
        except FileExistsError:
            pass
        except OSError:  # a file system without hard links
            if not target.exists():
                os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _migrate_legacy_data(data_dir: Path) -> bool:
    """One-time copy of config.json / bin/ from a pre-0.3.3 data folder.

    Windows used `%APPDATA%\\Eumbra` (Roaming) and Linux `~/.local/share/Eumbra` (capitalised).
    The old folder is left untouched; nothing is copied once the new config.json exists.
    Returns False if the old settings could not be copied, so that the next call tries again.
    """
    if (data_dir / "config.json").exists():
        return True
    for legacy in _legacy_data_dirs():
        if not _is_other_folder(legacy, data_dir):
            continue
        try:
            if (legacy / "bin").is_dir() and not (data_dir / "bin").exists():
                shutil.copytree(legacy / "bin", data_dir / "bin", symlinks=True)
        except OSError:
            pass  # tools can be installed again
        # Last, because its presence says that the migration is done.
        try:
            if (legacy / "config.json").is_file():
                _copy_if_absent(legacy / "config.json", data_dir / "config.json")
        except OSError:
            return False
        break
    return True


_DATA_DIR_CACHE: dict[str, Path] = {}


def get_data_dir() -> Path:
    """Return directory for writable user data (config.json, bin/, jobs/).

    Frozen builds never write next to the executable or inside `_internal` (the install directory
    may be read-only, e.g. `C:\\Program Files\\Eumbra`): Windows uses `%LOCALAPPDATA%\\Eumbra`,
    macOS `~/Library/Application Support/Eumbra`, Linux `$XDG_DATA_HOME/eumbra`
    (default `~/.local/share/eumbra`).
    """
    env_dir = (os.environ.get("EUMBRA_DATA_DIR") or os.environ.get("CHERRY_DATA_DIR") or "").strip()
    if env_dir:
        d = Path(env_dir)
        d.mkdir(parents=True, exist_ok=True)
        return d
    if is_frozen():
        data_dir = _frozen_data_base() / _frozen_data_dir_name()
        key = str(data_dir)
        # One thread migrates; the others wait, so that none sees (or saves over) half of the old settings.
        with _CONFIG_LOCK:
            cached = _DATA_DIR_CACHE.get(key)
            if cached is not None:
                return cached
            try:
                data_dir.mkdir(parents=True, exist_ok=True)
                if _migrate_legacy_data(data_dir):
                    _DATA_DIR_CACHE[key] = data_dir
                return data_dir
            except OSError:
                pass
        fallback = Path(tempfile.gettempdir()) / "Eumbra"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback
    return Path(__file__).resolve().parent.parent


def get_user_documents_dir() -> Path:
    """Writable default working directory for relative user paths in frozen builds."""
    home = Path.home()
    docs = home / "Documents"
    return docs if docs.is_dir() and os.access(docs, os.W_OK) else home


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


def get_top8000_dir() -> Path:
    """Return path to bundled offline Richardson Lab Top8000 Ramachandran tables."""
    return get_resource_root() / "backend" / "data" / "top8000"


def get_docs_dir() -> Path:
    """Return path to bundled documentation directory."""
    return get_resource_root() / "docs"


@dataclass
class AppConfig:
    """Persistent application configuration stored in config.json."""

    tool_paths: dict[str, str] = field(
        default_factory=lambda: {tool_id: "" for tool_id in TOOL_IDS}
    )
    worker_count: int = 0  # 0 means auto: max(1, cpu_count - 1)
    recent_sessions: list[str] = field(default_factory=list)
    console_window: dict[str, Any] = field(default_factory=dict)
    # Pop-out console window opacity on Windows (WinForms Form.Opacity), clamped to 0.3-1.0.
    console_opacity: float = 0.84
    # Not a setting: config.json exists but could not be read, so these are only defaults.
    unreadable: ClassVar[bool] = False

    def resolved_worker_count(self) -> int:
        if self.worker_count and self.worker_count > 0:
            return min(self.worker_count, 32)
        return max(1, (os.cpu_count() or 4) - 1)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _while_in_use(action: Callable[[], Any]) -> Any:
    """Run `action`, again for up to 0.2 s if refused.

    Windows does not open a file that another process is replacing, nor replace one that is being read.
    """
    for _ in range(10):
        try:
            return action()
        except PermissionError:
            time.sleep(0.02)
    return action()


def _settings_file() -> Path:
    """The config.json to read: the current one or, while it could not be copied, that of the earlier release."""
    path = get_config_path()
    if path.exists() or not is_frozen() or path.parent != _frozen_data_base() / _frozen_data_dir_name():
        return path
    for legacy in _legacy_data_dirs():
        if _is_other_folder(legacy, path.parent) and (legacy / "config.json").is_file():
            return legacy / "config.json"
    return path


def load_config() -> AppConfig:
    """Load config.json safely, returning defaults if missing or invalid."""
    with _CONFIG_LOCK:
        path = _settings_file()
        default_paths = {tool_id: "" for tool_id in TOOL_IDS}
        if not path.exists():
            return AppConfig(tool_paths=default_paths)
        try:
            raw = json.loads(_while_in_use(lambda: path.read_text(encoding="utf-8")))
            if not isinstance(raw, dict):
                raise ValueError("config.json is not an object")
        except (OSError, ValueError):
            cfg = AppConfig(tool_paths=default_paths)
            cfg.unreadable = True
            return cfg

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

        raw_console = raw.get("console_window")
        console_prefs: dict[str, Any] = {}
        if isinstance(raw_console, dict):
            for key in ("x", "y", "width", "height"):
                val = raw_console.get(key)
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    console_prefs[key] = int(val)
            if isinstance(raw_console.get("on_top"), bool):
                console_prefs["on_top"] = raw_console["on_top"]

        return AppConfig(
            tool_paths=merged_paths,
            worker_count=int(raw.get("worker_count", 0) or 0),
            recent_sessions=recent_list,
            console_window=console_prefs,
            console_opacity=_clamp_console_opacity(raw.get("console_opacity", DEFAULT_CONSOLE_OPACITY)),
        )


def _set_aside(path: Path) -> None:
    """Keep a config.json that could not be read, under a name that is still free. It also stays where it is."""
    n = 1
    while True:
        backup = path.with_name(f"config.unreadable-{n}.json")
        try:
            os.link(path, backup)
            return
        except FileExistsError:
            n += 1
        except OSError:  # a file system without hard links
            if not backup.exists():
                shutil.copy2(path, backup)
                return
            n += 1


def _remove_abandoned(path: Path) -> None:
    """Delete temporary files that a killed process left an hour ago or earlier."""
    for tmp in path.parent.glob(f"{path.name}.*.tmp"):
        try:
            if time.time() - tmp.stat().st_mtime > 3600:
                tmp.unlink()
        except OSError:
            pass


def save_config(cfg: AppConfig) -> AppConfig:
    """Persist AppConfig atomically to config.json. If this fails, the file there is unchanged."""
    with _CONFIG_LOCK:
        path = get_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        # A name of its own: another Eumbra process may be saving at the same time.
        tmp_path = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp_path.write_text(
                json.dumps(cfg.to_dict(), indent=2, sort_keys=False) + "\n",
                encoding="utf-8",
            )
            if cfg.unreadable and path.exists():
                _set_aside(path)
            _while_in_use(lambda: tmp_path.replace(path))
        finally:
            tmp_path.unlink(missing_ok=True)
        cfg.unreadable = False
        _remove_abandoned(path)
        return cfg


def update_config(
    *,
    tool_paths: dict[str, str] | None = None,
    worker_count: int | None = None,
) -> AppConfig:
    """Update specific configuration fields and save."""
    with _CONFIG_LOCK:
        cfg = load_config()
        if tool_paths is not None:
            for k, v in tool_paths.items():
                if k in cfg.tool_paths:
                    cfg.tool_paths[k] = (v or "").strip()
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


DEFAULT_CONSOLE_OPACITY = 0.84


def _clamp_console_opacity(value: Any) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return DEFAULT_CONSOLE_OPACITY
    if v != v:  # NaN
        return DEFAULT_CONSOLE_OPACITY
    return round(min(1.0, max(0.3, v)), 3)


def get_console_opacity() -> float:
    """Pop-out console opacity from config.json (``console_opacity``, default 0.84)."""
    with _CONFIG_LOCK:
        return load_config().console_opacity


def get_console_window_prefs() -> dict[str, Any]:
    """Return persisted native pop-out console geometry and Always-on-Top state."""
    with _CONFIG_LOCK:
        cfg = load_config()
        return dict(cfg.console_window)


def update_console_window_prefs(
    *,
    x: int | None = None,
    y: int | None = None,
    width: int | None = None,
    height: int | None = None,
    on_top: bool | None = None,
) -> dict[str, Any]:
    """Update and persist native pop-out console window bounds / Always-on-Top preference."""
    with _CONFIG_LOCK:
        cfg = load_config()
        prefs = dict(cfg.console_window)
        if x is not None:
            prefs["x"] = int(x)
        if y is not None:
            prefs["y"] = int(y)
        if width is not None:
            prefs["width"] = int(width)
        if height is not None:
            prefs["height"] = int(height)
        if on_top is not None:
            prefs["on_top"] = bool(on_top)
        cfg.console_window = prefs
        save_config(cfg)
        return dict(prefs)
