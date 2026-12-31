"""Validate Eumbra natively on this computer: Windows x64, Linux x64 or macOS ARM64.

    python scripts/native_validation/run.py                      every step
    python scripts/native_validation/run.py tools data science   only these steps
    python scripts/native_validation/run.py --resume             only steps that failed, were not run, or are out of date
    options: --data FOLDER (official *.cif.gz files that are already here), --only 1UBQ 2HHB, --out FOLDER

Steps: platform, tools, data, science, pytest, frontend, stress, package, report. Results go to .native_validation/results,
one JSON file per step. Each file holds a fingerprint of the code, programs and options the step depends on. `report` fails
if any step failed, was not run, or passed with another fingerprint, so nothing can be left out or mixed unnoticed.
The GitHub workflow native-validation.yml calls the same steps. Nothing is published, and outside GitHub Actions no
system setting is changed.
"""
import argparse
import contextlib
import gzip
import hashlib
import importlib.metadata
import io
import json
import os
import platform
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE)]
WORK = ROOT / ".native_validation"
WIN, MAC, LINUX = sys.platform == "win32", sys.platform == "darwin", sys.platform.startswith("linux")
TARGET = "win-x64" if WIN else "macos-arm64" if MAC else "linux-x64"
CI = os.environ.get("GITHUB_ACTIONS") == "true"
EXE = ".exe" if WIN else ""
STEPS = ("platform", "tools", "data", "science", "pytest", "frontend", "stress", "package")
# Tests that need data which is not public. Every other skipped test is a failure here.
ALLOWED_SKIPS = {"Part III.zip": "private AlphaFold/native collection", "Homo4Mers dataset not present": "private AlphaFold/native collection"}
MICROMAMBA = {  # conda-forge micromamba 2.10.0 build 1, only used to install the pinned mkdssp
    "linux-x64": ("linux-64", "bin/micromamba", "ac4e93e4e20c41525042e7c789efc6a3a615a954dfed52afebe83ddafe4199ad"),
    "macos-arm64": ("osx-arm64", "bin/micromamba", "9288bb5412a65b1f71ee0651292750fe53c91bd49561707a5d4d164d6afdeb6f"),
    "win-x64": ("win-64", "Library/bin/micromamba.exe", "5f16d17c6f363188752199f35792427e5cd3fb273490858213468969091064c9"),
}


class Failed(Exception):
    """A check did not pass. `details` is still written to the results."""

    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = details or {}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def call(*args, log=None, env=None, timeout=3600, check=True, cwd=ROOT):
    """Run a program with its output on the screen and in a log file."""
    print("+", *args, flush=True)
    lines = []
    with subprocess.Popen([str(a) for a in args], cwd=cwd, env={**os.environ, **(env or {})}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as p:
        begin = time.time()
        for line in p.stdout:
            print(line, end="", flush=True)
            lines.append(line)
            if time.time() - begin > timeout:
                p.kill()
        code = p.wait()
    if log:
        log.write_text("".join(lines), encoding="utf-8")
    if check and code:
        raise Failed(f"{Path(str(args[0])).name} {' '.join(map(str, args[1:3]))} ended with exit code {code}", {"output": lines[-15:]})
    return code, "".join(lines)


# What each step depends on, besides this folder's run.py and binaries.py. Paths are prefixes in the repository.
SOURCES = {
    "platform": (), "tools": ("backend/config.py", "backend/engines/", "scripts/bundle_engines.py", "scripts/install_dssp.py"), "data": ("scripts/native_validation/panel.json",),
    "science": ("backend/", "scripts/native_validation/"), "pytest": ("",), "frontend": ("frontend/",), "stress": ("backend/", "scripts/stress_test.py"),
    "package": ("backend/", "frontend/", "packaging/", "docs/", "eumbra.py", "scripts/check_package.py", "scripts/check_scripts.py", "scripts/native_validation/"),
}
NEEDS_PROGRAMS = ("tools", "science", "pytest", "stress", "package")


def fingerprint(step, args):
    """SHA-256 of everything that can change the result of a step."""
    names = [n for n in output("git", "-C", ROOT, "ls-files", "-co", "--exclude-standard")[1].splitlines()
             if n.startswith(SOURCES[step]) or n in ("scripts/native_validation/run.py", "scripts/native_validation/binaries.py")]
    if not names:
        raise Failed("git does not list the source files, so results cannot be tied to them")
    packages = sorted(f"{d.metadata['Name']}=={d.version}" for d in importlib.metadata.distributions())
    parts = [TARGET, platform.platform(), platform.python_version(), packages if step != "platform" else [], sorted(args.only) if step in ("data", "science") else []]
    parts += [[n, sha(ROOT / n)] for n in sorted(set(names)) if (ROOT / n).is_file()]
    if step in NEEDS_PROGRAMS:
        from backend.engines.dssp import resolve_dssp

        programs = [p for p in sorted((ROOT / "bin").iterdir()) if p.is_file()]
        parts += [[str(p), sha(p)] for p in (*programs, resolve_dssp().executable) if p]
    if step == "science":
        parts += [[p.name, sha(p)] for p in (args.out / "science_values.json", args.out / "science_details.json.gz") if p.is_file()]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def is_current(step, args):
    path = args.out / f"{step}.json"
    if not path.is_file():
        return False
    record = json.loads(path.read_text(encoding="utf-8"))
    return record["status"] == "passed" and record.get("fingerprint") == fingerprint(step, args)


def output(*args):
    try:
        r = subprocess.run([str(a) for a in args], capture_output=True, text=True, errors="replace", timeout=120)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)


