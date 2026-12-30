"""Standalone native desktop launcher for Eumbra (pywebview + FastAPI)."""

from __future__ import annotations

import multiprocessing
import sys

if __name__ == "__main__":
    # A user's script needs neither the window nor the server, so this comes before their imports.
    multiprocessing.freeze_support()  # a script's own pool of processes
    from backend.platform_support import SCRIPT_PROGRAM

    if sys.argv[1:2] == ["--script-worker"] and len(sys.argv) == 3:
        from backend.script_worker import main as run_script

        raise SystemExit(run_script(sys.argv[2]))
    if getattr(sys, "frozen", False) and sys.executable.endswith((SCRIPT_PROGRAM, f"{SCRIPT_PROGRAM}.exe")):
        print(f"{SCRIPT_PROGRAM} is a part of Eumbra that runs scripts for it. It cannot be used alone, or as a Python for other scripts.", file=sys.stderr)
        raise SystemExit(2)

import argparse
import importlib.util
import inspect
import io
import json
import math
import os
import re
import socket
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

import httpx
import uvicorn
import webview

from backend.app import create_app
from backend.api.sessions import set_launch_session_path
from backend.config import (
    APP_VERSION,
    get_console_opacity,
    get_console_window_prefs,
    get_data_dir,
    get_resource_root,
    get_user_documents_dir,
    is_frozen,
    update_console_window_prefs,
)
from backend.platform_support import (
    apply_windows_icon_async,
    icon_paths,
    missing_bundle_assets,
    platform_icon_path,
    runtime_window_icon,
    set_window_topmost,
    set_windows_app_user_model_id,
)

MAIN_WINDOW_TITLE = "Eumbra — Fovea 3D Workbench"
PLOTS_WINDOW_TITLE = "Eumbra — Fovea Plots"
CONSOLE_WINDOW_TITLE = "Eumbra — Console"
CONSOLE_DEFAULT_WIDTH = 780
CONSOLE_DEFAULT_HEIGHT = 360
CONSOLE_MIN_WIDTH = 420
CONSOLE_MIN_HEIGHT = 200


def _resolve_runtime_icons() -> Path | None:
    """Return the window icon for this platform, generating icons from eumbra_icon.jpg in dev if needed."""
    res_root = get_resource_root()
    icons = icon_paths(res_root)
    src_jpg = icons["png"].parent / "eumbra_icon.jpg"

    if not is_frozen() and src_jpg.is_file() and any(not p.is_file() for p in icons.values()):
        build_script = res_root / "packaging" / "build.py"
        if build_script.is_file():
            try:
                spec = importlib.util.spec_from_file_location("eumbra_build", build_script)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    mod.ensure_icons(res_root)
            except Exception:
                pass

    return runtime_window_icon(root=res_root)


def _webview_start_supports_icon() -> bool:
    try:
        return "icon" in inspect.signature(webview.start).parameters
    except (TypeError, ValueError):
        return False


def _ensure_std_streams() -> None:
    """Guard against None stdout/stderr in console=False PyInstaller Windows builds."""
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _dialog_enum(name: str, legacy_name: str):
    fd = getattr(webview, "FileDialog", None)
    if fd is not None and hasattr(fd, name):
        return getattr(fd, name)
    return getattr(webview, legacy_name)



# Pop-out console opacity: a fixed 95 % keeps log text crisp over 3D ribbons. The frontend opens
# the console with this value; ``set_console_opacity`` remains for runtime overrides.
POPOUT_CONSOLE_DEFAULT_OPACITY = 0.95
# Earlier shipped defaults (config 0.84, then 0.94) are upgraded to 0.95 when left untouched.
_LEGACY_CONSOLE_OPACITY_DEFAULTS = (0.84, 0.94)


def clamp_console_opacity(value: object) -> float:
    try:
        v = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return POPOUT_CONSOLE_DEFAULT_OPACITY
    if v != v:  # NaN
        return POPOUT_CONSOLE_DEFAULT_OPACITY
    return round(min(1.0, max(0.3, v)), 3)


def default_console_opacity() -> float:
    """config.json ``console_opacity`` when customised, else the readable 0.95 default.

    Untouched legacy defaults (0.84, 0.94) are upgraded to 0.95; any other explicit value is
    respected.
    """
    try:
        cfg = float(get_console_opacity())
    except Exception:
        return POPOUT_CONSOLE_DEFAULT_OPACITY
    if any(abs(cfg - legacy) < 1e-6 for legacy in _LEGACY_CONSOLE_OPACITY_DEFAULTS):
        return POPOUT_CONSOLE_DEFAULT_OPACITY
    return clamp_console_opacity(cfg)


def apply_window_opacity(win: "webview.Window", opacity: float) -> None:
    """Set WinForms ``Form.Opacity`` on the window's UI thread (Windows only; no-op elsewhere).

    A layered top-level window keeps its native frame, title bar and Windows Snap; only the
    whole window becomes slightly see-through. Marshalled with ``BeginInvoke`` so the caller
    (js_api worker thread / event thread) never blocks on the UI thread.
    """
    native = getattr(win, "native", None)
    if sys.platform != "win32" or native is None or not hasattr(native, "BeginInvoke"):
        return
    value = min(1.0, max(0.3, float(opacity)))

    def _apply():
        try:
            native.Opacity = value
        except Exception:
            pass
        return None

    try:
        from System import Func, Type  # pythonnet (WinForms backend)

        native.BeginInvoke(Func[Type](_apply))
    except Exception:
        pass

