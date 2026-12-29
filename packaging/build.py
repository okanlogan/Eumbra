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
import time
import zipfile
from pathlib import Path

PACKAGING_DIR = Path(__file__).resolve().parent
ROOT = PACKAGING_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import APP_VERSION  # noqa: E402
from backend.core.pdf_manual import generate_command_reference_pdf  # noqa: E402
from backend.platform_support import usalign_binary_name  # noqa: E402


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


def resolve_installer_name(tag: str) -> str:
    """Return the Windows installer asset filename (without .exe) for the given tag."""
    clean_tag = tag.strip()
    if not clean_tag.startswith("v"):
        clean_tag = f"v{clean_tag}"
    return f"Eumbra-{clean_tag}-win64-setup"


def find_iscc(env: dict[str, str] | None = None) -> Path | None:
    """Locate Inno Setup 6's ISCC.exe (PATH, per-user install, Program Files, $ISCC override)."""
    env = dict(os.environ if env is None else env)
    override = (env.get("ISCC") or "").strip().strip('"')
    if override and Path(override).is_file():
        return Path(override)
    on_path = shutil.which("ISCC.exe") or shutil.which("iscc")
    if on_path:
        return Path(on_path)
    candidates: list[Path] = []
    local = env.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    candidates += [
        Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(env.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def build_windows_installer(
    tag: str, dist_root: Path, release_dir: Path, iscc: Path | None = None
) -> Path | None:
    """Compile packaging/eumbra.iss into release/Eumbra-<tag>-win64-setup.exe. None if ISCC is missing."""
    iscc = iscc or find_iscc()
    if iscc is None:
        print(
            "  ISCC.exe (Inno Setup 6) not found on PATH, in %LOCALAPPDATA%\\Programs\\Inno Setup 6, or in "
            "Program Files; skipping the installer (the portable .zip is unaffected). "
            "Install Inno Setup 6 or set ISCC=<path>.",
        )
        return None
    base = resolve_installer_name(tag)
    out = release_dir / f"{base}.exe"
    if out.exists():
        out.unlink()
    cmd = [
        str(iscc),
        "/Qp",
        f"/DMyAppVersion={APP_VERSION}",
        f"/DMyOutputBase={base}",
        f"/DMySourceDir={dist_root}",
        f"/DMyOutputDir={release_dir}",
        str(PACKAGING_DIR / "eumbra.iss"),
    ]
    print(f"  Using {iscc}")
    subprocess.run(cmd, cwd=PACKAGING_DIR, check=True)
    if not out.is_file():
        raise RuntimeError(f"Inno Setup finished but {out} is missing")
    return out


def resolve_native_installer_filename(tag: str, platform: str = sys.platform) -> str | None:
    """Native installer asset for the OS: Windows setup.exe, macOS .dmg, Linux .deb (None otherwise)."""
    clean_tag = tag.strip()
    if not clean_tag.startswith("v"):
        clean_tag = f"v{clean_tag}"
    if platform == "win32":
        return f"{resolve_installer_name(clean_tag)}.exe"
    if platform == "darwin":
        return f"Eumbra-{clean_tag}-macos-arm64.dmg"
    if platform.startswith("linux"):
        return f"Eumbra-{clean_tag}-linux-x64.deb"
    return None


# --------------------------------------------------------------------------- macOS .dmg


def stage_dmg_tree(app_bundle: Path, stage_dir: Path) -> Path:
    """Drag-and-drop layout: `Eumbra.app` plus an `Applications` -> /Applications symlink."""
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)
    target = stage_dir / "Eumbra.app"
    ditto_bin = Path("/usr/bin/ditto")
    if ditto_bin.exists():
        # ditto keeps symlinks, extended attributes and the code signature intact.
        subprocess.run([str(ditto_bin), str(app_bundle), str(target)], check=True)
    else:
        shutil.copytree(app_bundle, target, symlinks=True)
    os.symlink("/Applications", stage_dir / "Applications")
    return stage_dir


def build_macos_dmg(tag: str, app_bundle: Path, release_dir: Path, work_dir: Path | None = None) -> Path | None:
    """Create release/Eumbra-<tag>-macos-arm64.dmg (compressed UDZO) with the built-in `hdiutil`."""
    hdiutil = shutil.which("hdiutil") or ("/usr/bin/hdiutil" if Path("/usr/bin/hdiutil").exists() else None)
    if not hdiutil:
        print("  hdiutil not found (macOS only); skipping the .dmg (the portable .zip is unaffected).")
        return None
    if not (app_bundle / "Contents" / "Info.plist").is_file():
        raise RuntimeError(f"App bundle missing or incomplete: {app_bundle}")
    out = release_dir / resolve_native_installer_filename(tag, "darwin")
    if out.exists():
        out.unlink()
    stage = stage_dmg_tree(app_bundle, (work_dir or ROOT / "build") / "dmg_staging")
    cmd = [
        hdiutil, "create",
        "-volname", "Eumbra",
        "-srcfolder", str(stage),
        "-fs", "HFS+",
        "-format", "UDZO",
        "-imagekey", "zlib-level=9",
        "-ov",
        str(out),
    ]
    # hdiutil occasionally fails with "Resource busy" on CI runners; retry a few times.
    for attempt in range(1, 4):
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0 and out.is_file():
            break
        print(f"  hdiutil create failed (attempt {attempt}/3): {proc.stderr.strip() or proc.stdout.strip()}")
        time.sleep(3 * attempt)
    else:
        raise RuntimeError("hdiutil create failed after 3 attempts")
    shutil.rmtree(stage, ignore_errors=True)
    return out


# --------------------------------------------------------------------------- Linux .deb

DEB_PACKAGE = "eumbra"
DEB_INSTALL_DIR = "/opt/eumbra"
DEB_MIME_TYPE = "application/x-eumbra"
# The oldest supported distribution is Ubuntu 22.04. Release packages are built there: a program runs on newer systems
# than the one it was built on, not on older ones.
LINUX_LIMITS = {"GLIBC": (2, 35), "GLIBCXX": (3, 4, 30), "CXXABI": (1, 3, 13)}
# Never packed (eumbra.spec). The system's graphics driver is loaded into the program and needs its own, newer versions of
# these. With the copies from Ubuntu 22.04 the window does not open on Ubuntu 24.04.
LINUX_SYSTEM_LIBRARIES = ("libgbm.so.1", "libstdc++.so.6", "libgcc_s.so.1")
# Never packed either (eumbra.spec). Only Python's readline module needs them, for a command prompt, which Eumbra does not
# have. A program that a user's script starts inherits the library path of the package. Bash of Arch Linux and openSUSE
# would then load this older readline and not start.
LINUX_UNUSED_LIBRARIES = ("libreadline.so.8", "libtinfo.so.6")
# What the package takes from the system: the libraries above and those that PyInstaller never copies (libgl1, libegl1,
# libxcb1, libxcb-dri3-0), the keyboard tables (xkb-data), and the font configuration, which brings a font. Without the
# last one the window stays empty. All other distributions have the same libraries under other package names
# (scripts/check_clean_linux.py). libva and libpulse are missing on purpose: only QtMultimedia needs them, which Eumbra
# does not use.
DEB_DEPENDS = ("libgl1", "libegl1", "libgbm1", "libstdc++6", "libgcc-s1", "libxcb1", "libxcb-dri3-0", "xkb-data", "fontconfig-config")
DEB_DEFAULT_MAINTAINER = "Okan Logan Van Nieuwenhove <okanlogan@users.noreply.github.com>"

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Version=1.5
Name=Eumbra
GenericName=Structural Bioinformatics Workbench
Comment=Fovea 3D molecular workbench and multimeric structure benchmarking
Exec=/usr/bin/eumbra %f
TryExec=/usr/bin/eumbra
Icon=eumbra
Terminal=false
Categories=Science;Biology;Chemistry;Education;
Keywords=protein;structure;PDB;mmCIF;TM-score;RMSD;
MimeType={mime};
StartupNotify=true
"""

MIME_XML = """<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="{mime}">
    <comment>Eumbra session</comment>
    <icon name="eumbra"/>
    <glob pattern="*.eumbra" weight="80"/>
  </mime-type>
</mime-info>
"""

LAUNCHER_SCRIPT = """#!/bin/sh
# Eumbra launcher: forwards every argument, e.g. `eumbra file.eumbra` or `eumbra --smoke-test`.
exec {install_dir}/Eumbra "$@"
"""


def required_glibc(folder: Path) -> str:
    """Newest glibc version that a program or library in the folder needs, "" if none needs one."""
    from scripts.native_validation import binaries

    version = binaries.oldest_glibc(folder / name for name, archs in binaries.scan(folder).items() if archs)
    return "" if version == "0.0" else version


def _debian_version(version: str) -> str:
    """Debian-sortable version: `0.3.3` stays, `0.4.0-rc1` -> `0.4.0~rc1` (pre-releases sort first)."""
    return version.strip().lstrip("v").replace("-", "~")


def _deb_control(version: str, installed_kb: int, maintainer: str, glibc: str = "") -> str:
    depends = ([f"libc6 (>= {glibc})"] if glibc else []) + list(DEB_DEPENDS)
    return (
        f"Package: {DEB_PACKAGE}\n"
        f"Version: {_debian_version(version)}\n"
        "Section: science\n"
        "Priority: optional\n"
        "Architecture: amd64\n"
        f"Maintainer: {maintainer}\n"
        f"Installed-Size: {installed_kb}\n"
        f"Depends: {', '.join(depends)}\n"
        "Homepage: https://github.com/okanlogan/Eumbra\n"
        "Description: Structural bioinformatics desktop workbench\n"
        " Eumbra bundles the Fovea 3D molecular workbench (PyMOL-style console,\n"
        " undo/redo, .eumbra sessions), live Fovea Plots (Ramachandran, contact maps,\n"
        " pLDDT/B-factor and SASA profiles) and multimeric batch benchmarking\n"
        " (USalign TM-score, float64 Kabsch RMSD, Shrake-Rupley SASA).\n"
        " .\n"
        " Installed to /opt/eumbra; user data lives in ~/.local/share/eumbra.\n"
    )


def stage_deb_tree(
    dist_root: Path,
    stage_dir: Path,
    version: str,
    icon_png: Path,
    maintainer: str | None = None,
) -> Path:
    """Lay out the .deb payload (dpkg-deb input) under stage_dir.

    /opt/eumbra/{Eumbra,_internal}, /usr/bin/eumbra (sh launcher passing "$@"),
    /usr/share/applications/eumbra.desktop, /usr/share/mime/packages/eumbra.xml and hicolor icons.
    Permissions are normalised: directories and executables 0755, everything else 0644
    (executable bits of bundled helpers such as QtWebEngineProcess / USalign are preserved).
    """
    from PIL import Image

    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    opt = stage_dir / DEB_INSTALL_DIR.lstrip("/")
    shutil.copytree(dist_root, opt, symlinks=True)

    exec_paths: set[Path] = set()
    for p in opt.rglob("*"):
        if p.is_file() and not p.is_symlink() and os.access(p, os.X_OK) and sys.platform != "win32":
            exec_paths.add(p)
    exec_paths.add(opt / "Eumbra")
    bundled_bin = opt / "_internal" / "bin"
    if bundled_bin.is_dir():
        exec_paths.update(p for p in bundled_bin.iterdir() if p.is_file() and p.name != ".gitkeep")

    launcher = stage_dir / "usr" / "bin" / "eumbra"
    launcher.parent.mkdir(parents=True)
    launcher.write_text(LAUNCHER_SCRIPT.format(install_dir=DEB_INSTALL_DIR), encoding="utf-8", newline="\n")
    exec_paths.add(launcher)

    share = stage_dir / "usr" / "share"
    (share / "applications").mkdir(parents=True)
    (share / "applications" / "eumbra.desktop").write_text(
        DESKTOP_ENTRY.format(mime=DEB_MIME_TYPE), encoding="utf-8", newline="\n"
    )
    (share / "mime" / "packages").mkdir(parents=True)
    (share / "mime" / "packages" / "eumbra.xml").write_text(
        MIME_XML.format(mime=DEB_MIME_TYPE), encoding="utf-8", newline="\n"
    )
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    with Image.open(icon_png) as img:
        for size in (256, 512):
            icon_dir = share / "icons" / "hicolor" / f"{size}x{size}" / "apps"
            icon_dir.mkdir(parents=True)
            img.convert("RGBA").resize((size, size), resampling).save(icon_dir / "eumbra.png", format="PNG")

    installed_kb = sum(p.stat().st_size for p in stage_dir.rglob("*") if p.is_file() and not p.is_symlink()) // 1024
    debian = stage_dir / "DEBIAN"
    debian.mkdir()
    (debian / "control").write_text(
        _deb_control(version, max(1, installed_kb), maintainer or os.environ.get("EUMBRA_DEB_MAINTAINER") or DEB_DEFAULT_MAINTAINER, required_glibc(opt)),
        encoding="utf-8",
        newline="\n",
    )

    for p in [stage_dir, *stage_dir.rglob("*")]:
        if p.is_symlink():
            continue
        if p.is_dir():
            p.chmod(0o755)
        else:
            p.chmod(0o755 if p in exec_paths else 0o644)
    return stage_dir


def build_linux_deb(tag: str, dist_root: Path, release_dir: Path, work_dir: Path | None = None) -> Path | None:
    """Build release/Eumbra-<tag>-linux-x64.deb with `dpkg-deb --build` (root-owned, xz)."""
    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        print("  dpkg-deb not found; skipping the .deb (the portable .tar.gz is unaffected).")
        return None
    out = release_dir / resolve_native_installer_filename(tag, "linux")
    if out.exists():
        out.unlink()
    stage = stage_deb_tree(
        dist_root,
        (work_dir or ROOT / "build") / "deb_staging",
        APP_VERSION,
        PACKAGING_DIR / "assets" / "eumbra_icon.png",
    )
    subprocess.run([dpkg_deb, "--root-owner-group", "-Zxz", "--build", str(stage), str(out)], check=True)
    shutil.rmtree(stage, ignore_errors=True)
    return out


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


def _plain_permissions(member: tarfile.TarInfo) -> tarfile.TarInfo:
    """As in the .deb: owned by root, changed only by its owner, whatever the settings of the build machine are."""
    member.uid = member.gid = 0
    member.uname = member.gname = "root"
    member.mode = 0o755 if member.isdir() or member.mode & stat.S_IXUSR else 0o644
    return member


def _create_archive(dist_root: Path, archive_path: Path) -> None:
    if archive_path.exists():
        archive_path.unlink()

    if archive_path.name.endswith(".tar.gz"):
        with tarfile.open(archive_path, "w:gz") as tf:
            tf.add(dist_root, arcname="Eumbra", recursive=True, filter=_plain_permissions)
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


def check_window_libraries(resources: Path, release: bool) -> None:
    """PyInstaller only warns if a library of Qt's window plugin is missing. The package then ends before its window opens."""
    if not sys.platform.startswith("linux"):
        return
    from scripts.native_validation import binaries

    missing = sorted({name for names in binaries.missing_window_libraries(resources).values() for name in names})
    if not missing:
        return
    message = (f"The package cannot open a window. Missing on this computer: {', '.join(missing)}. "
               "The Linux step of .github/workflows/release.yml lists the packages that a build needs.")
    if release:
        raise RuntimeError(message)
    print(f"  WARNING: {message}")


def check_linux_baseline(package: Path, release: bool) -> None:
    """Every file must run on Ubuntu 22.04, and libraries that clash with those of newer systems must not be in the package."""
    if not sys.platform.startswith("linux"):
        return
    from scripts.native_validation import binaries

    files = [package / name for name, archs in binaries.scan(package).items() if archs]
    problems = [f"{f.relative_to(package)} must come from the user's system" for f in files if f.name in LINUX_SYSTEM_LIBRARIES]
    problems += [f"{f.relative_to(package)} keeps programs of newer systems from starting" for f in files if f.name in LINUX_UNUSED_LIBRARIES]
    for prefix, limit in LINUX_LIMITS.items():
        name = "glibc " if prefix == "GLIBC" else f"{prefix}_"
        problems += [f"{name}{'.'.join(map(str, version))} is needed by {f.relative_to(package)}" for f, version in binaries.newest_version(files, prefix).items() if version > limit]
    if not problems:
        return
    message = f"The package does not run on every supported Linux system. {'; '.join(sorted(problems)[:20])}. Build it on Ubuntu 22.04, the oldest one, as release.yml does."
    if release:
        raise RuntimeError(message)
    print(f"  WARNING: {message}")


def _clean_stale_build_dir(stale_dir: Path) -> None:
    """Safely remove a stale build/dist directory without half-wiping locked bundles."""
    if stale_dir.parent.exists():
        for leftover in stale_dir.parent.glob(f".{stale_dir.name}_removing_*"):
            shutil.rmtree(leftover, ignore_errors=True)
    if not stale_dir.exists():
        return
    if stale_dir.parent == ROOT / "dist":
        tmp_trash = stale_dir.with_name(f".{stale_dir.name}_removing_{int(time.time() * 1000)}")
        try:
            stale_dir.rename(tmp_trash)
        except OSError as exc:
            raise RuntimeError(
                f"Cannot clean {stale_dir}: a file inside it is locked (close any running Eumbra instance and re-run build.py)."
            ) from exc
        shutil.rmtree(tmp_trash, ignore_errors=True)
        return
    shutil.rmtree(stale_dir, ignore_errors=True)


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
        "--skip-installer",
        action="store_true",
        help="Do not build the native installer (Windows setup.exe, macOS .dmg, Linux .deb); portable archive only",
    )
    parser.add_argument(
        "--release",
        action="store_true",
        help="Stop if the package would lack Reduce, Probe or a library its window needs, or would not run on the oldest supported Linux, instead of only saying so",
    )
    parser.add_argument(
        "--icons-only",
        action="store_true",
        help="Generate cross-platform application icons and exit",
    )
    args = parser.parse_args(argv)

    print("[0/5] Generating cross-platform icons from packaging/assets/eumbra_icon.jpg...")
    ensure_icons(ROOT)
    if args.icons_only:
        return 0

    usalign_name = usalign_binary_name()
    from backend.engines.usalign_distribution import verify_distribution, verify_packaged_binary

    if not (ROOT / "bin" / usalign_name).is_file():
        raise RuntimeError(
            f"bin/{usalign_name} is missing, so the package could not compute TM-scores. "
            "Compile the pinned sources with: python scripts/bundle_engines.py"
        )

    verify_distribution(ROOT / "bin" / usalign_name)
    from backend.engines import molprobity

    with_molprobity = molprobity.verify_distribution(ROOT / "bin")
    if not with_molprobity:
        message = ("Reduce and Probe are not in bin/. The package will have no MolProbity Clashscore. Build them with: "
                   "python scripts/bundle_engines.py")
        if args.release:
            raise RuntimeError(message)
        print(f"  {message}")
    frontend_dir = ROOT / "frontend"
    old_pdf = ROOT / "docs" / "Cherry_Command_Reference.pdf"
    if old_pdf.exists():
        old_pdf.unlink(missing_ok=True)

    pdf_path = ROOT / "docs" / "Eumbra_Command_Reference.pdf"
    print(f"[1/5] Verifying Command Reference PDF ({pdf_path.name})...")
    generate_command_reference_pdf(pdf_path)

    print("[2/5] Building React frontend...")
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
        _clean_stale_build_dir(stale_dir)

    release_dir = ROOT / "release"
    if release_dir.exists():
        for stale_zip in release_dir.glob("Cherry-*"):
            stale_zip.unlink(missing_ok=True)

    print("[3/5] Packaging standalone executable with PyInstaller...")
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
    if not (internal_dir / "bin" / usalign_name).is_file():
        raise RuntimeError(f"Bundled bin/{usalign_name} missing from _internal")
    verify_packaged_binary(ROOT / "bin" / usalign_name, internal_dir / "bin" / usalign_name)
    if sys.platform == "darwin":
        app_bin = ROOT / "dist" / "Eumbra.app" / "Contents" / "Frameworks" / "bin"
        verify_packaged_binary(ROOT / "bin" / usalign_name, app_bin / usalign_name)
    if with_molprobity:
        for folder in (internal_dir / "bin", *([app_bin] if sys.platform == "darwin" else [])):
            molprobity.verify_packaged(ROOT / "bin", folder)
    check_window_libraries(internal_dir, args.release)
    check_linux_baseline(internal_dir.parent, args.release)
    blosum62 = internal_dir / "Bio" / "Align" / "substitution_matrices" / "data" / "BLOSUM62"
    if not blosum62.is_file():
        raise RuntimeError(f"Bundled Biopython substitution matrix missing from _internal: {blosum62}")
    top8000_dir = internal_dir / "backend" / "data" / "top8000"
    for rama_asset in (
        "rama8000-general-noGPIVpreP.data",
        "rama8000-gly-sym.data",
        "rama8000-transpro.data",
        "rama8000-cispro.data",
        "rama8000-prepro-noGP.data",
        "rama8000-ileval-nopreP.data",
        "PROVENANCE.json",
        "LICENSE.md",
    ):
        if not (top8000_dir / rama_asset).is_file():
            raise RuntimeError(f"Bundled Top8000 asset missing from _internal: {top8000_dir / rama_asset}")
    if (internal_dir / "sample_data").exists():
        raise RuntimeError("sample_data must not be bundled into dist/Eumbra")

    _ensure_unix_executables(dist_root, dist_exe)

    archive_name = resolve_release_archive_name(args.tag)
    print(f"[4/5] Creating release archive {archive_name}...")
    release_dir.mkdir(parents=True, exist_ok=True)
    archive_path = release_dir / archive_name
    _create_archive(dist_root, archive_path)

    installer_path: Path | None = None
    installer_name = resolve_native_installer_filename(args.tag)
    if installer_name is None:
        pass
    elif args.skip_installer:
        print(f"[5/5] Skipping native installer {installer_name} (--skip-installer).")
    elif sys.platform == "win32":
        print(f"[5/5] Compiling Windows installer {installer_name} (Inno Setup)...")
        installer_path = build_windows_installer(args.tag, dist_root, release_dir)
    elif sys.platform == "darwin":
        print(f"[5/5] Creating macOS disk image {installer_name} (hdiutil, UDZO)...")
        installer_path = build_macos_dmg(args.tag, ROOT / "dist" / "Eumbra.app", release_dir)
    else:
        print(f"[5/5] Building Debian package {installer_name} (dpkg-deb)...")
        installer_path = build_linux_deb(args.tag, dist_root, release_dir)

    size_mb = archive_path.stat().st_size / (1024 * 1024)
    print(f"Build complete: {dist_exe}")
    print(f"Release archive: {archive_path} ({size_mb:.1f} MB)")
    if installer_path is not None:
        print(f"Native installer: {installer_path} ({installer_path.stat().st_size / (1024 * 1024):.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
