"""Runs one Python script of the user for the packaged Linux application: `Eumbra --script-worker <runner.py>`.

The package cannot start a plain Python as the source version does, so it starts itself. The script used to run inside
Eumbra, where the programs it started inherited the libraries of the package. This is a process of its own, not a sandbox:
the script has all the rights of the user.
"""

from __future__ import annotations

import ctypes
import os
import runpy
import signal
import sys

from .platform_support import external_environment

_PR_SET_PDEATHSIG = 1


def main(runner: str) -> int:
    if sys.platform.startswith("linux"):  # end with Eumbra, even if it is killed
        ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)
    # The libraries of this process are found the way it was started; the change concerns only what the script starts.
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
