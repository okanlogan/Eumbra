"""Install a Linux package in a plain distribution image and require that it opens its window and computes Clashscore.

    python scripts/check_clean_linux.py ubuntu:24.04 release/Eumbra-v0.3.6-linux-x64.deb release/Eumbra-v0.3.6-linux-x64.tar.gz

A build machine has many libraries that users may lack. The image has none of them: a .deb gets only what it declares, a
.tar.gz only the packages that README.md names. Needs Docker and Xvfb. The display runs outside the image, because
installing Xvfb inside would bring the libraries that are to be tested.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO_ROOT), str(REPO_ROOT / "scripts"), str(REPO_ROOT / "packaging")]

import build as packaging_build  # noqa: E402  packaging/build.py
import check_package  # noqa: E402

QT = "PyQt6/Qt6"
WINDOW_FILES = (f"{QT}/plugins/platforms/libqxcb.so", f"{QT}/lib/libQt6WebEngineCore.so.6")


def run(*cmd, check=True, timeout=900):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace", timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))[:300]}: exit code {p.returncode}\n{(p.stdout + p.stderr)[-3000:]}")
    return p


def check(image, package, display):
    name, deb = f"eumbra-clean-{uuid.uuid4().hex[:8]}", package.suffix == ".deb"
    target = "/package.deb" if deb else "/package.tar.gz"
    # The host's network reaches the display and, where one is set, a proxy on this computer.
    run("docker", "run", "-d", "--rm", "--name", name, "--network", "host", "--shm-size", "1g", "-e", "http_proxy", "-e", "https_proxy",
        "-v", "/tmp/.X11-unix:/tmp/.X11-unix", "-v", f"{package.resolve()}:{target}:ro", image, "sleep", "infinity")
    try:
        inside = lambda script, **k: run("docker", "exec", "-e", "DEBIAN_FRONTEND=noninteractive", name, "sh", "-ec", script, **k).stdout  # noqa: E731
        packages = "dpkg-query -W -f '${Package}\\n' | sort"
        before = set(inside(packages).split())
        inside("apt-get update -qq")
        if deb:
            inside("apt-get install -y --no-install-recommends /package.deb")
            program, resources = "/usr/bin/eumbra", f"{packaging_build.DEB_INSTALL_DIR}/_internal"
        else:
            inside(f"apt-get install -y --no-install-recommends {' '.join(packaging_build.DEB_DEPENDS)}")
            inside("mkdir /portable && tar -xzf /package.tar.gz -C /portable")
            program, resources = "/portable/Eumbra/Eumbra", "/portable/Eumbra/_internal"
        result = dict(image=image, package=package.name, system=inside(". /etc/os-release; echo $PRETTY_NAME; ldd --version | head -n 1").splitlines(),
                      installed=sorted(set(inside(packages).split()) - before - {"eumbra"}), problems=[])
        compilers = inside("for c in gcc g++ cc c++ clang; do command -v $c || true; done").split()
        if compilers:
            result["problems"].append(f"the image has a compiler, so the test proves less: {compilers}")
        for path in WINDOW_FILES:
            lines = inside(f"LD_LIBRARY_PATH={resources} ldd {resources}/{path}").splitlines()
            result["problems"] += [f"{path} needs {line.split()[0]}" for line in lines if "not found" in line]
        inside("useradd -m tester")
        for option, variable, judge in (("--smoke-test", "EUMBRA_SMOKE_REPORT", check_package.headless_problems), ("--smoke", "EUMBRA_SMOKE_RESULT", check_package.window_problems)):
            report = f"/tmp/{option.strip('-')}.json"
            try:
                p = run("docker", "exec", "-u", "tester", "-e", "HOME=/home/tester", "-e", f"DISPLAY={display}", "-e", f"{variable}={report}", "-e", "PATH=/no-programs",
                        "-e", f"QTWEBENGINE_CHROMIUM_FLAGS={check_package.SOFTWARE_WEBGL}", name, program, option, check=False, timeout=300)
                code, log = p.returncode, (p.stdout + p.stderr)[-2500:]
            except subprocess.TimeoutExpired:
                code, log = None, "no end after 300 s"
            answer = run("docker", "exec", name, "cat", report, check=False).stdout
            data = json.loads(answer) if answer.strip() else {}
            problems = judge(data) + ([] if code == 0 else [f"exit code {code}"])
            result[option] = dict(exit_code=code, result=data, **({"output": log} if problems else {}))
            result["problems"] += [f"{option}: {p}" for p in problems]
        return result
    finally:
        run("docker", "rm", "-f", name, check=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("image")
    ap.add_argument("packages", nargs="+", type=Path)
    ap.add_argument("--report", type=Path)
    args = ap.parse_args()
    results = []
    with tempfile.TemporaryFile() as answer:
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
                    results.append(check(args.image, package, f":{number}"))
                except RuntimeError as exc:
                    results.append(dict(image=args.image, package=package.name, problems=[str(exc)]))
                print(f"{package.name} in {args.image}: {'; '.join(results[-1]['problems']) or 'passed'}", flush=True)
        finally:
            xvfb.terminate()
            xvfb.wait(10)
    text = json.dumps(results, indent=1, ensure_ascii=False)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    failed = any(r["problems"] for r in results)
    print(text if failed else json.dumps([{k: r[k] for k in ("package", "system", "installed")} for r in results], indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
