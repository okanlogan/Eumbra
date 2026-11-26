"""Run the frontend pure-logic self-tests (v030 + v031) under Node, as `npm --prefix frontend test` does."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent


def test_frontend_selftests_pass():
    node_bin = shutil.which("node")
    if not node_bin or not (ROOT / "frontend" / "node_modules" / "esbuild").exists():
        pytest.skip("Node or frontend/node_modules/esbuild not available")
    proc = subprocess.run(
        [node_bin, "scripts/selftest.mjs"],
        cwd=ROOT / "frontend",
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "v030SelfTest: all assertions passed" in proc.stdout
    assert "v031SelfTest: all" in proc.stdout and "checks passed" in proc.stdout
