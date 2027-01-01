"""`run script.py`: what a user's script gets and gives back, from source and in the packaged application."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import scripts  # noqa: E402
from backend.app import create_app  # noqa: E402
from backend.core.editor import EditorSessionStore  # noqa: E402



class Watched:
    """Processes of which the test knows for certain whether they run: each one holds a connection to the test.

    The system closes a connection when its process ends, in whatever way, and not before. A process that runs answers
    each byte. (A file that a process writes again and again does not show this: it is empty for a moment at each write,
    so a process that ends just then leaves it empty, and that looks the same as reading it while the process goes on.)
    """

    def __init__(self):
        self.server, self.links, self.pids = socket.create_server(("127.0.0.1", 0)), {}, {}

    def code(self, name, before_waiting=""):
        """Python code of a process that runs until it is killed, or until the test is over."""
        address = self.server.getsockname()
        return (
            f"import os, socket\nlink = socket.create_connection({address!r})\nlink.sendall(f'{name} {{os.getpid()}}\\n'.encode())\n"
            f"{before_waiting}\nwhile link.recv(1):\n    link.sendall(b'.')\n"
        )

    def script(self):
        """Code of a script that starts a program and goes on at the same time; both are watched."""
        return self.code("script", f"import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', {self.code('program')!r}])")

    def arrived(self, *names, seconds=0.05):
        """Wait for connections, at most `seconds` for each. True as soon as all `names` run."""
        while not set(names) <= set(self.links):
            self.server.settimeout(seconds)
            try:
                link, _ = self.server.accept()
            except TimeoutError:
                return False
            link.settimeout(30)
            name, pid = link.makefile("rb", buffering=0).readline().decode().split()
            self.links[name], self.pids[name] = link, int(pid)
        return True

    def ended(self, name, seconds):
        """Whether the process ends within `seconds`."""
        self.links[name].settimeout(seconds)
        try:
            return self.links[name].recv(1) == b""
        except TimeoutError:
            return False
        except ConnectionError:  # Windows reports the end of a killed process in this way
            return True

    def answers(self, name):
        """Whether the process still works, not only exists."""
        self.links[name].settimeout(30)
        try:
            self.links[name].sendall(b"?")
            return self.links[name].recv(1) == b"."
        except (TimeoutError, ConnectionError):
            return False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for link in (*self.links.values(), self.server):
            link.close()  # what still runs ends now by itself


SHOW_ENVIRONMENT = [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"]


@pytest.fixture(params=["source", "package"])
def run(request, monkeypatch, tmp_path):
    """Run a script through the API. "package" takes the way of the packaged application, without the package."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(scripts, "SESSIONS", EditorSessionStore())  # other tests leave open structures behind
    if request.param == "package":
        monkeypatch.setattr(scripts, "is_frozen", lambda: True)
        monkeypatch.setattr(scripts, "_worker_command", lambda runner: [sys.executable, str(ROOT / "eumbra.py"), "--script-worker", str(runner)])
    client = TestClient(create_app())

    def run(text, name="script.py", sid=None):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        reply = client.post("/api/scripts/run-python", json={"path": str(path), "active_sid": sid})
        assert reply.status_code == 200, reply.text
        return reply.json()

    run.mode, run.folder = request.param, tmp_path
    return run


def test_script_has_its_folder_names_and_streams(run):
    folder = "Öğrenci çalışma"
    (run.folder / folder).mkdir()
    (run.folder / folder / "veri dosyası.txt").write_text("içerik ğ", encoding="utf-8")
    reply = run(
        "import os, sys\n"
        "print(open('veri dosyası.txt', encoding='utf-8').read(), os.path.basename(os.getcwd()))\n"
        "print(__name__, os.path.basename(__file__), sys.argv[1:], os.path.basename(sys.argv[0]))\n"
        "print(gemmi.__name__, np.__name__, Bio.__name__, active_structure, EUMBRA_SESSIONS, CHERRY_ACTIVE_PATH == EUMBRA_ACTIVE_PATH)\n"
        "print('uyarı α→β', file=sys.stderr)\n"
        "print('last', end='')\n",
        f"{folder}/betik ğ.py",
    )
    assert reply["stdout"] == (
        f"içerik ğ {folder}\n__main__ betik ğ.py [] betik ğ.py\ngemmi numpy Bio None {{}} True\nlast"
    )
    assert reply["stderr"] == "uyarı α→β\n"
    assert (reply["status"], reply["returncode"]) == ("ok", 0)


