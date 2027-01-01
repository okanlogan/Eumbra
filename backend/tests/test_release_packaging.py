"""A release must contain Reduce and Probe and must open its window on Linux; a package that cannot must not be built or published."""

import hashlib
import importlib.util
import itertools
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.engines import molprobity as mp  # noqa: E402
from backend.engines import usalign_distribution as us  # noqa: E402

WORKFLOWS = {name: re.sub(r"(?m)^\s*#.*\n", "", (ROOT / ".github" / "workflows" / f"{name}.yml").read_text(encoding="utf-8")) for name in ("ci", "release", "native-validation")}  # without comments
WINDOW_PLUGIN = {"libxcb-cursor0", "libxcb-icccm4", "libxcb-keysyms1", "libxcb-shape0", "libxkbcommon-x11-0"}
WEB_ENGINE = {"libnss3", "libxtst6", "libasound2"}
EXE = ".exe" if sys.platform == "win32" else ""


def _load(path):
    spec = importlib.util.spec_from_file_location(f"eumbra_{path.stem}_release", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def build():
    return _load(ROOT / "packaging" / "build.py")


@pytest.fixture
def check():
    return _load(ROOT / "scripts" / "check_package.py")


def _molprobity_folder(folder):
    """A complete distribution with stand-in programs: only the files and their manifest matter here."""
    folder.mkdir(parents=True, exist_ok=True)
    names = [f"probe{EXE}", f"reduce{EXE}", mp.HET_DICT, *mp.LICENSES["probe"].values(), *mp.LICENSES["reduce"].values()]
    for name in names:
        (folder / name).write_bytes(name.encode())
    (folder / mp.MANIFEST).write_text("".join(f"{hashlib.sha256(n.encode()).hexdigest()}  {n}\n" for n in names), encoding="ascii")
    return folder


# -- Workflows --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(WORKFLOWS))
def test_workflow_installs_the_libraries_of_the_qt_window_and_no_multimedia(name):
    installed = {p for block in re.findall(r"apt-get install -y (.+)", WORKFLOWS[name]) for p in block.split()}
    assert WINDOW_PLUGIN | WEB_ENGINE <= installed
    assert not {p for p in installed if p.startswith(("libva", "libpulse", "gstreamer", "libavcodec"))}


@pytest.mark.parametrize("name", list(WORKFLOWS))
def test_linux_package_is_built_in_one_fixed_ubuntu_22_04(name):
    """A moving label such as ubuntu-latest raises the glibc that the package needs, without any change of the code."""
    text = WORKFLOWS[name]
    images = set(re.findall(r"image: (ubuntu\S+@sha256:[0-9a-f]{64})", text))
    assert len(images) == 1 and images.pop().startswith("ubuntu:22.04@")
    assert len({i for w in WORKFLOWS.values() for i in re.findall(r"image: (ubuntu\S+@\S+)", w)}) == 1
    assert "container: ${{ matrix.container }}" in text and "ubuntu-latest" not in text and "ubuntu-22.04" not in text
    assert re.search(r'RUNNER_OS.*Linux.*\n(?:.*\n){0,3}.*constraints\.txt', text) or name == "native-validation"


@pytest.mark.parametrize("name", ["ci", "release"])
def test_workflow_builds_all_engines_and_a_release_package(name):
    text = WORKFLOWS[name]
    assert "python scripts/bundle_engines.py" in text
    assert re.search(r"packaging/build\.py .*--release\b", text)
    assert "check_package.py" in text and "--window" in text
    # The check of the package must come after the build and before anything is uploaded.
    assert text.index("bundle_engines.py") < text.index("packaging/build.py") < text.index("check_package.py")


def test_release_checks_every_installer_before_the_release():
    text = WORKFLOWS["release"]
    disk_image = text[text.index("- name: Disk image check"):].split("- name:")[1]
    assert disk_image.index("check_package.py") < disk_image.index('scripts/detach_image.py" "$mnt"') < disk_image.index("volume still mounted")
    assert [line.strip() for line in disk_image.splitlines() if "hdiutil detach" in line] == ["trap 'hdiutil detach \"$mnt\" -force >/dev/null 2>&1 || true' EXIT"]
    for step in ("Installer check", "Debian package check", "Disk image check"):
        body = text[text.index(step):].split("\n      - name:")[0]
        assert "check_package.py" in body, step
    linux = text[text.index("  linux-packages:"):text.index("  other-linux:")]
    assert "needs: build" in linux and "scripts/check_clean_linux.py" in linux and "--analyses" in linux
    assert {"ubuntu:22.04", "ubuntu:24.04", "ubuntu:26.04", "debian:12"} == set(re.findall(r"image: (\S+)", linux))
    publish = text[text.index("  publish:"):]
    assert "needs: [build, linux-packages]" in publish and "if: startsWith(github.ref, 'refs/tags/v')" in publish


@pytest.mark.parametrize("name", ["ci", "release"])
def test_workflow_uses_free_standard_runners(name):
    runners = set(re.findall(r"(?:runs-on|- os): ([\w.-]+)", WORKFLOWS[name]))
    assert runners <= {"windows-latest", "ubuntu-24.04", "macos-latest"}
    assert "continue-on-error" not in WORKFLOWS[name]


# -- Engines ----------------------------------------------------------------------------------------------


def test_bundle_copies_programs_licences_and_manifest(tmp_path, monkeypatch):
    bundle = _load(ROOT / "scripts" / "bundle_engines.py")
    built, bundled = tmp_path / "built", tmp_path / "bin"
    built.mkdir()
    monkeypatch.setattr(bundle, "get_bin_dir", lambda: built)
    monkeypatch.setattr(bundle, "get_bundled_bin_dir", lambda: bundled)
    monkeypatch.setattr(us, "LICENSE_SHA256", hashlib.sha256(b"licence").hexdigest())
    calls = []

    def usalign(_say):
        calls.append("usalign")
        (built / f"USalign{EXE}").write_bytes(b"program")
        (built / us.LICENSE_NAME).write_bytes(b"licence")
        (built / us.MANIFEST_NAME).write_text(us.build_manifest(built / f"USalign{EXE}"), encoding="ascii")

    monkeypatch.setattr(bundle.USALIGN_ENGINE, "install", usalign)
    monkeypatch.setattr(mp, "build", lambda _say: (calls.append("molprobity"), _molprobity_folder(built)))
    bundle.bundle()
    assert calls == ["usalign", "molprobity"] and mp.verify_distribution(bundled)
    assert {p.name for p in bundled.iterdir()} == {p.name for p in built.iterdir()}
    bundle.bundle()  # complete: nothing is built twice
    assert calls == ["usalign", "molprobity"]
    (bundled / mp.HET_DICT).write_bytes(b"changed")
    bundle.bundle()  # repaired from the verified build
    assert mp.verify_distribution(bundled) and calls == ["usalign", "molprobity"]


def test_packaged_engines_must_equal_the_verified_build(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux" if sys.platform == "darwin" else sys.platform)
    source, packaged = _molprobity_folder(tmp_path / "bin"), _molprobity_folder(tmp_path / "packaged")
    mp.verify_packaged(source, packaged)
    (packaged / "Reduce-NOTICE.txt").unlink()
    with pytest.raises(RuntimeError, match="Reduce-NOTICE"):
        mp.verify_packaged(source, packaged)
    with pytest.raises(RuntimeError, match="not in the package"):
        mp.verify_packaged(source, tmp_path / "empty")


def test_packaged_mac_programs_are_checked_by_signature_and_version(tmp_path, monkeypatch):
    """PyInstaller signs its Mach-O copies again, so there only the other files can be compared byte by byte."""
    source, packaged = tmp_path / "bin", tmp_path / "packaged"
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setitem(globals(), "EXE", "")
    _molprobity_folder(source), _molprobity_folder(packaged)
    (packaged / "probe").write_bytes(b"signed again")
    signed = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **_k: signed.append(Path(cmd[-1]).name))
    versions = {"probe": mp.PROBE_VERSION, "reduce": mp.REDUCE_VERSION}
    for engine in (mp.PROBE_ENGINE, mp.REDUCE_ENGINE):
        monkeypatch.setattr(engine, "probe_version", lambda path: versions[Path(path).name])
    mp.verify_packaged(source, packaged)
    assert sorted(signed) == ["probe", "reduce"]
    versions["probe"] = "probe.1.0"
    with pytest.raises(RuntimeError, match="probe"):
        mp.verify_packaged(source, packaged)


# -- build.py ---------------------------------------------------------------------------------------------


def _prepared(build, monkeypatch, tmp_path):
    """Everything before the PDF step works; the step itself ends the build."""
    class Continued(Exception):
        pass

    def stop(*_):
        raise Continued

    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build, "ensure_icons", lambda *_: None)
    monkeypatch.setattr(build, "generate_command_reference_pdf", stop)
    monkeypatch.setattr(us, "verify_distribution", lambda *_: None)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / f"USalign{EXE}").write_bytes(b"x")
    return Continued