# -- platform ---------------------------------------------------------------------------------------------


def step_platform(args):
    import binaries

    info = dict(target=TARGET, sys_platform=sys.platform, machine=platform.machine(), platform=platform.platform(), python=platform.python_version(),
                python_architecture=list(binaries.architectures(Path(sys.executable).resolve())), cpu_count=os.cpu_count(),
                runner_image=os.environ.get("ImageOS"), runner_image_version=os.environ.get("ImageVersion"), runner_label=os.environ.get("NATIVE_RUNNER_LABEL"), github_run=os.environ.get("GITHUB_RUN_ID"))
    if WIN:
        import ctypes

        kernel, process, native = ctypes.WinDLL("kernel32"), ctypes.c_ushort(), ctypes.c_ushort()
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        if not kernel.IsWow64Process2(ctypes.c_void_p(kernel.GetCurrentProcess()), ctypes.byref(process), ctypes.byref(native)):
            raise Failed("IsWow64Process2 failed")
        # x64 programs on Windows for ARM64 are emulated: the native machine is then ARM64.
        info.update(native_architecture=binaries.PE.get(native.value, hex(native.value)), emulated=process.value != 0, os_version=" ".join(platform.win32_ver()[:2]), cpu=platform.processor())
    elif MAC:
        translated = output("/usr/sbin/sysctl", "-n", "sysctl.proc_translated")[1]
        arm = output("/usr/sbin/sysctl", "-n", "hw.optional.arm64")[1]
        info.update(native_architecture="arm64" if arm == "1" else "x86_64", emulated=translated == "1", os_version=platform.mac_ver()[0], cpu=output("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string")[1])
    else:
        cpu = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), "")
        info.update(native_architecture=os.uname().machine.replace("aarch64", "arm64"), emulated="qemu" in cpu.lower(), os_version=" ".join(platform.freedesktop_os_release().get(k, "") for k in ("NAME", "VERSION")), cpu=cpu, glibc=platform.libc_ver()[1])
    commit, dirty = output("git", "-C", ROOT, "rev-parse", "HEAD")[1], output("git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no")[1]
    info.update(commit=commit, modified_tracked_files=[line.split(maxsplit=1)[1] for line in dirty.splitlines()])
    want = binaries.NATIVE[TARGET]  # Python for macOS can be a universal file; what counts is how it runs now
    if info["native_architecture"] != want or want not in info["python_architecture"] or platform.machine().lower().replace("amd64", "x86_64") != want or info["emulated"]:
        raise Failed(f"not a native {TARGET} environment", info)
    if CI and dirty:
        raise Failed("the checkout is not clean", info)
    return info


# -- tools ------------------------------------------------------------------------------------------------


def micromamba():
    for name in ("micromamba", "mamba", "conda"):
        if found := shutil.which(name):
            return found
    subdir, member, digest = MICROMAMBA[TARGET]
    target = WORK / "micromamba" / Path(member).name
    if not target.is_file():
        url = f"https://conda.anaconda.org/conda-forge/{subdir}/micromamba-2.10.0-1.tar.bz2"
        with urllib.request.urlopen(url, timeout=300) as reply:
            data = reply.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise Failed("micromamba: SHA-256 mismatch")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as tf:
            target.write_bytes(tf.extractfile(member).read())
        target.chmod(0o755)
    return str(target)


def mkdssp():
    from backend.engines.dssp import resolve_dssp

    if resolve_dssp().executable is None:
        call(sys.executable, ROOT / "scripts" / "install_dssp.py", "--manager", micromamba())
    else:
        call(sys.executable, ROOT / "scripts" / "install_dssp.py", "--verify-only", check=CI)
    dssp = resolve_dssp()
    if dssp.executable is None:
        raise Failed("mkdssp is not available")
    return dssp