class DesktopCoordinator:
    """Coordinates the main Workbench window and dedicated child windows (Plots & Console)."""

    def __init__(self, base_url: str, win_ico_path: Path | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.win_ico_path = win_ico_path
        self.main_window: webview.Window | None = None
        self.plots_window: webview.Window | None = None
        self.console_window: webview.Window | None = None
        self._smoke_folder: str | None = None
        self._shutting_down: bool = False
        # Re-entrant: open_console_window() -> _schedule_console_prefs_save() re-acquires it.
        self._lock = threading.RLock()
        # Serializes open_console_window(); never acquired from UI-thread event handlers.
        self._console_open_lock = threading.Lock()
        self._console_bounds: dict[str, int | bool] = {}
        self._console_save_timer: threading.Timer | None = None
        # Runtime opacity override (None = default_console_opacity(), i.e. 0.95).
        self._console_opacity: float | None = None
        # Native forms that already carry the pinned-z-order Deactivate guard.
        self._topmost_guarded: set[int] = set()
        try:
            saved = get_console_window_prefs()
            for key in ("x", "y", "width", "height"):
                val = saved.get(key)
                if isinstance(val, int) and not isinstance(val, bool):
                    self._console_bounds[key] = val
            if isinstance(saved.get("on_top"), bool):
                self._console_bounds["on_top"] = saved["on_top"]
        except Exception:
            pass

    def _flush_console_prefs(self) -> None:
        with self._lock:
            timer = self._console_save_timer
            self._console_save_timer = None
            snap = dict(self._console_bounds)
        if timer is not None:
            timer.cancel()
        if not snap:
            return
        try:
            update_console_window_prefs(
                x=snap["x"] if isinstance(snap.get("x"), int) and not isinstance(snap.get("x"), bool) else None,
                y=snap["y"] if isinstance(snap.get("y"), int) and not isinstance(snap.get("y"), bool) else None,
                width=snap["width"] if isinstance(snap.get("width"), int) and not isinstance(snap.get("width"), bool) else None,
                height=snap["height"] if isinstance(snap.get("height"), int) and not isinstance(snap.get("height"), bool) else None,
                on_top=snap["on_top"] if isinstance(snap.get("on_top"), bool) else None,
            )
        except Exception:
            pass

    def _schedule_console_prefs_save(self) -> None:
        with self._lock:
            if self._console_save_timer is not None:
                self._console_save_timer.cancel()
            t = threading.Timer(0.25, self._flush_console_prefs)
            t.daemon = True
            self._console_save_timer = t
            t.start()

    @staticmethod
    def _sanitize_console_position(
        x: int | None, y: int | None, width: int, height: int
    ) -> tuple[int | None, int | None]:
        if x is None or y is None or x <= -16000 or y <= -16000:
            return None, None
        screens = getattr(webview, "screens", None) or []
        if screens:
            visible_on_any = False
            for scr in screens:
                try:
                    sx, sy = int(scr.x), int(scr.y)
                    sw, sh = int(scr.width), int(scr.height)
                except Exception:
                    continue
                if sw <= 0 or sh <= 0:
                    continue
                ix0 = max(x, sx)
                iy0 = max(y, sy)
                ix1 = min(x + width, sx + sw)
                iy1 = min(y + 48, sy + sh)
                if (ix1 - ix0) >= 64 and (iy1 - iy0) >= 24:
                    visible_on_any = True
                    break
            if not visible_on_any:
                return None, None
        return x, y

    def _on_console_moved(self, x: float, y: float) -> None:
        ix, iy = int(x), int(y)
        if ix <= -16000 or iy <= -16000:
            return
        with self._lock:
            self._console_bounds["x"] = ix
            self._console_bounds["y"] = iy
        self._schedule_console_prefs_save()

    def _on_console_resized(self, width: float, height: float) -> None:
        iw, ih = int(width), int(height)
        if iw < CONSOLE_MIN_WIDTH or ih < CONSOLE_MIN_HEIGHT:
            return
        with self._lock:
            self._console_bounds["width"] = iw
            self._console_bounds["height"] = ih
        self._schedule_console_prefs_save()

    def _notify_main_console_closed(self) -> None:
        with self._lock:
            if self._shutting_down:
                return
            mw = self.main_window
        if mw is None or mw not in webview.windows:
            return

        def _deliver() -> None:
            try:
                mw.evaluate_js(
                    "(() => {"
                    " try { const ch = new BroadcastChannel('eumbra-console-sync'); ch.postMessage({ type: 'console:closed' }); ch.close(); } catch (_) {}"
                    " try { window.dispatchEvent(new CustomEvent('eumbra:console-window-closed')); } catch (_) {}"
                    " })()"
                )
            except Exception:
                pass

        threading.Thread(target=_deliver, daemon=True, name="eumbra-console-closed").start()

    def _on_console_closed(self) -> None:
        with self._lock:
            self.console_window = None
        self._schedule_console_prefs_save()
        self._notify_main_console_closed()

    def open_console_window(self, on_top: bool | None = None, opacity: float | None = None) -> bool:
        if opacity is not None:
            with self._lock:
                self._console_opacity = clamp_console_opacity(opacity)
        # _console_open_lock serializes concurrent opens (e.g. a double-clicked pop-out button) so
        # only one console window is ever created. It is never taken by UI-thread callbacks, so it
        # can safely be held across window API calls; self._lock is only held for state access.
        with self._console_open_lock:
            return self._open_console_window_serialized(on_top)

    def _open_console_window_serialized(self, on_top: bool | None) -> bool:
        console_url = f"{self.base_url}/?popout=console"
        with self._lock:
            override = self._console_opacity
        opacity = override if override is not None else default_console_opacity()
        with self._lock:
            saved_on_top = bool(self._console_bounds.get("on_top", False))
            eff_on_top = saved_on_top if on_top is None else bool(on_top)
            self._console_bounds["on_top"] = eff_on_top
            existing = self.console_window
            if existing is not None and existing not in webview.windows:
                existing = None

            raw_w = self._console_bounds.get("width")
            raw_h = self._console_bounds.get("height")
            raw_x = self._console_bounds.get("x")
            raw_y = self._console_bounds.get("y")

        if existing is not None:
            # Window APIs are called outside self._lock (they may block on the UI thread).
            try:
                if getattr(existing, "minimized", False):
                    existing.restore()
                existing.show()
                self._apply_on_top_async(existing, eff_on_top)
                apply_window_opacity(existing, opacity)
                self._schedule_console_prefs_save()
                return True
            except Exception:
                with self._lock:
                    if self.console_window is existing:
                        self.console_window = None

        width = max(
            CONSOLE_MIN_WIDTH,
            min(3840, int(raw_w) if isinstance(raw_w, int) and not isinstance(raw_w, bool) else CONSOLE_DEFAULT_WIDTH),
        )
        height = max(
            CONSOLE_MIN_HEIGHT,
            min(2160, int(raw_h) if isinstance(raw_h, int) and not isinstance(raw_h, bool) else CONSOLE_DEFAULT_HEIGHT),
        )
        pos_x, pos_y = self._sanitize_console_position(
            int(raw_x) if isinstance(raw_x, int) and not isinstance(raw_x, bool) else None,
            int(raw_y) if isinstance(raw_y, int) and not isinstance(raw_y, bool) else None,
            width,
            height,
        )

        console_api = JsApi(self)
        cw = webview.create_window(
            CONSOLE_WINDOW_TITLE,
            console_url,
            js_api=console_api,
            width=width,
            height=height,
            x=pos_x,
            y=pos_y,
            min_size=(CONSOLE_MIN_WIDTH, CONSOLE_MIN_HEIGHT),
            resizable=True,
            on_top=eff_on_top,
            background_color="#14110e",  # Eumbra console surface (no white flash on open)
        )
        if cw is None:
            return False
        console_api.bind_window(cw)
        cw.events.moved += self._on_console_moved
        cw.events.resized += self._on_console_resized
        cw.events.closed += self._on_console_closed
        shown_event = getattr(cw.events, "shown", None)
        if shown_event is not None:
            shown_event += lambda *_a: apply_window_opacity(cw, opacity)
        # Re-assert the pinned z-order whenever focus leaves the console (e.g. a click back into
        # the main 3D viewport), and apply the initial pin through the same UI-thread path.
        self._install_topmost_guard(cw)
        if eff_on_top:
            self._apply_on_top_async(cw, True)
        if self.win_ico_path is not None:
            apply_windows_icon_async(CONSOLE_WINDOW_TITLE, self.win_ico_path)
        with self._lock:
            self.console_window = cw

        self._schedule_console_prefs_save()
        return True

    def close_console_window(self) -> bool:
        with self._lock:
            cw = self.console_window
            self.console_window = None
        if cw is not None and cw in webview.windows:
            try:
                cx = getattr(cw, "x", None)
                cy = getattr(cw, "y", None)
                cw_w = getattr(cw, "width", None)
                cw_h = getattr(cw, "height", None)
                with self._lock:
                    if isinstance(cx, (int, float)) and int(cx) > -16000:
                        self._console_bounds["x"] = int(cx)
                    if isinstance(cy, (int, float)) and int(cy) > -16000:
                        self._console_bounds["y"] = int(cy)
                    if isinstance(cw_w, (int, float)) and int(cw_w) >= CONSOLE_MIN_WIDTH:
                        self._console_bounds["width"] = int(cw_w)
                    if isinstance(cw_h, (int, float)) and int(cw_h) >= CONSOLE_MIN_HEIGHT:
                        self._console_bounds["height"] = int(cw_h)
                self._schedule_console_prefs_save()
            except Exception:
                pass
            try:
                cw.destroy()
                return True
            except Exception:
                return False
        return False

    @staticmethod
    def _native_hwnd(native: object) -> int:
        """HWND of a WinForms form. Only call on the form's UI thread."""
        try:
            handle = getattr(native, "Handle", None)
            if handle is None:
                return 0
            to_int = getattr(handle, "ToInt64", None) or getattr(handle, "ToInt32", None)
            return int(to_int()) if to_int is not None else int(handle)
        except Exception:
            return 0

    @staticmethod
    def _apply_on_top_async(win: "webview.Window", flag: bool) -> None:
        """Apply Always-on-Top without blocking the caller (never call with self._lock held).

        pywebview's WinForms backend sets ``Form.TopMost`` directly from the calling thread
        (``set_on_top`` has no ``Invoke``). js_api calls run on a worker thread, and a cross-thread
        ``TopMost`` change (``SetWindowPos``) can block on the UI thread and freeze both windows.
        On WinForms we therefore marshal the change with ``Form.BeginInvoke`` (fire-and-forget).
        On the UI thread the change is then made twice: ``Form.TopMost`` (WinForms' own state) and
        an explicit Win32 ``SetWindowPos(HWND_TOPMOST | HWND_NOTOPMOST, SWP_NOACTIVATE)`` so the
        z-order band is applied live even if WinForms skipped it (layered/opacity window, handle
        not yet realised when the flag was first set).
        Other backends (GTK ``idle_add``, Cocoa ``callAfter``) already marshal asynchronously.
        """
        native = getattr(win, "native", None)
        if sys.platform == "win32" and native is not None and hasattr(native, "BeginInvoke"):
            try:
                from System import Func, Type  # pythonnet; present with the WinForms backend

                def _set_topmost():
                    try:
                        native.TopMost = flag
                    except Exception:
                        pass
                    set_window_topmost(DesktopCoordinator._native_hwnd(native), flag)
                    return None

                native.BeginInvoke(Func[Type](_set_topmost))
                try:
                    # Keep pywebview's cached state in sync without re-entering gui.set_on_top.
                    setattr(win, "_Window__on_top", flag)
                except Exception:
                    pass
                return
            except Exception:
                pass  # fall through to the backend's own setter
        try:
            win.on_top = flag
        except Exception:
            pass

    def _install_topmost_guard(self, win: "webview.Window") -> None:
        """WinForms only: on ``Form.Deactivate`` (UI thread) re-pin the console if it is pinned.

        Clicking back into the main window activates it; without this guard a z-order change
        made by the WebView2 child or the layered-window update could drop the console behind
        the main window even though ``TopMost`` reads True.
        """
        native = getattr(win, "native", None)
        if sys.platform != "win32" or native is None or not hasattr(native, "Deactivate"):
            return
        key = id(native)
        with self._lock:
            if key in self._topmost_guarded:
                return
            self._topmost_guarded.add(key)

        def _on_deactivate(*_args):
            with self._lock:
                pinned = bool(self._console_bounds.get("on_top", False)) and self.console_window is win
            if pinned:
                set_window_topmost(DesktopCoordinator._native_hwnd(native), True)

        try:
            native.Deactivate += _on_deactivate
        except Exception:
            with self._lock:
                self._topmost_guarded.discard(key)

    def set_console_on_top(self, enabled: bool) -> bool:
        flag = bool(enabled)
        with self._lock:
            cw = self.console_window
            self._console_bounds["on_top"] = flag
        # Persist the preference immediately (outside the lock) so it survives a crash/hang.
        try:
            update_console_window_prefs(on_top=flag)
        except Exception:
            pass
        if cw is not None and cw in webview.windows:
            self._install_topmost_guard(cw)
            self._apply_on_top_async(cw, flag)
        return flag

    def get_console_on_top(self) -> bool:
        """Actual native pin state when the console is open (``Form.TopMost`` is a plain field
        read, safe off the UI thread), else the saved preference."""
        with self._lock:
            cw = self.console_window
            pref = bool(self._console_bounds.get("on_top", False))
        native = getattr(cw, "native", None) if cw is not None else None
        if native is not None and sys.platform == "win32":
            try:
                return bool(native.TopMost)
            except Exception:
                pass
        return pref

    def set_console_opacity(self, opacity: float) -> float:
        value = clamp_console_opacity(opacity)
        with self._lock:
            self._console_opacity = value
            cw = self.console_window
        if cw is not None and cw in webview.windows:
            apply_window_opacity(cw, value)
        return value

    def get_console_opacity(self) -> float:
        with self._lock:
            override = self._console_opacity
        return override if override is not None else default_console_opacity()

    def _on_plots_closed(self) -> None:
        with self._lock:
            self.plots_window = None

    def close_plots_window(self) -> None:
        with self._lock:
            pw = self.plots_window
            self.plots_window = None
        if pw is not None and pw in webview.windows:
            try:
                pw.destroy()
            except Exception:
                pass

    def close_child_windows(self) -> None:
        with self._lock:
            self._shutting_down = True
        self.close_console_window()
        self.close_plots_window()
        self._flush_console_prefs()

    def open_plots_window(
        self, sid: str, tab: str = "ramachandran", cutoff: float | None = None
    ) -> bool:
        params: dict[str, str] = {"tab": tab or "ramachandran"}
        if sid:
            params["sid"] = sid
        if cutoff is not None:
            params["cutoff"] = str(cutoff)
        qs = urllib.parse.urlencode(params)
        hash_route = f"/plots?{qs}"
        plots_url = f"{self.base_url}/#{hash_route}"

        with self._lock:
            existing = self.plots_window
            if existing is not None and existing in webview.windows:
                try:
                    if getattr(existing, "minimized", False):
                        existing.restore()
                    existing.show()
                    existing.evaluate_js(f"window.location.hash = {json.dumps(hash_route)}")
                    return True
                except Exception:
                    self.plots_window = None

            plots_api = JsApi(self)
            pw = webview.create_window(
                PLOTS_WINDOW_TITLE,
                plots_url,
                js_api=plots_api,
                width=1180,
                height=820,
                min_size=(860, 600),
                resizable=True,
                background_color="#0e0b0a",
            )
            if pw is None:
                return False
            plots_api.bind_window(pw)
            pw.events.closed += self._on_plots_closed
            if self.win_ico_path is not None:
                # Non-blocking fallback only (pywebview without start(icon=)); never touches WinForms objects.
                apply_windows_icon_async(PLOTS_WINDOW_TITLE, self.win_ico_path)
            self.plots_window = pw
            return True


def _sanitize_file_types(filters: list[str] | None) -> tuple[str, ...]:
    """Normalize dialog filter strings so pywebview parse_file_type never rejects punctuation."""
    if not filters:
        return ()
    cleaned: list[str] = []
    for raw in filters:
        idx = raw.rfind("(")
        if idx == -1 or not raw.endswith(")"):
            cleaned.append(raw)
            continue
        desc = raw[:idx].replace("&", " and ")
        desc = re.sub(r"[^\w ]+", " ", desc)
        desc = re.sub(r"\s+", " ", desc).strip() or "Files"
        ext_part = raw[idx:]
        cleaned.append(f"{desc} {ext_part}")
    return tuple(cleaned)


class JsApi:
    """Native OS dialog & window bridge exposed as window.pywebview.api."""

    def __init__(self, coordinator: DesktopCoordinator | None = None) -> None:
        self._window: webview.Window | None = None
        self._coordinator = coordinator

    def bind_window(self, window: webview.Window) -> None:
        self._window = window

    def open_files(self, filters: list[str] | None = None) -> list[str]:
        if not self._window:
            return []
        dialog_type = _dialog_enum("OPEN", "OPEN_DIALOG")
        file_types = _sanitize_file_types(filters)
        res = self._window.create_file_dialog(
            dialog_type,
            allow_multiple=True,
            file_types=file_types,
        )
        return list(res) if res else []

    def open_folder(self) -> str | None:
        if self._coordinator and self._coordinator._smoke_folder:
            return self._coordinator._smoke_folder
        if not self._window:
            return None
        dialog_type = _dialog_enum("FOLDER", "FOLDER_DIALOG")
        res = self._window.create_file_dialog(dialog_type)
        if res and len(res) > 0:
            return str(res[0])
        return None

    def save_file(self, default_name: str = "", filters: list[str] | None = None) -> str | None:
        if not self._window:
            return None
        dialog_type = _dialog_enum("SAVE", "SAVE_DIALOG")
        file_types = _sanitize_file_types(filters)
        res = self._window.create_file_dialog(
            dialog_type,
            save_filename=default_name or "export.xlsx",
            file_types=file_types,
        )
        if isinstance(res, (list, tuple)):
            return str(res[0]) if res else None
        return str(res) if res else None

    def open_plots_window(
        self, sid: str = "", tab: str = "ramachandran", cutoff: float | None = None
    ) -> bool:
        if not self._coordinator:
            return False
        return self._coordinator.open_plots_window(sid, tab, cutoff)

    def open_console_window(self, on_top: bool | None = None, opacity: float | None = None) -> bool:
        if not self._coordinator:
            return False
        return self._coordinator.open_console_window(
            on_top=None if on_top is None else bool(on_top),
            opacity=None if opacity is None else clamp_console_opacity(opacity),
        )

    def close_console_window(self) -> bool:
        if not self._coordinator:
            return False
        return self._coordinator.close_console_window()

    def set_console_on_top(self, enabled: bool) -> bool:
        if not self._coordinator:
            return False
        return self._coordinator.set_console_on_top(bool(enabled))

    def get_console_on_top(self) -> bool:
        if not self._coordinator:
            return False
        return self._coordinator.get_console_on_top()

    def set_console_opacity(self, opacity: float) -> float:
        if not self._coordinator:
            return clamp_console_opacity(opacity)
        return self._coordinator.set_console_opacity(opacity)

    def get_console_opacity(self) -> float:
        if not self._coordinator:
            return POPOUT_CONSOLE_DEFAULT_OPACITY
        return self._coordinator.get_console_opacity()

    def close_current_window(self) -> bool:
        win = self._window
        if win is not None and win in webview.windows:
            try:
                win.destroy()
                return True
            except Exception:
                return False
        return False


def _start_backend(port: int) -> tuple[uvicorn.Server, threading.Thread]:
    app = create_app()
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True, name="eumbra-fastapi")
    thread.start()
    return server, thread