def test_release_build_needs_reduce_and_probe_but_a_local_build_does_not(build, monkeypatch, tmp_path, capsys):
    continued = _prepared(build, monkeypatch, tmp_path)
    with pytest.raises(RuntimeError, match="Reduce and Probe"):
        build.main(["--release"])
    with pytest.raises(continued):
        build.main([])
    assert "no MolProbity Clashscore" in capsys.readouterr().out
    _molprobity_folder(tmp_path / "bin")
    with pytest.raises(continued):
        build.main(["--release"])


def test_release_build_stops_if_the_linux_window_libraries_are_missing(build, monkeypatch, tmp_path, capsys):
    from scripts.native_validation import binaries

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(binaries, "missing_window_libraries", lambda _r: {"libqxcb.so": ["libxcb-icccm.so.4", "libxcb-shape.so.0"]})
    with pytest.raises(RuntimeError, match="libxcb-icccm.so.4, libxcb-shape.so.0"):
        build.check_window_libraries(tmp_path, release=True)
    build.check_window_libraries(tmp_path, release=False)
    assert "libxcb-shape.so.0" in capsys.readouterr().out
    monkeypatch.setattr(binaries, "missing_window_libraries", lambda _r: {})
    build.check_window_libraries(tmp_path, release=True)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(binaries, "missing_window_libraries", lambda _r: pytest.fail("only Linux has this plugin"))
    build.check_window_libraries(tmp_path, release=True)


# -- check_package.py -------------------------------------------------------------------------------------


def _report(**change):
    tools = {n: {"path": f"/opt/eumbra/_internal/bin/{n}", "version": v} for n, v in (("probe", mp.PROBE_VERSION), ("reduce", mp.REDUCE_VERSION))}
    result = {"tools": tools, "clashscore": 12.5, "clashscore_clashes": 4, "clashscore_atoms": 410, "ok": True}
    return {"ok": True, "frozen": True, "resource_root": "/opt/eumbra/_internal", "molprobity": {**result, **change}, "python_script": {"ok": True}}


