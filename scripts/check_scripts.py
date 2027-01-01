"""How a packaged Eumbra runs the user's Python scripts: each in a process of its own. Used by check_package.py.

The checks go through the local server, like the console of Eumbra, and end by killing Eumbra, so they need an instance
of their own. Scripts that crash on purpose do so in their own process.
"""

import contextlib
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.request

WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
# "/d": without the AutoRun command that a user may have set for every cmd.
# Never one text "cmd /c set": it would be quoted, and cmd passes the second quote on (bugs.python.org/msg321271).
WINDOWS_SHELLS = {"shell": ["cmd", "/c", "set"], "shell without AutoRun": ["cmd", "/d", "/c", "set"], "shell of a shell": ["cmd", "/c", "cmd", "/c", "set"], "shell of a shell without AutoRun": ["cmd", "/d", "/c", "cmd", "/d", "/c", "set"]}
PROGRAMS = dict(WINDOWS_SHELLS) if WINDOWS else {"shell": ["/bin/sh", "-c", "/usr/bin/env"], "shell of a shell": ["/bin/sh", "-c", "/bin/sh -c /usr/bin/env"]}
if WINDOWS or MAC:  # the Python that runs this check; "-I": it must start in spite of PYTHONHOME. On Linux it can need LD_LIBRARY_PATH
    SHOW = "import json, os; print(json.dumps(dict(os.environ)))"
    PROGRAMS["python"] = [sys.executable, "-I", "-c", SHOW]
    PROGRAMS["python of a python"] = [sys.executable, "-I", "-c", f"import subprocess, sys; sys.exit(subprocess.run({[sys.executable, '-I', '-c', SHOW]!r}).returncode)"]
USERS_OWN = {"EUMBRA_CHECK_VALUE": "user 1", "PYTHONPATH": str(Path("user", "python")), "PYTHONHOME": str(Path("user", "home"))}

