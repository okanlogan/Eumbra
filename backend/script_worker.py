"""Runs one Python script of the user for the packaged application: `EumbraScript --script-worker <runner.py>`.

The package cannot start a plain Python as the source version does, so it brings a program that does this; on Linux it is
Eumbra itself. Scripts used to run inside Eumbra, where they shared its folder, environment and output, and the programs
they started inherited the libraries of the package. This is a process of its own, not a sandbox: the script has all the
rights of the user.
"""

from __future__ import annotations

import ctypes
import os
import runpy
import signal
import sys
import threading

from .platform_support import external_environment, leave_package_dll_folder

_PR_SET_PDEATHSIG = 1


def _end_with_eumbra() -> None:
    """End this process when Eumbra ends, even if it is killed. On Windows, Eumbra itself arranges that."""
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)
    elif sys.platform == "darwin":
        import select

        parent, queue = os.getppid(), select.kqueue()
        try:
            queue.control([select.kevent(parent, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)], 0)
        except ProcessLookupError:
            parent = 1
        if parent == 1:  # Eumbra has already ended
            os._exit(1)

        def wait() -> None:
            queue.control(None, 1)
            os._exit(1)

        threading.Thread(target=wait, daemon=True, name="eumbra-end").start()


def main(runner: str) -> int:
    _end_with_eumbra()
    # The libraries of this process are found the way it was started; the change concerns only what the script starts.
    leave_package_dll_folder()
    env = external_environment(os.environ)
    for name in set(os.environ) - set(env):
        del os.environ[name]
    os.environ.update(env)
    for stream in (sys.stdout, sys.stderr):
        # By line, so that the output of programs appears between the script's own.
        stream.reconfigure(encoding="utf-8", errors="backslashreplace", line_buffering=True)
    sys.argv = [runner]
    try:
        runpy.run_path(runner, run_name="__main__")
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0