def _wait_for_health(port: int, timeout: float = 15.0) -> None:
    url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            resp = httpx.get(url, timeout=1.0, trust_env=False)
            if resp.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.15)
    raise RuntimeError(f"Eumbra FastAPI backend failed to respond at {url}")


def _build_smoke_structures(out_dir: Path) -> tuple[Path, Path, int]:
    """Build a self-contained 5-chain alpha-helical pentamer pair in PDB & mmCIF formats."""
    import gemmi
    import numpy as np
    from backend.core.structure_io import prepare_mmcif

    def _place(p1: np.ndarray, p2: np.ndarray, p3: np.ndarray, length: float, angle_deg: float, tors_deg: float) -> np.ndarray:
        bc = p3 - p2
        bc = bc / np.linalg.norm(bc)
        n = np.cross(p2 - p1, bc)
        n = n / np.linalg.norm(n)
        m = np.cross(n, bc)
        th = math.radians(180.0 - angle_deg)
        d = math.radians(tors_deg)
        return p3 + length * (bc * math.cos(th) + m * math.sin(th) * math.cos(d) + n * math.sin(th) * math.sin(d))

    def _build_pentamer(b_factor: float) -> gemmi.Structure:
        st = gemmi.Structure()
        model = gemmi.Model("1")
        for ci, cid in enumerate(("A", "B", "C", "D", "E")):
            ang = math.radians(ci * 72.0)
            ox, oy = 18.0 * math.cos(ang), 18.0 * math.sin(ang)
            ch = gemmi.Chain(cid)
            p_c_prev = np.array([ox - 1.5, oy - 0.5, -1.2], dtype=np.float64)
            p_n = np.array([ox, oy, 0.0], dtype=np.float64)
            p_ca = np.array([ox + 1.46, oy, 0.0], dtype=np.float64)
            p_c = _place(p_c_prev, p_n, p_ca, 1.52, 111.0, -47.0)
            for ri in range(1, 9):
                res = gemmi.Residue()
                res.name = "ALA"
                res.seqid = gemmi.SeqId(ri, " ")
                p_o = _place(p_n, p_ca, p_c, 1.23, 120.5, 133.0)
                p_cb = _place(p_c, p_n, p_ca, 1.53, 110.5, 122.0)
                for aname, el, pos in (("N", "N", p_n), ("CA", "C", p_ca), ("C", "C", p_c), ("O", "O", p_o), ("CB", "C", p_cb)):
                    a = gemmi.Atom()
                    a.name = aname
                    a.element = gemmi.Element(el)
                    a.b_iso = b_factor
                    a.occ = 1.0
                    a.pos = gemmi.Position(float(pos[0]), float(pos[1]), float(pos[2]))
                    res.add_atom(a)
                ch.add_residue(res)
                n_next = _place(p_n, p_ca, p_c, 1.33, 116.5, -47.0)
                ca_next = _place(p_ca, p_c, n_next, 1.46, 121.0, 180.0)
                c_next = _place(p_c, n_next, ca_next, 1.52, 111.0, -57.0)
                p_n, p_ca, p_c = n_next, ca_next, c_next
            model.add_chain(ch)
        st.add_model(model)
        st.setup_entities()
        return st

    st_pdb = _build_pentamer(22.0)
    atom_count = sum(len(r) for ch in st_pdb[0] for r in ch)
    p_pdb = out_dir / "2I0F.pdb"
    p_pdb.write_text(st_pdb.make_pdb_string(), encoding="utf-8")

    st_af = _build_pentamer(93.5)
    p_cif = out_dir / "fold_2i0f_af_model_0.cif"
    p_cif.write_text(prepare_mmcif(st_af, "fold_2i0f_af_model_0").as_string(), encoding="utf-8")
    return p_pdb, p_cif, atom_count


