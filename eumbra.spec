# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Eumbra v0.2.5 (Windows standalone onedir build, excluding sample_data)."""

from __future__ import annotations

import sys
from pathlib import Path
from PyInstaller.compat import is_win
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

ROOT = Path(SPECPATH).resolve()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

frontend_dist = ROOT / "frontend" / "dist"
if not (frontend_dist / "index.html").exists():
    raise SystemExit("frontend/dist/index.html missing — run 'npm --prefix frontend run build' first.")

datas = [
    (str(ROOT / "backend" / "engines" / "scripts"), "backend/engines/scripts"),
    (str(frontend_dist), "frontend/dist"),
]

if (ROOT / "bin").exists():
    datas.append((str(ROOT / "bin"), "bin"))

pdf_manual = ROOT / "docs" / "Eumbra_Command_Reference.pdf"
if pdf_manual.exists():
    datas.append((str(pdf_manual), "docs"))

datas += collect_data_files("Bio")
datas += collect_data_files("gemmi")
datas += collect_data_files("pythonnet")
datas += collect_data_files("clr_loader")
datas += collect_data_files("webview", subdir="js")
if is_win:
    datas += collect_data_files("webview", subdir="lib")

try:
    datas += collect_data_files("certifi")
except Exception:
    pass

binaries = collect_dynamic_libs("webview") if is_win else []

backend_submodules = [
    m for m in collect_submodules("backend") if not m.startswith("backend.tests")
]

hiddenimports = (
    collect_submodules("uvicorn")
    + backend_submodules
    + [
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "webview.platforms.mshtml",
        "clr",
        "pythonnet",
        "clr_loader",
        "gemmi",
        "Bio.Align.substitution_matrices",
        "Bio.Data.PDBData",
        "Bio.PDB.SASA",
        "scipy.optimize._lsap",
        "openpyxl",
        "pandas",
        "multipart",
        "python_multipart",
        "certifi",
    ]
)

a = Analysis(
    [str(ROOT / "run_app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "_pytest", "backend.tests", "tkinter", "matplotlib", "IPython"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Eumbra",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Eumbra",
)