def step_tools(args):
    import binaries
    from backend.engines import molprobity, usalign_distribution as us
    from backend.engines.dssp import DSSP_VERSION
    from scripts.bundle_engines import bundle
    from scripts.install_dssp import PACKAGES

    bundled = bundle(print)
    usalign = bundled / f"USalign{EXE}"
    dssp = mkdssp()
    compiler = output("g++", "--version")[1].splitlines()[:1]
    package = next(v for k, v in PACKAGES.items() if k[0] == sys.platform)

    def describe(path, flag, wanted, **extra):
        code, text = output(path, flag)
        libraries, missing = binaries.dependencies(path)
        got = dict(version=wanted if wanted in text else text[:200], sha256=sha(path), bytes=path.stat().st_size, architecture=list(binaries.architectures(path)),
                   libraries=libraries, missing_libraries=missing, **extra)
        if LINUX:
            got["needs_glibc"] = binaries.oldest_glibc([path])
        return got, wanted in text

    licences = lambda *names: {n: sha(bundled / n) for n in names}  # noqa: E731
    tools, problems = {}, []
    for name, (path, flag, wanted, extra) in {
        "USalign": (usalign, "-v", us.VERSION, dict(source=us.SOURCE_URL, commit=us.REVISION, source_sha256=us.SOURCE_SHA256, licence="Zhang lab permissive licence", licence_files=licences(us.LICENSE_NAME), compiler=compiler)),
        "Reduce": (bundled / f"reduce{EXE}", "-Version", molprobity.REDUCE_VERSION, dict(source="https://github.com/rlabduke/reduce", commit=molprobity.REDUCE_REVISION, source_sha256=molprobity.SOURCES["reduce"][1], licence="see licence files", licence_files=licences(*molprobity.LICENSES["reduce"].values()), dictionary_sha256=sha(bundled / molprobity.HET_DICT), compiler=compiler)),
        "Probe": (bundled / f"probe{EXE}", "-version", molprobity.PROBE_VERSION, dict(source="https://github.com/rlabduke/probe", commit=molprobity.PROBE_REVISION, source_sha256=molprobity.SOURCES["probe"][1], licence="see licence files", licence_files=licences(*molprobity.LICENSES["probe"].values()), compiler=compiler)),
        "mkdssp": (dssp.executable, "--version", DSSP_VERSION, dict(source=f"conda-forge/{package[0]}/dssp-{DSSP_VERSION}-{package[1]}", package_sha256=package[2], licence="BSD-2-Clause", bundled=False)),
    }.items():
        tools[name], good = describe(path, flag, wanted, **extra)
        if not good:
            problems.append(f"{name} does not report {wanted}")
        if tools[name]["architecture"] != [binaries.NATIVE[TARGET]] or tools[name]["missing_libraries"]:
            problems.append(f"{name}: architecture {tools[name]['architecture']}, missing libraries {tools[name]['missing_libraries']}")
    if problems:
        raise Failed("; ".join(problems), tools)
    return tools


# -- data -------------------------------------------------------------------------------------------------


def step_data(args):
    """Put the official mmCIF files into .native_validation/panel. The SHA-256 of the uncompressed content must match."""
    panel, folder = json.loads((HERE / "panel.json").read_text(encoding="utf-8")), WORK / "panel"
    folder.mkdir(parents=True, exist_ok=True)
    local = {p.name.lower(): p for p in args.data.rglob("*.cif.gz")} if args.data else {}
    good, wrong = {}, {}
    for code, entry in panel.items():
        if args.only and code not in (*args.only, "1UBQ"):
            continue
        name = f"{code.lower()}.cif.gz"
        target, source = folder / name, "already here"
        if not target.is_file():
            if name in local:
                data, source = local[name].read_bytes(), "local file"
            else:
                for attempt in range(4):
                    try:
                        request = urllib.request.Request(entry["url"], headers={"User-Agent": "Eumbra native validation"})
                        with urllib.request.urlopen(request, timeout=180) as reply:
                            data = reply.read()
                        gzip.decompress(data)
                        break
                    except (OSError, EOFError) as exc:
                        if attempt == 3:
                            raise Failed(f"{code}: {exc}", dict(verified=good)) from exc
                        time.sleep(5 * (attempt + 1))
                source = entry["url"]
            target.write_bytes(data)
        content = gzip.decompress(target.read_bytes())
        digest = hashlib.sha256(content).hexdigest()
        if digest == entry["sha256"]:
            good[code] = dict(sha256=digest, bytes=len(content), source=source)
        else:
            wrong[code] = dict(expected=entry["sha256"], found=digest, source=source)
            target.unlink()
        print(code, "verified" if code in good else "CHANGED", source, flush=True)
    if wrong:
        raise Failed("content differs from the pinned wwPDB revision (a newer revision, or a damaged file): " + ", ".join(wrong), dict(verified=good, wrong=wrong))
    return dict(verified=good)


# -- science ----------------------------------------------------------------------------------------------


def step_science(args):
    import compare

    call(sys.executable, HERE / "science.py", WORK / "panel", args.out, *(["--only", *args.only] if args.only else []), log=args.out / "science.log")
    here = json.loads((args.out / "science_values.json").read_text(encoding="utf-8"))
    reference = json.loads((HERE / "reference.json").read_text(encoding="utf-8"))
    rows = compare.compare(reference["values"], here["values"], partial=bool(args.only))
    compare.write_csv(args.out / "science_vs_reference.csv", rows, ("linux_reference", TARGET))
    result = dict(reference=reference["meta"], here=here["meta"], comparison=compare.summary(rows), different=[list(r) for r in compare.failures(rows)][:200])
    if not result["comparison"]["ok"]:
        raise Failed(f"{len(compare.failures(rows))} values differ from the Linux reference", result)
    return result


# -- tests ------------------------------------------------------------------------------------------------


def skip_policy(cases):
    """Split skipped tests [(name, reason)] into allowed ones by category and forbidden ones."""
    allowed, forbidden = {}, []
    for name, reason in cases:
        for text in ALLOWED_SKIPS:
            if text in reason:
                allowed.setdefault(text, []).append(name)
                break
        else:
            forbidden.append([name, reason])
    return allowed, forbidden


