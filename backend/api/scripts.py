"""Script execution API routes (.pml PyMOL macros, .py Python scripts, .tcl VMD, external PyMOL)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import runpy
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..config import get_jobs_dir, is_frozen, load_config
from ..core.editor import SESSIONS
from ..core.structure_io import _normalize_chains_for_pdb
from ..engines.base import subprocess_hidden_kwargs
from ..engines.pymol import PYMOL_ENGINE
from ..engines.vmd import VMD_ENGINE

router = APIRouter(prefix="/scripts", tags=["scripts"])

# Match unquoted inline # comment that is NOT a #rgb / #rrggbb color literal
_RE_HEX_LIKE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})(?=$|[\s,;])")


class ScriptPathRequest(BaseModel):
    path: str


class RunPythonRequest(BaseModel):
    path: str
    active_sid: str | None = None


def _strip_inline_comment(line: str) -> str:
    """Remove # comments outside quotes while preserving standalone #rgb/#rrggbb hex tokens."""
    in_sq = False
    in_dq = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == "#" and not in_sq and not in_dq:
            if i == 0 or line[i - 1].isspace():
                tail = line[i:]
                if _RE_HEX_LIKE.match(tail):
                    i += 1
                    continue
                return line[:i].rstrip()
        i += 1
    return line.strip()


def _split_semicolons(line: str) -> list[str]:
    """Split line by ';' outside single/double quotes."""
    parts: list[str] = []
    cur: list[str] = []
    in_sq = False
    in_dq = False
    for ch in line:
        if ch == "'" and not in_dq:
            in_sq = not in_sq
            cur.append(ch)
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
            cur.append(ch)
        elif ch == ";" and not in_sq and not in_dq:
            seg = "".join(cur).strip()
            if seg:
                parts.append(seg)
            cur = []
        else:
            cur.append(ch)
    seg = "".join(cur).strip()
    if seg:
        parts.append(seg)
    return parts


def parse_pml_text(text: str) -> list[str]:
    """Parse PyMOL .pml macro lines, stripping comments and joining line continuations."""
    raw_lines = text.splitlines()
    joined: list[str] = []
    buf = ""
    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            if buf:
                joined.append(buf)
                buf = ""
            continue
        if stripped.endswith("\\"):
            part = stripped[:-1].rstrip()
            buf = f"{buf} {part}".strip() if buf else part
            continue
        buf = f"{buf} {stripped}".strip() if buf else stripped
        joined.append(buf)
        buf = ""
    if buf:
        joined.append(buf)

    commands: list[str] = []
    for ln in joined:
        cleaned = _strip_inline_comment(ln).strip()
        if not cleaned:
            continue
        commands.extend(_split_semicolons(cleaned))
    return commands


def _resolve_existing_file(raw_path: str) -> Path:
    p = Path(raw_path.strip().strip('"').strip("'")).expanduser()
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail=f"Script file not found: {raw_path}")
    return p.resolve()


@router.post("/read")
def read_pml_script(req: ScriptPathRequest):
    p = _resolve_existing_file(req.path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = p.read_text(encoding="latin-1", errors="replace")
    return {
        "path": str(p),
        "script_dir": str(p.parent),
        "name": p.name,
        "commands": parse_pml_text(text),
    }


def _uses_worker() -> bool:
    """The packaged Linux application runs a script in a second process of itself (backend/script_worker.py)."""
    return is_frozen() and sys.platform.startswith("linux")


def _worker_command(runner: Path) -> list[str]:
    return [sys.executable, "--script-worker", str(runner)]


def _time_limit() -> int | None:
    """Seconds. The packaged application never had a limit, and long analyses must not start to fail."""
    return None if _uses_worker() else 120


def _run_script_process(command: list[str], cwd: Path, work_dir: Path, limit: int | None, **kwargs) -> tuple[int, str, str]:
    """Exit code, stdout and stderr of a script.

    The output goes to files. A pipe stays open as long as any program that the script left running, and the answer
    would wait for that program.
    """
    paths = work_dir / "stdout.txt", work_dir / "stderr.txt"
    with open(paths[0], "wb") as out, open(paths[1], "wb") as err:
        process = subprocess.Popen(command, cwd=str(cwd), stdout=out, stderr=err, start_new_session=limit is not None, **kwargs)
        try:
            process.wait(limit)
        except subprocess.TimeoutExpired:  # the script and what it has started
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, **subprocess_hidden_kwargs())
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise
    return (process.returncode, *(p.read_bytes().decode("utf-8", "replace").replace(os.linesep, "\n") for p in paths))