def _smoke_molprobity(base: str) -> dict:
    """Run Reduce and Probe through the API as the workbench does. They are optional, so their absence is not an error."""
    import gemmi

    from backend.core.editor import SESSIONS

    with httpx.Client(base_url=base, timeout=180.0, trust_env=False) as client:
        tools = {t["id"]: t for t in client.get("/api/tools").json()["tools"] if t["id"] in ("probe", "reduce")}
        found = {name: {key: t[key] for key in ("path", "version")} for name, t in tools.items() if t["found"]}
        if len(found) < 2:
            return {"tools": found, "clashscore": None}
        with tempfile.TemporaryDirectory() as td:
            structure = gemmi.read_structure(str(_build_smoke_structures(Path(td))[0]))
        # Chain B moves 3.5 A next to A: without clashes, a Probe that finds nothing would give the same score of 0.
        # Closer than that, Probe takes atoms of the two chains for bonded and reports no clash.
        first, second = (next(iter(structure[0][name][0])).pos for name in ("A", "B"))
        for atom in (a for residue in structure[0]["B"] for a in residue):
            atom.pos += first - second + gemmi.Position(3.5, 0.0, 0.0)
        text = structure.make_pdb_string()
        sid = SESSIONS.open_text("smoke", text, "pdb")["session_id"]
        try:
            reply = client.post(f"/api/analysis/{sid}/clashes", json={"method": "all_atom"})
            summary = reply.json().get("summary", {})
        finally:
            SESSIONS.delete_session(sid)
    keys = ("clashscore", "clashscore_clashes", "clashscore_atoms", "fallback_message", "hydrogens")
    return {"tools": found, **{key: summary.get(key) for key in keys},
            "ok": summary.get("engine") == "probe" and (summary.get("clashscore") or 0) > 0}