def test_package_is_refused_if_its_scripts_are_not_checked(check, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(check, "start", lambda *_: (0, _report(), ""))
    answers = iter([([], {"empty_script_s": [0.2]}), (["a crash of a script ended Eumbra"], {})])
    monkeypatch.setattr(check.check_scripts, "check", lambda *_: next(answers))
    monkeypatch.setattr(sys, "argv", ["check_package.py", str(tmp_path / "Eumbra"), "--report", str(tmp_path / "report.json")])
    assert check.main() == 0
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["scripts"]["result"] == {"empty_script_s": [0.2]}
    monkeypatch.setattr(check.check_scripts, "check", lambda _program, _env, folder, log, _before: (log.write_text("log"), next(answers))[1])
    assert check.main() == 1
    assert "a crash of a script ended Eumbra" in capsys.readouterr().out


def _programs(check, change=None):
    """What the programs of a script print if everything is right; `change` spoils one of them."""
    own = check.check_scripts.USERS_OWN
    text = "\n".join(f"{k}={v}" for k, v in {**own, "HOME": "x"}.items()) + "\n"
    programs = {"python": dict(exit_code=0, stdout=json.dumps({**own, "HOME": "x"}), stderr=""), "shell": dict(exit_code=0, stdout=text, stderr=""), "shell of a shell": dict(exit_code=0, stdout=text, stderr="")}
    for name, values in (change or {}).items():
        programs[name].update(values)
    return programs


def test_script_check_does_not_quote_commands_for_cmd(check):
    """`cmd /c "cmd /c set"` runs `cmd /c set"`: cmd takes a quoted text that starts with "cmd " for the name of a
    program, keeps both quotes, and the second one ends up in the inner command (bugs.python.org/msg321271)."""
    shells = check.check_scripts.WINDOWS_SHELLS
    assert {name: command.count("/c") for name, command in shells.items()} == {"shell": 1, "shell without AutoRun": 1, "shell of a shell": 2, "shell of a shell without AutoRun": 2}
    lines = {name: subprocess.list2cmdline(command) for name, command in shells.items()}
    assert not [line for line in lines.values() if '"' in line], lines
    assert lines["shell of a shell"] == "cmd /c cmd /c set"


def test_script_check_commands_work_here(check, tmp_path):
    """With the real shell of this system, in a folder with spaces and Turkish letters."""
    scripts, folder, programs = check.check_scripts, tmp_path / "Öğrenci çalışma klasörü ğüşıİ", {}
    folder.mkdir()
    for name, command in scripts.PROGRAMS.items():
        p = subprocess.run(command, cwd=folder, env={**os.environ, **scripts.USERS_OWN}, capture_output=True, text=True, errors="replace", timeout=60)
        programs[name] = dict(exit_code=p.returncode, stdout=p.stdout, stderr=p.stderr)
    assert {"shell", "shell of a shell"} <= set(programs)
    assert scripts.environment_problems(None, dict(scripts.USERS_OWN), programs, str(tmp_path / "package")) == []


@pytest.mark.parametrize("change, words", [
    ({}, []),
    ({"shell of a shell": dict(stdout="", stderr="'cmd' is not recognized", exit_code=1)}, ["shell of a shell", "exit code 1", "0 variables", "not recognized"]),
    ({"shell": dict(stdout="COMSPEC=x\n")}, ["shell:", "1 variables", "EUMBRA_CHECK_VALUE", "PYTHONHOME"]),
    ({"python": dict(stdout="Fatal Python error")}, ["python:", "no JSON"]),
    ({"python": dict(stdout=json.dumps({"_PYI_ARCHIVE_FILE": "x"}))}, ["python:", "of the package", "_PYI_ARCHIVE_FILE"]),
])
def test_script_check_says_where_the_environment_is_lost(check, change, words):
    own = check.check_scripts.USERS_OWN
    problems = check.check_scripts.environment_problems(dict(own), dict(own), _programs(check, change), str(ROOT / "package"))
    assert bool(problems) == bool(words)
    assert all(word in " ".join(problems) for word in words), problems


def test_script_check_tells_eumbra_from_its_script(check):
    own = check.check_scripts.USERS_OWN
    lost = {name: None for name in own}
    problems = " ".join(check.check_scripts.environment_problems(dict(own), lost, _programs(check), "/package"))
    assert "the script itself" in problems and "Eumbra itself" not in problems
    problems = " ".join(check.check_scripts.environment_problems(lost, lost, _programs(check), "/package"))
    assert "Eumbra itself" in problems
    assert check.check_scripts.environment_problems(None, dict(own), _programs(check), "/package") == []  # not measured


def test_script_check_never_prints_other_variables(check):
    """The reports are uploaded, and an environment may hold secrets."""
    programs = _programs(check, {"shell": dict(stdout="API_TOKEN=secret-value\n", exit_code=0)})
    own = check.check_scripts.USERS_OWN
    assert "secret-value" not in " ".join(check.check_scripts.environment_problems(dict(own), dict(own), programs, "/package"))


def test_script_check_knows_when_a_process_has_ended(check):
    process = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    assert check.check_scripts.running(process.pid)
    process.stdin.close()
    # Not waited for: on Linux and macOS it stays in the list of processes, as in a container without an init process.
    assert check.check_scripts.until(lambda: not check.check_scripts.running(process.pid), 30)
    process.wait()


SLOW_WRITING = """import builtins, time
class Slow:
    def __init__(self, file): self.file = file
    def __enter__(self): return self
    def __exit__(self, *_): self.file.close()
    def write(self, text):
        time.sleep(0.3)
        self.file.write(text)
really_open = open
builtins.open = lambda *args: Slow(really_open(*args))
"""


class StandInForEumbra:
    """A process and its server, as far as Check.end_of_eumbra() uses them: a request ends when its script does, or is cut off."""

    pid = os.getpid()

    def __init__(self, ends_its_script=True, prelude=""):
        self.ends_its_script, self.prelude = ends_its_script, prelude
        self.started, self.killed, self.script = queue.Queue(), threading.Event(), None

    def run(self, text, _name):
        script = subprocess.Popen([sys.executable, "-c", self.prelude + text])
        self.started.put(script)
        while script.poll() is None and not self.killed.wait(0.02):
            pass
        if self.killed.is_set():
            raise ConnectionResetError("the server is gone")
        return {"returncode": script.returncode}

    def poll(self):
        return -9 if self.killed.is_set() else None

    def kill(self):
        self.script = self.started.get(timeout=60)
        self.killed.set()
        if self.ends_its_script:
            self.script.kill()

    def wait(self, _seconds):
        if self.ends_its_script:
            self.script.wait(30)

    def clean_up(self):
        script = self.script or self.started.get(timeout=60)
        script.kill()
        script.wait(30)


@pytest.mark.parametrize("ends", [True, False])
def test_script_check_sees_whether_a_script_ends_with_eumbra(check, monkeypatch, tmp_path, ends):
    """Also if the check looks at the worst moment: a file is empty between its opening and its first text."""
    scripts, eumbra, sign = check.check_scripts, StandInForEumbra(ends, SLOW_WRITING), tmp_path / "alive.txt"
    really_until = scripts.until
    checked = scripts.Check("", eumbra, tmp_path)
    monkeypatch.setattr(checked, "run", eumbra.run)

    def until(condition, seconds=20.0 if ends else 1.0):  # a script that goes on is not waited for as long as in a real package
        met = really_until(condition, seconds)
        really_until(lambda: sign.is_file() and not sign.read_text(), 0.7)  # the worst moment, if there is one
        return met

    monkeypatch.setattr(scripts, "until", until)
    try:
        checked.end_of_eumbra()
        assert [p for p in checked.problems if "goes on after Eumbra was killed" not in p] == []
        assert checked.problems == ([] if ends else [f"the script {int(sign.read_text())} goes on after Eumbra was killed"])  # in a venv on Windows this is not the process that the test started
    finally:
        eumbra.clean_up()


@pytest.mark.parametrize("slow", ["", "import atexit, time\natexit.register(time.sleep, 1)\n"], ids=["at once", "slowly"])
def test_script_check_refuses_a_script_that_ended_too_early(check, monkeypatch, tmp_path, slow):
    """Such a script says nothing about the end of Eumbra. It counts that it ended, not how long its process takes to go."""
    eumbra = StandInForEumbra(prelude=slow)
    checked = check.check_scripts.Check("", eumbra, tmp_path)
    monkeypatch.setattr(checked, "run", lambda text, name: eumbra.run(text.replace("while True:", "while False:"), name))
    try:
        checked.end_of_eumbra()
        assert len(checked.problems) == 1 and "ended before Eumbra" in checked.problems[0], checked.problems
    finally:
        eumbra.clean_up()


def test_script_check_says_why_the_last_script_did_not_start(check, monkeypatch, tmp_path):
    checked = check.check_scripts.Check("", StandInForEumbra(), tmp_path)
    monkeypatch.setattr(checked, "run", lambda *_: {"returncode": 1, "stderr": "no permission"})
    checked.end_of_eumbra()
    assert len(checked.problems) == 1 and "did not start" in checked.problems[0] and "no permission" in checked.problems[0]


def test_script_check_looks_for_a_finished_script_before_its_number_is_used_again(check, monkeypatch, tmp_path):
    """Windows soon gives the process ID of a finished script to another program."""
    scripts, reused = check.check_scripts, []
    checked = scripts.Check("", StandInForEumbra(), tmp_path)
    steps = scripts.Check.STEPS
    for name in steps:
        monkeypatch.setattr(checked, name, lambda: None)
    monkeypatch.setattr(checked, steps[0], lambda: checked.pids.append(4711))
    monkeypatch.setattr(checked, steps[1], lambda: reused.append(4711))
    monkeypatch.setattr(scripts, "running", lambda pid: pid in reused)
    assert checked()[0] == []
    monkeypatch.setattr(scripts, "until", lambda condition, seconds=20.0: bool(condition()))
    monkeypatch.setattr(checked, steps[0], lambda: checked.pids.append(4712))
    monkeypatch.setattr(scripts, "running", lambda pid: pid == 4712)  # this one really goes on
    assert checked()[0] == ["processes of finished scripts are still there: [4712]"]


if sys.platform != "win32":  # there the uninstaller of the release check finds files in use

    def test_script_check_finds_processes_that_the_package_left(check, monkeypatch, tmp_path):
        """Whoever started them: here a program without any connection to the check."""
        scripts = check.check_scripts
        before = set(scripts.processes().items())
        assert os.getpid() in dict(before)
        code = "import sys\nprint('ready', flush=True)\nsys.stdin.read()"
        with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as left:
            try:
                assert left.stdout.readline() == "ready\n"
                really_processes = scripts.processes  # "the package" is the folder of Python here, and another Python may start meanwhile
                monkeypatch.setattr(scripts, "processes", lambda: {pid: program for pid, program in really_processes().items() if pid == left.pid or (pid, program) in before})
                checked = scripts.Check("", left, tmp_path, before)
                checked.package_is_seen()
                assert len(checked.problems) == 1 and "is not seen" in checked.problems.pop()  # the folder is not known yet
                checked.package = Path(scripts.processes()[left.pid]).parent
                checked.package_is_seen()
                assert checked.problems == []
                really_until = scripts.until
                monkeypatch.setattr(scripts, "until", lambda condition, seconds: really_until(condition, 0.2))
                checked.nothing_left()
                assert len(checked.problems) == 1 and f"still run: {{{left.pid}: " in checked.problems.pop()
                monkeypatch.setattr(scripts, "until", really_until)
            finally:
                left.kill()
                left.wait(30)
            checked.nothing_left()
            assert checked.problems == []

    @pytest.mark.parametrize("moment", ["before ps looks", "while /proc is read"] if sys.platform == "linux" else ["before ps looks"])
    def test_process_that_ends_during_the_question_has_ended(check, monkeypatch, moment):
        """Linux then answers "no such process" when the file is read, and ps of macOS says nothing."""
        scripts = check.check_scripts
        process = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)

        def end():
            process.kill()
            process.wait(30)

        if moment == "before ps looks":
            really_run = subprocess.run
            monkeypatch.setattr(scripts, "MAC", True)
            monkeypatch.setattr(scripts.subprocess, "run", lambda command, **options: (end() if command[0] == "ps" else None, really_run(command, **options))[1])
        else:

            def read_text(path, **options):
                with open(path, **options) as file:
                    end()
                    return file.read()

            monkeypatch.setattr(scripts.Path, "read_text", read_text)
        try:
            assert scripts.running(process.pid) is False
            assert process.returncode is not None  # it did end at that moment
        finally:
            end()
            process.stdin.close()

    def test_process_id_that_was_used_before_by_another_program_is_no_excuse(check, tmp_path, monkeypatch):
        checked = check.check_scripts.Check("", StandInForEumbra(), tmp_path, {(100, "/usr/bin/git"), (200, "/opt/eumbra/Eumbra")})
        checked.package = Path("/opt/eumbra")
        monkeypatch.setattr(check.check_scripts, "processes", lambda: {100: "/opt/eumbra/Eumbra", 200: "/opt/eumbra/Eumbra", 300: "/usr/bin/git"})
        assert checked.of_the_package() == {100: "/opt/eumbra/Eumbra"}  # 200 is an Eumbra that the user had open

    def test_check_of_the_package_also_sees_what_the_window_left(check, monkeypatch, tmp_path):
        """Processes are compared with those before the first start of Eumbra, not before the check of the scripts."""
        order, given = [], []
        monkeypatch.setattr(check.check_scripts, "processes", lambda: order.append("processes") or {1: "/sbin/init"})
        monkeypatch.setattr(check, "start", lambda *_: order.append("start") or (0, _report(), ""))
        monkeypatch.setattr(check.check_scripts, "check", lambda *arguments: given.append(arguments[4]) or ([], {"a": 1}))
        monkeypatch.setattr(sys, "argv", ["check_package.py", str(tmp_path / "Eumbra")])
        assert check.main() == 0
        assert order == ["processes", "start"] and given == [{(1, "/sbin/init")}]


