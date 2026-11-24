"""Build script to compile frontend assets, package Eumbra.exe, and create release archive."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import APP_VERSION  # noqa: E402
from backend.core.pdf_manual import generate_command_reference_pdf  # noqa: E402


def _find_npm() -> str | None:
    if sys.platform == "win32":
        return shutil.which("npm.cmd") or shutil.which("npm")
    return shutil.which("npm")


def main() -> int:
    frontend_dir = ROOT / "frontend"
    npm_cmd = _find_npm()
    if not npm_cmd:
        print("Error: npm not found on PATH.", file=sys.stderr)
        return 1

    old_pdf = ROOT / "docs" / "Cherry_Command_Reference.pdf"
    if old_pdf.exists():
        old_pdf.unlink(missing_ok=True)

    pdf_path = ROOT / "docs" / "Eumbra_Command_Reference.pdf"
    print(f"[1/4] Verifying Command Reference PDF ({pdf_path.name})...")
    generate_command_reference_pdf(pdf_path)

    print("[2/4] Building React frontend...")
    if not (frontend_dir / "node_modules").exists():
        subprocess.run([npm_cmd, "ci"], cwd=frontend_dir, check=True)
    subprocess.run([npm_cmd, "run", "build"], cwd=frontend_dir, check=True)

    for stale_dir in (
        ROOT / "build" / "eumbra",
        ROOT / "build" / "cherry",
        ROOT / "dist" / "Eumbra",
        ROOT / "dist" / "Cherry",
    ):
        if stale_dir.exists():
            shutil.rmtree(stale_dir, ignore_errors=True)

    release_dir = ROOT / "release"
    if release_dir.exists():
        for stale_zip in release_dir.glob("Cherry-*"):
            stale_zip.unlink(missing_ok=True)

    print("[3/4] Packaging standalone executable with PyInstaller...")
    pyinstaller_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "eumbra.spec",
    ]
    subprocess.run(pyinstaller_cmd, cwd=ROOT, check=True)

    dist_root = ROOT / "dist" / "Eumbra"
    exe_name = "Eumbra.exe" if sys.platform == "win32" else "Eumbra"
    dist_exe = dist_root / exe_name
    internal_dir = dist_root / "_internal"

    if not dist_exe.is_file():
        raise RuntimeError(f"Expected packaged executable missing: {dist_exe}")
    if not (internal_dir / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("Bundled frontend/dist/index.html missing from _internal")
    if not (internal_dir / "docs" / "Eumbra_Command_Reference.pdf").is_file():
        raise RuntimeError("Bundled docs/Eumbra_Command_Reference.pdf missing from _internal")
    if (internal_dir / "sample_data").exists():
        raise RuntimeError("sample_data must not be bundled into dist/Eumbra")

    print(f"[4/4] Creating release archive for v{APP_VERSION}...")
    release_dir.mkdir(parents=True, exist_ok=True)
    platform_tag = "win64" if sys.platform == "win32" else sys.platform
    zip_path = release_dir / f"Eumbra-v{APP_VERSION}-{platform_tag}.zip"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(dist_root.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(dist_root)
                zf.write(file_path, arcname=str(Path("Eumbra") / rel))

    zip_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Build complete: {dist_exe}")
    print(f"Release archive: {zip_path} ({zip_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