SAME_TIME = """import json, os, sys, time
open(os.path.join({signs!r}, '{n}'), 'w').close()
end = time.time() + 60
while len(os.listdir({signs!r})) < 3 and time.time() < end:
    time.sleep(0.02)
for _ in range(20):
    print({name!r})
    print({name!r}, file=sys.stderr)
    time.sleep(0.02)
print(json.dumps([os.path.basename(os.getcwd()), EUMBRA_SESSIONS, os.environ['EUMBRA_SESSIONS'], os.getpid()]))
"""
# (script, exit code, last line of stderr)
ENDS = {
    "sys.exit(0)": ("import sys\nprint('out ğ')\nsys.exit(0)\n", 0, ""),
    "sys.exit(1)": ("import sys\nprint('out ğ')\nsys.exit(1)\n", 1, ""),
    "sys.exit(text)": ("import sys\nprint('out ğ')\nsys.exit('dosya yok ğ')\n", 1, "dosya yok ğ"),
    "exception": ("print('out ğ')\nraise ValueError('kötü değer')\n", 1, "ValueError: kötü değer"),
    "missing program": ("import subprocess\nprint('out ğ')\nsubprocess.run(['eumbra-no-such-program'])\n", 1, "FileNotFoundError: "),
}
SURROUNDINGS = """import ctypes, json, os, subprocess, sys
found = dict(package=sys._MEIPASS, pid=os.getpid(), executable=sys.executable, script={{n: os.environ.get(n) for n in {names!r}}}, programs={{}})
for name, command in {commands!r}.items():
    try:
        p = subprocess.run(command, capture_output=True, text=True, errors='replace', timeout=60)
        found['programs'][name] = dict(exit_code=p.returncode, stdout=p.stdout, stderr=p.stderr)
    except (OSError, subprocess.TimeoutExpired) as exc:
        found['programs'][name] = dict(exit_code=None, stdout='', stderr=repr(exc))
if sys.platform == 'win32':
    from ctypes import wintypes
    k, u = ctypes.windll.kernel32, ctypes.windll.user32
    text = ctypes.create_unicode_buffer(1000)
    k.GetDllDirectoryW(1000, text)
    k.GetConsoleWindow.restype = wintypes.HWND
    found['dll_folder'] = text.value
    found['console'] = bool(k.GetConsoleCP())  # programs get this one, so that Windows opens no window for them
    shown = [bool(u.IsWindowVisible(wintypes.HWND(k.GetConsoleWindow())))] if k.GetConsoleWindow() else []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(window, _):
        owner = wintypes.DWORD()
        u.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == os.getpid():
            shown.append(bool(u.IsWindowVisible(window)))
        return True
    u.EnumWindows(each, 0)
    found['window'] = any(shown)
if sys.platform == 'darwin':  # the list of applications that the Dock knows
    apps = subprocess.run(['/usr/bin/lsappinfo', 'list'], capture_output=True, text=True, errors='replace').stdout
    pids = {{int(n) for n in __import__('re').findall(r'\\bpid ?= ?(\\d+)', apps)}}
    found['applications'], found['window'] = len(pids), os.getpid() in pids
print(json.dumps(found))
"""
LIBRARIES = """import math, os, sqlite3, ssl
import Bio.PDB, openpyxl, pandas, scipy.spatial
from multiprocessing import get_context
if __name__ == '__main__':
    with get_context('spawn').Pool(2) as pool:
        print(pool.map(math.sqrt, [4, 9]), sorted(EUMBRA_SESSIONS), active_structure[0].count_atom_sites(), os.environ['EUMBRA_ACTIVE_PATH'] == EUMBRA_ACTIVE_PATH == CHERRY_ACTIVE_PATH)
"""
ATOMS = "".join(f"ATOM  {i:5d}  CA  ALA A{i:4d}    {3.8 * i:8.3f}{0:8.3f}{0:8.3f}  1.00 10.00           C\n" for i in range(1, 6)) + "END\n"
MEMORY = """import sys
if sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in ('peak', 'now', 'a', 'b', 'c', 'd', 'private', 'peak_private')]
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = wintypes.HANDLE
    counters = Counters(cb=ctypes.sizeof(Counters))
    k.K32GetProcessMemoryInfo(wintypes.HANDLE(k.GetCurrentProcess()), ctypes.byref(counters), counters.cb)
    print(counters.peak // 2**20)
elif sys.platform == 'darwin':
    import resource
    print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20)
else:  # ru_maxrss would include Eumbra, from which this process was split off
    print(int(next(line for line in open('/proc/self/status') if line.startswith('VmHWM')).split()[1]) // 2**10)
"""


# The file is complete as soon as it is there. One that is written again and again is empty for a moment each time.
ENDLESS = """import os, time
with open({sign!r} + '.new', 'w') as f:
    f.write(str(os.getpid()))
os.replace({sign!r} + '.new', {sign!r})
while True:
    with open({sign!r} + '.beats', 'ab') as f:  # it only grows
        f.write(b'.')
    time.sleep(0.05)
"""


def get(url, data=None):
    request = urllib.request.Request(url, None if data is None else json.dumps(data).encode(), {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=180) as reply:
        return json.load(reply)


def running(pid):
    if not WINDOWS:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        # In a container nobody may collect a process that has ended; it stays in the list as "Z".
        if MAC:
            state = subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        else:
            try:
                state = Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1].strip()
            except (FileNotFoundError, ProcessLookupError):  # it ended before the file was opened, or before it was read
                return False
        return bool(state) and not state.startswith("Z")  # ps says nothing about a process that has ended meanwhile
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return False
    try:
        return kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x102  # WAIT_TIMEOUT
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def processes():
    """{process ID: file of its program} of all processes that this user may see. Not for Windows."""
    found = {}
    if MAC:
        library = ctypes.CDLL("/usr/lib/libproc.dylib")
        for pid in subprocess.run(["ps", "-axo", "pid="], capture_output=True, text=True).stdout.split():
            path = ctypes.create_string_buffer(4096)
            if library.proc_pidpath(int(pid), path, len(path)) > 0:
                found[int(pid)] = os.fsdecode(path.value)
    else:
        for folder in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):  # ended meanwhile, or of another user
                found[int(folder.name)] = os.readlink(folder / "exe")
    return found


