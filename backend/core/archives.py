"""Safe archive detection and extraction for Batch Analysis."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from typing import Callable, Literal
import zipfile

from ..engines.base import subprocess_hidden_kwargs

ArchiveKind = Literal["zip", "tar", "7z", "rar"]


class ArchiveError(ValueError):
    """Raised when an archive cannot be validated, supported, or safely extracted."""


# Check compound tar extensions before plain .tar/.zip/.7z/.rar and always
# check these BEFORE treating a trailing .gz as a single-file structure.
_ARCHIVE_KIND_SUFFIXES: tuple[tuple[str, ArchiveKind], ...] = (
    (".tar.gz", "tar"),
    (".tar.bz2", "tar"),
    (".tar.xz", "tar"),
    (".tgz", "tar"),
    (".tbz2", "tar"),
    (".txz", "tar"),
    (".tar", "tar"),
    (".zip", "zip"),
    (".7z", "7z"),
    (".rar", "rar"),
)

ARCHIVE_EXTENSIONS: tuple[str, ...] = (
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tbz2",
    ".tar.xz",
    ".txz",
    ".tar",
    ".zip",
    ".7z",
    ".rar",
)

SUPPORTED_ARCHIVE_FORMATS_LABEL = (
    ".zip, .tar.gz, .tgz, .tar.bz2, .tbz2, .tar.xz, .txz, .tar, .7z, .rar"
)


def detect_archive_kind(filename: str | Path) -> ArchiveKind | None:
    """Return the archive kind for a filename or path, or None if not an archive.

    Compound archive extensions such as ``.tar.gz`` are matched here so callers
    can distinguish them from single gzip-compressed structure files (``.pdb.gz``).
    """
    name = (filename.name if isinstance(filename, Path) else str(filename).strip()).lower()
    if not name:
        return None
    for ext, kind in _ARCHIVE_KIND_SUFFIXES:
        if name.endswith(ext):
            return kind
    return None


def is_archive_file(filename: str | Path) -> bool:
    """Return True if the filename has a supported compressed archive extension."""
    return detect_archive_kind(filename) is not None


def _safe_member_target(dest_dir: Path, member_name: str) -> Path:
    """Resolve *member_name* inside *dest_dir*, rejecting traversal or absolute paths."""
    raw = member_name.replace("\\", "/").lstrip("\x00")
    if not raw:
        raise ArchiveError("Archive contains an empty member path.")
    # Reject Windows drive letters (e.g. C:foo) or leading slashes/UNC paths
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise ArchiveError(f"Unsafe archive entry path rejected: {member_name!r}")
    parts = [p for p in raw.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ArchiveError(f"Unsafe archive entry path rejected: {member_name!r}")
    dest_root = dest_dir.resolve()
    target = (dest_root / "/".join(parts)).resolve() if parts else dest_root
    if target != dest_root and dest_root not in target.parents:
        raise ArchiveError(f"Unsafe archive entry path rejected: {member_name!r}")
    return target


def _extract_zip(archive_path: Path, dest_dir: Path) -> None:
    """Extract a ZIP archive safely using stdlib zipfile."""
    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                # Reject Unix symlinks (mode 0120000 stored in external_attr >> 16)
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ArchiveError(
                        f"Symlink entry inside archive is not allowed: {info.filename!r}"
                    )
                target = _safe_member_target(dest_dir, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    except ArchiveError:
        raise
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError) as exc:
        raise ArchiveError(f"Failed to read ZIP archive '{archive_path.name}': {exc}") from exc


def _extract_tar(archive_path: Path, dest_dir: Path) -> None:
    """Extract .tar / .tar.gz / .tgz / .tar.bz2 / .tbz2 / .tar.xz / .txz safely."""
    try:
        with tarfile.open(archive_path, "r:*") as tf:
            members = tf.getmembers()
            for member in members:
                if member.issym() or member.islnk():
                    raise ArchiveError(
                        f"Symlink or hardlink entry inside archive is not allowed: {member.name!r}"
                    )
                if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    raise ArchiveError(
                        f"Special device entry inside archive is not allowed: {member.name!r}"
                    )
                target = _safe_member_target(dest_dir, member.name)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isreg():
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
    except ArchiveError:
        raise
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ArchiveError(f"Failed to extract TAR archive '{archive_path.name}': {exc}") from exc


def _list_and_validate_cli_archive_entries(
    entries: list[str], dest_dir: Path, archive_name: str
) -> None:
    """Validate relative member names reported by an external CLI archiver before extracting."""
    for raw in entries:
        line = raw.strip()
        if not line:
            continue
        _safe_member_target(dest_dir, line)
        if os.path.isabs(line):
            raise ArchiveError(f"Unsafe archive entry path in '{archive_name}': {line!r}")


def _find_bsdtar() -> str | None:
    """Return path to bsdtar (libarchive tar, e.g. Windows System32 tar.exe) if available."""
    tar_exe = shutil.which("tar")
    if not tar_exe:
        return None
    try:
        res = subprocess.run(
            [tar_exe, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            **subprocess_hidden_kwargs(),
        )
        ver = f"{res.stdout}\n{res.stderr}".lower()
        if "bsdtar" in ver or "libarchive" in ver:
            return tar_exe
    except Exception:
        return None
    return None


def _run_bsdtar_extract(tar_exe: str, archive_path: Path, dest_dir: Path) -> None:
    """List, validate against traversal/symlinks, and extract via bsdtar."""
    try:
        list_res = subprocess.run(
            [tar_exe, "-tvf", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=60,
            **subprocess_hidden_kwargs(),
        )
    except Exception as exc:
        raise ArchiveError(f"Failed to inspect '{archive_path.name}' with tar: {exc}") from exc

    if list_res.returncode != 0:
        err = (list_res.stderr or list_res.stdout or "Unknown error").strip()
        raise ArchiveError(f"Failed to inspect '{archive_path.name}': {err}")

    # tar -tvf emits permission bits in col 0 (e.g. 'lrwxr-xr-x' for symlinks, 'hrw...' for hardlinks)
    # and filenames; also obtain raw filenames cleanly via tar -tf.
    for line in (list_res.stdout or "").splitlines():
        stripped = line.lstrip()
        if stripped.startswith("l") or stripped.startswith("h"):
            raise ArchiveError(
                f"Symlink or hardlink entry inside '{archive_path.name}' is not allowed."
            )

    names_res = subprocess.run(
        [tar_exe, "-tf", str(archive_path)],
        capture_output=True,
        text=True,
        timeout=60,
        **subprocess_hidden_kwargs(),
    )
    if names_res.returncode != 0:
        err = (names_res.stderr or names_res.stdout or "Unknown error").strip()
        raise ArchiveError(f"Failed to list entries in '{archive_path.name}': {err}")
    _list_and_validate_cli_archive_entries(
        (names_res.stdout or "").splitlines(), dest_dir, archive_path.name
    )

    ext_res = subprocess.run(
        [tar_exe, "-xf", str(archive_path), "-C", str(dest_dir)],
        capture_output=True,
        text=True,
        timeout=120,
        **subprocess_hidden_kwargs(),
    )
    if ext_res.returncode != 0:
        err = (ext_res.stderr or ext_res.stdout or "Unknown error").strip()
        raise ArchiveError(f"Failed to extract '{archive_path.name}': {err}")


def _extract_7z(archive_path: Path, dest_dir: Path) -> None:
    """Extract a .7z archive via py7zr if installed, else bsdtar or 7z/7za CLI."""
    try:
        import py7zr  # type: ignore[import-not-found]
    except ImportError:
        py7zr = None

    if py7zr is not None:
        try:
            with py7zr.SevenZipFile(archive_path, mode="r") as sz:
                for name in sz.getnames():
                    _safe_member_target(dest_dir, name)
                sz.extractall(path=dest_dir)
            return
        except ArchiveError:
            raise
        except Exception as exc:
            raise ArchiveError(f"Failed to extract 7z archive '{archive_path.name}': {exc}") from exc

    bsdtar = _find_bsdtar()
    if bsdtar:
        _run_bsdtar_extract(bsdtar, archive_path, dest_dir)
        return

    seven_z = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz")
    if seven_z:
        list_res = subprocess.run(
            [seven_z, "l", "-slt", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=60,
            **subprocess_hidden_kwargs(),
        )
        if list_res.returncode != 0:
            err = (list_res.stderr or list_res.stdout or "Unknown error").strip()
            raise ArchiveError(f"Failed to inspect '{archive_path.name}': {err}")
        paths = [
            ln.split("=", 1)[1].strip()
            for ln in (list_res.stdout or "").splitlines()
            if ln.startswith("Path = ")
        ]
        # First "Path =" is the archive itself; validate remaining member paths.
        _list_and_validate_cli_archive_entries(paths[1:], dest_dir, archive_path.name)
        ext_res = subprocess.run(
            [seven_z, "x", "-y", f"-o{dest_dir}", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        if ext_res.returncode != 0:
            err = (ext_res.stderr or ext_res.stdout or "Unknown error").strip()
            raise ArchiveError(f"Failed to extract '{archive_path.name}': {err}")
        return

    raise ArchiveError(
        f"Cannot extract '{archive_path.name}': no .7z extractor is available on this system. "
        "Please install '7z' (p7zip) or 'py7zr', or convert the archive to .zip or .tar.gz."
    )


def _extract_rar(archive_path: Path, dest_dir: Path) -> None:
    """Extract a .rar archive via rarfile, bsdtar, unrar, unar, or 7z, else error clearly."""
    try:
        import rarfile  # type: ignore[import-not-found]
    except ImportError:
        rarfile = None

    if rarfile is not None:
        try:
            with rarfile.RarFile(archive_path) as rf:
                for info in rf.infolist():
                    if getattr(info, "is_symlink", lambda: False)():
                        raise ArchiveError(
                            f"Symlink entry inside archive is not allowed: {info.filename!r}"
                        )
                    _safe_member_target(dest_dir, info.filename)
                rf.extractall(path=dest_dir)
            return
        except ArchiveError:
            raise
        except Exception as exc:
            # If Python rarfile failed solely because unrar binary is missing, try bsdtar/CLI next.
            if "Cannot find working tool" not in str(exc) and "RarCannotExec" not in type(exc).__name__:
                raise ArchiveError(
                    f"Failed to extract RAR archive '{archive_path.name}': {exc}"
                ) from exc

    unrar = shutil.which("unrar")
    if unrar:
        list_res = subprocess.run(
            [unrar, "lb", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=60,
            **subprocess_hidden_kwargs(),
        )
        if list_res.returncode != 0:
            err = (list_res.stderr or list_res.stdout or "Unknown error").strip()
            raise ArchiveError(f"Failed to inspect '{archive_path.name}': {err}")
        _list_and_validate_cli_archive_entries(
            (list_res.stdout or "").splitlines(), dest_dir, archive_path.name
        )
        ext_res = subprocess.run(
            [unrar, "x", "-o+", "-y", str(archive_path), str(dest_dir) + os.sep],
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        if ext_res.returncode != 0:
            err = (ext_res.stderr or ext_res.stdout or "Unknown error").strip()
            raise ArchiveError(f"Failed to extract '{archive_path.name}': {err}")
        return

    unar = shutil.which("unar")
    if unar:
        lsar = shutil.which("lsar")
        if lsar:
            list_res = subprocess.run(
                [lsar, str(archive_path)],
                capture_output=True,
                text=True,
                timeout=60,
                **subprocess_hidden_kwargs(),
            )
            if list_res.returncode == 0:
                _list_and_validate_cli_archive_entries(
                    (list_res.stdout or "").splitlines()[1:], dest_dir, archive_path.name
                )
        ext_res = subprocess.run(
            [unar, "-f", "-o", str(dest_dir), str(archive_path)],
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        if ext_res.returncode != 0:
            err = (ext_res.stderr or ext_res.stdout or "Unknown error").strip()
            raise ArchiveError(f"Failed to extract '{archive_path.name}': {err}")
        return

    bsdtar = _find_bsdtar()
    if bsdtar:
        _run_bsdtar_extract(bsdtar, archive_path, dest_dir)
        return

    seven_z = shutil.which("7z") or shutil.which("7zz")
    if seven_z:
        list_res = subprocess.run(
            [seven_z, "l", "-slt", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=60,
            **subprocess_hidden_kwargs(),
        )
        if list_res.returncode == 0:
            paths = [
                ln.split("=", 1)[1].strip()
                for ln in (list_res.stdout or "").splitlines()
                if ln.startswith("Path = ")
            ]
            _list_and_validate_cli_archive_entries(paths[1:], dest_dir, archive_path.name)
        ext_res = subprocess.run(
            [seven_z, "x", "-y", f"-o{dest_dir}", str(archive_path)],
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        if ext_res.returncode != 0:
            err = (ext_res.stderr or ext_res.stdout or "Unknown error").strip()
            raise ArchiveError(f"Failed to extract '{archive_path.name}': {err}")
        return

    raise ArchiveError(
        f"Cannot extract RAR archive '{archive_path.name}': no RAR extractor "
        "(unrar, unar, bsdtar/libarchive, or rarfile) is available on this system. "
        "Please install 'unrar'/'bsdtar' or re-compress the dataset as .zip or .tar.gz."
    )


def _post_extract_verify(dest_dir: Path) -> None:
    """Ensure external extractors did not materialize symlinks or escapes outside dest_dir."""
    dest_root = dest_dir.resolve()
    for root, dirs, files in os.walk(dest_root, followlinks=False):
        root_path = Path(root)
        for name in [*dirs, *files]:
            candidate = root_path / name
            if candidate.is_symlink():
                raise ArchiveError(
                    f"Symlink entry inside archive is not allowed: {candidate.relative_to(dest_root)}"
                )
            resolved = candidate.resolve()
            if resolved != dest_root and dest_root not in resolved.parents:
                raise ArchiveError(f"Unsafe extracted path outside destination: {candidate}")


MAX_NESTED_ARCHIVE_DEPTH = 3
MAX_NESTED_ARCHIVES = 64


def _extract_one(archive_path: Path, dest_dir: Path) -> None:
    kind = detect_archive_kind(archive_path)
    if kind is None:
        raise ArchiveError(
            f"Unsupported archive format '{archive_path.name}'. "
            f"Supported archives: {SUPPORTED_ARCHIVE_FORMATS_LABEL}."
        )
    dest_dir.mkdir(parents=True, exist_ok=True)
    if kind == "zip":
        _extract_zip(archive_path, dest_dir)
    elif kind == "tar":
        _extract_tar(archive_path, dest_dir)
    elif kind == "7z":
        _extract_7z(archive_path, dest_dir)
    elif kind == "rar":
        _extract_rar(archive_path, dest_dir)
    _post_extract_verify(dest_dir)


def _archive_stem(name: str) -> str:
    low = name.lower()
    for suffix, _ in _ARCHIVE_KIND_SUFFIXES:
        if low.endswith(suffix):
            return name[: -len(suffix)] or "archive"
    return name


def _extract_nested(dest_dir: Path, max_depth: int = MAX_NESTED_ARCHIVE_DEPTH) -> None:
    """Expand archives found inside an extracted archive (e.g. a .zip holding .tar.gz bundles).

    Each nested archive is extracted next to itself into ``<name>/`` with the same traversal and
    symlink protections, then removed from the working copy. A corrupted nested archive is left in
    place (the matcher reports it as ignored) instead of failing the whole dataset.
    """
    done = 0
    for _depth in range(max_depth):
        nested = sorted(
            p for p in dest_dir.rglob("*") if p.is_file() and not p.is_symlink() and is_archive_file(p.name)
        )
        if not nested:
            return
        progressed = False
        for arch in nested:
            if done >= MAX_NESTED_ARCHIVES:
                return
            target = arch.parent / _archive_stem(arch.name)
            k = 2
            while target.exists():
                target = arch.parent / f"{_archive_stem(arch.name)}_{k}"
                k += 1
            try:
                _extract_one(arch, target)
            except ArchiveError:
                shutil.rmtree(target, ignore_errors=True)
                continue
            try:
                arch.unlink()
            except OSError:
                pass
            done += 1
            progressed = True
        if not progressed:
            return


def safe_extract_archive(
    archive_path: Path,
    dest_dir: Path,
    *,
    is_structure_fn: Callable[[Path], bool] | None = None,
    nested: bool = True,
) -> Path:
    """Safely extract any supported archive preventing traversal, returning effective root dir.

    With ``nested=True`` (default) archives inside the archive are expanded too (bounded depth).
    """
    _extract_one(archive_path, dest_dir)
    if nested:
        _extract_nested(dest_dir)

    entries = [
        p for p in dest_dir.iterdir() if not p.name.startswith("__MACOSX") and not p.name.startswith(".")
    ]
    if len(entries) == 1 and entries[0].is_dir():
        sub_dirs = [
            p
            for p in entries[0].iterdir()
            if p.is_dir() and not p.name.startswith("__MACOSX") and not p.name.startswith(".")
        ]
        sub_struct_files = (
            [p for p in entries[0].iterdir() if p.is_file() and is_structure_fn(p)]
            if is_structure_fn
            else []
        )
        if sub_dirs and not sub_struct_files:
            return entries[0]
    return dest_dir
