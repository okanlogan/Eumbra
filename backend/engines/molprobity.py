"""MolProbity all-atom contacts: hydrogens from Reduce, clashes and Clashscore from Probe.

Both programs come from the Richardson Laboratory and run as separate processes, built from pinned source. The
commands and the evaluation follow `mmtbx/validation/clashscore.py` (cctbx a37876f), the reference implementation:

    reduce -oh -his -flip -keep -allalt -limit120 -pen9999 -    after removing the hydrogens of the file; the
                                                                penalty prevents any flip
    probe -u -q -mc -het -once -NOVDWOUT "ogt1 not water" "ogt1" -
    probe -q -mc -het -dumpatominfo "ogt1 not water" -          atoms for the denominator

Clashscore = 1000 * clashes / atoms: atom pairs with an overlap of 0.4 A or more that do not also form a hydrogen
bond, per 1000 non-water atoms, hydrogens included. Nothing here is estimated: without the programs, or after an
error, there is no Clashscore.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import Callable

import gemmi
import httpx

from ..config import AppConfig, get_bin_dir
from .base import Engine, ToolStatus, register_engine, subprocess_hidden_kwargs

PROBE_REVISION = "f3e0fadd3986d228f3b37c17f4ec20a7391daf37"
PROBE_VERSION = "probe.2.27.101226"
REDUCE_REVISION = "6749e64de95fd37bc552014c03a0ababba8a8ef3"
REDUCE_VERSION = "reduce.4.17.261012"
SOURCES = {
    "probe": (PROBE_REVISION, "cc26eebbf98434f67dd088432a718ed71569b772b205de572c6fe361368d7a3b"),
    "reduce": (REDUCE_REVISION, "3294d72fa6baf24ad4aa44bf213c8f1cb7fa18d93d0bcb7eb69d375482761129"),
}
HET_DICT = "reduce_wwPDB_het_dict.txt"
LICENSES = {"probe": {"LICENSE.txt": "Probe-LICENSE.txt"},
            "reduce": {"LICENSE": "Reduce-LICENSE.txt", "NOTICE": "Reduce-NOTICE.txt", "libpdb/LICENSE.txt": "Reduce-libpdb-LICENSE.txt"}}
MANIFEST = "MolProbity.build.sha256"
# The definitions of Reduce's own CMakeLists. Without HASSSCANFEXTERN libpdb declares sscanf itself, which MinGW rejects.
_REDUCE_FLAGS = ("-DAROMATICS_ACCEPT_HBONDS -DCHARFUNCMACROS -DBOOLPREDEFINED -DBRACKETOPERPARMS "
                 "-DLEFT_JUSTIFY_NUC_RES_OK -DLISTFRIENDFIX -DINCTEMPLATEDEFNS -DHASSSCANFEXTERN -std=c++11").split()

SERIOUS = -0.4
REDUCE_LIMIT_S = 120  # Reduce's own limit for one hydrogen-bond network, as in cctbx
TIMEOUT_S = 900
_CHAIN_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


class MolProbityError(RuntimeError):
    """All-atom analysis is not possible. `code` is stable, the message is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class _RichardsonEngine(Engine):
    phase = 1
    category = "Structure Validation"
    installable = True
    pinned = ""

    def install(self, progress_cb: Callable[[str], None] | None = None) -> ToolStatus:
        """Both programs are built together: neither is useful alone."""
        build(progress_cb)
        return self.detect()

    def detect(self, cfg: AppConfig | None = None) -> ToolStatus:
        status = super().detect(cfg)
        if status.found and status.version != self.pinned:
            status.status_note = f"Validated with {self.pinned}. Results of this version may differ."
        return status


class ProbeEngine(_RichardsonEngine):
    id = "probe"
    display_name = "Probe"
    description = "All-atom contact analysis (MolProbity Clashscore). Needs Reduce for hydrogens."
    executables_win, executables_posix = ("probe.exe",), ("probe", "phenix.probe", "molprobity.probe")
    version_args = ("-version",)
    pinned = PROBE_VERSION


