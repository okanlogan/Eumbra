# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Eumbra standalone onedir build (Win64 / Linux x64 / macOS, excluding sample_data)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from PyInstaller.compat import is_darwin, is_linux, is_win
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import APP_VERSION  # noqa: E402
from backend.engines import molprobity  # noqa: E402
from backend.engines.usalign_distribution import verify_distribution  # noqa: E402
from backend.platform_support import SCRIPT_PROGRAM  # noqa: E402

assets_dir = ROOT / "packaging" / "assets"
required_icons = (
    assets_dir / "eumbra_icon.png",
    assets_dir / "eumbra.ico",
    assets_dir / "eumbra.icns",
    ROOT / "frontend" / "public" / "favicon.png",
    ROOT / "frontend" / "public" / "eumbra-logo.png",
)
if any(not p.is_file() for p in required_icons):
    _build_spec = importlib.util.spec_from_file_location("eumbra_build", SPEC_DIR / "build.py")
    if _build_spec and _build_spec.loader:
        _build_mod = importlib.util.module_from_spec(_build_spec)
        _build_spec.loader.exec_module(_build_mod)
        _build_mod.ensure_icons(ROOT)

frontend_dist = ROOT / "frontend" / "dist"
if not (frontend_dist / "index.html").exists():
    raise SystemExit("frontend/dist/index.html missing — run 'npm --prefix frontend run build' first.")

datas = [
    (str(ROOT / "backend" / "engines" / "scripts"), "backend/engines/scripts"),
    (str(ROOT / "backend" / "data" / "top8000"), "backend/data/top8000"),
    (str(frontend_dist), "frontend/dist"),
]

if assets_dir.exists():
    datas.append((str(assets_dir), "packaging/assets"))

verify_distribution(ROOT / "bin" / ("USalign.exe" if is_win else "USalign"))
molprobity.verify_distribution(ROOT / "bin")  # optional programs, but never incomplete or modified ones
datas.append((str(ROOT / "bin"), "bin"))

pdf_manual = ROOT / "docs" / "Eumbra_Command_Reference.pdf"
if pdf_manual.exists():
    datas.append((str(pdf_manual), "docs"))

datas += collect_data_files("Bio.Align.substitution_matrices")
datas += collect_data_files("Bio")
datas += collect_data_files("gemmi")
datas += collect_data_files("webview", subdir="js")

if is_win:
    datas += collect_data_files("pythonnet")
    datas += collect_data_files("clr_loader")
    datas += collect_data_files("webview", subdir="lib")

try:
    datas += collect_data_files("certifi")
except Exception:
    pass

datas = list(dict.fromkeys(datas))

binaries = collect_dynamic_libs("webview") if is_win else []

backend_submodules = [
    m for m in collect_submodules("backend") if not m.startswith("backend.tests")
]

if is_win:
    platform_hiddenimports = [
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "webview.platforms.mshtml",
        "clr",
        "pythonnet",
        "clr_loader",
    ]
elif is_darwin:
    platform_hiddenimports = [
        "webview.platforms.cocoa",
        "objc",
        "Foundation",
        "AppKit",
        "WebKit",
        "UniformTypeIdentifiers",
    ]
elif is_linux:
    platform_hiddenimports = [
        "webview.platforms.qt",
        "webview.platforms.gtk",
    ]
else:
    platform_hiddenimports = []

hiddenimports = (
    collect_submodules("uvicorn")
    + backend_submodules
    + platform_hiddenimports
    + [
        "gemmi",
        "Bio.Align.substitution_matrices",
        "Bio.Align.substitution_matrices._arraycore",
        "Bio.Data.PDBData",
        "Bio.PDB.SASA",
        "scipy.optimize._lsap",
        "scipy.spatial._ckdtree",
        "openpyxl",
        "pandas",
        "tarfile",
        "zipfile",
        "lzma",
        "bz2",
        "multipart",
        "python_multipart",
        "certifi",
    ]
)

a = Analysis(
    [str(ROOT / "eumbra.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(ROOT / "packaging" / "rthook_environment.py")] if is_linux else [],
    excludes=["pytest", "_pytest", "backend.tests", "tkinter", "matplotlib", "IPython"] + (["readline"] if is_linux else []),  # build.py, LINUX_UNUSED_LIBRARIES
    noarchive=False,
)

if is_linux:  # the reason is in build.py, LINUX_SYSTEM_LIBRARIES
    system_libraries = {"libgbm.so.1", "libstdc++.so.6", "libgcc_s.so.1"}
    a.binaries = [entry for entry in a.binaries if Path(entry[0]).name not in system_libraries]

pyz = PYZ(a.pure)

exe_icon = (
    str(assets_dir / "eumbra.ico")
    if is_win and (assets_dir / "eumbra.ico").is_file()
    else (str(assets_dir / "eumbra.icns") if is_darwin and (assets_dir / "eumbra.icns").is_file() else None)
)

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
    # macOS: Finder delivers double-clicked `.eumbra` files as an Apple "open document" event, not
    # argv. Argv emulation turns the launch event into sys.argv for eumbra._launch_session_arg.
    argv_emulation=is_darwin,
    icon=exe_icon,
)

# Runs the user's Python scripts (backend/platform_support.py, script_program): the same program without a window of its own
# and, on macOS, without the handling of Finder's events. On Linux, Eumbra itself does this.
script_exe = [
    EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=SCRIPT_PROGRAM,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=True,
        icon=exe_icon,
    )
] if not is_linux else []

coll = COLLECT(
    exe,
    *script_exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Eumbra",
)

if is_darwin:
    app = BUNDLE(
        coll,
        name="Eumbra.app",
        icon=str(assets_dir / "eumbra.icns") if (assets_dir / "eumbra.icns").is_file() else None,
        bundle_identifier="org.eumbra.desktop",
        version=APP_VERSION,
        info_plist={
            "CFBundleName": "Eumbra",
            "CFBundleDisplayName": "Eumbra",
            "LSBackgroundOnly": False,  # PyInstaller would take it from SCRIPT_PROGRAM
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "LSApplicationCategoryType": "public.app-category.education",
            # `.eumbra` sessions: declared as Eumbra's own type and opened by Eumbra (Owner).
            "UTExportedTypeDeclarations": [
                {
                    "UTTypeIdentifier": "org.eumbra.session",
                    "UTTypeDescription": "Eumbra Session",
                    "UTTypeConformsTo": ["public.data", "public.content"],
                    "UTTypeIconFile": "eumbra.icns",
                    "UTTypeTagSpecification": {
                        "public.filename-extension": ["eumbra"],
                        "public.mime-type": ["application/x-eumbra"],
                    },
                }
            ],
            "CFBundleDocumentTypes": [
                {
                    "CFBundleTypeName": "Eumbra Session",
                    "CFBundleTypeRole": "Editor",
                    "LSHandlerRank": "Owner",
                    "CFBundleTypeIconFile": "eumbra.icns",
                    "CFBundleTypeExtensions": ["eumbra"],
                    "LSItemContentTypes": ["org.eumbra.session"],
                }
            ],
        },
    )