def test_script_gets_the_open_structures(run):
    for name, atoms in (("first", 2), ("second", 3)):
        text = "".join(f"ATOM  {i:5d}  CA  ALA A{i:4d}    {3.8 * i:8.3f}{0:8.3f}{0:8.3f}  1.00 10.00           C\n" for i in range(1, atoms + 1))
        sid = scripts.SESSIONS.open_text(name, text + "END\n", "pdb")["session_id"]
    reply = run(
        "import os\n"
        "print(active_structure[0].count_atom_sites(), sorted(EUMBRA_SESSIONS), os.path.exists(EUMBRA_ACTIVE_PATH))\n"
        "print(os.environ['EUMBRA_ACTIVE_PATH'] == EUMBRA_ACTIVE_PATH == CHERRY_ACTIVE_PATH)\n",
        sid=sid,
    )
    assert reply["stdout"] == "3 ['first', 'second'] True\nTrue\n", reply


def test_exit_codes_and_errors(run):
    reply = run("import sys\nprint('before')\nsys.exit(3)\n")
    assert (reply["status"], reply["returncode"], reply["stdout"]) == ("error", 3, "before\n")
    reply = run("import subprocess\nsubprocess.run(['/no/such/program'])\n")
    assert reply["returncode"] == 1
    assert reply["stderr"].splitlines()[-1].startswith("FileNotFoundError: ")
    reply = run("raise ValueError('kötü değer')\n")
    assert (reply["returncode"], reply["stderr"].splitlines()[-1]) == (1, "ValueError: kötü değer")
    if run.mode == "package":  # one line, as always in the packaged application
        assert reply["stderr"] == "ValueError: kötü değer\n"
    reply = run("import os\nprint('before the crash')\nos._exit(9)\n" if run.mode == "package" else "import os\nos._exit(9)\n")
    assert reply["returncode"] == 9  # and the server still answers
    if run.mode == "package":
        assert reply["stdout"] == "before the crash\n"


@pytest.mark.parametrize("text, code, message", [("sys.exit(0)", 0, ""), ("sys.exit()", 0, ""), ("sys.exit(1)", 1, ""), ("sys.exit('dosya yok ğ')", 1, "dosya yok ğ\n")])
def test_sys_exit(run, text, code, message):
    reply = run(f"import sys\nprint('önce')\n{text}\n")
    assert (reply["returncode"], reply["stdout"], reply["stderr"]) == (code, "önce\n", message)
    assert reply["status"] == ("error" if code else "ok")


def test_crash_ends_only_the_script(run):
    """Safe here in both modes: the script never runs in the process of the tests."""
    reply = run("import os\nprint('önce', flush=True)\nos.abort()\n")
    assert reply["status"] == "error" and reply["returncode"] not in (0, None)
    assert reply["stdout"] == "önce\n"
    assert run("print('next')\n")["stdout"] == "next\n"


def test_negative_exit_code_stays_small(run):
    """Windows gives -1 back as 4294967295."""
    assert run("import sys\nsys.exit(-1)\n")["returncode"] == (-1 if sys.platform == "win32" else 255)


