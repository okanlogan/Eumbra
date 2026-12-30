"""Install a Linux package in a plain image of a distribution and require that it opens its window and computes Clashscore.

    python scripts/check_clean_linux.py ubuntu:22.04 release/Eumbra-v0.3.6-linux-x64.deb release/Eumbra-v0.3.6-linux-x64.tar.gz --analyses

A build machine has many libraries that users may lack. The image has none of them: a .deb gets only what it declares, a
.tar.gz only the libraries and data in LIBRARIES and SYSTEMS. Works with images that have apt-get, dnf, zypper or pacman; the .deb
needs one with apt-get. Needs Docker and Xvfb. The display runs outside the image, because
installing Xvfb inside would bring the libraries that are to be tested.

--analyses also starts programs of the system through the application (PROGRAMS), because they must not get the libraries of
the package, and repeats 23 analyses of 1UBQ and 2HHB in the installed application and compares them with the reference values
of scripts/native_validation (Ramachandran, DSSP, Clashscore, SASA, hydrogen bonds, USalign). It needs the Python packages of
requirements.txt and a network, and it installs mkdssp, which is not part of the package.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO_ROOT), str(REPO_ROOT / "scripts"), str(REPO_ROOT / "packaging")]

import build as packaging_build  # noqa: E402  packaging/build.py
import check_package  # noqa: E402

# The libraries that the package expects from every distribution. RPM packages can be asked for by these names.
LIBRARIES = ("libGL.so.1", "libEGL.so.1", "libgbm.so.1", "libstdc++.so.6", "libgcc_s.so.1", "libxcb.so.1", "libxcb-dri3.so.0")
RPM = " ".join(f"'{name}()(64bit)'" for name in LIBRARIES) + " xkeyboard-config fontconfig"
SYSTEMS = {  # `tools` is what the check itself needs in the image; `programs` are installed after the tests of the plain image
    # zypper needs the names of packages: unlike dnf, it does not find /usr/bin/curl in the file lists.
    "apt-get": dict(refresh="apt-get update -qq", install="apt-get install -y --no-install-recommends " + " ".join(packaging_build.DEB_DEPENDS), tools="", programs="apt-get install -y --no-install-recommends curl libglib2.0-bin sqlite3 openssl python3", list="dpkg-query -W -f '${Package}\\n'"),
    "dnf": dict(refresh="", install=f"dnf install -y --setopt=install_weak_deps=False {RPM} dejavu-sans-fonts", tools="dnf install -y tar gzip shadow-utils", programs="dnf install -y --setopt=install_weak_deps=False /usr/bin/bash /usr/bin/curl /usr/bin/gio /usr/bin/sqlite3 /usr/bin/openssl /usr/bin/python3", list="rpm -qa --qf '%{NAME}\\n'"),
    "zypper": dict(refresh="zypper --non-interactive refresh", install=f"zypper --non-interactive install --no-recommends {RPM} dejavu-fonts", tools="zypper --non-interactive install --no-recommends tar gzip shadow", programs="zypper --non-interactive install --no-recommends bash curl glib2-tools sqlite3 openssl python3", list="rpm -qa --qf '%{NAME}\\n'"),
    "pacman": dict(refresh="pacman -Syu --noconfirm --disable-sandbox", install="pacman -S --noconfirm --needed --disable-sandbox libglvnd mesa libxcb gcc-libs xkeyboard-config fontconfig ttf-dejavu", tools="", programs="pacman -S --noconfirm --needed --disable-sandbox bash curl glib2 sqlite openssl python", list="pacman -Qq"),
}
QT = "PyQt6/Qt6"
# What a user's Python script may start. Most print the version of a library that the package has too, usually an older one.
PROGRAMS = {
    "bash": "/usr/bin/bash -c 'echo $BASH_VERSION'",
    "curl": "/usr/bin/curl --version",
    "gio": "/usr/bin/gio version",
    "sqlite3": "/usr/bin/sqlite3 :memory: 'select sqlite_version()'",
    "openssl": "/usr/bin/openssl version",
    "python3": "/usr/bin/python3 -c 'import sys; print(sys.version)'",
    "ssl module of python3": "/usr/bin/python3 -c 'import ssl; ssl.create_default_context(); print(ssl.OPENSSL_VERSION)'",
}
LOADER = "/lib64/ld-linux-x86-64.so.2"  # the same path on every x64 system with glibc
WINDOW_FILES = (f"{QT}/plugins/platforms/libqxcb.so", f"{QT}/lib/libQt6WebEngineCore.so.6")


def run(*cmd, check=True, timeout=900):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace", timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))[:300]}: exit code {p.returncode}\n{(p.stdout + p.stderr)[-3000:]}")
    return p


def prepare_analyses(shared):
    """The two structures and mkdssp in a folder that has the same path inside and outside of the image."""
    sys.path.insert(0, str(REPO_ROOT / "scripts" / "native_validation"))
    import run as validation

    os.environ.setdefault("EUMBRA_DATA_DIR", str(validation.WORK / "data"))
    validation.step_data(argparse.Namespace(only=["2HHB"], data=None))
    dssp, tool = validation.mkdssp(), shared / "dssp"
    prefix = Path(dssp.executable).resolve().parent.parent
    shutil.copytree(prefix, tool, symlinks=True)
    for code in ("1ubq", "2hhb"):
        shutil.copy(validation.WORK / "panel" / f"{code}.cif.gz", shared)
    return validation, {"EUMBRA_DSSP_EXECUTABLE": str(tool / Path(dssp.executable).resolve().relative_to(prefix)),
                        "LIBCIFPP_DATA_DIR": str(tool / Path(dssp.data).resolve().relative_to(prefix))}


def missing_libraries(name, resources, path):
    """What `ldd` prints as "not found". ldd itself is a Bash script: with the library path of the package, Bash of some
    systems does not start, and the application would not even be tried."""
    lines = run("docker", "exec", "-e", "LD_TRACE_LOADED_OBJECTS=1", "-e", f"LD_LIBRARY_PATH={resources}", name, LOADER, f"{resources}/{path}").stdout.splitlines()
    if not any(line.split()[:1] == ["libc.so.6"] for line in lines):
        raise RuntimeError(f"no list of the libraries of {path}: {lines[:5]}")
    return [line.split()[0] for line in lines if "not found" in line]


def post(url, data):
    request = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=60) as reply:
        return json.load(reply)


def install_programs(name, command):
    """Install what PROGRAMS needs and look for each file. A failure is a problem, but the results so far are kept."""
    p = run("docker", "exec", "-e", "DEBIAN_FRONTEND=noninteractive", name, "sh", "-ec", command, check=False)
    problems = [f"the programs for scripts cannot be installed: exit code {p.returncode}\n{(p.stdout + p.stderr)[-1500:]}"] if p.returncode else []
    for path in sorted({command.split()[0] for command in PROGRAMS.values()}):
        if run("docker", "exec", name, "sh", "-c", 'test -x "$0"', path, check=False).returncode:
            problems.append(f"{path} is not installed")
    return problems


def system_program_problems(base, shared, outside):
    """Bash as an external tool of Eumbra (many are Bash scripts), and PROGRAMS started by a user's Python script.

    `outside` runs a command in the image without Eumbra and returns its exit code and output. A program must give the same.
    """
    tool, script = shared / "pymol", shared / "starts_programs.py"
    tool.write_text("#!/bin/bash\necho bash works\n", encoding="utf-8")
    tool.chmod(0o755)
    script.write_text(f"""import json, os, subprocess