def test_script_check_reports_a_program_that_does_not_start(check, tmp_path):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    problems, facts = check.check_scripts.check(sys.executable, environment, tmp_path, tmp_path / "log.txt")  # Python knows no --smoke-test
    assert facts == {} and "no server for the scripts" in problems[0]


def test_headless_check_requires_the_packaged_programs_and_a_real_clashscore(check):
    assert check.headless_problems(_report()) == []
    assert check.headless_problems({}) and check.headless_problems({**_report(), "frozen": False})
    assert check.headless_problems({**_report(), "ok": False, "error": "x"})
    assert check.headless_problems({**_report(), "python_script": {"ok": False, "stderr": "x"}})
    assert check.headless_problems({k: v for k, v in _report().items() if k != "python_script"})  # not tried is not passed
    assert check.headless_problems(_report(tools={}, clashscore=None))  # what a package without the programs reports
    assert check.headless_problems(_report(clashscore=0.0, clashscore_clashes=0))  # the test structure has clashes
    foreign = _report()
    foreign["molprobity"]["tools"]["probe"]["path"] = "/usr/local/bin/probe"
    assert any("probe" in p for p in check.headless_problems(foreign))
    other = _report()
    other["molprobity"]["tools"]["reduce"]["version"] = "reduce.3.23"
    assert any("reduce" in p for p in check.headless_problems(other))