class ReduceEngine(_RichardsonEngine):
    id = "reduce"
    display_name = "Reduce"
    description = "Adds hydrogens for all-atom contact analysis. The structure itself is never changed."
    executables_win, executables_posix = ("reduce.exe",), ("reduce", "phenix.reduce", "molprobity.reduce")
    version_args = ("-Version",)
    pinned = REDUCE_VERSION


# -- Build ------------------------------------------------------------------------------------------------


def build(progress_cb: Callable[[str], None] | None = None) -> None:
    """Compile the pinned sources with GCC or Clang into the writable bin directory."""
    say = progress_cb or (lambda _: None)
    cc = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
    cxx = shutil.which("g++") or shutil.which("c++") or shutil.which("clang++")
    if not cc or not cxx:
        raise RuntimeError("Building Reduce and Probe requires gcc and g++ on PATH (MinGW-w64 on Windows).")
    bin_dir, exe = get_bin_dir(), ".exe" if sys.platform == "win32" else ""
    static = ["-static", "-Wl,--no-insert-timestamp"] if sys.platform == "win32" else []
    # Not inside bin/: the package takes that whole folder, and a virus scanner can keep files from being removed.
    with tempfile.TemporaryDirectory(prefix="eumbra-molprobity-", ignore_cleanup_errors=True) as td:
        work, ready = Path(td), Path(td) / "ready"
        ready.mkdir()
        roots = {}
        for name, (revision, digest) in SOURCES.items():
            say(f"Downloading {name} {revision[:12]}...")
            reply = httpx.get(f"https://codeload.github.com/rlabduke/{name}/zip/{revision}", follow_redirects=True, timeout=120)
            reply.raise_for_status()
            if hashlib.sha256(reply.content).hexdigest() != digest:
                raise RuntimeError(f"{name} source archive SHA-256 mismatch")
            with zipfile.ZipFile(io.BytesIO(reply.content)) as archive:
                archive.extractall(work)
            roots[name] = work / f"{name}-{revision}"

        def compile_(*args):
            run = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=600, **subprocess_hidden_kwargs())
            if run.returncode:
                errors = [line for line in run.stderr.splitlines() if "error" in line or "undefined reference" in line]
                raise RuntimeError(f"Compilation failed: {chr(10).join(errors[:5]) or run.stderr[-600:]}")

        say("Compiling Probe...")
        compile_(cc, "-std=gnu99", "-w", "-O2", *sorted(roots["probe"].glob("*.c")), "-o", ready / f"probe{exe}", *static, "-lm")
        say("Compiling Reduce...")
        root, helper = roots["reduce"], work / "hybrid_36_c.o"
        compile_(cc, "-w", "-O2", "-c", root / "reduce_src" / "hybrid_36_c.c", "-o", helper)
        # neighbors.cpp is included as a template, reduce_bpl.cpp is the Python binding.
        units = [p for part in ("toolclasses", "libpdb", "reduce_src") for p in sorted((root / part).glob("*.cpp"))
                 if p.name not in ("neighbors.cpp", "reduce_bpl.cpp")]
        compile_(cxx, "-w", "-O3", *_REDUCE_FLAGS, "-I", root / "libpdb", "-I", root / "toolclasses", *units, helper,
                 "-o", ready / f"reduce{exe}", *static, "-lm")
        for engine, name in ((PROBE_ENGINE, "probe"), (REDUCE_ENGINE, "reduce")):
            # A virus scanner can delay the first start of a new program beyond the time limit of probe_version.
            if not any(engine.probe_version(ready / f"{name}{exe}") == engine.pinned for _ in range(3)):
                raise RuntimeError(f"Compiled {name} does not report the pinned version {engine.pinned}")
            for source, target in LICENSES[name].items():
                shutil.copyfile(roots[name] / source, ready / target)
        shutil.copyfile(root / HET_DICT, ready / HET_DICT)
        lines = [f"# rlabduke/{name} {revision}" for name, (revision, _) in SOURCES.items()]
        lines += [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in sorted(ready.iterdir())]
        (ready / MANIFEST).write_text("\n".join(lines) + "\n", encoding="ascii")
        verify_distribution(ready)
        # Programs first: if one is running, Windows refuses here and the installed files still fit together.
        for path in sorted(ready.iterdir(), key=lambda p: (p.stem not in SOURCES, p.name == MANIFEST)):
            fresh = bin_dir / f".{path.name}.new"
            shutil.copy2(path, fresh)
            try:
                os.replace(fresh, bin_dir / path.name)
            except OSError as exc:
                fresh.unlink(missing_ok=True)
                raise RuntimeError(f"{bin_dir / path.name} cannot be replaced ({exc.strerror}). Is an analysis running?") from exc