@router.post("/run-python")
def run_python_script(req: RunPythonRequest):
    script_path = _resolve_existing_file(req.path)
    if script_path.suffix.lower() != ".py":
        raise HTTPException(status_code=400, detail=f"Not a Python script (.py): {script_path.name}")
    work_dir = get_jobs_dir() / "_scripts" / uuid.uuid4().hex[:12]
    work_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    try:
        session_map: dict[str, str] = {}
        active_file = ""
        for sid, sname, st in SESSIONS.list_editable_sessions():
            safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in sname) or sid
            out_pdb = work_dir / f"{safe}.pdb"
            idx = 1
            while out_pdb.exists():
                out_pdb = work_dir / f"{safe}_{idx}.pdb"
                idx += 1
            pdb_st, _, _, _ = _normalize_chains_for_pdb(st)
            out_pdb.write_text(pdb_st.make_pdb_string(), encoding="utf-8")
            session_map[sname] = str(out_pdb)
            if req.active_sid and sid == req.active_sid:
                active_file = str(out_pdb)

        if not active_file and session_map:
            active_file = next(iter(session_map.values()))

        env = os.environ.copy()
        env["EUMBRA_ACTIVE_PATH"] = active_file
        env["EUMBRA_SESSIONS"] = json.dumps(session_map)
        env["CHERRY_ACTIVE_PATH"] = active_file
        env["CHERRY_SESSIONS"] = json.dumps(session_map)
        worker = _uses_worker()
        if not worker:  # the worker sets it for the script alone, not for the programs that the script starts
            env["PYTHONIOENCODING"] = "utf-8"

        runner_py = work_dir / "_eumbra_runner.py"
        runner_code = (
            "import json, os, runpy\n"
            "import gemmi\n"
            "import numpy as np\n"
            "import Bio\n"
            "active_path = os.environ.get('EUMBRA_ACTIVE_PATH') or os.environ.get('CHERRY_ACTIVE_PATH', '')\n"
            "sessions_map = json.loads(os.environ.get('EUMBRA_SESSIONS') or os.environ.get('CHERRY_SESSIONS', '{}'))\n"
            "active_structure = gemmi.read_structure(active_path) if active_path and os.path.exists(active_path) else None\n"
            "init_ns = {\n"
            "    'gemmi': gemmi,\n"
            "    'np': np,\n"
            "    'Bio': Bio,\n"
            "    'EUMBRA_ACTIVE_PATH': active_path,\n"
            "    'EUMBRA_SESSIONS': sessions_map,\n"
            "    'CHERRY_ACTIVE_PATH': active_path,\n"
            "    'CHERRY_SESSIONS': sessions_map,\n"
            "    'active_structure': active_structure,\n"
            "}\n"
            f"runpy.run_path({repr(str(script_path))}, init_globals=init_ns, run_name='__main__')\n"
        )
        runner_py.write_text(runner_code, encoding="utf-8")

        if is_frozen() and not worker:
            buf_out = io.StringIO()
            buf_err = io.StringIO()
            rc = 0
            old_cwd = os.getcwd()
            import gemmi as _gemmi
            import numpy as _np
            import Bio as _bio

            old_env = {
                k: os.environ.get(k)
                for k in (
                    "EUMBRA_ACTIVE_PATH",
                    "EUMBRA_SESSIONS",
                    "CHERRY_ACTIVE_PATH",
                    "CHERRY_SESSIONS",
                )
            }
            try:
                os.environ["EUMBRA_ACTIVE_PATH"] = active_file
                os.environ["EUMBRA_SESSIONS"] = json.dumps(session_map)
                os.environ["CHERRY_ACTIVE_PATH"] = active_file
                os.environ["CHERRY_SESSIONS"] = json.dumps(session_map)
                active_st = (
                    _gemmi.read_structure(active_file)
                    if active_file and Path(active_file).exists()
                    else None
                )
                init_ns = {
                    "gemmi": _gemmi,
                    "np": _np,
                    "Bio": _bio,
                    "EUMBRA_ACTIVE_PATH": active_file,
                    "EUMBRA_SESSIONS": session_map,
                    "CHERRY_ACTIVE_PATH": active_file,
                    "CHERRY_SESSIONS": session_map,
                    "active_structure": active_st,
                }
                os.chdir(str(script_path.parent))
                with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
                    runpy.run_path(str(script_path), init_globals=init_ns, run_name="__main__")
            except SystemExit as exc:
                rc = int(exc.code) if isinstance(exc.code, int) else (0 if exc.code is None else 1)
            except Exception as exc:
                rc = 1
                buf_err.write(f"{type(exc).__name__}: {exc}\n")
            finally:
                os.chdir(old_cwd)
                for k, v in old_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

            return {
                "status": "ok" if rc == 0 else "error",
                "returncode": rc,
                "stdout": buf_out.getvalue(),
                "stderr": buf_err.getvalue(),
                "elapsed_sec": round(time.perf_counter() - t0, 3),
            }

        # The worker is part of the package and gets its libraries; it cleans the environment for the script itself.
        command, kwargs = (_worker_command(runner_py), {"env": env}) if worker else ([sys.executable, str(runner_py)], subprocess_hidden_kwargs(env))
        limit = _time_limit()
        try:
            rc, out, err = _run_script_process(command, script_path.parent, work_dir, limit, **kwargs)
            return {
                "status": "ok" if rc == 0 else "error",
                "returncode": rc,
                "stdout": out,
                "stderr": err,
                "elapsed_sec": round(time.perf_counter() - t0, 3),
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "error",
                "returncode": -1,
                "stdout": "",
                "stderr": f"Python script execution timed out after {limit}s.",
                "elapsed_sec": round(time.perf_counter() - t0, 3),
            }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@router.post("/run-vmd")