def test_program_of_a_program(run):
    inner = [sys.executable, "-c", "print('inner ok')"]
    outer = [sys.executable, "-c", f"import subprocess; subprocess.run({inner!r}); print('outer ok')"]
    reply = run(f"import subprocess\np = subprocess.run({outer!r}, capture_output=True, text=True)\nprint(sorted(p.stdout.split()), p.returncode)\n")
    assert reply["stdout"] == "['inner', 'ok', 'ok', 'outer'] 0\n", reply


def test_script_that_asks_for_input_does_not_wait_forever(run):
    reply = run("input()\n")
    assert reply["returncode"] == 1 and reply["stderr"].splitlines()[-1].startswith("EOFError")


def test_nothing_stays_behind(run):
    pid = int(run("import os\nprint(os.getpid())\n")["stdout"])
    assert pid != os.getpid()
    if sys.platform != "win32":
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    assert list((scripts.get_jobs_dir() / "_scripts").iterdir()) == []


def test_package_without_its_script_program_says_so(run, monkeypatch):
    if run.mode == "source":
        return  # there it is Python itself
    monkeypatch.setattr(scripts, "_worker_command", lambda runner: [str(run.folder / "missing"), str(runner)])
    reply = run("print(1)\n")
    assert (reply["status"], reply["returncode"], reply["stdout"]) == ("error", -1, "")
    assert "missing" in reply["stderr"]


@pytest.mark.parametrize("platform, program", [("win32", "EumbraScript.exe"), ("darwin", "EumbraScript"), ("linux", "Eumbra")])
def test_packaged_application_starts_its_own_program(monkeypatch, tmp_path, platform, program):
    """Windows needs one with a console, macOS one that is not started as an application (packaging/eumbra.spec)."""
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Eumbra"))
    monkeypatch.setattr(sys, "platform", platform)
    command = scripts._worker_command(tmp_path / "runner.py")
    monkeypatch.undo()
    assert command == [str(tmp_path / program), "--script-worker", str(tmp_path / "runner.py")]


def test_package_without_its_script_program_is_incomplete(monkeypatch, tmp_path):
    from backend import platform_support

    monkeypatch.setattr(platform_support, "is_frozen", lambda: True)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Eumbra"))
    name = platform_support.script_program().name
    assert name in platform_support.missing_bundle_assets()
    (tmp_path / name).write_text("")
    assert name not in platform_support.missing_bundle_assets()


@pytest.mark.parametrize("arguments", [[], ["other.py"], ["--smoke-test"]])
def test_script_program_never_becomes_a_second_eumbra(arguments):
    """A script may start `sys.executable`, which is this program in the package."""
    code = f"import runpy, sys\nsys.frozen = True\nsys.executable = '/opt/EumbraScript'\nsys.argv = {['EumbraScript', *arguments]!r}\nrunpy.run_path({str(ROOT / 'eumbra.py')!r}, run_name='__main__')\n"
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert p.returncode == 2 and "EumbraScript" in p.stderr, p


def test_scripts_at_the_same_time_do_not_meet(run):
    """In one process they shared the output, the working folder and the environment, also with Eumbra itself."""
    environment, folder = dict(os.environ), os.getcwd()
    replies, seen = {}, []
    text = (
        "import os, time\n"
        "for _ in range(5):\n    print('{0}')\n    time.sleep(0.1)\n"
        "print(os.path.basename(os.getcwd()), os.environ['EUMBRA_SESSIONS'])\n"
    )
    threads = [threading.Thread(target=lambda n=n: replies.__setitem__(n, run(text.format(n), f"{n}/script.py"))) for n in "abcd"]
    for thread in threads:
        thread.start()
    while any(thread.is_alive() for thread in threads):
        seen.append((dict(os.environ) == environment, os.getcwd() == folder))
        time.sleep(0.01)
    for name in "abcd":
        assert replies[name]["stdout"] == f"{name}\n" * 5 + f"{name} {{}}\n", replies[name]
    assert set(seen) == {(True, True)}
    assert (dict(os.environ), os.getcwd()) == (environment, folder)