def verify_distribution(folder: Path) -> bool:
    """Check a build that is about to be packaged. False if the programs are not there: they are optional."""
    exe = ".exe" if sys.platform == "win32" else ""
    manifest = folder / MANIFEST
    if not manifest.is_file() and not (folder / f"probe{exe}").is_file() and not (folder / f"reduce{exe}").is_file():
        return False
    listed = dict(reversed(line.split("  ", 1)) for line in manifest.read_text(encoding="ascii").splitlines()
                  if not line.startswith("#")) if manifest.is_file() else {}
    needed = {f"probe{exe}", f"reduce{exe}", HET_DICT, *LICENSES["probe"].values(), *LICENSES["reduce"].values()}
    for name in needed:
        path = folder / name
        if name not in listed or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != listed[name]:
            raise RuntimeError(f"Reduce/Probe distribution is incomplete or modified: {path}")
    return True


def verify_packaged(source: Path, packaged: Path) -> None:
    """The package must hold the same programs, dictionary and licences as the verified build it was made from."""
    if not verify_distribution(source):
        raise RuntimeError(f"Reduce and Probe are missing: {source}")
    if sys.platform != "darwin":
        if not verify_distribution(packaged):
            raise RuntimeError(f"Reduce and Probe are not in the package: {packaged}")
        return
    # PyInstaller signs its copies of Mach-O programs again, so there only the other files keep their hash.
    engines = {"probe": PROBE_ENGINE, "reduce": REDUCE_ENGINE}
    for name in (MANIFEST, HET_DICT, *LICENSES["probe"].values(), *LICENSES["reduce"].values()):
        if not (packaged / name).is_file() or (packaged / name).read_bytes() != (source / name).read_bytes():
            raise RuntimeError(f"Packaged {name} is missing or differs from the verified build")
    for name, engine in engines.items():
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(packaged / name)], check=True)
        if engine.probe_version(packaged / name) != engine.pinned:
            raise RuntimeError(f"Packaged {name} does not report {engine.pinned}")


# -- Input ------------------------------------------------------------------------------------------------


