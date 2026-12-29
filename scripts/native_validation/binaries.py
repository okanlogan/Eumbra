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
            if head[:4] == b"\x7fELF" and len(head) >= 20:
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


def clr_flags(path):
    """Flags of the .NET header (ECMA-335 II.25.3.3.1) of a PE file, or None if it holds no .NET code."""
    data = Path(path).read_bytes()
    pe = struct.unpack_from("<I", data, 60)[0]
    sections, optional_size = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    optional = pe + 24
    directories = optional + (112 if struct.unpack_from("<H", data, optional)[0] == 0x20B else 96)
    if struct.unpack_from("<I", data, directories - 4)[0] < 15:
        return None
    rva = struct.unpack_from("<I", data, directories + 14 * 8)[0]
    for k in range(sections if rva else 0):
        size, address, raw_size, raw = struct.unpack_from("<IIII", data, optional + optional_size + 40 * k + 8)
        if address <= rva < address + max(size, raw_size):
            return struct.unpack_from("<I", data, raw + rva - address + 16)[0]
    return None


VARIANT_FOLDERS = {"x86": "x86", "win-x86": "x86", "arm64": "arm64", "win-arm64": "arm64"}
NATIVE_FOLDERS = {"x86": ("amd64", "x64"), "arm64": ("amd64", "x64"), "win-x86": ("win-x64",), "win-arm64": ("win-x64",)}


def classify(folder, found, want):
    """Sort the files of `scan` into native, managed, other_variants and wrong ones.

    managed: .NET code without machine code of its own. Its header says I386 (PE32), but it runs as x64 in an x64 process.
    other_variants: a library for another processor in a folder named after it, next to the same library for `want`.
    Everything else that is not built for `want` is wrong.
    """
    out = dict(native=[], managed={}, other_variants={}, wrong={})
    for name, archs in found.items():
        if want in archs:
            out["native"].append(name)
            continue
        path, parts = Path(folder) / name, name.split("/")
        with open(path, "rb") as fh:
            flags = clr_flags(path) if fh.read(2) == b"MZ" else None
        if flags is not None and flags & 1 and not flags & 2:  # ILONLY and not 32BITREQUIRED
            out["managed"][name] = flags
            continue
        twin = next((other for k, part in enumerate(parts[:-1]) if archs == (VARIANT_FOLDERS.get(part.lower()),)
                     for n in NATIVE_FOLDERS[part.lower()] if want in found.get(other := "/".join([*parts[:k], n, *parts[k + 1:]]), ())), None)
        if twin:
            out["other_variants"][name] = dict(architecture=list(archs), used_instead=twin)
        else:
            out["wrong"][name] = list(archs)
    return out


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


def missing_window_libraries(resources):
    """{plugin or engine: libraries that neither the package nor this computer has} for Qt's window on Linux.

    PyInstaller only warns about them while it builds, and the program then ends before its window opens.
    """
    # LD_LIBRARY_PATH as the PyInstaller start program sets it. Not through ldd: that is a Bash script, and Bash may not start
    # with the libraries of the package.
    env = {**os.environ, "LD_LIBRARY_PATH": str(resources), "LD_TRACE_LOADED_OBJECTS": "1"}
    found = {}
    for pattern in ("PyQt6/Qt6/plugins/platforms/libqxcb.so", "PyQt6/Qt6/lib/libQt6WebEngineCore.so.6"):
        path = Path(resources) / pattern
        if not path.is_file():
            found[pattern] = ["the file itself"]
            continue
        lines = run("/lib64/ld-linux-x86-64.so.2", path, env=env).stdout.splitlines()
        if not any("libc.so.6" in line for line in lines):
            found[pattern] = ["a list of its libraries"]
        elif missing := sorted({line.split()[0] for line in lines if "not found" in line}):
            found[pattern] = missing
    return found


def newest_version(paths, prefix):
    """{file: newest version} of the symbol versions with this prefix, such as GLIBC or GLIBCXX, that the files name."""
    found = {}
    for path in paths:
        data = Path(path).read_bytes()
        versions = [tuple(int(n) for n in v.split(b".")) for v in re.findall(rb"\b" + prefix.encode() + rb"_(\d+(?:\.\d+)+)", data)]
        if prefix == "GLIBC" and b"GLIBC_ABI_DT_RELR" in data:  # relative relocations, which older versions cannot load
            versions.append((2, 36))
        if versions:
            found[path] = max(versions)
    return found


def oldest_glibc(paths):
    """The newest GLIBC symbol version that any of the files needs: the oldest distribution they can run on."""
    return ".".join(map(str, max(newest_version(paths, "GLIBC").values(), default=(0, 0))[:2]))
