"""Cross-platform desktop helpers for the Eumbra launcher (icons, Windows shell integration).

Every Windows-only API (``ctypes.windll``) is reached only behind an explicit
``platform == "win32"`` check, so this module imports and runs cleanly on
macOS and Linux. Functions take an optional ``platform`` argument (defaulting to
``sys.platform`` at call time) so the guards can be unit-tested on any host.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path

from .config import get_frontend_dist_dir, get_resource_root, is_frozen

APP_USER_MODEL_ID = "org.eumbra.desktop"

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010

# Keep loaded HICONs alive for the process lifetime (Windows does not copy them).
_WIN32_ICON_HANDLES: list[int] = []


def external_environment(env: Mapping[str, str]) -> dict[str, str]:
    """`env` of the packaged application as a program outside of the package must get it.

    PyInstaller points these variables at the package: its start program the first (and keeps the user's value under
    `_ORIG`), its PyQt6 hook the others (packaging/rthook_environment.py keeps those). An external program would load
    the libraries and Qt plugins of the package instead of its own.
    """
    clean = {name: value for name, value in env.items() if not name.startswith("_PYI_")}
    bundle = str(get_resource_root())
    for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
        original = clean.pop(f"{name}_ORIG", None)
        if original is not None:
            clean[name] = original
        elif clean.get(name, "").startswith(bundle):
            del clean[name]
    return clean


SCRIPT_PROGRAM = "EumbraScript"  # packaging/eumbra.spec builds it for Windows and macOS


def script_program() -> Path:
    """The program of the packaged application that runs a user's Python script in a process of its own.

    Linux: Eumbra itself. Windows: a console program, because programs that the script starts share its hidden console;
    without one, Windows opens a window for each. macOS: a second start of the application's main program would take part
    in the "open document" events of Finder and could show another icon in the Dock.
    """
    this = Path(sys.executable)
    if sys.platform.startswith("linux"):
        return this
    return this.with_name(SCRIPT_PROGRAM + (".exe" if sys.platform == "win32" else ""))


_JOB_KILL_ON_CLOSE = 0x2000
_JOB_SILENT_BREAKAWAY = 0x1000  # programs that a script leaves running are not part of the job and go on
_script_job: int | None = None
_script_job_lock = threading.Lock()


def end_with_eumbra(process: subprocess.Popen) -> None:
    """Windows: end `process` when this process ends, even if it is killed. Other systems: script_worker does that."""
    global _script_job
    if sys.platform != "win32":
        return
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # own signatures, not those of ctypes.windll
    with _script_job_lock:
        if _script_job is None:
            kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            kernel.CreateJobObjectW.restype = wintypes.HANDLE
            kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            job = kernel.CreateJobObjectW(None, None)
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 144 bytes in a 64-bit process; LimitFlags follows two 8-byte times.
            limits = (ctypes.c_uint32 * 36)()
            limits[4] = _JOB_KILL_ON_CLOSE | _JOB_SILENT_BREAKAWAY
            if not job or not kernel.SetInformationJobObject(job, 9, limits, ctypes.sizeof(limits)):
                return  # the script still runs
            _script_job = job  # Windows closes it with this process
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject(_script_job, int(process._handle))  # type: ignore[attr-defined]


def leave_package_dll_folder() -> None:
    """Windows: stop programs that this process starts from looking for their libraries in the package.

    PyInstaller sets the folder with SetDllDirectory, which started programs inherit. This process keeps it another way.
    """
    if sys.platform == "win32" and is_frozen():
        os.add_dll_directory(str(get_resource_root()))
        ctypes.WinDLL("kernel32").SetDllDirectoryW(None)


def _platform(platform: str | None) -> str:
    return sys.platform if platform is None else platform


def assets_dir(root: Path | None = None) -> Path:
    """Return the packaging/assets directory (dev checkout or frozen ``sys._MEIPASS``)."""
    return (root if root is not None else get_resource_root()) / "packaging" / "assets"


def icon_paths(root: Path | None = None) -> dict[str, Path]:
    """Return every platform icon path, whether or not it exists."""
    d = assets_dir(root)
    return {
        "ico": d / "eumbra.ico",
        "icns": d / "eumbra.icns",
        "png": d / "eumbra_icon.png",
    }


def platform_icon_key(platform: str | None = None) -> str:
    """Return the native icon format for the platform: win32→ico, darwin→icns, else png."""
    plat = _platform(platform)
    if plat == "win32":
        return "ico"
    if plat == "darwin":
        return "icns"
    return "png"


def platform_icon_path(platform: str | None = None, root: Path | None = None) -> Path:
    """Return the expected native icon path for the platform (may not exist)."""
    return icon_paths(root)[platform_icon_key(platform)]


def runtime_window_icon(platform: str | None = None, root: Path | None = None) -> Path | None:
    """Return the icon to hand to ``webview.start(icon=...)``.

    Windows uses ``.ico``. On macOS and Linux the pywebview backends (Cocoa / Qt / GTK)
    load raster images, so the PNG is used for the window icon; ``.icns`` is only used by
    the PyInstaller ``.app`` bundle.
    """
    icons = icon_paths(root)
    candidate = icons["ico"] if _platform(platform) == "win32" else icons["png"]
    return candidate if candidate.is_file() else None


def usalign_binary_name(platform: str | None = None) -> str:
    """Return the file name of the USalign binary that ships in ``bin/``."""
    return "USalign.exe" if _platform(platform) == "win32" else "USalign"


def missing_bundle_assets(platform: str | None = None, root: Path | None = None) -> list[str]:
    """Return human-readable names of required runtime assets that are missing."""
    res_root = root if root is not None else get_resource_root()
    dist = (res_root / "frontend" / "dist") if root is not None else get_frontend_dist_dir()
    required = {
        "frontend/dist/index.html": dist / "index.html",
        "packaging/assets/eumbra_icon.png": icon_paths(res_root)["png"],
    }
    native = platform_icon_path(platform, res_root)
    required[f"packaging/assets/{native.name}"] = native
    missing = [name for name, p in required.items() if not p.is_file()]
    assets = dist / "assets"
    if (dist / "index.html").is_file() and not (assets.is_dir() and any(assets.iterdir())):
        missing.append("frontend/dist/assets/*")
    if (res_root / "Bio").is_dir():
        blosum62 = res_root / "Bio" / "Align" / "substitution_matrices" / "data" / "BLOSUM62"
        if not blosum62.is_file():
            missing.append("Bio/Align/substitution_matrices/data/BLOSUM62")
    if (res_root / "backend").is_dir():
        top8000 = res_root / "backend" / "data" / "top8000"
        for rama_file in (
            "rama8000-general-noGPIVpreP.data",
            "rama8000-gly-sym.data",
            "rama8000-transpro.data",
            "rama8000-cispro.data",
            "rama8000-prepro-noGP.data",
            "rama8000-ileval-nopreP.data",
            "PROVENANCE.json",
            "LICENSE.md",
        ):
            if not (top8000 / rama_file).is_file():
                missing.append(f"backend/data/top8000/{rama_file}")
    if root is None and is_frozen() and not script_program().is_file():
        missing.append(script_program().name)
    # Source checkouts may use USalign from PATH; a packaged app must bring its own.
    usalign = usalign_binary_name(platform)
    if root is None and is_frozen() and not (res_root / "bin" / usalign).is_file():
        missing.append(f"bin/{usalign}")
    return missing


def set_windows_app_user_model_id(platform: str | None = None) -> bool:
    """Set the explicit AppUserModelID so the taskbar groups/brands Eumbra, not python.exe.

    No-op (returns False) on non-Windows platforms. Never raises.
    """
    if _platform(platform) != "win32":
        return False
    try:
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
        return int(windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)) == 0
    except Exception:
        return False


def _find_own_window(user32, title: str) -> int:
    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        return 0
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(hwnd) if pid.value == os.getpid() else 0


def _post_window_icon(title: str, ico_path: Path, timeout: float) -> None:
    """Background worker: locate our top-level window by title and *post* WM_SETICON.

    PostMessageW only enqueues the message and returns immediately, so this never blocks
    on (or deadlocks with) the WinForms UI thread, unlike SendMessageW or touching
    ``Form.Icon`` from a non-UI thread.
    """
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(ctypes.c_ulong)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int

        deadline = time.monotonic() + timeout
        hwnd = 0
        while time.monotonic() < deadline:
            hwnd = _find_own_window(user32, title)
            if hwnd:
                break
            time.sleep(0.2)
        if not hwnd:
            return

        sizes = (
            (_ICON_SMALL, user32.GetSystemMetrics(49) or 16, user32.GetSystemMetrics(50) or 16),
            (_ICON_BIG, user32.GetSystemMetrics(11) or 32, user32.GetSystemMetrics(12) or 32),
        )
        for which, cx, cy in sizes:
            h_icon = user32.LoadImageW(None, str(ico_path), _IMAGE_ICON, cx, cy, _LR_LOADFROMFILE)
            if h_icon:
                _WIN32_ICON_HANDLES.append(int(h_icon))
                user32.PostMessageW(hwnd, _WM_SETICON, which, h_icon)
    except Exception:
        pass


def apply_windows_icon_async(
    title: str,
    ico_path: Path | None,
    platform: str | None = None,
    timeout: float = 15.0,
) -> threading.Thread | None:
    """Fallback for pywebview builds whose ``start()`` lacks ``icon=``: set the window icon
    from a short-lived daemon thread using non-blocking ``PostMessageW``.

    Returns the started thread, or None when not applicable (non-Windows / no icon).
    """
    if _platform(platform) != "win32" or ico_path is None or not ico_path.is_file():
        return None
    t = threading.Thread(
        target=_post_window_icon,
        args=(title, ico_path, timeout),
        daemon=True,
        name="eumbra-win-icon",
    )
    t.start()
    return t


_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_ASYNCWINDOWPOS = 0x4000


def set_window_topmost(hwnd: int, enabled: bool, platform: str | None = None) -> bool:
    """Pin / unpin a top-level window in the Win32 z-order (``HWND_TOPMOST`` / ``HWND_NOTOPMOST``).

    Belt-and-braces companion to WinForms ``Form.TopMost``: it re-asserts the topmost band without
    moving, resizing or activating the window. ``SWP_ASYNCWINDOWPOS`` makes the call post (never
    block) when it is issued from a thread other than the window's owner. Returns False off Windows
    or on any failure; never raises.
    """
    if _platform(platform) != "win32" or not hwnd:
        return False
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        insert_after = wintypes.HWND(_HWND_TOPMOST if enabled else _HWND_NOTOPMOST)
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_ASYNCWINDOWPOS
        return bool(user32.SetWindowPos(wintypes.HWND(int(hwnd)), insert_after, 0, 0, 0, 0, flags))
    except Exception:
        return False