def test_answer_does_not_wait_for_a_program_left_running(run):
    with Watched() as watched:  # the program runs as long as the test wants, so the answer came before its end
        reply = run(f"import subprocess\nsubprocess.Popen([{sys.executable!r}, '-c', {watched.code('left')!r}])\nprint('now')\n")
        assert reply["stdout"] == "now\n"
        assert watched.arrived("left", seconds=60) and watched.answers("left")


def test_output_of_programs_appears_in_order(run):
    reply = run(f"import subprocess\nprint('1', flush=True)\nsubprocess.run([{sys.executable!r}, '-c', 'print(2)'])\nprint('3')\n")
    assert reply["stdout"].split() == ["1", "2", "3"]


def test_watched_processes_are_seen_to_run_and_to_end():
    with Watched() as watched:
        process = subprocess.Popen([sys.executable, "-c", watched.code("one")])
        assert watched.arrived("one", seconds=60) and watched.answers("one")
        assert not watched.ended("one", 0.5) and watched.answers("one")
        os.kill(watched.pids["one"], signal.SIGTERM)
        assert watched.ended("one", 30) and not watched.answers("one")
        process.wait(30)
        left = subprocess.Popen([sys.executable, "-c", watched.code("left")], stderr=subprocess.DEVNULL)
        assert watched.arrived("left", seconds=60)
    left.wait(30)  # nothing stays behind when a test fails


def _run_out_of_time(run, monkeypatch, watched, patience=30):
    """Run a script whose time is over as soon as it and its program run, however slow this computer is.

    Returns the answer, and which of the two still ran when Eumbra had ended them.
    """
    names, running, left, late = ("script", "program"), [], [], []
    wait, run_process = subprocess.Popen.wait, scripts._run_script_process

    def out_of_time(process, timeout=None):
        if timeout != 77:
            return wait(process, patience if timeout is None and process in late else timeout)  # a script that goes on must not block the test
        late.append(process)
        if watched.arrived(*names, seconds=60):
            running.extend(name for name in names if watched.answers(name))
        raise subprocess.TimeoutExpired(process.args, timeout)

    def then_look(*args, **kwargs):
        # Here and not after the answer: on Linux, the end of the thread that started the worker would end it as well.
        try:
            return run_process(*args, **kwargs)
        finally:
            left.extend(name for name in names if name in watched.links and not watched.ended(name, 0.5))

    monkeypatch.setattr(scripts, "_time_limit", lambda: 77)
    monkeypatch.setattr(subprocess.Popen, "wait", out_of_time)
    monkeypatch.setattr(scripts, "_run_script_process", then_look)
    reply = run(watched.script())
    assert running == list(names), (watched.pids, reply)
    assert len({os.getpid(), *watched.pids.values()}) == 3
    return reply, left


def test_time_limit_ends_the_script_and_its_programs(run, monkeypatch):
    with Watched() as watched:
        reply, left = _run_out_of_time(run, monkeypatch, watched)
    assert (reply["status"], reply["returncode"], reply["stderr"]) == ("error", -1, "Python script execution timed out after 77s.")
    assert left == []


@pytest.mark.parametrize("killed, expected", [("nothing", ["script", "program"]), ("only the script", ["program"])])
def test_time_limit_that_leaves_a_process_running_is_noticed(run, monkeypatch, killed, expected):
    """The check of the test above must fail if Eumbra does not end both."""
    if sys.platform == "win32":
        real = subprocess.run
        incomplete = {"nothing": lambda command: [sys.executable, "-c", ""], "only the script": lambda command: [c for c in command if c != "/T"]}[killed]
        monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: real(incomplete(command) if command[0] == "taskkill" else command, **kwargs))
    else:
        monkeypatch.setattr(os, "killpg", {"nothing": lambda pid, sign: None, "only the script": os.kill}[killed])
    with Watched() as watched:
        _, left = _run_out_of_time(run, monkeypatch, watched, patience=1)
        assert left == expected
        assert watched.answers("program")


