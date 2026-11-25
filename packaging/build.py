"""Build script to compile frontend assets, package Eumbra standalone bundle, and create release archive."""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

PACKAGING_DIR = Path(__file__).resolve().parent
ROOT = PACKAGING_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import APP_VERSION  # noqa: E402
from backend.core.pdf_manual import generate_command_reference_pdf  # noqa: E402


def resolve_release_archive_name(tag: str, platform: str = sys.platform) -> str:
    """Return canonical release asset filename for the given tag and OS."""
    clean_tag = tag.strip()
    if not clean_tag.startswith("v"):
        clean_tag = f"v{clean_tag}"
    if platform == "win32":
        return f"Eumbra-{clean_tag}-win64.zip"
    if platform.startswith("linux"):
        return f"Eumbra-{clean_tag}-linux-x64.tar.gz"
    if platform == "darwin":
        return f"Eumbra-{clean_tag}-macos-arm64.zip"
    return f"Eumbra-{clean_tag}-{platform}.zip"


def _find_npm() -> str | None:
    if sys.platform == "win32":
        return shutil.which("npm.cmd") or shutil.which("npm")
    return shutil.which("npm")


def _ensure_unix_executables(dist_root: Path, exe_path: Path) -> None:
    if sys.platform == "win32":
        return
    if exe_path.exists():
        exe_path.chmod(exe_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    bundled_bin = dist_root / "_internal" / "bin"
    if bundled_bin.is_dir():
        for item in bundled_bin.iterdir():
            if item.is_file() and item.name != ".gitkeep":
                item.chmod(item.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _create_archive(dist_root: Path, archive_path: Path) -> None:
    if archive_path.exists():
        archive_path.unlink()

    if archive_path.name.endswith(".tar.gz"):
        with tarfile.open(archive_path, "w:gz") as tf:
            tf.add(dist_root, arcname="Eumbra", recursive=True)
        return

    app_bundle = dist_root.parent / "Eumbra.app"
    ditto_bin = Path("/usr/bin/ditto")
    if sys.platform == "darwin" and app_bundle.is_dir() and ditto_bin.exists():
        subprocess.run(
            [str(ditto_bin), "-c", "-k", "--keepParent", str(app_bundle), str(archive_path)],
            check=True,
        )
        return

    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(dist_root.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(dist_root)
                arcname = str(Path("Eumbra") / rel)
                if sys.platform == "win32":
                    zf.write(file_path, arcname=arcname)
                else:
                    zi = zipfile.ZipInfo.from_file(file_path, arcname=arcname)
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zf.writestr(zi, file_path.read_bytes())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone Eumbra distribution archive.")
    env_ref = os.environ.get("GITHUB_REF_NAME", "").strip()
    default_tag = env_ref if env_ref.startswith("v") else f"v{APP_VERSION}"
    parser.add_argument("--tag", default=default_tag, help="Release tag prefix (default: v<APP_VERSION>)")
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Skip npm build when frontend/dist/index.html is already prepared",
    )
    args = parser.parse_args(argv)

    frontend_dir = ROOT / "frontend"
    old_pdf = ROOT / "docs" / "Cherry_Command_Reference.pdf"
    if old_pdf.exists():
        old_pdf.unlink(missing_ok=True)

    pdf_path = ROOT / "docs" / "Eumbra_Command_Reference.pdf"
    print(f"[1/4] Verifying Command Reference PDF ({pdf_path.name})...")
    generate_command_reference_pdf(pdf_path)

    print("[2/4] Building React frontend...")
    if args.skip_frontend and (frontend_dir / "dist" / "index.html").is_file():
        print("  Using prebuilt frontend/dist/index.html (--skip-frontend).")
    else:
        npm_cmd = _find_npm()
        if not npm_cmd:
            print("Error: npm not found on PATH.", file=sys.stderr)
            return 1
        if not (frontend_dir / "node_modules").exists():
            subprocess.run([npm_cmd, "ci"], cwd=frontend_dir, check=True)
        subprocess.run([npm_cmd, "run", "build"], cwd=frontend_dir, check=True)

    for stale_dir in (
        ROOT / "build" / "eumbra",
        ROOT / "build" / "cherry",
        ROOT / "dist" / "Eumbra",
        ROOT / "dist" / "Eumbra.app",
        ROOT / "dist" / "Cherry",
    ):
        if stale_dir.exists():
            shutil.rmtree(stale_dir, ignore_errors=True)

    release_dir = ROOT / "release"
    if release_dir.exists():
        for stale_zip in release_dir.glob("Cherry-*"):
            stale_zip.unlink(missing_ok=True)

    print("[3/4] Packaging standalone executable with PyInstaller...")
    spec_path = PACKAGING_DIR / "eumbra.spec"
    pyinstaller_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build"),
        str(spec_path),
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

    _ensure_unix_executables(dist_root, dist_exe)

    archive_name = resolve_release_archive_name(args.tag)
    print(f"[4/4] Creating release archive {archive_name}...")
    release_dir.mkdir(parents=True, exist_ok=True)
    archive_path = release_dir / archive_name
    _create_archive(dist_root, archive_path)

    size_mb = archive_path.stat().st_size / (1024 * 1024)
    print(f"Build complete: {dist_exe}")
    print(f"Release archive: {archive_path} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
