"""Start a packaged Eumbra as a user does and require what every release must be able to do.

    python scripts/check_package.py dist/Eumbra/Eumbra --window
    xvfb-run -a python scripts/check_package.py /usr/bin/eumbra --window      (Linux without a display)

The program sees neither a compiler nor the data folder of the build, so Clashscore works only with its own Reduce and
Probe. A user's scripts must run in processes of their own (check_scripts.py). With --window it must also open its
window, load two structures and draw a plot.
"""

import argparse
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import signal
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.engines.molprobity import PROBE_VERSION, REDUCE_VERSION  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_scripts  # noqa: E402

# Machines without a GPU: Chromium refuses WebGL unless its software renderer is allowed.
SOFTWARE_WEBGL = "--ignore-gpu-blocklist --enable-unsafe-swiftshader --use-angle=swiftshader"


def headless_problems(report):
    """Reasons why the JSON report of --smoke-test is not good enough for a release."""
    clash = report.get("molprobity") or {}
    problems = [text for bad, text in (
        (not report, "no report: the program did not start or ended early"),
        (report.get("frozen") is not True, "this is not the packaged program"),
        (report.get("ok") is not True, f"smoke test failed: {report.get('error') or report.get('missing_assets')}"),
        (not (clash.get("clashscore") or 0) > 0 or not clash.get("clashscore_clashes"), f"no MolProbity Clashscore: {clash.get('fallback_message') or clash}"),
        ((report.get("python_script") or {}).get("ok") is not True, f"a user's Python script does not run: {report.get('python_script')}"),
    ) if bad]
    root = str(report.get("resource_root") or "?")
    kind = PureWindowsPath if "\\" in root else PurePosixPath
    for name, version in (("probe", PROBE_VERSION), ("reduce", REDUCE_VERSION)):
        tool = (clash.get("tools") or {}).get(name) or {}
        if not tool or not kind(tool["path"]).is_relative_to(kind(root)):
            problems.append(f"{name} is not the one of the package: {tool.get('path')}")
        elif tool["version"] != version:
            problems.append(f"{name} is {tool['version']} instead of {version}")
    return problems


def window_problems(result):
    """The same for the result of --smoke, the application's own check of its window."""
    if not result:
        return ["no result: the window did not open"]
    panels = result.get("panels") or {}
    problems = [f"missing in the window: {name}" for name, there in panels.items() if not there] or ([] if panels else ["the window is empty"])
    problems += [f"{key} is not true" for key in ("loaded_2i0f_in_objects", "loaded_af_in_objects", "plots_svg_rendered") if result.get(key) is not True]
    return problems + ([result["smoke_error"]] if result.get("smoke_error") else [])


def environment(data, default_data):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "EUMBRA_", "LD_LIBRARY_PATH")) and k.upper() != "PATH"}
    if not default_data:
        env["EUMBRA_DATA_DIR"] = str(data)
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    env["PATH"] = os.pathsep.join([str(windows / "System32"), str(windows)]) if sys.platform == "win32" else str(data / "no-programs")
    if sys.platform.startswith("linux"):
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = SOFTWARE_WEBGL
    return env


def start(program, option, variable, env, folder, seconds):
    """Run the program and return its exit code (None: it had to be stopped), its JSON file and the end of its output."""
    target = folder / f"{option.strip('-')}.json"
    log = folder / f"{option.strip('-')}.log"
    windows = sys.platform == "win32"
    with open(log, "wb") as output:
        process = subprocess.Popen([str(program), option], env={**env, variable: str(target)}, cwd=tempfile.gettempdir(), stdout=output, stderr=output, start_new_session=not windows)
        try:
            process.wait(seconds)
            code = process.returncode
        except subprocess.TimeoutExpired:
            code = None
            if windows:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(30)
    return code, json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}, log.read_text(encoding="utf-8", errors="replace")[-2500:]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("program", type=Path)
    ap.add_argument("--window", action="store_true", help="also open the window (needs a display)")
    ap.add_argument("--default-data", action="store_true", help="use the user's own data folder instead of an empty one")
    ap.add_argument("--report", type=Path, help="write the results to this JSON file")
    args = ap.parse_args()
    program, results = args.program.absolute(), {}
    before = () if check_scripts.WINDOWS else set(check_scripts.processes().items())
    with tempfile.TemporaryDirectory(prefix="eumbra-check-", ignore_cleanup_errors=True) as td:
        checks = [("--smoke-test", "EUMBRA_SMOKE_REPORT", headless_problems, 300)]
        if args.window:
            checks.append(("--smoke", "EUMBRA_SMOKE_RESULT", window_problems, 300))
        for option, variable, judge, seconds in checks:
            data = Path(td) / f"data{option}"
            data.mkdir()
            code, result, log = start(program, option, variable, environment(data, args.default_data), Path(td), seconds)
            problems = judge(result) + ([] if code == 0 else [f"no end after {seconds} s" if code is None else f"exit code {code}"])
            results[option] = dict(problems=problems, exit_code=code, result=result, **({"output": log} if problems else {}))
            print(f"{program} {option}: {'; '.join(problems) if problems else 'passed'}", flush=True)
        data, log = Path(td) / "data-scripts", Path(td) / "scripts.log"
        data.mkdir()
        problems, facts = check_scripts.check(program, environment(data, args.default_data), data, log, before)
        results["scripts"] = dict(problems=problems, result=facts, **({"output": log.read_text(encoding="utf-8", errors="replace")[-2500:]} if problems else {}))
        print(f"{program} scripts: {'; '.join(problems) if problems else 'passed'}", flush=True)
    text = json.dumps(results, indent=1, ensure_ascii=False)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    failed = any(r["problems"] for r in results.values())
    print(text if failed else json.dumps(dict(molprobity=results["--smoke-test"]["result"].get("molprobity"), scripts=results["scripts"]["result"]), indent=1), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    sys.exit(main())