def test_window_check_requires_the_interface_and_loaded_structures(check):
    panels = dict.fromkeys(("workbench_canvas", "objects_panel", "reps_panel", "seq_strip", "console", "axis_gizmo", "has_webgl_canvas"), True)
    good = {"panels": panels, "smoke_error": None, "loaded_2i0f_in_objects": True, "loaded_af_in_objects": True, "plots_svg_rendered": True}
    assert check.window_problems(good) == []
    assert check.window_problems({})  # the program ended before its window opened
    assert check.window_problems({**good, "panels": {**panels, "has_webgl_canvas": False}})
    assert check.window_problems({**good, "loaded_2i0f_in_objects": False}) and check.window_problems({**good, "smoke_error": "x"})
    assert check.window_problems({**good, "plots_svg_rendered": False})


def test_checked_program_sees_no_compiler_and_no_earlier_data(check, monkeypatch, tmp_path):
    monkeypatch.setenv("PYTHONPATH", "/somewhere")
    monkeypatch.setenv("EUMBRA_DATA_DIR", "/has/reduce/from/the/build")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/python/of/the/build/lib")
    env = check.environment(tmp_path, default_data=False)
    assert env["EUMBRA_DATA_DIR"] == str(tmp_path) and not {"PYTHONPATH", "LD_LIBRARY_PATH"} & set(env)
    assert not any(shutil.which(name, path=env["PATH"]) for name in ("gcc", "g++", "cc", "c++", "clang", "clang++"))
    assert "EUMBRA_DATA_DIR" not in check.environment(tmp_path, default_data=True)


def test_smoke_structure_has_clashes(tmp_path, monkeypatch):
    """A Clashscore of 0 would also come from a Probe that finds nothing."""
    import eumbra

    if not all(e.detect().found for e in (mp.PROBE_ENGINE, mp.REDUCE_ENGINE)):
        pytest.skip("Reduce and Probe are not installed")
    server, thread = eumbra._start_backend(port := eumbra._find_free_port())
    try:
        eumbra._wait_for_health(port)
        result = eumbra._smoke_molprobity(f"http://127.0.0.1:{port}")
    finally:
        server.should_exit = True
        thread.join(10)
    assert result["ok"] and result["clashscore"] > 0 and result["clashscore_clashes"] > 0, json.dumps(result)


# -- .deb -------------------------------------------------------------------------------------------------


def test_deb_names_what_the_package_needs_from_the_system_and_nothing_else(build):
    names = {n for entry in build.DEB_DEPENDS for n in re.split(r"\s*\|\s*", entry)}
    assert not {n for n in names if n.startswith(("libva", "libpulse", "gstreamer", "gcc", "g++"))}
    assert names == {"libgl1", "libegl1", "libgbm1", "libstdc++6", "libgcc-s1", "libxcb1", "libxcb-dri3-0", "xkb-data", "fontconfig-config"}
    control = build._deb_control("0.3.6", 1, "T <t@example.org>")
    assert f"Depends: {', '.join(build.DEB_DEPENDS)}\n" in control
    assert "Depends: libc6 (>= 2.38), libgl1" in build._deb_control("0.3.6", 1, "T <t@example.org>", "2.38")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"sudo apt install {' '.join(build.DEB_DEPENDS)}" in readme  # the .tar.gz cannot declare them itself


def test_deb_asks_for_the_glibc_its_programs_need(build, tmp_path):
    header = b"\x7fELF\x02\x01\x01" + bytes(9) + (2).to_bytes(2, "little") + (62).to_bytes(2, "little") + bytes(44)
    (tmp_path / "a").write_bytes(header + b"GLIBC_2.17\0GLIBC_2.38\0")
    (tmp_path / "text.txt").write_bytes(b"GLIBC_2.99")  # not a program
    assert build.required_glibc(tmp_path) == "2.38"
    (tmp_path / "a").unlink()
    assert build.required_glibc(tmp_path) == ""