answers = {{}}
for name, command in {PROGRAMS!r}.items():
    p = subprocess.run(command, shell=True, capture_output=True, text=True)
    with os.popen(command + " 2>&1") as output:
        text = output.read()
    answers[name] = [[p.returncode, (p.stdout + p.stderr).strip()], [os.system(command + " >/dev/null 2>&1"), text.strip()]]
print(json.dumps(answers))
""", encoding="utf-8")
    script.chmod(0o644)
    post(f"{base}/api/tools/config", {"tool_paths": {"pymol": str(tool)}})
    problems = []
    answer = post(f"{base}/api/scripts/run-pymol", {"path": str(script)})
    if answer.get("returncode") != 0 or answer.get("stdout", "").strip() != "bash works":
        problems.append(f"Bash does not start as an external tool: {answer}")
    answer = post(f"{base}/api/scripts/run-python", {"path": str(script)})
    try:
        answers = json.loads(answer["stdout"])
    except (KeyError, ValueError):
        return [*problems, f"the script gave no answer: {answer}"]
    for name, command in PROGRAMS.items():
        code, text = outside(command)
        if code:
            problems.append(f"{name} does not work in this image, so it was not checked: {text}")
        elif answers.get(name) != [[0, text]] * 2:
            problems.append(f"{name} started by a script gives {answers.get(name)} instead of {text!r}")
    return problems


def servers():
    """Ports on which a program waits for local connections."""
    lines = Path("/proc/net/tcp").read_text().splitlines()[1:]
    return {int(f[1].split(":")[1], 16) for f in map(str.split, lines) if f[3] == "0A" and f[1].startswith(("0100007F", "00000000"))}


def run_analyses(name, start, program, folder, shared, prepared, programs):
    with open(shared / "application.log", "w+", encoding="utf-8", errors="replace") as log:
        try:
            result = compare_with_reference(name, start, program, folder, shared, prepared, programs, log)
        except Exception as exc:
            result = dict(problems=[f"{type(exc).__name__}: {exc}"])
        if result["problems"]:
            log.seek(0)
            result["output"] = log.read()[-3000:]
        return result


def compare_with_reference(name, start, program, folder, shared, prepared, programs, log):
    validation, tools_env = prepared
    before = servers()
    env = [x for k, v in tools_env.items() for x in ("-e", f"{k}={v}")]
    process = subprocess.Popen(["docker", "exec", *start, *env, name, program], stdout=log, stderr=log)
    base, deadline = None, time.time() + 120
    while not base and time.time() < deadline and process.poll() is None:
        time.sleep(0.5)
        for port in servers() - before:
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/health", timeout=2) as reply:
                    base = f"http://127.0.0.1:{port}" if reply.status == 200 else None
            except OSError:
                pass
    if not base:
        return dict(problems=[f"no local server, exit code {process.poll()}"])
    got, tools = validation.analyses(base, shared, shared)
    good, rows = validation.compare_analyses(got)
    problems = install_programs(name, programs)

    def outside(command):
        p = run("docker", "exec", *start, name, "/bin/sh", "-c", command, check=False)
        return p.returncode, (p.stdout + p.stderr).strip()

    problems += system_program_problems(base, shared, outside)
    problems += [f"{row[0]}: {row}" for row in rows if row[-1] not in ("identical", "within_tolerance")]
    problems += [f"{t} is not the one of the package: {tools[t]}" for t in ("probe", "reduce") if not tools[t].startswith(folder)]
    return dict(problems=problems or ([] if good else ["different values"]), values=len(rows), identical=sum(r[-1] == "identical" for r in rows), tools=tools, comparison=rows)


def check(image, package, display, shared=None, prepared=None, developer_image=False):
    name, deb = f"eumbra-clean-{uuid.uuid4().hex[:8]}", package.suffix == ".deb"
    target = "/package.deb" if deb else "/package.tar.gz"
    # The host's network reaches the display and, where one is set, a proxy on this computer.
    run("docker", "run", "-d", "--rm", "--name", name, "--network", "host", "--shm-size", "1g", "-e", "http_proxy", "-e", "https_proxy",
        "-v", "/tmp/.X11-unix:/tmp/.X11-unix", "-v", f"{package.resolve()}:{target}:ro",
        *(["-v", f"{shared}:{shared}"] if prepared else []), image, "sleep", "infinity")
    try:
        inside = lambda script, **k: run("docker", "exec", "-e", "DEBIAN_FRONTEND=noninteractive", name, "sh", "-ec", script, **k).stdout  # noqa: E731
        manager = inside(f"for m in {' '.join(SYSTEMS)}; do command -v $m >/dev/null && echo $m && break; done").strip()
        system = SYSTEMS[manager]
        for command in (system["refresh"], system["tools"]):
            if command:
                inside(command)
        before = set(inside(system["list"]).split())
        if deb:
            inside("apt-get install -y --no-install-recommends /package.deb")
            program, resources = "/usr/bin/eumbra", f"{packaging_build.DEB_INSTALL_DIR}/_internal"
        else:
            inside(system["install"])
            inside("mkdir /portable && tar -xzf /package.tar.gz -C /portable")
            program, resources = "/portable/Eumbra/Eumbra", "/portable/Eumbra/_internal"
        result = dict(image=image, package=package.name, system=inside(". /etc/os-release; echo $PRETTY_NAME; ldd --version | head -n 1").splitlines(),
                      installed=sorted(set(inside(system["list"]).split()) - before - {"eumbra"}), problems=[])
        compilers = inside("for c in gcc g++ cc c++ clang; do command -v $c || true; done").split()
        result["compilers"] = compilers  # the application cannot find them: its PATH is empty
        if compilers and not developer_image:
            result["problems"].append(f"the image has a compiler, so the test proves less: {compilers}")
        for path in WINDOW_FILES:
            result["problems"] += [f"{path} needs {library}" for library in missing_libraries(name, resources, path)]
        inside("useradd -m tester")
        start = ["-u", "tester", "-e", "HOME=/home/tester", "-e", f"DISPLAY={display}", "-e", "PATH=/no-programs", "-e", f"QTWEBENGINE_CHROMIUM_FLAGS={check_package.SOFTWARE_WEBGL}"]
        for option, variable, judge in (("--smoke-test", "EUMBRA_SMOKE_REPORT", check_package.headless_problems), ("--smoke", "EUMBRA_SMOKE_RESULT", check_package.window_problems)):
            report = f"/tmp/{option.strip('-')}.json"
            try:
                p = run("docker", "exec", *start, "-e", f"{variable}={report}", name, program, option, check=False, timeout=300)
                code, log = p.returncode, (p.stdout + p.stderr)[-2500:]
            except subprocess.TimeoutExpired:
                code, log = None, "no end after 300 s"
            answer = run("docker", "exec", name, "cat", report, check=False).stdout
            data = json.loads(answer) if answer.strip() else {}
            problems = judge(data) + ([] if code == 0 else [f"exit code {code}"])
            result[option] = dict(exit_code=code, result=data, **({"output": log} if problems else {}))
            result["problems"] += [f"{option}: {p}" for p in problems]
        if prepared:
            result["analyses"] = run_analyses(name, start, program, resources, shared, prepared, system["programs"])
            result["problems"] += [f"analyses: {p}" for p in result["analyses"]["problems"]]
        return result
    finally:
        run("docker", "rm", "-f", name, check=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("image")
    ap.add_argument("packages", nargs="+", type=Path)
    ap.add_argument("--analyses", action="store_true", help="also compare 23 analyses with the scientific reference")
    ap.add_argument("--developer-image", action="store_true", help="the image is known to contain a compiler")
    ap.add_argument("--report", type=Path)
    args = ap.parse_args()
    results = []
    with tempfile.TemporaryFile() as answer, tempfile.TemporaryDirectory(prefix="eumbra-clean-") as td:
        shared = Path(td).resolve()
        shared.chmod(0o755)  # the application runs as another user
        prepared = prepare_analyses(shared) if args.analyses else None
        xvfb = subprocess.Popen(["Xvfb", "-displayfd", "1", "-ac", "-screen", "0", "1600x1000x24"], stdout=answer, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                time.sleep(0.1)
                answer.seek(0)
                if number := answer.read().decode().strip():
                    break
            else:
                raise RuntimeError("Xvfb did not start")
            for package in args.packages:
                try:
                    results.append(check(args.image, package, f":{number}", shared, prepared, args.developer_image))
                except Exception as exc:
                    results.append(dict(image=args.image, package=package.name, problems=[f"{type(exc).__name__}: {exc}"]))
                print(f"{package.name} in {args.image}: {'; '.join(results[-1]['problems']) or 'passed'}", flush=True)
        finally:
            xvfb.terminate()
            xvfb.wait(10)
    text = json.dumps(results, indent=1, ensure_ascii=False)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    failed = any(r["problems"] for r in results)
    print(text if failed else json.dumps([{k: r[k] for k in ("package", "system", "installed")} | {k: r["analyses"][k] for k in ("values", "identical") if "analyses" in r} for r in results], indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