def within(program, folder):
    return program.startswith((f"{folder}/", f"{os.path.realpath(folder)}/"))


def environment_of(pid):
    """USERS_OWN as the process `pid` has them. None if that cannot be read here."""
    try:
        import psutil

        env = psutil.Process(pid).environ()
    except Exception:  # not installed, or not allowed by the system
        return None
    return {name: env.get(name) for name in USERS_OWN}


def variables(name, answer):
    if name.startswith("python"):
        try:
            return json.loads(answer["stdout"])
        except ValueError:
            return None
    return dict(line.split("=", 1) for line in answer["stdout"].splitlines() if "=" in line)


def environment_problems(eumbra, script, programs, package):
    """Where the user's variables are lost on the way Eumbra -> process of the script -> programs, and what is there too much.

    Names only, never the values of other variables: the reports are uploaded.
    """
    problems = []
    for place, found in (("Eumbra itself", eumbra), ("the script itself", script)):
        if found is not None and found != USERS_OWN:
            problems.append(f"{place} does not have the user's variables: {found}")
    for name, answer in programs.items():
        env = variables(name, answer)
        about = f"{name}: exit code {answer['exit_code']}, {'no JSON' if env is None else f'{len(env)} variables'}, stderr {answer['stderr'][-300:]!r}"
        env = env or {}
        missing = [n for n in USERS_OWN if env.get(n) != USERS_OWN[n]]
        if missing or answer["exit_code"] != 0:
            problems.append(f"a program does not get the user's variables {missing}, {about}")
        inside = sorted(n for n, value in env.items() if n.startswith("_PYI_") or package.lower() in value.lower())
        if inside:
            problems.append(f"a program gets variables of the package: {inside}, {about}")
    return problems


def until(condition, seconds=20.0):
    end = time.monotonic() + seconds
    while not (met := condition()) and time.monotonic() < end:
        time.sleep(0.05)
    return bool(met)