def _elf(*symbols):
    header = b"\x7fELF\x02\x01\x01" + bytes(9) + (2).to_bytes(2, "little") + (62).to_bytes(2, "little") + bytes(44)
    return header + b"\0".join(s.encode() for s in symbols) + b"\0"


def test_glibc_check_knows_relative_relocations(build, tmp_path):
    """Such a file starts only with glibc 2.36, although all its functions are older."""
    (tmp_path / "a").write_bytes(_elf("GLIBC_2.17", "GLIBC_ABI_DT_RELR"))
    assert build.required_glibc(tmp_path) == "2.36"


@pytest.mark.parametrize("symbols, culprit", [(("GLIBC_2.38",), "glibc 2.38"), (("GLIBC_2.17", "GLIBCXX_3.4.32"), "GLIBCXX_3.4.32"), (("GLIBC_ABI_DT_RELR",), "glibc 2.36"), (("CXXABI_1.3.14",), "CXXABI_1.3.14")])
def test_release_build_stops_if_ubuntu_22_04_could_not_run_it(build, monkeypatch, tmp_path, capsys, symbols, culprit):
    monkeypatch.setattr(sys, "platform", "linux")
    (tmp_path / "good").write_bytes(_elf("GLIBC_2.35", "GLIBCXX_3.4.30", "CXXABI_1.3.13"))
    build.check_linux_baseline(tmp_path, release=True)
    assert capsys.readouterr().out == ""
    (tmp_path / "new.so").write_bytes(_elf(*symbols))
    with pytest.raises(RuntimeError, match=f"{re.escape(culprit)}.*new.so"):
        build.check_linux_baseline(tmp_path, release=True)
    build.check_linux_baseline(tmp_path, release=False)
    assert "new.so" in capsys.readouterr().out
    monkeypatch.setattr(sys, "platform", "darwin")
    build.check_linux_baseline(tmp_path, release=True)


def test_package_takes_driver_interface_and_cpp_runtime_from_the_system(build):
    """Copies from Ubuntu 22.04 are older than the graphics drivers of newer systems need, and the window does not open there."""
    spec = (ROOT / "packaging" / "eumbra.spec").read_text(encoding="utf-8")
    excluded = set(re.findall(r'"(lib[\w+-]+\.so\.\d+)"', spec))
    assert excluded == {"libgbm.so.1", "libstdc++.so.6", "libgcc_s.so.1"} == set(build.LINUX_SYSTEM_LIBRARIES)


def test_release_build_stops_if_a_system_library_was_packed(build, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    (tmp_path / "_internal").mkdir()
    (tmp_path / "_internal" / "libstdc++.so.6").write_bytes(_elf("GLIBC_2.34"))
    with pytest.raises(RuntimeError, match="libstdc"):
        build.check_linux_baseline(tmp_path, release=True)


@pytest.mark.parametrize("name", list(WORKFLOWS))
def test_linux_image_gets_its_own_python_before_the_first_use(name):
    """The runner shows the image its own tool folder, with a Python of the same version that needs a newer glibc."""
    text = WORKFLOWS[name]
    assert re.search(r"container:.*\n\s+image: ubuntu:22\.04@.*\n(?:.*\n){0,4}\s+AGENT_TOOLSDIRECTORY: /opt/", text)
    steps = text[text.index("    steps:"):]
    setup = steps.index("actions/setup-python")
    assert not re.search(r"(?m)(^\s+|run: |\()(python|pip|pytest) ", steps[:setup])
    assert steps.index("apt-get install") < steps.index("actions/checkout") < setup


@pytest.mark.parametrize("name", list(WORKFLOWS))
def test_caches_of_the_linux_image_are_outside_the_mounted_home(name):
    """GitHub mounts HOME from the runner, where another user owns it. pip then turns its cache off and setup-python fails."""
    container = re.search(r"container:.*\n(\s+)image: ubuntu:22\.04@.*\n(?:\1.*\n)+", WORKFLOWS[name])[0]
    for variable in ("PIP_CACHE_DIR", "NPM_CONFIG_CACHE"):
        assert re.search(rf"\s{variable}: /opt/\S+", container), variable
    assert "chmod" not in WORKFLOWS[name] and "--user" not in container


def test_portable_package_is_checked_with_the_package_manager_of_the_distribution():
    """The names of Debian packages mean nothing elsewhere, but the names of the libraries are the same."""
    clean = _load(ROOT / "scripts" / "check_clean_linux.py")
    assert set(clean.SYSTEMS) == {"apt-get", "dnf", "zypper", "pacman"}
    for manager in ("dnf", "zypper"):
        for library in clean.LIBRARIES:
            assert f"'{library}()(64bit)'" in clean.SYSTEMS[manager]["install"]
    import build as packaging_build

    assert set(packaging_build.LINUX_SYSTEM_LIBRARIES) <= set(clean.LIBRARIES)
    assert all(d in clean.SYSTEMS["apt-get"]["install"] for d in packaging_build.DEB_DEPENDS)


def test_library_check_starts_no_program_of_the_system(monkeypatch):
    """ldd is a Bash script. With the package's library path, Bash of Arch Linux and openSUSE does not start."""
    clean = _load(ROOT / "scripts" / "check_clean_linux.py")
    listed = "\tlibc.so.6 => /lib/libc.so.6 (0x1)\n\tlibGL.so.1 => not found\n"
    calls = []

    def fake_run(*command, **_):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, listed, "")

    monkeypatch.setattr(clean, "run", fake_run)
    assert clean.missing_libraries("image", "/opt/eumbra/_internal", "a.so") == ["libGL.so.1"]
    assert calls[0][-3:] == ("image", "/lib64/ld-linux-x86-64.so.2", "/opt/eumbra/_internal/a.so")
    assert "LD_LIBRARY_PATH=/opt/eumbra/_internal" in calls[0]
    assert not re.search(r"[\"' ]ldd /|ldd \{", (ROOT / "scripts" / "check_clean_linux.py").read_text(encoding="utf-8"))
    listed = ""  # no list is not a list without problems
    with pytest.raises(RuntimeError, match="a.so"):
        clean.missing_libraries("image", "/opt/eumbra/_internal", "a.so")