def _smoke_script(base: str) -> dict:
    """Run a user's Python script as `run script.py` does, and a program of the system from it."""
    command = ["cmd", "/c", "echo smoke"] if sys.platform == "win32" else ["/bin/sh", "-c", "echo smoke"]
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "smoke script.py"
        script.write_text(
            "import subprocess\n"
            f"p = subprocess.run({command!r}, capture_output=True, text=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n"
            "print(gemmi.__name__, (p.stdout + p.stderr).strip())\n",
            encoding="utf-8",
        )
        with httpx.Client(base_url=base, timeout=60.0, trust_env=False) as client:
            reply = client.post("/api/scripts/run-python", json={"path": str(script)}).json()
    return {**reply, "ok": reply.get("returncode") == 0 and reply.get("stdout") == "gemmi smoke\n"}


def _hold_smoke_server(port: int, sign: Path, limit: float = 600.0) -> None:
    """Keep the server of the smoke test running for scripts/check_package.py until it deletes `sign`."""
    draft = sign.with_name(sign.name + ".new")
    draft.write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")
    draft.replace(sign)
    end = time.monotonic() + limit
    while sign.exists() and time.monotonic() < end:
        time.sleep(0.1)


def run_smoke_test(timeout: float = 20.0) -> int:
    """Headless packaging check: assets present, embedded server serves UI + API, clean shutdown.

    Never creates a GUI window. Prints a JSON report and returns 0 on success, 1 on failure.
    """
    report: dict = {
        "version": APP_VERSION,
        "platform": sys.platform,
        "frozen": is_frozen(),
        "resource_root": str(get_resource_root()),
        "native_icon": str(platform_icon_path()),
        "missing_assets": missing_bundle_assets(),
        "checks": {},
        "error": None,
    }
    ok = not report["missing_assets"]
    server = None
    thread = None
    try:
        port = _find_free_port()
        report["port"] = port
        server, thread = _start_backend(port)
        _wait_for_health(port, timeout=timeout)
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base, timeout=5.0, trust_env=False) as client:
            root = client.get("/")
            report["checks"]["GET /"] = root.status_code
            ok = ok and root.status_code == 200 and "<html" in root.text.lower()

            # Vite emits relative (`./assets/...`) or absolute (`/assets/...`) bundle URLs.
            m = re.search(r'src="\.?(/assets/[^"]+\.js)"', root.text)
            if m:
                asset = client.get(m.group(1))
                report["checks"][f"GET {m.group(1)}"] = asset.status_code
                ok = ok and asset.status_code == 200
            else:
                report["checks"]["frontend_js_asset"] = "not referenced in index.html"
                ok = False

            for path in ("/api/health", "/api/sessions/recent"):
                r = client.get(path)
                report["checks"][f"GET {path}"] = r.status_code
                ok = ok and r.status_code == 200
        report["molprobity"] = _smoke_molprobity(base)
        ok = ok and report["molprobity"].get("ok", True)
        report["python_script"] = _smoke_script(base)
        ok = ok and report["python_script"]["ok"]
        if hold := os.environ.get("EUMBRA_SMOKE_HOLD", "").strip():
            _hold_smoke_server(port, Path(hold))
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        ok = False
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=10.0)
            report["clean_shutdown"] = not thread.is_alive()
            ok = ok and not thread.is_alive()

    report["ok"] = ok
    text = json.dumps(report, indent=2)
    print(text, flush=True)
    report_path = os.environ.get("EUMBRA_SMOKE_REPORT", "").strip()
    if report_path:
        try:
            Path(report_path).write_text(text + "\n", encoding="utf-8")
        except OSError:
            pass
    return 0 if ok else 1


def _frozen_install_root() -> Path:
    """Directory the frozen app was installed into (treated as read-only).

    Windows `…\\Eumbra` (Eumbra.exe + _internal), Linux `/opt/eumbra` (symlinks such as
    `/usr/bin/eumbra` are resolved), macOS the enclosing `Eumbra.app` bundle rather than
    `Eumbra.app/Contents/MacOS`.
    """
    exe_dir = Path(sys.executable).resolve().parent
    if sys.platform == "darwin":
        for parent in (exe_dir, *exe_dir.parents):
            if parent.suffix.lower() == ".app":
                return parent
    return exe_dir


def _prepare_frozen_cwd() -> None:
    """Never let relative user paths resolve into the (possibly read-only) install directory.

    Windows Start Menu shortcuts and file associations start the app inside its install folder;
    macOS Finder/LaunchServices starts it with cwd `/`; desktop launchers may do either. Relative
    `save` / `save_session` paths would then target `Program Files`, `/Applications/Eumbra.app` or
    `/`. In those cases the cwd moves to the user's Documents folder (or home); a writable cwd
    outside the install directory (e.g. chosen in a terminal) is kept.
    """
    if not is_frozen():
        return
    try:
        install_dir = os.path.normcase(str(_frozen_install_root()))
        cwd = os.path.normcase(str(Path.cwd().resolve()))
    except OSError:
        cwd, install_dir = "", "\0"
    inside_install = cwd == install_dir or cwd.startswith(install_dir.rstrip(os.sep) + os.sep)
    if not cwd or inside_install or not os.access(cwd, os.W_OK):
        try:
            os.chdir(get_user_documents_dir())
        except OSError:
            pass