def step_pytest(args):
    xml = args.out / "pytest.xml"
    with keep_tracked_files():
        code, text = call(sys.executable, "-m", "pytest", "backend/tests", "-q", "-rs", "-p", "no:cacheprovider", f"--junitxml={xml}", log=args.out / "pytest.log", check=False)
    suite = ET.parse(xml).getroot().find("testsuite")
    skipped = [(f"{c.get('classname')}::{c.get('name')}", (s.get("message") or "") + (s.text or "")) for c in suite.iter("testcase") if (s := c.find("skipped")) is not None]
    allowed, forbidden = skip_policy(skipped)
    failed = [f"{c.get('classname')}::{c.get('name')}" for c in suite.iter("testcase") if c.find("failure") is not None or c.find("error") is not None]
    total = int(suite.get("tests"))
    result = dict(total=total, passed=total - len(skipped) - len(failed), failed=failed, skipped={k: dict(count=len(v), why=ALLOWED_SKIPS[k], tests=v) for k, v in allowed.items()},
                  forbidden_skips=forbidden, summary=text.strip().splitlines()[-1], seconds=float(suite.get("time")), warnings=[line.strip() for line in text.splitlines() if "Warning:" in line][:10])
    if code or failed or forbidden:
        raise Failed(f"pytest: {len(failed)} failed, {len(forbidden)} skipped without permission, exit code {code}", result)
    return result


def step_frontend(args):
    npm, npx = (shutil.which(n + ".cmd") or shutil.which(n) if WIN else shutil.which(n) for n in ("npm", "npx"))
    if not npm:
        raise Failed("Node.js is not installed")
    front, seconds = ROOT / "frontend", {}
    if CI or not (front / "node_modules").is_dir():
        call(npm, "ci", "--no-audit", "--no-fund", cwd=front)
    for name, cmd in {"self-tests": (npm, "test"), "typescript": (npx, "--no-install", "tsc", "-b"), "vite build": (npx, "--no-install", "vite", "build")}.items():
        begin = time.time()
        text = call(*cmd, cwd=front, log=args.out / f"frontend_{name.replace(' ', '_')}.log")[1]
        seconds[name] = round(time.time() - begin, 1)
        if name == "self-tests":
            tail = text.strip().splitlines()[-3:]
    return dict(node=output(shutil.which("node"), "--version")[1], typescript=output(npx, "--no-install", "--prefix", front, "tsc", "--version")[1], seconds=seconds, self_tests=tail, index=sha(front / "dist" / "index.html"))


def step_stress(args):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        text = call(sys.executable, ROOT / "scripts" / "stress_test.py", env=dict(EUMBRA_STRESS_DATA_DIR=td), log=args.out / "stress.log")[1]
    return dict(phases=[line.strip()[2:] for line in text.splitlines() if line.startswith("  - [")])


# -- package ----------------------------------------------------------------------------------------------


@contextlib.contextmanager
def keep_tracked_files():
    """The tests and packaging/build.py rewrite icons and the PDF. Give them back their content afterwards."""
    names = output("git", "-C", ROOT, "ls-files", "packaging/assets", "frontend/public", "docs")[1].splitlines()
    before = {p: p.read_bytes() for n in names if (p := ROOT / n).is_file()}
    try:
        yield
    finally:
        for path, data in before.items():
            if not path.is_file() or path.read_bytes() != data:
                path.write_bytes(data)


def unpack(archive, folder):
    """Unpack the release archive as a user would, and return (folder to scan, program, resource folder)."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    if MAC:
        call("/usr/bin/ditto", "-x", "-k", archive, folder)
        app = folder / "Eumbra.app"
        return app, app / "Contents" / "MacOS" / "Eumbra", app / "Contents" / "Frameworks"
    if WIN:
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(folder)
    else:
        with tarfile.open(archive) as tf:
            tf.extractall(folder, filter="tar")
    return folder / "Eumbra", folder / "Eumbra" / f"Eumbra{EXE}", folder / "Eumbra" / "_internal"


def display(*cmd):
    return ["xvfb-run", "-a", *cmd] if LINUX and not os.environ.get("DISPLAY") else list(cmd)


def frozen_env(args, name):
    """A new, empty data folder: the package must find its own programs. mkdssp is not part of the package."""
    from backend.engines.dssp import resolve_dssp

    data = WORK / "frozen_data" / name
    shutil.rmtree(data, ignore_errors=True)
    data.mkdir(parents=True)
    dssp = resolve_dssp()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "EUMBRA_", "LIBCIFPP"))}
    return {**env, "EUMBRA_DATA_DIR": str(data), "EUMBRA_DSSP_EXECUTABLE": str(dssp.executable), "LIBCIFPP_DATA_DIR": str(dssp.data), "EUMBRA_SMOKE_REPORT": str(args.out / f"{name}.json")}


def smoke(args, program, name, prefix=()):
    env = frozen_env(args, name)
    report = Path(env["EUMBRA_SMOKE_REPORT"])
    report.unlink(missing_ok=True)
    cmd = display(*prefix, program, "--smoke-test")
    p = subprocess.run([str(c) for c in cmd], env=env, cwd=tempfile.gettempdir(), capture_output=True, text=True, errors="replace", timeout=600)
    data = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {}
    inside = all(Path(t["path"]).resolve().is_relative_to(program.parents[1].resolve()) for t in data.get("molprobity", {}).get("tools", {}).values())
    ok = p.returncode == 0 and data.get("ok") is True and data.get("frozen") is True and data["molprobity"].get("clashscore") is not None and inside
    return dict(ok=ok, exit_code=p.returncode, tools_from_package=inside, report=data, **({} if ok else dict(output=(p.stdout + p.stderr)[-1500:])))


def packaged_engine_run(folder, resources):
    """Start USalign from the package directly and compare its complete output with the verified build."""
    from backend.engines import usalign_distribution as us

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        files = []
        for code in ("2hhb", "1ubq"):
            files.append(Path(td) / f"{code}.cif")
            files[-1].write_bytes(gzip.decompress((WORK / "panel" / f"{code}.cif.gz").read_bytes()) if (WORK / "panel" / f"{code}.cif.gz").is_file() else b"")
        runs = [output(b, files[0], files[1], "-outfmt", "2") for b in (ROOT / "bin" / f"USalign{EXE}", resources / "bin" / f"USalign{EXE}")]
    us.verify_packaged_binary(ROOT / "bin" / f"USalign{EXE}", resources / "bin" / f"USalign{EXE}")
    return dict(ok=runs[0] == runs[1] and runs[0][0] == 0 and "2hhb" in runs[0][1], output=runs[1][1].splitlines()[-1:])


def loaded_libraries(pid, folder):
    """The package's own libraries that its running processes have in memory, sorted like the files on disk."""
    if MAC:
        return dict(status="not_run", reason="macOS does not show the memory of other processes")
    import psutil

    import binaries

    names, folder = set(), folder.resolve()
    for p in [psutil.Process(pid), *psutil.Process(pid).children(recursive=True)]:
        with contextlib.suppress(psutil.Error):
            for m in p.memory_maps():
                with contextlib.suppress(ValueError, OSError):
                    names.add(Path(m.path).resolve().relative_to(folder).as_posix())
    want = binaries.NATIVE[TARGET]
    found = {n: a for n in names if (a := binaries.architectures(folder / n))}
    kinds = binaries.classify(folder, found, want)
    # A library for another processor must not be loaded at all, whatever folder it is in.
    return dict(native=len(kinds["native"]), managed=sorted(kinds["managed"]), wrong={**kinds["wrong"], **kinds["other_variants"]},
                loaders=sorted(n for n in found if "loader" in n.lower()))