def _program_check(monkeypatch, tmp_path, outside=(0, "3.5.2"), inside=(0, "3.5.2"), tool="bash works\n"):
    clean = _load(ROOT / "scripts" / "check_clean_linux.py")
    script = {name: [list(inside), list(inside)] for name in clean.PROGRAMS}
    replies = iter([{}, {"returncode": 0, "stdout": tool}, {"returncode": 0, "stdout": json.dumps(script)}])
    monkeypatch.setattr(clean, "post", lambda *_: next(replies))
    return clean.system_program_problems("http://127.0.0.1:1", tmp_path, lambda command: outside), len(clean.PROGRAMS)


def test_programs_started_by_the_application_are_checked_too(monkeypatch, tmp_path):
    problems, count = _program_check(monkeypatch, tmp_path)
    assert problems == [] and count >= 7
    problems, _ = _program_check(monkeypatch, tmp_path, inside=(127, "undefined symbol: rl_trim_arg_from_keyseq"))
    assert len(problems) == count and "rl_trim_arg" in problems[0]
    problems, _ = _program_check(monkeypatch, tmp_path, inside=(0, "3.0.2"))  # it starts, but with a library of the package
    assert len(problems) == count
    problems, _ = _program_check(monkeypatch, tmp_path, outside=(127, "not found"), inside=(127, "not found"))
    assert len(problems) == count  # a program that is not installed is no success
    assert len(_program_check(monkeypatch, tmp_path, tool="")[0]) == 1


def test_every_image_gets_the_programs_that_scripts_are_checked_with():
    clean = _load(ROOT / "scripts" / "check_clean_linux.py")
    for system in clean.SYSTEMS.values():
        for name in ("curl", "sqlite", "openssl", "python"):
            assert name in system["programs"]


def test_zypper_gets_package_names():
    """`zypper install /usr/bin/curl` finds nothing: it does not search the file lists (openSUSE bug 1230094)."""
    clean = _load(ROOT / "scripts" / "check_clean_linux.py")
    command = clean.SYSTEMS["zypper"]["programs"]
    assert command.startswith("zypper --non-interactive install ") and "/usr/bin/" not in command
    assert {"bash", "curl", "glib2-tools", "sqlite3", "openssl", "python3"} <= set(command.split())  # gio is in glib2-tools


@pytest.mark.parametrize("installs, absent, count", [(0, (), 0), (104, (), 1), (0, ("gio", "sqlite3"), 2), (104, ("curl", "gio", "sqlite3"), 4)])
def test_programs_that_are_not_installed_are_reported(monkeypatch, installs, absent, count):
    clean = _load(ROOT / "scripts" / "check_clean_linux.py")
    tried = []

    def fake_run(*command, check=True, **_):
        assert not check  # an exception would lose the results of the analyses, which are complete by then
        if command[-1] == "install them":
            return subprocess.CompletedProcess(command, installs, "", "No provider of 'x' found.")
        tried.append(command[-1])
        return subprocess.CompletedProcess(command, int(Path(command[-1]).name in absent), "", "")

    monkeypatch.setattr(clean, "run", fake_run)
    problems = clean.install_programs("image", "install them")
    assert len(problems) == count
    assert sorted(tried) == ["/usr/bin/bash", "/usr/bin/curl", "/usr/bin/gio", "/usr/bin/openssl", "/usr/bin/python3", "/usr/bin/sqlite3"]
    assert all(any(name in p for p in problems) for name in absent)
    if installs:
        assert "exit code 104" in problems[0] and "No provider" in problems[0]


def test_package_has_no_libraries_that_only_a_command_prompt_needs(build, monkeypatch, tmp_path):
    """Bash of newer systems would load them when a user's script starts it, and does not start with them."""
    spec = (ROOT / "packaging" / "eumbra.spec").read_text(encoding="utf-8")
    assert re.search(r'excludes=\[.*\] \+ \(\["readline"\] if is_linux else \[\]\)', spec)
    monkeypatch.setattr(sys, "platform", "linux")
    for name in ("libreadline.so.8", "libtinfo.so.6"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / name).write_bytes(_elf("GLIBC_2.34"))
        with pytest.raises(RuntimeError, match=re.escape(name)):
            build.check_linux_baseline(folder, release=True)


# -- Which jobs of release.yml run when another one failed ------------------------------------------------


def _release_job(name):
    text = WORKFLOWS["release"]
    return re.split(r"(?m)^  (?=\S)", text[text.index("\njobs:\n") + 7 :])[["build", "linux-packages", "other-linux", "publish"].index(name) + 1]


def _condition(job):
    """(jobs it needs, condition) as written in release.yml."""
    body = _release_job(job)
    needs, condition = re.search(r"(?m)^    needs: (.+)$", body)[1], re.search(r"(?m)^    if: (.+)$", body)
    return re.findall(r"[\w-]+", needs), condition[1] if condition else ""


def _evaluate(expression, values, cancelled=False, ancestors_ok=True):
    """The part of GitHub's expressions that release.yml uses in the conditions of its jobs and in the output of `build`."""
    functions = dict(cancelled=lambda: cancelled, always=lambda: True, success=lambda: ancestors_ok and not cancelled, failure=lambda: not ancestors_ok, startsWith=lambda text, start: text.startswith(start))
    code = re.sub(r"^\$\{\{\s*|\s*\}\}$", "", expression.strip())
    code = re.sub(r"!(?!=)", " not ", code.replace("&&", " and ").replace("||", " or "))
    code = re.sub(r"\b(?:github|needs|matrix|steps)\.[\w.-]+", lambda name: repr(values[name[0]]), code).strip()
    return eval(code, {"__builtins__": {}}, functions)  # noqa: S307 - text of this repository


def _runs(job, results, values, cancelled):
    needs, condition = _condition(job)
    ok = all(results[n] == "success" for n in needs)
    if not re.search(r"\b(success|failure|always|cancelled)\(\)", condition):  # GitHub then adds "success() &&"
        condition = f"success() && ({condition or '1 == 1'})"
    return bool(_evaluate(condition, values, cancelled, ok))