class Check:
    STEPS = ("scripts_at_the_same_time", "ends", "surroundings", "libraries_and_open_structure", "measure", "crash", "package_is_seen", "end_of_eumbra", "nothing_left")

    def __init__(self, base, process, folder, before=()):
        self.base, self.process, self.folder, self.before = base, process, folder, before
        self.problems, self.facts, self.pids, self.package = [], {}, [], None

    def require(self, good, text):
        if not good:
            self.problems.append(text)

    def run(self, text, name="script.py", **request):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return get(f"{self.base}/api/scripts/run-python", {"path": str(path), **request})

    def scripts_at_the_same_time(self):
        """Each has its own output, folder and variables, and Eumbra keeps its own folder meanwhile."""
        names, replies, signs = ["a", "b", "çalışma klasörü ğ"], {}, self.folder / "signs"
        signs.mkdir()
        before, seen = get(f"{self.base}/api/cwd"), []
        jobs = [threading.Thread(target=lambda n=n, name=name: replies.__setitem__(name, self.run(SAME_TIME.format(signs=str(signs), n=n, name=name), f"{name}/betik {name}.py"))) for n, name in enumerate(names)]
        for job in jobs:
            job.start()
        while any(job.is_alive() for job in jobs):
            seen.append(get(f"{self.base}/api/cwd"))
            time.sleep(0.03)
        for name in names:
            reply = replies.get(name) or {}
            lines = reply.get("stdout", "").splitlines()
            with contextlib.suppress(ValueError, IndexError):
                self.pids.append(json.loads(lines[-1])[3])
                lines[-1] = json.loads(lines[-1])[:3]
            self.require(reply.get("returncode") == 0 and lines == [name] * 20 + [[name, {}, "{}"]] and reply["stderr"].splitlines() == [name] * 20, f"scripts at the same time: {name} got {str(reply)[:600]}")
        self.require(len({*self.pids, self.process.pid}) == 4, f"scripts and Eumbra ({self.process.pid}) are not separate processes: {self.pids}")
        self.require(all(folder == before for folder in seen) and get(f"{self.base}/api/cwd") == before, "a script changed the working folder of Eumbra")

    def ends(self):
        for name, (text, code, last) in ENDS.items():
            reply = self.run(text)
            line = (reply["stderr"].splitlines() or [""])[-1]
            self.require((reply["returncode"], reply["stdout"]) == (code, "out ğ\n") and reply["status"] == ("error" if code else "ok") and line.startswith(last) and bool(line) == bool(last), f"{name}: {reply}")

    def libraries_and_open_structure(self):
        """The modules of the package, a pool of processes and the structure that is open in Eumbra."""
        sid = get(f"{self.base}/api/editor/from-text", {"name": "opened", "data": ATOMS, "format": "pdb"})["session_id"]
        reply = self.run(LIBRARIES, active_sid=sid)
        self.require((reply["returncode"], reply["stdout"]) == (0, "[2.0, 3.0] ['opened'] 5 True\n"), f"libraries and open structure: {reply}")

    def surroundings(self):
        """No window or Dock icon, and programs get the user's environment."""
        reply = self.run(SURROUNDINGS.format(commands=PROGRAMS, names=list(USERS_OWN)), "çalışma klasörü ğ/ortam betiği.py")
        try:
            found = json.loads(reply["stdout"])
        except ValueError:
            return self.require(False, f"surroundings: {reply}")
        self.pids.append(found["pid"])
        eumbra, programs = environment_of(self.process.pid), found.pop("programs")
        self.problems += environment_problems(eumbra, found["script"], programs, found["package"])
        found["eumbra"] = eumbra
        found["programs"] = {name: dict(exit_code=answer["exit_code"], variables=len(variables(name, answer) or {}), stderr=answer["stderr"][-300:]) for name, answer in programs.items()}
        self.require(not found.get("window"), "the process of the script has a window or is an application of its own")
        if WINDOWS:
            self.require(found["console"], "the process of the script has no hidden console, so its programs open windows")
            self.require(not found["dll_folder"], f"programs look for their libraries in the package: {found['dll_folder']}")
        if MAC:
            self.require(found["applications"], "lsappinfo lists no application, so the Dock was not checked")
        self.facts["surroundings"] = found
        self.package = Path(found["package"]).parent  # Linux: the folder of Eumbra; macOS: Eumbra.app/Contents

    def measure(self):
        """Not judged: computers differ."""
        def together(count):
            text = "n = 0\nfor i in range(4_000_000):\n    n += i\n"
            jobs = [threading.Thread(target=self.run, args=(text, f"load{i}.py")) for i in range(count)]
            start = time.monotonic()
            for job in jobs:
                job.start()
            for job in jobs:
                job.join()
            return round(time.monotonic() - start, 3)

        self.facts["empty_script_s"] = [self.run("pass\n")["elapsed_sec"] for _ in range(6)]
        self.facts["one_busy_script_s"], self.facts["four_busy_scripts_s"] = together(1), together(4)
        with contextlib.suppress(ValueError):
            self.facts["peak_memory_mb"] = int(self.run(MEMORY)["stdout"])

    def crash(self):
        reply = {}
        with contextlib.suppress(OSError):
            reply = self.run("import os\nprint('before', flush=True)\nos.abort()\n")
        time.sleep(0.5)
        alive = self.process.poll() is None and get(f"{self.base}/api/health") is not None
        self.require(alive, "a crash of a script ended Eumbra")
        self.require(reply.get("status") == "error" and reply.get("returncode") not in (0, None) and reply.get("stdout") == "before\n", f"crash of a script: {reply}")
        self.facts["crash_exit_code"] = reply.get("returncode")
        return alive

    def end_of_eumbra(self):
        """If Eumbra is killed, its scripts end too."""
        sign, beats, replies = self.folder / "alive.txt", self.folder / "alive.txt.beats", []

        def ask():
            with contextlib.suppress(OSError, ValueError):  # the normal end: Eumbra is killed and cannot reply
                replies.append(self.run(ENDLESS.format(sign=str(sign)), "endless.py"))

        asking = threading.Thread(target=ask, daemon=True)
        asking.start()
        until(lambda: sign.is_file() or not asking.is_alive(), 60)
        if not sign.is_file():
            self.require(False, f"the endless script did not start: {replies}")
            return False  # Eumbra still runs, so nothing_left() would only repeat that
        pid, size = int(sign.read_text()), lambda: beats.stat().st_size if beats.is_file() else 0
        # Its process alone says little: that of a script that has ended by itself can take a while to go.
        seen = size()
        until(lambda: size() > seen or not asking.is_alive())
        if size() <= seen:
            self.require(False, f"the endless script {pid} ended before Eumbra: {replies}")
            return False
        start = time.monotonic()
        self.process.kill()
        self.process.wait(30)
        ended = until(lambda: not running(pid))
        self.facts["script_ended_after_eumbra_s"] = round(time.monotonic() - start, 3)
        self.require(ended, f"the script {pid} goes on after Eumbra was killed")
        if not ended:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)] if WINDOWS else ["kill", "-9", str(pid)], capture_output=True)

    def of_the_package(self):
        """Without those of `before`: the same ID alone could be a new process."""
        return {pid: program for pid, program in processes().items() if (pid, program) not in self.before and within(program, self.package)}

    def package_is_seen(self):
        """Otherwise nothing_left() would prove nothing."""
        if not WINDOWS:
            self.require(self.package and self.process.pid in self.of_the_package(), f"Eumbra ({self.process.pid}) is not seen as a process of {self.package}")

    def nothing_left(self):
        """No process of the package is left, whoever started it: scripts, their pools, helpers of the window, Reduce, Probe."""
        if not WINDOWS:  # there the uninstaller finds files that are in use
            until(lambda: not self.of_the_package(), 5)
            left = self.of_the_package()
            self.require(not left, f"processes of the package still run: {left}")

    def finished_scripts_are_gone(self):
        """Asked after each step, because the system may give the ID to another program later."""
        left = [pid for pid in self.pids if pid != self.process.pid and not until(lambda pid=pid: not running(pid), 5)]
        self.require(not left, f"processes of finished scripts are still there: {left}")
        self.pids.clear()

    def __call__(self):
        for name in self.STEPS:
            try:
                go_on = getattr(self, name)() is not False
            except Exception as exc:
                self.problems.append(f"{name}: {type(exc).__name__}: {exc}")
                go_on = self.process.poll() is None
                self.require(go_on, "Eumbra is no longer running")
            self.finished_scripts_are_gone()
            if not go_on:
                break
        return self.problems, self.facts


def check(program, env, folder, log, before=()):
    """Start `program` and return the problems and the measured values. `before`: (ID, program) of processes that are not of this check."""
    folder = folder.resolve()
    sign = folder / "server.json"
    with open(log, "wb") as output:
        process = subprocess.Popen([str(program), "--smoke-test"], env={**env, **USERS_OWN, "EUMBRA_SMOKE_HOLD": str(sign)}, cwd=folder, stdout=output, stderr=output)
        try:
            if not until(lambda: sign.is_file() or process.poll() is not None, 180) or not sign.is_file():
                return [f"no server for the scripts, exit code {process.poll()}"], {}
            return Check(f"http://127.0.0.1:{json.loads(sign.read_text(encoding='utf-8'))['port']}", process, folder, before)()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(30)