def analyses(base, panel, scratch=None):
    """Repeat analyses of the scientific check in a running application. The files must have the same path for both sides."""
    import httpx

    got = {}
    with httpx.Client(base_url=base, timeout=300, trust_env=False) as client:
        def ok(r):
            r.raise_for_status()
            return r.json()

        for code in ("1UBQ", "2HHB"):
            sid = ok(client.post("/api/editor/open", json={"path": str(panel / f"{code.lower()}.cif.gz")}))["session_id"]
            r = ok(client.get(f"/api/analysis/{sid}/ramachandran"))
            got.update({f"{code}/rama.favored": r["favored_count"], f"{code}/rama.allowed": r["allowed_count"], f"{code}/rama.outliers": r["outlier_count"]})
            r = ok(client.get(f"/api/analysis/{sid}/secondary-structure"))
            got.update({f"{code}/dssp.status": r["ss_method"]["status"], f"{code}/dssp.version": r["ss_method"].get("version"), f"{code}/dssp.H": sum(x["ss"] == "H" for x in r["residues"])})
            r = ok(client.post(f"/api/analysis/{sid}/clashes", json={"method": "all_atom"}))["summary"]
            got.update({f"{code}/clashscore.score": r["clashscore"], f"{code}/clashscore.clashes": r.get("clashscore_clashes")})
            got[f"{code}/sasa.complex"] = float(ok(client.post(f"/api/editor/{sid}/sasa", json={}))["complex"])
            got[f"{code}/hbonds.count"] = ok(client.post(f"/api/analysis/{sid}/hbonds", json={}))["summary"]["count"]
        tools = {t["id"]: t["path"] for t in ok(client.get("/api/tools"))["tools"] if t["id"] in ("probe", "reduce", "dssp")}
        with tempfile.TemporaryDirectory(dir=scratch, ignore_cleanup_errors=True) as td:  # the pair usalign/2HHB/permuted
            sys.path.insert(0, str(HERE))
            import cases
            from backend.core.structure_io import load_structure_bytes

            td = Path(td)
            td.chmod(0o755)  # the application may run as another user
            for code in ("1UBQ", "2HHB"):
                full = load_structure_bytes(gzip.decompress((panel / f"{code.lower()}.cif.gz").read_bytes()), f"{code}.cif").gemmi_structure
                list(cases.lddt_cases(code, full, td))
            foreign = cases.protein(td / "1UBQ.native.cif")[0]["A"].clone()
            _, native, model, _ = next(c for c in cases.mapping_cases("2HHB", td / "2HHB.native.cif", foreign, td) if c[0] == "2HHB/permuted")
            pair = td / "pair"
            pair.mkdir()
            shutil.copy(native, pair / "2HHB.cif")
            shutil.copy(model, pair / "fold_2hhb_model_0.cif")
            job = ok(client.post("/api/batch", json={"source_type": "files", "paths": [str(pair / "2HHB.cif"), str(pair / "fold_2hhb_model_0.cif")], "run_async": False, "metrics": ["tm", "lddt"]}))["job_id"]
            result = ok(client.get(f"/api/jobs/{job}"))["results"][0]
            got.update({"usalign/2HHB/permuted/usalign.tm": result["complex_tm"], "usalign/2HHB/permuted/usalign.map": result["tm_chain_mapping"], "usalign/2HHB/permuted/usalign.rmsd": round(result["complex_rmsd"], 6)})
    return got, tools