def to_tool_pdb(model: gemmi.Model) -> tuple[str, dict[str, tuple[int, int, int]], dict[str, str]]:
    """PDB text of one model, plus {atom label used by Probe: (chain, residue, atom index)} and warnings.

    Chains get new names of one or two characters, so long mmCIF names and split chains stay distinct.
    """
    if len(model) > len(_CHAIN_CHARS) * (len(_CHAIN_CHARS) + 1):
        raise MolProbityError("too_large", "The structure has too many chains for the PDB format that Reduce and Probe read.")
    st = gemmi.Structure()
    st.add_model(model)
    copy = st[0]
    codes = [" " + c for c in _CHAIN_CHARS] + [a + b for a in _CHAIN_CHARS for b in _CHAIN_CHARS]
    long_names = {r.name for c in copy for r in c if len(r.name) > 3}
    short = {name: f"~{_CHAIN_CHARS[n // 62]}{_CHAIN_CHARS[n % 62]}" for n, name in enumerate(sorted(long_names))}
    lines, labels, duplicates, serial = [], {}, 0, 0
    for ci, chain in enumerate(copy):
        polymer_end = max((ri for ri, r in enumerate(chain) if r.entity_type == gemmi.EntityType.Polymer), default=None)
        for ri, res in enumerate(chain):
            het = res.het_flag == "H" or (res.het_flag not in "AH" and not gemmi.find_tabulated_residue(res.name).is_standard())
            name = short.get(res.name, res.name)
            number = _hybrid36(res.seqid.num)
            for ai, atom in enumerate(res):
                p = atom.pos
                if not all(-999.9995 < v < 9999.9995 for v in p.tolist()):
                    raise MolProbityError("coordinates_out_of_range", "Coordinates exceed the PDB format that Reduce and Probe read.")
                alt = atom.altloc if atom.altloc != "\0" else " "
                label = f"{codes[ci]}{number}{res.seqid.icode}{name:>3} {atom.padded_name():<4}{alt}"
                duplicates += label in labels
                labels.setdefault(label, (ci, ri, ai))
                serial += 1
                lines.append(f"{'HETATM' if het else 'ATOM  '}{serial % 100000:5} {atom.padded_name():<4}{alt}{name:>3}{codes[ci]}{number}"
                             f"{res.seqid.icode}   {p.x:8.3f}{p.y:8.3f}{p.z:8.3f}{atom.occ:6.2f}{min(atom.b_iso, 999.99):6.2f}"
                             f"          {atom.element.name.upper():>2}")
            if ri == polymer_end:
                lines.append("TER")
    lines.append("END")
    return "\n".join(lines) + "\n", labels, {"renamed_residues": short, "duplicate_atoms": duplicates}


def _hybrid36(number: int) -> str:
    if -999 <= number <= 9999:
        return f"{number:4}"
    value, digits = number - 10000, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if not 0 <= value < 26 * 36 ** 3:
        raise MolProbityError("residue_number", f"Residue number {number} does not fit the PDB format that Reduce and Probe read.")
    value += 10 * 36 ** 3
    out = ""
    for _ in range(4):
        value, rest = divmod(value, 36)
        out = digits[rest] + out
    return out


# -- Run --------------------------------------------------------------------------------------------------


def _spawn(cmd, text, on_line, timeout, cwd=None):
    """Feed `text` and hand over the output line by line, so that Probe's dots never sit in memory at once."""
    proc = subprocess.Popen([os.path.abspath(cmd[0]), *map(str, cmd[1:])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="latin-1", cwd=cwd, **subprocess_hidden_kwargs(exe=cmd[0]))
    expired, errors = threading.Event(), []

    def feed():
        try:
            proc.stdin.write(text)
            proc.stdin.close()
        except OSError:
            pass  # the exit code tells

    def stop():
        expired.set()
        proc.kill()

    timer = threading.Timer(timeout, stop)
    workers = [threading.Thread(target=feed, daemon=True),
               threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)]
    timer.start()
    try:
        for worker in workers:
            worker.start()
        for line in proc.stdout:
            on_line(line.rstrip("\r\n"))
        code = proc.wait()
        for worker in workers:
            worker.join(timeout=10)
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    name = Path(cmd[0]).name
    if expired.is_set():
        raise MolProbityError("timeout", f"{name} did not finish within {timeout:.0f} s.")
    return code, "".join(errors)


def _collect(cmd, text, timeout, cwd=None):
    lines: list[str] = []
    code, err = _spawn(cmd, text, lines.append, timeout, cwd)
    if "could not open" in err:  # Reduce goes on without its dictionary and still ends with 0
        raise MolProbityError("tool_failed", f"{Path(cmd[0]).name} cannot read its hydrogen dictionary: {err.strip()[:300]}")
    if code or not lines:
        raise MolProbityError("tool_failed", f"{Path(cmd[0]).name} failed (exit {code}): {err.strip()[-300:] or 'no output'}")
    return lines


def _is_hydrogen_line(line):
    return line[76:78].strip() in ("H", "D")