def _release_run(failed=(), cancelled=False, ref="refs/heads/ci/native-validation"):
    """Results of the jobs of release.yml if the parts in `failed` fail."""
    output = re.search(r"(?m)^      linux_artifact: (.+)$", _release_job("build"))[1]
    artifact = ""
    for target in ("win64", "linux-x64", "macos-arm64"):  # an empty output does not replace that of another job of the matrix
        uploaded = "" if target in failed else {"win64": "11", "linux-x64": "22", "macos-arm64": "33"}[target]
        artifact = _evaluate(output, {"matrix.asset_label": target, "steps.upload.outputs.artifact-id": uploaded}) or artifact
    values = {"github.ref": ref, "needs.build.outputs.linux_artifact": artifact}
    results = {"build": "failure" if {"win64", "linux-x64", "macos-arm64"} & set(failed) else "success"}
    for job in ("linux-packages", "other-linux", "publish"):
        results[job] = ("failure" if job in failed else "success") if _runs(job, results, values, cancelled) else "skipped"
    return results, artifact


TAG = "refs/tags/v9.9.9"


@pytest.mark.parametrize("failed", [(), ("win64",), ("macos-arm64",), ("win64", "macos-arm64")])
def test_linux_packages_are_tested_whatever_the_other_builds_do(failed):
    results, artifact = _release_run(failed, ref=TAG)
    assert artifact == "22"  # the package of Linux, never that of another system
    assert (results["linux-packages"], results["other-linux"]) == ("success", "success")
    assert results["publish"] == ("skipped" if failed else "success")


@pytest.mark.parametrize("failed", [("linux-x64",), ("linux-x64", "macos-arm64"), ("win64", "linux-x64", "macos-arm64")])
def test_failed_linux_build_is_not_tested_as_if_it_had_passed(failed):
    results, artifact = _release_run(failed, ref=TAG)
    assert artifact == ""
    assert {results[j] for j in ("linux-packages", "other-linux", "publish")} == {"skipped"}


@pytest.mark.parametrize("failed", [(), ("macos-arm64",)])
def test_cancelled_run_starts_no_further_job(failed):
    results, _ = _release_run(failed, cancelled=True, ref=TAG)
    assert {results[j] for j in ("linux-packages", "other-linux", "publish")} == {"skipped"}


def test_release_is_published_only_if_every_required_job_passed():
    required = ("win64", "linux-x64", "macos-arm64", "linux-packages")
    for n in range(len(required) + 1):
        for failed in itertools.combinations(required, n):
            assert _release_run(failed, ref=TAG)[0]["publish"] == ("skipped" if failed else "success"), failed
            assert _release_run(failed)[0]["publish"] == "skipped", failed  # no tag
    assert _release_run(("other-linux",), ref=TAG)[0]["publish"] == "success"  # Fedora, Arch Linux, openSUSE, Mint: information only
    # No function that would let it run in spite of a failure.
    assert _condition("publish") == (["build", "linux-packages"], "startsWith(github.ref, 'refs/tags/v')")


def test_linux_jobs_test_exactly_the_package_that_this_build_uploaded():
    """By ID. After "Re-run all jobs", the run still holds the packages of the attempt before, under the same name."""
    build = _release_job("build")
    steps = build.split("\n      - name: ")[1:]
    assert steps[-1].startswith("Upload platform release artifact\n        id: upload\n        uses: actions/upload-artifact@")  # after every check
    assert "\n        if:" not in steps[-1] and "if-no-files-found: error" in steps[-1]
    assert build.count("id: upload") == 1 and "always()" not in build and "cancelled()" not in build
    for job in ("linux-packages", "other-linux"):
        downloads = [step for step in _release_job(job).split("\n      - name: ") if "actions/download-artifact@" in step]
        assert len(downloads) == 1
        assert re.search(r"(?m)^          artifact-ids: \$\{\{ needs\.build\.outputs\.linux_artifact \}\}$", downloads[0])
        assert not re.search(r"(?m)^          (name|pattern|run-id|repository|github-token):", downloads[0])
        assert "\n        if:" not in downloads[0]


def test_other_distributions_are_tested_but_do_not_hold_up_a_release():
    text = WORKFLOWS["release"]
    other = text[text.index("  other-linux:"):text.index("  publish:")]
    assert "needs: build" in other and "check_clean_linux.py" in other and ".deb" not in other.split("Mint")[0]
    assert "continue-on-error" not in text and "other-linux" not in text[text.index("  publish:"):]


def test_portable_archive_never_contains_files_that_everyone_can_change(build, tmp_path, monkeypatch):
    """The permissions and the owner must not depend on the machine that built the package."""
    import tarfile

    folder, modes = tmp_path / "Eumbra", {"Eumbra": 0o777, "Eumbra/_internal": 0o777, "Eumbra/Eumbra": 0o777, "Eumbra/_internal/data.txt": 0o666, "Eumbra/_internal/private.txt": 0o600}
    (folder / "_internal").mkdir(parents=True)
    for name in ("Eumbra", "_internal/data.txt", "_internal/private.txt"):
        (folder / name).write_bytes(b"x")
    for name, mode in modes.items():
        (tmp_path / name).chmod(mode)
    read = tarfile.TarFile.gettarinfo

    def as_on_a_build_machine(self, *args, **kwargs):
        member = read(self, *args, **kwargs)
        if sys.platform != "win32":  # Windows stores no such permissions. Elsewhere they are really read from the file
            assert member.mode & 0o777 == modes[member.name]
        member.mode, member.uid, member.gid, member.uname, member.gname = modes[member.name], 1001, 1001, "runner", "runner"
        return member

    monkeypatch.setattr(tarfile.TarFile, "gettarinfo", as_on_a_build_machine)
    build._create_archive(folder, tmp_path / "a.tar.gz")
    with tarfile.open(tmp_path / "a.tar.gz") as tf:
        found = {m.name: (oct(m.mode), m.uid, m.gid, m.uname, m.gname) for m in tf.getmembers()}
    program, data = ("0o755", 0, 0, "root", "root"), ("0o644", 0, 0, "root", "root")
    assert found == {"Eumbra": program, "Eumbra/Eumbra": program, "Eumbra/_internal": program, "Eumbra/_internal/data.txt": data, "Eumbra/_internal/private.txt": data}