def _launch_session_arg(argv: list[str]) -> str | None:
    """First existing `*.eumbra` positional argument (file association / drag onto the exe)."""
    for raw in argv:
        if raw.startswith("-"):
            continue
        p = Path(raw.strip('"')).expanduser()
        if p.suffix.lower() == ".eumbra" and p.is_file():
            return str(p.resolve())
    return None


def main(argv: list[str] | None = None) -> int:
    _ensure_std_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    launch_session = _launch_session_arg(argv)
    _prepare_frozen_cwd()

    # Checked before argparse: macOS Finder/LaunchServices may append `-psn_*` flags.
    if "--smoke-test" in argv:
        return run_smoke_test()

    parser = argparse.ArgumentParser(
        prog="eumbra.py", description="Launch Eumbra Desktop Workbench", allow_abbrev=False
    )
    parser.add_argument("--version", action="version", version=f"Eumbra {APP_VERSION}")
    parser.add_argument("--dev", action="store_true", help="Point window at Vite dev server (localhost:5173)")
    parser.add_argument("--smoke", action="store_true", help="Run automated GUI smoke check and exit")
    parser.add_argument(
        "--smoke-test", action="store_true", help="Headless server/asset check (no GUI window); exits 0 on success"
    )
    args, _unknown = parser.parse_known_args(argv)

    # Must run before any window exists so the taskbar uses Eumbra's identity (win32 only).
    set_windows_app_user_model_id()
    window_icon = _resolve_runtime_icons()
    start_has_icon = _webview_start_supports_icon()
    # Only for pywebview builds without start(icon=). pywebview 6.x WinForms sets Form.Icon from
    # start(icon=...) on the UI thread itself, so no cross-thread WinForms/Win32 calls are made here.
    fallback_ico = (
        window_icon if (sys.platform == "win32" and not start_has_icon) else None
    )

    if launch_session:
        set_launch_session_path(launch_session)

    port = 8000 if args.dev else _find_free_port()
    server, _thread = _start_backend(port)
    _wait_for_health(port)

    target_url = "http://localhost:5173" if args.dev else f"http://127.0.0.1:{port}/"
    coord = DesktopCoordinator(target_url, win_ico_path=fallback_ico)
    api = JsApi(coord)

    window = webview.create_window(
        MAIN_WINDOW_TITLE,
        target_url,
        js_api=api,
        width=1500,
        height=950,
        min_size=(1100, 720),
        background_color="#0e0b0a",
    )
    api.bind_window(window)
    coord.main_window = window
    window.events.closed += coord.close_child_windows
    if fallback_ico is not None:
        apply_windows_icon_async(MAIN_WINDOW_TITLE, fallback_ico)

    if args.smoke:
        def _on_loaded() -> None:
            def _verify_and_close() -> None:
                import tempfile

                state: dict = {}
                loaded_2i0f = False
                loaded_af = False
                has_a = False
                has_b = False
                obj1_rep: dict[str, str] = {}
                obj2_rep: dict[str, str] = {}
                obj2_still_tv_red = False
                obj1_after_marine_cmd: dict[str, str] = {}
                count_atoms_logged = False
                tab_complete_col = ""
                tab_multi_match_logged = False
                vmd_preset_color = ""
                camera_get_view_logged = False
                plots_window_opened = False
                plots_window_count = 0
                plots_title = ""
                plots_paper_bg = ""
                plots_svg_rendered = False
                rama_2d_axis_locked = False
                rama_3d_toggled = False
                af_profiles_plddt_label = False
                af_profiles_chain_dividers = False
                sync_channel_focused = False
                export_all_pngs_files: list[str] = []
                export_all_pngs_ok = False
                pdf_endpoint_ok = False
                smoke_error: str | None = None

                probe_js = """
                (() => {
                    const q = (id) => document.querySelector(`[data-testid="${id}"]`);
                    const canvas = q('workbench-canvas');
                    const objects = q('objects-panel');
                    const reps = q('reps-panel');
                    const seq = q('seq-strip');
                    const con = q('console');
                    const glCanvas = canvas ? canvas.querySelector('canvas') : null;
                    const axisGizmo = q('axis-gizmo');
                    const plotsModal = q('plots-modal');
                    const plotsHasSvg = Boolean(plotsModal && plotsModal.querySelector('svg.main-svg'));
                    const repMethod = q('rep-method-select');
                    const repColor = q('rep-color-select');
                    const repSwatch = q('rep-color-swatch');
                    return {
                        title: document.title || '',
                        workbench_canvas: Boolean(canvas),
                        objects_panel: Boolean(objects),
                        reps_panel: Boolean(reps),
                        seq_strip: Boolean(seq),
                        console: Boolean(con),
                        axis_gizmo: Boolean(axisGizmo),
                        plots_modal: Boolean(plotsModal),
                        plots_has_svg: plotsHasSvg,
                        has_webgl_canvas: Boolean(glCanvas),
                        has_hook: Boolean(
                            window.__eumbra
                            && typeof window.__eumbra.openPath === 'function'
                            && typeof window.__eumbra.execCommand === 'function'
                        ),
                        objects_text: objects ? objects.innerText : '',
                        seq_text: seq ? seq.innerText : '',
                        console_text: con ? con.innerText : '',
                        rep_method: repMethod ? repMethod.value : '',
                        rep_color: repColor ? repColor.value : '',
                        rep_swatch: repSwatch ? (repSwatch.value || '').toLowerCase() : '',
                        has_quick_chips: Boolean(
                            reps && Array.from(reps.querySelectorAll('button')).some(
                                (b) => (b.textContent || '').trim() === 'resid 10 to 50'
                            )
                        ),
                    };
                })()
                """

                try:
                    for _ in range(20):
                        time.sleep(0.5)
                        try:
                            state = window.evaluate_js(probe_js) or {}
                            if state.get("workbench_canvas") and state.get("has_hook"):
                                break
                        except Exception:
                            pass

                    if state.get("has_hook"):
                        with tempfile.TemporaryDirectory() as td:
                            p_2i0f, p_af, expected_atoms = _build_smoke_structures(Path(td))

                            window.evaluate_js(f"window.__eumbra.openPath({json.dumps(str(p_2i0f))})")
                            for _ in range(20):
                                time.sleep(0.35)
                                try:
                                    state = window.evaluate_js(probe_js) or {}
                                    obj_txt = state.get("objects_text", "")
                                    seq_txt = state.get("seq_text", "")
                                    loaded_2i0f = "2I0F" in obj_txt
                                    has_a = "/A" in seq_txt
                                    has_b = "/B" in seq_txt
                                    if loaded_2i0f and has_a and has_b and state.get("rep_method"):
                                        break
                                except Exception:
                                    pass
                            obj1_rep = {
                                "method": str(state.get("rep_method", "")),
                                "color": str(state.get("rep_color", "")),
                                "swatch": str(state.get("rep_swatch", "")),
                            }

                            window.evaluate_js(f"window.__eumbra.openPath({json.dumps(str(p_af))})")
                            for _ in range(20):
                                time.sleep(0.35)
                                try:
                                    state = window.evaluate_js(probe_js) or {}
                                    obj_txt = state.get("objects_text", "")
                                    loaded_af = "fold_2i0f_af_model_0" in obj_txt
                                    if loaded_af and state.get("rep_swatch") == "#ff3333":
                                        break
                                except Exception:
                                    pass
                            obj2_rep = {
                                "method": str(state.get("rep_method", "")),
                                "color": str(state.get("rep_color", "")),
                                "swatch": str(state.get("rep_swatch", "")),
                            }

                            # Recolor Object 0 via console command while Object 1 stays active
                            window.evaluate_js('window.__eumbra.execCommand("color marine, 2I0F")')
                            time.sleep(0.3)
                            mid_state = window.evaluate_js(probe_js) or {}
                            obj2_still_tv_red = str(mid_state.get("rep_swatch", "")) == "#ff3333"

                            # Test expanded command: count_atoms 2I0F
                            window.evaluate_js('window.__eumbra.execCommand("count_atoms 2I0F")')
                            time.sleep(0.25)
                            cnt_state = window.evaluate_js(probe_js) or {}
                            count_atoms_logged = f"count_atoms: {expected_atoms} atoms" in str(
                                cnt_state.get("console_text", "")
                            )

                            # Test Tab autocomplete: 'col' -> 'color ', then 'color tv_' -> Tab matches log
                            window.evaluate_js(
                                """(() => {
                                    const inp = document.querySelector('[data-testid="console-input"]');
                                    if (!inp) return;
                                    const setter = Object.getOwnPropertyDescriptor(
                                        window.HTMLInputElement.prototype, 'value'
                                    ).set;
                                    setter.call(inp, 'col');
                                    inp.dispatchEvent(new Event('input', { bubbles: true }));
                                    inp.setSelectionRange(3, 3);
                                    inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }));
                                })()"""
                            )
                            time.sleep(0.15)
                            tab_complete_col = str(
                                window.evaluate_js(
                                    "document.querySelector('[data-testid=\"console-input\"]')?.value || ''"
                                )
                                or ""
                            )
                            window.evaluate_js(
                                """(() => {
                                    const inp = document.querySelector('[data-testid="console-input"]');
                                    if (!inp) return;
                                    const setter = Object.getOwnPropertyDescriptor(
                                        window.HTMLInputElement.prototype, 'value'
                                    ).set;
                                    setter.call(inp, 'color tv_');
                                    inp.dispatchEvent(new Event('input', { bubbles: true }));
                                    inp.setSelectionRange(9, 9);
                                    inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }));
                                })()"""
                            )
                            time.sleep(0.25)
                            tab_state = window.evaluate_js(probe_js) or {}
                            con_txt = str(tab_state.get("console_text", ""))
                            tab_multi_match_logged = (
                                "Tab matches:" in con_txt
                                and "tv_red" in con_txt
                                and "tv_green" in con_txt
                            )

                            window.evaluate_js(
                                '(() => { const el = document.querySelector(\'[data-object-name="2I0F"]\'); if (el) el.click(); })()'
                            )
                            for _ in range(12):
                                time.sleep(0.25)
                                try:
                                    sw_state = window.evaluate_js(probe_js) or {}
                                    obj1_after_marine_cmd = {
                                        "method": str(sw_state.get("rep_method", "")),
                                        "color": str(sw_state.get("rep_color", "")),
                                        "swatch": str(sw_state.get("rep_swatch", "")),
                                    }
                                    if obj1_after_marine_cmd.get("swatch") == "#0080cc":
                                        break
                                except Exception:
                                    pass

                            # Phase 2.5 checks: SecStruct preset, camera turn/get_view, dedicated Fovea Plots window
                            window.evaluate_js('window.__eumbra.execCommand("preset secstruct")')
                            time.sleep(0.3)
                            vmd_state = window.evaluate_js(probe_js) or {}
                            vmd_preset_color = str(vmd_state.get("rep_color", ""))

                            window.evaluate_js('window.__eumbra.execCommand("turn y, 30; get_view")')
                            time.sleep(0.25)
                            cam_state = window.evaluate_js(probe_js) or {}
                            camera_get_view_logged = "set_view [" in str(
                                cam_state.get("console_text", "")
                            )

                            # Open dedicated Fovea Plots native child window
                            window.evaluate_js('window.__eumbra.execCommand("ramachandran")')
                            pw = None
                            for _ in range(25):
                                time.sleep(0.3)
                                pw = coord.plots_window
                                if pw is not None and pw in webview.windows:
                                    plots_window_opened = True
                                    plots_window_count = len(webview.windows)
                                    try:
                                        pl_probe = pw.evaluate_js(
                                            """(() => {
                                                const m = document.querySelector('[data-testid="plots-modal"]');
                                                const svg = m ? m.querySelector('svg.main-svg') : null;
                                                const plotDiv = m ? m.querySelector('.js-plotly-plot') : null;
                                                const fl = plotDiv && plotDiv._fullLayout ? plotDiv._fullLayout : null;
                                                const xr = fl && fl.xaxis ? fl.xaxis.range : null;
                                                const yr = fl && fl.yaxis ? fl.yaxis.range : null;
                                                const paperBg = fl ? (fl.paper_bgcolor || '') : '';
                                                return {
                                                    title: document.title || '',
                                                    paperBg,
                                                    hasSvg: Boolean(svg),
                                                    xr,
                                                    yr,
                                                };
                                            })()"""
                                        ) or {}
                                        if pl_probe.get("hasSvg"):
                                            plots_svg_rendered = True
                                            plots_title = str(pl_probe.get("title", ""))
                                            plots_paper_bg = str(pl_probe.get("paperBg", ""))
                                            xr = pl_probe.get("xr") or []
                                            yr = pl_probe.get("yr") or []
                                            if (
                                                len(xr) == 2
                                                and len(yr) == 2
                                                and abs(float(xr[0]) + 180.0) < 1.0
                                                and abs(float(xr[1]) - 180.0) < 1.0
                                                and abs(float(yr[0]) + 180.0) < 1.0
                                                and abs(float(yr[1]) - 180.0) < 1.0
                                            ):
                                                rama_2d_axis_locked = True
                                            break
                                    except Exception:
                                        pass

                            if pw is not None and pw in webview.windows:
                                # Toggle VMD-style 3D Ramachandran Histogram
                                pw.evaluate_js(
                                    '(() => { const b = document.querySelector(\'[data-testid="rama-view-3d"]\'); if (b) b.click(); })()'
                                )
                                for _ in range(15):
                                    time.sleep(0.3)
                                    try:
                                        has_3d = pw.evaluate_js(
                                            """(() => {
                                                const m = document.querySelector('[data-testid="plots-modal"]');
                                                const p = m ? m.querySelector('.js-plotly-plot') : null;
                                                return Boolean(p && p._fullData && p._fullData.some(t => t.type === 'surface'));
                                            })()"""
                                        )
                                        if has_3d:
                                            rama_3d_toggled = True
                                            break
                                    except Exception:
                                        pass

                                # Switch Plots window to fold_2i0f_af_model_0 & click Residue Profiles
                                pw.evaluate_js(
                                    """(() => {
                                        const sel = document.querySelector('[data-testid="plots-session-select"]');
                                        if (sel) {
                                            const opt = Array.from(sel.options).find(o => o.text.includes('fold_2i0f_af_model_0'));
                                            if (opt) {
                                                sel.value = opt.value;
                                                sel.dispatchEvent(new Event('change', { bubbles: true }));
                                            }
                                        }
                                    })()"""
                                )
                                time.sleep(0.25)
                                pw.evaluate_js(
                                    '(() => { const b = document.querySelector(\'[data-testid="plot-tab-profiles"]\'); if (b) b.click(); })()'
                                )
                                for _ in range(20):
                                    time.sleep(0.3)
                                    try:
                                        prof_probe = pw.evaluate_js(
                                            """(() => {
                                                const m = document.querySelector('[data-testid="plots-modal"]');
                                                const txt = m ? m.innerText : '';
                                                const svgTxt = m ? Array.from(m.querySelectorAll('svg.main-svg text')).map(t => t.textContent || '').join(' | ') : '';
                                                const p = m ? m.querySelector('.js-plotly-plot') : null;
                                                const fl = p && p._fullLayout ? p._fullLayout : null;
                                                const shapes = fl && fl.shapes ? fl.shapes.length : 0;
                                                return { txt, svgTxt, shapes };
                                            })()"""
                                        ) or {}
                                        svg_txt = str(prof_probe.get("svgTxt", ""))
                                        if "pLDDT (0–100)" in svg_txt or "pLDDT (0-100)" in svg_txt:
                                            af_profiles_plddt_label = True
                                            af_profiles_chain_dividers = (
                                                int(prof_probe.get("shapes", 0)) >= 8
                                                and "Chain B" in svg_txt
                                            )
                                            break
                                    except Exception:
                                        pass

                                # Test BroadcastChannel('eumbra-fovea-sync') Fovea Plots -> Fovea 3D sync
                                pw.evaluate_js(
                                    """(() => {
                                        const ch = new BroadcastChannel('eumbra-fovea-sync');
                                        ch.postMessage({
                                            type: 'focus-residue',
                                            sid: '',
                                            residue: { chain: 'A', seq: 4, icode: '' },
                                            info: 'SmokeTest: A:4'
                                        });
                                        ch.close();
                                    })()"""
                                )
                                for _ in range(12):
                                    time.sleep(0.25)
                                    sync_state = window.evaluate_js(probe_js) or {}
                                    if "Synced 3D view -> SmokeTest: A:4" in str(
                                        sync_state.get("console_text", "")
                                    ):
                                        sync_channel_focused = True
                                        break

                                # Test 1-click 'Export All PNGs' (offscreen 3x PNGs incl. 3D surface)
                                export_out = Path(td) / "all_pngs"
                                export_out.mkdir(parents=True, exist_ok=True)
                                coord._smoke_folder = str(export_out)
                                try:
                                    pw.evaluate_js(
                                        '(() => { const b = document.querySelector(\'[data-testid="export-all-pngs-btn"]\'); if (b) b.click(); })()'
                                    )
                                    for _ in range(60):
                                        time.sleep(0.35)
                                        pngs = sorted(export_out.glob("*.png"))
                                        if len(pngs) >= 4:
                                            export_all_pngs_files = [p.name for p in pngs]
                                            export_all_pngs_ok = all(
                                                p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
                                                and p.stat().st_size > 10000
                                                for p in pngs
                                            )
                                            break
                                finally:
                                    coord._smoke_folder = None

                    try:
                        pdf_resp = httpx.get(
                            f"http://127.0.0.1:{port}/api/help/commands-pdf",
                            timeout=5.0,
                            trust_env=False,
                        )
                        pdf_endpoint_ok = (
                            pdf_resp.status_code == 200
                            and pdf_resp.content.startswith(b"%PDF-1.4")
                        )
                    except Exception:
                        pdf_endpoint_ok = False
                except Exception as exc:
                    smoke_error = f"{type(exc).__name__}: {exc}"
                finally:
                    result = {
                        "version": APP_VERSION,
                        "title": state.get("title", ""),
                        "panels": {
                            "workbench_canvas": bool(state.get("workbench_canvas")),
                            "objects_panel": bool(state.get("objects_panel")),
                            "reps_panel": bool(state.get("reps_panel")),
                            "seq_strip": bool(state.get("seq_strip")),
                            "console": bool(state.get("console")),
                            "axis_gizmo": bool(state.get("axis_gizmo")),
                            "has_webgl_canvas": bool(state.get("has_webgl_canvas")),
                        },
                        "quick_chips_removed": not bool(state.get("has_quick_chips")),
                        "loaded_2i0f_in_objects": loaded_2i0f,
                        "loaded_af_in_objects": loaded_af,
                        "seq_has_chain_a": has_a,
                        "seq_has_chain_b": has_b,
                        "obj1_rep": obj1_rep,
                        "obj2_rep": obj2_rep,
                        "obj2_still_tv_red": obj2_still_tv_red,
                        "obj1_after_marine_cmd": obj1_after_marine_cmd,
                        "count_atoms_logged": count_atoms_logged,
                        "tab_complete_col": tab_complete_col,
                        "tab_multi_match_logged": tab_multi_match_logged,
                        "vmd_preset_color": vmd_preset_color,
                        "camera_get_view_logged": camera_get_view_logged,
                        "plots_window_opened": plots_window_opened,
                        "plots_window_count": plots_window_count,
                        "plots_title": plots_title,
                        "plots_paper_bg": plots_paper_bg,
                        "plots_svg_rendered": plots_svg_rendered,
                        "rama_2d_axis_locked": rama_2d_axis_locked,
                        "rama_3d_toggled": rama_3d_toggled,
                        "af_profiles_plddt_label": af_profiles_plddt_label,
                        "af_profiles_chain_dividers": af_profiles_chain_dividers,
                        "sync_channel_focused": sync_channel_focused,
                        "export_all_pngs_ok": export_all_pngs_ok,
                        "export_all_pngs_files": export_all_pngs_files,
                        "pdf_endpoint_ok": pdf_endpoint_ok,
                        "smoke_error": smoke_error,
                        "gui_backend": str(getattr(webview, "guilib", "unknown")),
                        "url": target_url,
                    }
                    smoke_out = os.environ.get("EUMBRA_SMOKE_RESULT", "").strip() or (
                        str(get_data_dir() / "smoke_result.json") if is_frozen() else "smoke_result.json"
                    )
                    Path(smoke_out).write_text(
                        json.dumps(result, indent=2) + "\n", encoding="utf-8"
                    )
                    time.sleep(0.5)
                    coord.close_child_windows()
                    try:
                        window.destroy()
                    except Exception:
                        pass

            threading.Thread(target=_verify_and_close, daemon=True).start()

        window.events.loaded += _on_loaded

    try:
        if window_icon is not None and start_has_icon:
            webview.start(debug=args.dev, icon=str(window_icon))
        else:
            webview.start(debug=args.dev)
    finally:
        coord.close_child_windows()
        server.should_exit = True

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
