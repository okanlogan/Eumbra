"""Processor architecture and library dependencies of executables, read from the files themselves."""
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

ELF = {62: "x86_64", 183: "arm64", 3: "x86"}
PE = {0x8664: "x86_64", 0xAA64: "arm64", 0x14C: "x86"}
MACHO = {0x01000007: "x86_64", 0x0100000C: "arm64"}
NATIVE = {"win-x64": "x86_64", "linux-x64": "x86_64", "macos-arm64": "arm64"}


def architectures(path):
    """The architectures in an ELF, PE or Mach-O file, or an empty tuple for anything else."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096)
            if head[:4] == b"\x7fELF":
                return (ELF.get(struct.unpack_from("<H", head, 18)[0], "unknown"),)
            if head[:2] == b"MZ" and len(head) >= 64:
                offset = struct.unpack_from("<I", head, 60)[0]
                fh.seek(offset)
                pe = fh.read(6)
                return (PE.get(struct.unpack_from("<H", pe, 4)[0], "unknown"),) if pe[:4] == b"PE\0\0" else ()
            if head[:4] == b"\xcf\xfa\xed\xfe":
                return (MACHO.get(struct.unpack_from("<I", head, 4)[0], "unknown"),)
            if head[:4] == b"\xca\xfe\xba\xbe":
                count = struct.unpack_from(">I", head, 4)[0]
                if 0 < count < 20:  # a Java class file has its version number here
                    return tuple(MACHO.get(struct.unpack_from(">I", head, 8 + 20 * k)[0], "unknown") for k in range(count))
    except OSError:
        pass
    return ()


def scan(folder):
    """{relative path: architectures} of all executables and libraries below a folder. Links are not followed."""
    found = {}
    for base, _, names in os.walk(folder):
        for name in names:
            path = Path(base) / name
            if not path.is_symlink() and (archs := architectures(path)):
                found[path.relative_to(folder).as_posix()] = archs
    return found


def run(*args, **kw):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, errors="replace", timeout=kw.pop("timeout", 120), **kw)


def dependencies(path):
    """Libraries the file names, and those of them that this computer cannot find (only known on Linux)."""
    if sys.platform.startswith("linux"):
        lines = run("ldd", path).stdout.splitlines()
        return sorted(line.split()[0] for line in lines if line.strip()), sorted(line.split()[0] for line in lines if "not found" in line)
    if sys.platform == "darwin":
        lines = run("otool", "-L", path).stdout.splitlines()
        return sorted({line.split(" (")[0].strip() for line in lines if line.startswith("\t")}), []
    import pefile  # comes with PyInstaller on Windows

    pe = pefile.PE(str(path), fast_load=True)
    pe.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    return sorted(e.dll.decode().lower() for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])), []


def oldest_glibc(paths):
    """The newest GLIBC symbol version that any of the files needs: the oldest distribution they can run on."""
    newest = (0, 0)
    for path in paths:
        for a, b in re.findall(rb"GLIBC_(\d+)\.(\d+)", Path(path).read_bytes()):
            newest = max(newest, (int(a), int(b)))
    return ".".join(map(str, newest))