def compare_analyses(got):
    import compare

    reference = json.loads((HERE / "reference.json").read_text(encoding="utf-8"))["values"]
    rows = compare.compare({k: reference[k] for k in got}, got)
    return compare.summary(rows)["ok"], [list(r) for r in rows]


def packaged_analyses(args, program):
    """Start the packaged application normally, find its local server, and repeat analyses of the scientific check."""
    import httpx
    import psutil

    env = frozen_env(args, "app")
    log = open(args.out / "packaged_app.log", "wb")
    process = subprocess.Popen([str(c) for c in display(program)], env=env, cwd=tempfile.gettempdir(), stdout=log, stderr=log, start_new_session=not WIN)
    base = None
    try:
        deadline = time.time() + 120
        while not base and time.time() < deadline and process.poll() is None:
            time.sleep(0.5)
            for p in [q for q in [psutil.Process(process.pid), *psutil.Process(process.pid).children(recursive=True)]]:
                with contextlib.suppress(psutil.Error, httpx.HTTPError):
                    for c in p.net_connections("tcp"):
                        if c.status == psutil.CONN_LISTEN and httpx.get(f"http://127.0.0.1:{c.laddr.port}/api/health", timeout=2, trust_env=False).status_code == 200:
                            base = f"http://127.0.0.1:{c.laddr.port}"
        if not base:
            return dict(ok=False, error=f"no local server, exit code {process.poll()}", output=(args.out / "packaged_app.log").read_text(errors="replace")[-1500:])
        got, tools = analyses(base, WORK / "panel")
        loaded = loaded_libraries(process.pid, program.parents[1] if MAC else program.parent)
        good, rows = compare_analyses(got)
        own = all(Path(tools[t]).resolve().is_relative_to(program.parents[1].resolve()) for t in ("probe", "reduce"))
        return dict(ok=good and own and not loaded.get("wrong"), loaded_libraries=loaded, window_process_alive=process.poll() is None, tools=tools, probe_and_reduce_from_package=own, comparison=rows)
    finally:
        with contextlib.suppress(psutil.Error):
            for p in [*psutil.Process(process.pid).children(recursive=True), psutil.Process(process.pid)]:
                p.kill()
        process.wait(30)
        log.close()


RELEASE_CHECKS = ("--smoke-test", "--smoke", "scripts")  # the parts of check_package.py --window; each one is required


def release_problems(results):
    """Reasons why a report of check_package.py is not a pass. Its exit code alone does not say what was checked."""
    if not isinstance(results, dict):
        return ["the report is not a list of named checks"]
    problems = [f"{name}: unknown check" for name in sorted(set(results) - set(RELEASE_CHECKS))]
    for name in RELEASE_CHECKS:
        found = results.get(name)
        if not isinstance(found, dict):
            problems.append(f"{name}: {'not in the report' if found is None else 'no result'}")
        elif found.get("problems") != []:
            problems.append(f"{name}: {found.get('problems') or 'does not say whether there were problems'}")
        elif not isinstance(found.get("result"), dict) or not found["result"]:
            problems.append(f"{name}: nothing was measured")
        elif name != "scripts" and found.get("exit_code") != 0:  # the check of the scripts ends by killing the program
            problems.append(f"{name}: exit code {found.get('exit_code')}")
    return problems


def release_check(args, program):
    """The check of ci.yml and release.yml: no compiler, Clashscore from the package, and a window that works."""
    target = args.out / "release_check.json"
    target.unlink(missing_ok=True)
    code, text = call(*display(sys.executable, ROOT / "scripts" / "check_package.py", program, "--window", "--report", target), check=False)
    try:
        results = json.loads(target.read_text(encoding="utf-8"))
        problems = release_problems(results)
    except (OSError, ValueError) as exc:
        results, problems = {}, [f"no readable report: {type(exc).__name__}: {exc}"]
    if code != 0:
        problems.append(f"exit code {code}")
    return dict(ok=not problems, exit_code=code, results=results, **({"error": "; ".join(problems)} if problems else {}), **({} if results else {"output": text[-1500:]}))


CONNECT = "import socket,sys; s=socket.socket(); s.settimeout(8); sys.exit(0 if s.connect_ex(('1.1.1.1',443))==0 else 3)"