def test_packaged_application_has_no_time_limit(monkeypatch):
    """It never had one. Long analyses must not start to fail."""
    monkeypatch.setattr(scripts, "is_frozen", lambda: True)
    assert scripts._time_limit() is None
    monkeypatch.setattr(scripts, "is_frozen", lambda: False)
    assert scripts._time_limit() == 120


@pytest.mark.parametrize("users_own", [True, False])
def test_programs_get_the_environment_of_the_user(run, monkeypatch, users_own):
    if run.mode == "source":
        return  # nothing is changed there
    inside = str(ROOT / "_internal")
    for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
        monkeypatch.setenv(name, f"{inside}:/user/{name}" if users_own and name == "LD_LIBRARY_PATH" else inside)
        if users_own:
            monkeypatch.setenv(f"{name}_ORIG", f"/user/{name}")
        else:
            monkeypatch.delenv(f"{name}_ORIG", raising=False)
    kept = {"PYTHONPATH": "/user/python", "MY_VARIABLE": "değer 1", "PATH": os.environ["PATH"]}
    for name, value in kept.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "/opt/eumbra/Eumbra")
    reply = run(f"import json, os, subprocess\nprint(subprocess.run({SHOW_ENVIRONMENT!r}, capture_output=True, text=True).stdout)\nprint(json.dumps(dict(os.environ)))\n")
    for line in filter(None, reply["stdout"].splitlines()):  # of a program and of the script itself
        env = json.loads(line)
        for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
            assert env.get(name) == (f"/user/{name}" if users_own else None)
            assert f"{name}_ORIG" not in env
        assert {name: env[name] for name in kept} == kept
        assert not [name for name in env if name.startswith("_PYI_")]
        assert env["EUMBRA_SESSIONS"] == "{}"
    assert os.environ["QT_PLUGIN_PATH"] == inside  # Eumbra's own window needs it


def test_programs_of_a_script_do_not_look_for_libraries_in_the_package(tmp_path):
    """On Windows they inherit the folder that PyInstaller sets with SetDllDirectory. Other systems have no such folder."""
    code = f"""import ctypes, sys
sys.path.insert(0, {str(ROOT)!r})
sys.frozen, sys._MEIPASS = True, {str(tmp_path)!r}
from backend.platform_support import leave_package_dll_folder
windows, text = sys.platform == 'win32', ctypes.create_unicode_buffer(1000)
if windows:
    kernel = ctypes.WinDLL('kernel32')
    kernel.SetDllDirectoryW(sys._MEIPASS)
    assert kernel.GetDllDirectoryW(1000, text) and text.value == sys._MEIPASS
leave_package_dll_folder()
if windows:
    text.value = ''
    kernel.GetDllDirectoryW(1000, text)
print([text.value])
"""
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert p.stdout.strip() == "['']", p


class PretendedEumbra:
    """A process that runs `command` like the server of Eumbra, and meanwhile waits for input of its own."""

    CODE = """import json, os, sys, threading, traceback
from pathlib import Path
sys.path.insert(0, {root!r})
from backend.api import scripts
folder = Path({folder!r})
{first}

def run():
    try:
        code, out, err = scripts._run_script_process({command!r}, folder, folder, None)
        answer = dict(exit_code=code, stdout=out, stderr=err)
    except BaseException:
        answer = dict(exception=traceback.format_exc())
    (folder / "answer.new").write_text(json.dumps(answer), encoding="utf-8")
    os.replace(folder / "answer.new", folder / "answer.json")

threading.Thread(target=run, daemon=True).start()  # a daemon, as in Eumbra: it does not hold up the end
sys.stdin.read()
"""

    def __init__(self, folder, command, first=""):
        self.folder, self.command = folder, command
        self.errors = open(folder / "eumbra-stderr.txt", "wb")
        code = self.CODE.format(root=str(ROOT), folder=str(folder), command=command, first=first)
        self.process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.errors)

    def answer(self):
        path = self.folder / "answer.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def wait_for(self, condition, what, seconds=60):
        """Stop at once, with all that is known, if the script or the process around it has ended before."""
        end = time.monotonic() + seconds
        while not (met := condition()) and self.answer() is None and self.process.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
        if not (met or condition()):
            texts = {n: (self.folder / n).read_text(encoding="utf-8", errors="replace")[-3000:] for n in ("stdout.txt", "stderr.txt", "eumbra-stderr.txt") if (self.folder / n).is_file()}
            state = "has ended" if self.answer() else "still runs, or never started"
            pytest.fail(f"{what}. The script {state}: {self.answer()}\nexit code of the process around it: {self.process.poll()}\ncommand: {self.command}\noutput so far: {json.dumps(texts, indent=1, ensure_ascii=False)}")

    def end(self, how):
        if how == "killed":
            self.process.kill()
        else:
            self.process.stdin.close()
        self.process.wait(60)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait(60)
        self.process.stdin.close()
        self.errors.close()