def _dictionary(exe: Path) -> Path | None:
    return next((p for p in (exe.with_name(HET_DICT), get_bin_dir() / HET_DICT) if p.is_file()), None)


def add_hydrogens(exe: Path, text: str, *, flips=False, nuclear=False, timeout=TIMEOUT_S) -> tuple[str, dict]:
    """Remove and rebuild all hydrogens with Reduce. Returns PDB text and what was done."""
    dictionary = _dictionary(exe)
    # By name from its own folder: on Windows Reduce cannot open a path outside of the ANSI code page.
    db = ["-DB", dictionary.name] if dictionary else []
    before = [line for line in text.splitlines() if line.startswith(("ATOM", "HETATM"))]
    trimmed = [line for line in text.splitlines() if not (line.startswith(("ATOM", "HETATM")) and _is_hydrogen_line(line))]
    heavy = {line[12:27]: line[30:54] for line in before if not _is_hydrogen_line(line)}
    build_args = ["-quiet", "-oh", "-his", "-flip", "-keep", "-allalt", f"-limit{REDUCE_LIMIT_S}",
                  *([] if flips else ["-pen9999"]), *(["-nuc"] if nuclear else []), *db, "-"]
    built = _collect([exe, *build_args], "\n".join(trimmed) + "\n", timeout, dictionary.parent if dictionary else None)
    atoms = [line for line in built if line.startswith(("ATOM", "HETATM"))]
    moved = sum(heavy.get(line[12:27], line[30:54]) != line[30:54] for line in atoms if not _is_hydrogen_line(line))
    flipped = sorted({m.group(1).strip() for m in (re.search(r"^USER  MOD [^:]*:(.{4,20}?):FLIP", line) for line in built) if m})
    if moved and not flips:
        raise MolProbityError("tool_failed", "Reduce moved heavy atoms although flips are off.")
    existing = sum(map(_is_hydrogen_line, before))
    return "\n".join(built) + "\n", dict(
        source="reduce", added=sum(map(_is_hydrogen_line, atoms)), removed=existing, flips_allowed=flips, flipped=flipped,
        moved_heavy_atoms=moved, het_dictionary=dictionary is not None)


class _Contacts:
    """Evaluate Probe's raw dots as cctbx does: the deepest dot of every atom pair, without hydrogen-bonded pairs.

    cctbx joins consecutive dots of one pair and keeps the class of the first. A clash whose dots follow directly on
    the small overlaps of the same pair is lost that way (PDB 1EN2: 23 clashes, while cctbx's own fast mode finds 24).
    The Clashscore stays the one of cctbx. The lost pairs are kept in `uncounted`.
    """

    def __init__(self):
        self.clashes: dict[tuple[str, str], float] = {}
        self.every: dict[tuple[str, str], float] = {}
        self.hbonds: set[tuple[str, str]] = set()
        self.previous = None

    def __call__(self, line):
        part = line.split(":")
        if len(part) != 19:
            return
        try:
            gap = float(part[6])
        except ValueError:
            return
        atoms = part[3], part[4]
        if part[2] == "bo" and gap <= SERIOUS:
            pair = tuple(sorted(atoms))
            self.every[pair] = min(gap, self.every.get(pair, 0.0))
        if self.previous and self.previous[1] == atoms:
            self.previous[2] = min(self.previous[2], gap)
            return
        self.flush()
        self.previous = [part[2], atoms, gap]

    def flush(self):
        if not self.previous:
            return
        kind, atoms, gap = self.previous
        pair = tuple(sorted(atoms))
        if kind == "bo" and gap <= SERIOUS:
            self.clashes[pair] = min(gap, self.clashes.get(pair, 0.0))
        elif kind == "hb":
            self.hbonds.add(pair)
        self.previous = None

    def result(self):
        self.flush()
        return {pair: -gap for pair, gap in self.clashes.items() if pair not in self.hbonds}

    def uncounted(self):
        self.flush()
        return {pair: -gap for pair, gap in self.every.items() if pair not in self.hbonds and pair not in self.clashes}


