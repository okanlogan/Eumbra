"""Build script to compile frontend assets, package Eumbra standalone bundle, and create release archive."""

from __future__ import annotations

import argparse
import io
import os
import shutil
import stat
import struct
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


def _write_icns_from_png_chunks(img, out_path: Path) -> None:
    """Write a PNG-compressed Apple .icns bundle cleanly on non-macOS hosts."""
    chunks: list[bytes] = []
    for ostype, size in (
        (b"icp4", 16),
        (b"icp5", 32),
        (b"icp6", 64),
        (b"ic07", 128),
        (b"ic08", 256),
        (b"ic09", 512),
        (b"ic10", 1024),
    ):
        resized = img.resize((size, size))
        buf = io.BytesIO()
        resized.save(buf, format="PNG")
        png_bytes = buf.getvalue()
        chunks.append(ostype + struct.pack(">I", 8 + len(png_bytes)) + png_bytes)
    body = b"".join(chunks)
    out_path.write_bytes(b"icns" + struct.pack(">I", 8 + len(body)) + body)


def make_transparent_logo(rgba, size: int = 256, lo: float = 12.0, hi: float = 48.0):
    """Key out the flat dark backdrop of the icon artwork into a transparent RGBA logo.

    The backdrop colour is the median of the border pixels. Every pixel close to it becomes
    transparent (including the backdrop enclosed by the outer ring); pixels in the [lo, hi]
    colour-distance band get partial alpha and are colour-decontaminated, so anti-aliased
    edges show no dark fringe. The result is cropped to the artwork and padded to a square.
    """
    import numpy as np
    from PIL import Image

    arr = np.asarray(rgba.convert("RGB"), dtype=np.float32)
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
    bg = np.median(border, axis=0)
    dist = np.sqrt(((arr - bg) ** 2).sum(axis=2))
    alpha = np.clip((dist - lo) / (hi - lo), 0.0, 1.0)

    safe_a = np.maximum(alpha, 1e-3)[..., None]
    rgb = np.clip((arr - bg * (1.0 - alpha[..., None])) / safe_a, 0.0, 255.0)
    out = np.dstack([rgb, alpha * 255.0]).round().astype(np.uint8)
    out[alpha <= 0.0] = 0  # fully transparent pixels carry no colour

    img = Image.fromarray(out, mode="RGBA")
    bbox = img.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if bbox:
        img = img.crop(bbox)
    side = int(max(img.size) * 1.06) + 2
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(img, ((side - img.size[0]) // 2, (side - img.size[1]) // 2))
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    return canvas.resize((size, size), resampling)


def ensure_icons(root: Path = ROOT) -> dict[str, Path]:
    """Generate .png, .ico, .icns, favicon.png and the transparent sidebar logo from eumbra_icon.jpg."""
    from PIL import Image

    assets_dir = root / "packaging" / "assets"
    src_jpg = assets_dir / "eumbra_icon.jpg"
    if not src_jpg.is_file():
        raise FileNotFoundError(f"Source icon missing: {src_jpg}")

    assets_dir.mkdir(parents=True, exist_ok=True)
    png_path = assets_dir / "eumbra_icon.png"
    ico_path = assets_dir / "eumbra.ico"
    icns_path = assets_dir / "eumbra.icns"
    public_dir = root / "frontend" / "public"
    public_dir.mkdir(parents=True, exist_ok=True)
    favicon_path = public_dir / "favicon.png"
    logo_path = public_dir / "eumbra-logo.png"

    resampling = getattr(Image, "Resampling", Image).LANCZOS
    with Image.open(src_jpg) as raw_img:
        rgba = raw_img.convert("RGBA")
        w, h = rgba.size
        if w != h:
            side = min(w, h)
            left = (w - side) // 2
            top = (h - side) // 2
            rgba = rgba.crop((left, top, left + side, top + side))

        rgba_512 = rgba.resize((512, 512), resampling)
        rgba_512.save(png_path, format="PNG")

        rgba_256 = rgba.resize((256, 256), resampling)
        rgba_256.save(
            ico_path,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
        rgba_256.save(favicon_path, format="PNG")

        make_transparent_logo(rgba).save(logo_path, format="PNG")

        rgba_1024 = rgba.resize((1024, 1024), resampling)
        try:
            rgba_1024.save(icns_path, format="ICNS")
        except Exception:
            _write_icns_from_png_chunks(rgba_1024, icns_path)

    return {
        "png": png_path,
        "ico": ico_path,
        "icns": icns_path,
        "favicon": favicon_path,
        "logo": logo_path,
    }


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
    parser.add_argument(
        "--icons-only",
        action="store_true",
        help="Generate cross-platform application icons and exit",
    )
    args = parser.parse_args(argv)

    print("[0/4] Generating cross-platform icons from packaging/assets/eumbra_icon.jpg...")
    ensure_icons(ROOT)
    if args.icons_only:
        return 0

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