def run_vmd_script(req: ScriptPathRequest):
    script_path = _resolve_existing_file(req.path)
    cfg = load_config()
    exe, _ = VMD_ENGINE.find_executable(cfg)
    if exe is None:
        return {
            "found": False,
            "returncode": -1,
            "stdout": "",
            "stderr": "VMD executable is not configured or detected. Configure VMD in Tool Manager to run external .tcl scripts.",
            "elapsed_sec": 0.0,
        }
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [str(exe), "-dispdev", "text", "-eofexit", "-e", str(script_path)],
            cwd=str(script_path.parent),
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        return {
            "found": True,
            "returncode": proc.returncode,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "elapsed_sec": round(time.perf_counter() - t0, 3),
        }
    except subprocess.TimeoutExpired:
        return {
            "found": True,
            "returncode": -1,
            "stdout": "",
            "stderr": "External VMD TCL execution timed out after 120s.",
            "elapsed_sec": round(time.perf_counter() - t0, 3),
        }


@router.post("/run-pymol")
def run_pymol_script(req: ScriptPathRequest):
    script_path = _resolve_existing_file(req.path)
    cfg = load_config()
    exe, _ = PYMOL_ENGINE.find_executable(cfg)
    if exe is None:
        return {
            "found": False,
            "returncode": -1,
            "stdout": "",
            "stderr": "External PyMOL executable is not configured or detected. Configure PyMOL in Tool Manager for pymol_run.",
            "elapsed_sec": 0.0,
        }
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [str(exe), "-ckq", str(script_path)],
            cwd=str(script_path.parent),
            capture_output=True,
            text=True,
            timeout=120,
            **subprocess_hidden_kwargs(),
        )
        return {
            "found": True,
            "returncode": proc.returncode,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "elapsed_sec": round(time.perf_counter() - t0, 3),
        }
    except subprocess.TimeoutExpired:
        return {
            "found": True,
            "returncode": -1,
            "stdout": "",
            "stderr": "External PyMOL execution timed out after 120s.",
            "elapsed_sec": round(time.perf_counter() - t0, 3),
        }