def run_probe(exe: Path, text: str, *, max_occupancy=1.0, nuclear=False, timeout=TIMEOUT_S) -> tuple[dict, dict, int]:
    """{(label, label): overlap} of the clashes in the score and of those cctbx loses, and the number of atoms."""
    occupancy = int(min(max_occupancy, 10))  # cctbx compares a fraction with a percentage: the limit is 1 %, not 10 %
    source, target = f"ogt{occupancy} not water", f"ogt{occupancy}"
    extra = ["-nuclear"] if nuclear else []
    contacts = _Contacts()
    code, err = _spawn([exe, "-u", "-q", "-mc", "-het", "-once", "-NOVDWOUT", *extra, source, target, "-"], text, contacts, timeout)
    if code:
        raise MolProbityError("tool_failed", f"Probe failed (exit {code}): {err.strip()[-300:]}")
    info = _collect([exe, "-q", "-mc", "-het", "-dumpatominfo", *extra, source, "-"], text, timeout)
    count = next((int(m.group(1)) for m in (re.match(r".*:\s*(\d+)\s*$", line) for line in info) if m), 0)
    if not count:
        raise MolProbityError("no_atoms", "Probe found no atoms to check.")
    return contacts.result(), contacts.uncounted(), count


def analyze(model: gemmi.Model, *, hydrogens="rebuild", flips=False, nuclear=False, timeout=TIMEOUT_S,
            cfg: AppConfig | None = None) -> dict:
    """All-atom clashes and Clashscore of one model. Raises MolProbityError. The model is not changed."""
    probe, _ = PROBE_ENGINE.find_executable(cfg)
    if probe is None:
        raise MolProbityError("probe_missing", "Probe is not installed. Install it in the Tool Manager.")
    text, labels, notes = to_tool_pdb(model)
    present = sum(map(_is_hydrogen_line, text.splitlines()))
    tools = {"probe": PROBE_ENGINE.probe_version(probe)}
    if hydrogens == "keep" and present:
        treatment = dict(source="file", added=0, removed=0, flips_allowed=False, flipped=[], moved_heavy_atoms=0)
    else:
        reduce, _ = REDUCE_ENGINE.find_executable(cfg)
        if reduce is None:
            raise MolProbityError("reduce_missing", "Reduce is not installed, so hydrogens cannot be added. Install it in the Tool Manager.")
        tools["reduce"] = REDUCE_ENGINE.probe_version(reduce)
        text, treatment = add_hydrogens(reduce, text, flips=flips, nuclear=nuclear, timeout=timeout)
    occupancies = [a.occ for c in model for r in c for a in r]
    clashes, uncounted, atoms = run_probe(probe, text, max_occupancy=max(occupancies, default=1.0), nuclear=nuclear, timeout=timeout)
    places, with_h, with_c = {}, set(), {}
    for line in text.splitlines():
        if line.startswith(("ATOM", "HETATM")):
            label = f"{line[20:27]}{line[17:20]} {line[12:16]}{line[16]}"
            places.setdefault(label, tuple(float(line[c:c + 8]) for c in (30, 38, 46)))
            if _is_hydrogen_line(line):
                with_h.add(label[:10])
            elif line[76:78].strip() == "C":
                with_c[label[:10]] = line[17:20].strip()
    original = {short: name for name, short in notes["renamed_residues"].items()}
    bare = sorted({original.get(name, name) for residue, name in with_c.items() if residue not in with_h})
    return dict(clashes=clashes, uncounted=uncounted, atoms=atoms, clashscore=1000.0 * len(clashes) / atoms, labels=labels, places=places,
                hydrogens=dict(treatment, existing=present), tools=tools, nuclear=nuclear, without_hydrogens=bare,
                duplicate_atoms=notes["duplicate_atoms"])


PROBE_ENGINE = register_engine(ProbeEngine())
REDUCE_ENGINE = register_engine(ReduceEngine())
