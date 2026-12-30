"""`run script.py`: what a user's script gets and gives back, from source and in the packaged Linux application."""

from __future__ import annotations

import json
import os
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

SHOW_ENVIRONMENT = [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"]


@pytest.fixture(params=["source", "package"])
def run(request, monkeypatch, tmp_path):
    """Run a script through the API. "package" takes the way of the packaged Linux application, without the package."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(scripts, "SESSIONS", EditorSessionStore())  # other tests leave open structures behind
    if request.param == "package":
        monkeypatch.setattr(scripts, "_uses_worker", lambda: True)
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
    start = time.monotonic()
    reply = run(f"import subprocess\nsubprocess.Popen([{sys.executable!r}, '-c', 'import time; time.sleep(60)'])\nprint('now')\n")
    assert reply["stdout"] == "now\n"
    assert time.monotonic() - start < 50


def test_output_of_programs_appears_in_order(run):
    reply = run(f"import subprocess\nprint('1', flush=True)\nsubprocess.run([{sys.executable!r}, '-c', 'print(2)'])\nprint('3')\n")
    assert reply["stdout"].split() == ["1", "2", "3"]


def test_time_limit_ends_the_script_and_its_programs(run, monkeypatch):
    sign, wait = run.folder / "alive.txt", subprocess.Popen.wait

    def out_of_time(process, timeout=None):  # as soon as the program runs, however slow this computer is
        if timeout != 77:
            return wait(process, timeout)
        for _ in range(1200):
            if sign.is_file() and sign.read_text():
                break
            time.sleep(0.05)
        raise subprocess.TimeoutExpired(process.args, timeout)

    monkeypatch.setattr(scripts, "_time_limit", lambda: 77)
    monkeypatch.setattr(subprocess.Popen, "wait", out_of_time)
    writer = f"import time\nwhile True:\n    open({str(sign)!r}, 'w').write(str(time.time()))\n    time.sleep(0.05)\n"
    reply = run(f"import subprocess\nsubprocess.run([{sys.executable!r}, '-c', {writer!r}])\n")
    assert (reply["status"], reply["returncode"], reply["stderr"]) == ("error", -1, "Python script execution timed out after 77s.")
    before = sign.read_text()
    time.sleep(0.5)
    assert before and sign.read_text() == before


def test_packaged_application_has_no_time_limit(monkeypatch):
    """It never had one. Long analyses must not start to fail."""
    monkeypatch.setattr(scripts, "_uses_worker", lambda: True)
    assert scripts._time_limit() is None
    monkeypatch.setattr(scripts, "_uses_worker", lambda: False)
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


if sys.platform.startswith("linux"):  # the only packaged application with a worker process

    def test_worker_ends_with_eumbra(tmp_path):
        sign, runner = tmp_path / "alive.txt", tmp_path / "runner.py"
        runner.write_text(f"import time\nwhile True:\n    open({str(sign)!r}, 'w').write(str(time.time()))\n    time.sleep(0.05)\n", encoding="utf-8")
        parent = subprocess.Popen([sys.executable, "-c", f"import subprocess\nsubprocess.run({[sys.executable, str(ROOT / 'eumbra.py'), '--script-worker', str(runner)]!r})"])
        for _ in range(1200):
            time.sleep(0.05)
            if sign.is_file() and sign.read_text():
                break
        parent.kill()
        parent.wait()
        time.sleep(0.3)
        before = sign.read_text()
        time.sleep(0.5)
        assert sign.read_text() == before
