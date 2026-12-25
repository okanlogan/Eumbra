"""Pinned USalign build inputs and per-platform distribution checks."""

import hashlib
from pathlib import Path
import shutil
import subprocess
import sys


REVISION = "23f14ffcf8647f2dc1c0e01043db3a7f3a661c28"
SOURCE_URL = f"https://codeload.github.com/pylelab/USalign/zip/{REVISION}"
SOURCE_SHA256 = "c1fdbd41c9c0f0b1ad9cae2357741740e4be73518d534358aaf6ec2255408f8b"
LICENSE_SHA256 = "5bb88694391d0e0fef49ee8b60cd9208ce755d90213584c117bd8a21837bcdca"
LICENSE_NAME = "USalign-LICENSE.txt"
MANIFEST_NAME = "USalign.build.sha256"
VERSION = "US-align (Version 20261019)"


def build_manifest(executable: Path) -> str:
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    return f"# pylelab/USalign {REVISION}\n{digest}  {executable.name}\n"


def verify_distribution(executable: Path) -> None:
    notice = executable.with_name(LICENSE_NAME)
    manifest = executable.with_name(MANIFEST_NAME)
    if not notice.is_file() or hashlib.sha256(notice.read_bytes()).hexdigest() != LICENSE_SHA256:
        raise RuntimeError(f"USalign license missing or modified: {notice}")
    if not executable.is_file() or not manifest.is_file() or manifest.read_text(encoding="ascii") != build_manifest(executable):
        raise RuntimeError(f"USalign checksum missing or mismatched: {executable}")


def verify_packaged_binary(source: Path, packaged: Path) -> None:
    verify_distribution(source)
    if sys.platform != "darwin":
        verify_distribution(packaged)
    for name in (LICENSE_NAME, MANIFEST_NAME):
        if source.with_name(name).read_bytes() != packaged.with_name(name).read_bytes():
            raise RuntimeError(f"Packaged {name} differs from verified build")
    if sys.platform == "darwin":
        # PyInstaller rewrites Mach-O load commands and signs the collected copy.
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(packaged)], check=True)
        probe = subprocess.run([str(packaged), "-v"], capture_output=True, text=True, timeout=10)
        if VERSION not in probe.stdout + probe.stderr:
            raise RuntimeError("Packaged USalign version does not match the verified build")


def publish_build(output: Path, destination: Path) -> None:
    """Publish verified files on one filesystem and restore sidecars on a locked target."""
    verify_distribution(output)
    previous = output.parent / "previous"
    previous.mkdir()
    published = []
    try:
        for name in (LICENSE_NAME, MANIFEST_NAME, output.name):
            target = destination / name
            if target.exists():
                shutil.copy2(target, previous / name)
            (output.parent / name).replace(target)
            published.append(target)
        verify_distribution(destination / output.name)
    except Exception:
        for target in reversed(published):
            backup = previous / target.name
            if backup.exists():
                backup.replace(target)
            else:
                target.unlink(missing_ok=True)
        raise