def offline(args, program):
    """Repeat the smoke test, Clashscore included, while the operating system blocks the network for the program."""
    if output(sys.executable, "-c", CONNECT)[0] != 0:
        return dict(status="not_run", reason="this computer has no direct connection to block, so the test would prove nothing")
    if LINUX:
        sudo = [] if os.getuid() == 0 else ["sudo", "-n", "--preserve-env"]
        if sudo and output("sudo", "-n", "true")[0] != 0:
            return dict(status="not_run", reason="needs sudo without a password for a network namespace")
        script = 'ip link set lo up && exec setpriv --reuid "$1" --regid "$2" --clear-groups "${@:3}"'
        prefix = [*sudo, "unshare", "-n", "bash", "-c", script, "_", str(os.getuid()), str(os.getgid())]
        control = output(*prefix, sys.executable, "-c", CONNECT)[0]
        result = smoke(args, program, "offline", prefix)
        method = "empty network namespace (unshare -n)"
    elif MAC:
        profile = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))(allow network-outbound (remote unix-socket))'
        prefix = ["/usr/bin/sandbox-exec", "-p", profile]
        control = output(*prefix, sys.executable, "-c", CONNECT)[0]
        result = smoke(args, program, "offline", prefix)
        method = "sandbox-exec, only localhost allowed"
    else:
        if not CI:
            return dict(status="not_run", reason="would change the Windows firewall; only done on a GitHub runner")
        paths = [sys.executable, str(Path(sys.base_prefix) / "python.exe"), str(program), *map(str, program.parent.rglob("*.exe"))]
        call("netsh", "advfirewall", "set", "allprofiles", "state", "on")
        for k, path in enumerate(dict.fromkeys(paths)):
            call("netsh", "advfirewall", "firewall", "add", "rule", f"name=eumbra-offline-{k}", "dir=out", "action=block", f"program={path}", "enable=yes")
        try:
            control = output(sys.executable, "-c", CONNECT)[0]
            result = smoke(args, program, "offline")
        finally:
            for k in range(len(dict.fromkeys(paths))):
                call("netsh", "advfirewall", "firewall", "delete", "rule", f"name=eumbra-offline-{k}", check=False)
        method = "Windows firewall, outgoing connections of the package blocked"
    return dict(status="passed" if result["ok"] and control == 3 else "failed", method=method, control_connection_blocked=control == 3, smoke=result)


def mac_checks(app, program, resources, native):
    """Signature, Gatekeeper, quarantine and libraries of the application as it comes out of the archive."""
    import binaries

    outside = {}
    for name in native:
        for lib in binaries.dependencies(app / name)[0]:
            if not lib.startswith(("@", "/usr/lib/", "/System/")) and Path(lib).name != Path(name).name:
                outside.setdefault(name, []).append(lib)
    verify = output("/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", app)
    details = output("/usr/bin/codesign", "-dv", "--verbose=2", app)[1]
    before = output("/usr/sbin/spctl", "--assess", "--type", "execute", "-vv", app)
    marked = output("/usr/bin/xattr", "-w", "com.apple.quarantine", "0081;00000000;Safari;00000000-0000-0000-0000-000000000000", app)
    after = output("/usr/sbin/spctl", "--assess", "--type", "execute", "-vv", app)
    removed = output("/usr/bin/xattr", "-dr", "com.apple.quarantine", app)
    lowest = {n: output("/usr/bin/vtool", "-show-build", resources / "bin" / n)[1] for n in ("USalign", "reduce", "probe")}
    return dict(ok=verify[0] == 0 and not outside, libraries_outside_the_system_and_the_app=outside, signature_valid=verify[0] == 0, signature_output=verify[1][-800:], adhoc_signature="Signature=adhoc" in details,
                gatekeeper=dict(note="A rejection is expected: the app has no Developer ID signature and is not notarised.", accepted=before[0] == 0, output=before[1], quarantined_accepted=after[0] == 0, quarantined_output=after[1],
                                quarantine_set=marked[0] == 0, quarantine_removed=removed[0] == 0, spctl_status=output("/usr/sbin/spctl", "--status")[1]),
                minimum_system={n: " ".join(t.split()[-8:]) for n, t in lowest.items()})


def attempt(check, *args):
    """One broken check must not hide the results of the others."""
    try:
        return check(*args)
    except Exception as exc:
        traceback.print_exc()
        return dict(ok=False, error=f"{type(exc).__name__}: {exc}")