def test_script_does_not_get_the_input_of_eumbra(tmp_path):
    """On Windows, a Python that inherits a pipe from which Eumbra is reading does not even start (cpython issue 78961)."""
    with PretendedEumbra(tmp_path, [sys.executable, "-c", "import sys\nprint('started', repr(sys.stdin.read()))"]) as eumbra:
        eumbra.wait_for(eumbra.answer, "The script did not finish", seconds=30)
        assert eumbra.answer() == {"exit_code": 0, "stdout": "started ''\n", "stderr": ""}


def test_script_that_fails_at_its_start_is_explained_at_once(tmp_path):
    start, folders = time.monotonic(), [tmp_path / "a", tmp_path / "b"]
    for folder in folders:
        folder.mkdir()
    with PretendedEumbra(folders[0], [sys.executable, "-c", "raise SystemExit('no start')"]) as eumbra:
        with pytest.raises(pytest.fail.Exception, match="(?s)No sign.*has ended.*'exit_code': 1.*no start"):
            eumbra.wait_for(lambda: False, "No sign")
    with PretendedEumbra(folders[1], [str(tmp_path / "no-such-program")]) as eumbra:
        with pytest.raises(pytest.fail.Exception, match="(?s)No sign.*FileNotFoundError"):
            eumbra.wait_for(lambda: False, "No sign")
    assert time.monotonic() - start < 50  # far below the time limit of one of them


@pytest.mark.parametrize("end", ["closed", "killed"])
def test_script_ends_with_eumbra_but_not_the_programs_it_left(tmp_path, end):
    """Every packaged application has to do this, each in the way of its system."""
    runner = tmp_path / "runner.py"
    with Watched() as watched:
        runner.write_text(watched.script(), encoding="utf-8")
        with PretendedEumbra(tmp_path, [sys.executable, str(ROOT / "eumbra.py"), "--script-worker", str(runner)]) as eumbra:
            eumbra.wait_for(lambda: watched.arrived("script", "program"), "No sign of the script or its program")
            assert not watched.ended("script", 0.7) and watched.answers("script") and watched.answers("program")
            eumbra.end(end)
            assert watched.ended("script", 1)
            assert not watched.ended("program", 1.7) and watched.answers("program")


def test_script_that_goes_on_without_eumbra_is_noticed(tmp_path):
    """The check of the test above must fail if nothing ends the script: here without the worker and the Windows job."""
    runner = tmp_path / "runner.py"
    with Watched() as watched:
        runner.write_text(watched.script(), encoding="utf-8")
        with PretendedEumbra(tmp_path, [sys.executable, str(runner)], "scripts.end_with_eumbra = lambda process: None") as eumbra:
            eumbra.wait_for(lambda: watched.arrived("script", "program"), "No sign of the script or its program")
            eumbra.end("killed")
            assert not watched.ended("script", 1) and watched.answers("script")