def step_package(args):
    import binaries
    from backend.engines import molprobity

    if not args.keep_package:
        with keep_tracked_files():
            call(sys.executable, ROOT / "packaging" / "build.py", "--release", "--skip-frontend", "--skip-installer", "--tag", "v0.0.0-native", log=args.out / "package_build.log")
    archive = next(p for p in (ROOT / "release").iterdir() if p.name.startswith("Eumbra-v0.0.0-native-") and not p.name.endswith((".deb", ".dmg", ".exe")))
    folder, program, resources = unpack(archive, WORK / "unpacked")
    native, want = binaries.scan(folder), binaries.NATIVE[TARGET]
    result = dict(archive=dict(name=archive.name, bytes=archive.stat().st_size, sha256=sha(archive)), unpacked_bytes=sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink()))
    engines = [resources / "bin" / f"{n}{EXE}" for n in ("USalign", "reduce", "probe")]
    kinds, programs = binaries.classify(folder, native, want), {p.name: list(binaries.architectures(p)) for p in (program, *engines)}
    result["architecture"] = dict(ok=bool(kinds["native"]) and not kinds["wrong"] and all(want in a for a in programs.values()), files=len(native), native_files=len(kinds["native"]), programs=programs,
                                  managed=kinds["managed"], other_variants=kinds["other_variants"], wrong=kinds["wrong"], universal=sum(len(a) > 1 for a in native.values()))
    result["executable_permission"] = dict(ok=all(WIN or p.stat().st_mode & stat.S_IXUSR for p in (program, *engines)), files={p.name: oct(p.stat().st_mode & 0o777) for p in (program, *engines)})
    source = ROOT / "backend" / "data" / "top8000"
    differ = [p.name for p in sorted(source.iterdir()) if p.is_file() and (not (resources / "backend/data/top8000" / p.name).is_file() or sha(p) != sha(resources / "backend/data/top8000" / p.name))]
    pinned = json.loads((source / "PROVENANCE.json").read_text(encoding="utf-8"))
    pinned = {k: v for k, v in _hashes(pinned)}
    differ += [n for n, d in pinned.items() if (resources / "backend/data/top8000" / n).is_file() and sha(resources / "backend/data/top8000" / n) != d]
    result["top8000"] = dict(ok=not differ and len(pinned) >= 6, files=len(list(source.iterdir())), pinned_hashes=len(pinned), different=differ)
    libraries = {p.name: binaries.dependencies(p) for p in engines}
    result["libraries"] = dict(ok=not any(m for _, m in libraries.values()), engines={n: v[0] for n, v in libraries.items()}, missing={n: v[1] for n, v in libraries.items() if v[1]})
    if LINUX:
        result["libraries"]["needs_glibc"] = binaries.oldest_glibc([folder / n for n in native])
        missing = binaries.missing_window_libraries(resources)
        result["window_libraries"] = dict(ok=not missing, missing=missing, **({"error": "missing: " + ", ".join(sorted({n for v in missing.values() for n in v}))} if missing else {}))
    if not MAC:  # PyInstaller signs its Mach-O copies again, so their hashes change there
        molprobity.verify_distribution(resources / "bin")
    result["packaged_usalign"] = attempt(packaged_engine_run, folder, resources)
    result["smoke_test"] = attempt(smoke, args, program, "smoke")
    result["packaged_analyses"] = attempt(packaged_analyses, args, program)
    result["offline"] = attempt(offline, args, program)
    if MAC:
        result["macos"] = attempt(mac_checks, folder, program, resources, native)
    result["release_check"] = attempt(release_check, args, program)
    bad = [k for k, v in result.items() if isinstance(v, dict) and (v.get("ok") is False or v.get("status") == "failed" or (CI and v.get("status") == "not_run"))]
    if bad:
        for name in bad:
            print(f"--- {name}\n{json.dumps(result[name], indent=1, ensure_ascii=False, default=str)[-4000:]}", flush=True)
        reasons = [name + (f" ({result[name]['error']})" if result[name].get("error") else "") for name in bad]
        raise Failed("package: " + ", ".join(reasons), result)
    return result


def _hashes(node, name=None):
    """(file name, SHA-256) pairs anywhere in PROVENANCE.json."""
    if isinstance(node, dict):
        name = node.get("filename") or node.get("file") or name
        for key, value in node.items():
            if isinstance(value, str) and len(value) == 64 and "sha256" in key.lower() + str(name).lower():
                yield name, value
            elif isinstance(value, str) and len(value) == 64:
                yield key, value
            else:
                yield from _hashes(value, key)
    elif isinstance(node, list):
        for value in node:
            yield from _hashes(value, name)


# -- report -----------------------------------------------------------------------------------------------


def step_report(args):
    found = {s: json.loads(p.read_text(encoding="utf-8")) if (p := args.out / f"{s}.json").is_file() else dict(status="not_run") for s in STEPS}
    for name, r in found.items():
        if r["status"] == "passed" and not is_current(name, args):
            r.update(status="out_of_date", error="the code, programs or options changed after this step ran")
    lines = [f"### Native validation: {TARGET}", "", "| Step | Result | Seconds | Note |", "|---|---|---|---|"]
    for name, r in found.items():
        lines.append(f"| {name} | {r['status']} | {r.get('seconds', '')} | {str(r.get('error') or '').replace('|', '/')[:300]} |")
    text = "\n".join(lines) + "\n"
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(text)
    summary = dict(target=TARGET, steps={k: v["status"] for k, v in found.items()})
    missing = [k for k, v in found.items() if v["status"] != "passed"]
    if missing:
        raise Failed("not passed: " + ", ".join(missing), summary)
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("steps", nargs="*", default=[], choices=[*STEPS, "report", []])
    ap.add_argument("--data", type=Path)
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--resume", action="store_true", help="skip steps that passed before with the same code, programs and options")
    ap.add_argument("--keep-package", action="store_true", help="check the package of an earlier run instead of building it again")
    ap.add_argument("--out", type=Path, default=WORK / "results")
    args = ap.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("EUMBRA_DATA_DIR", str(WORK / "data"))
    os.environ["PYTHONUTF8"] = "1"
    failed = False
    for name in args.steps or [*STEPS, "report"]:
        print(f"\n===== {name} =====", flush=True)
        target, begin = args.out / f"{name}.json", time.time()
        if args.resume and name != "report" and is_current(name, args):
            print(f"===== {name}: passed before with the same fingerprint, not repeated", flush=True)
            continue
        target.unlink(missing_ok=True)
        try:
            record = dict(status="passed", details=globals()[f"step_{name}"](args))
        except Failed as exc:
            record = dict(status="failed", error=str(exc), details=exc.details)
        except Exception as exc:
            traceback.print_exc()
            record = dict(status="failed", error=f"{type(exc).__name__}: {exc}", details={})
        record["seconds"] = round(time.time() - begin, 1)
        if name != "report":
            record["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            try:
                record["fingerprint"] = fingerprint(name, args)
            except Exception as exc:
                record.update(status="failed", error=f"{record.get('error') or ''} no fingerprint: {exc}".strip())
        target.write_text(json.dumps(record, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8", newline="\n")
        failed |= record["status"] != "passed"
        print(f"===== {name}: {record['status']} in {record['seconds']} s {record.get('error', '')}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    sys.exit(main())
