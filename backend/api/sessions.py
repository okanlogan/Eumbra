"""FastAPI routes for saving, loading, and tracking recent `.eumbra` Workbench sessions."""

from __future__ import annotations

import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from pydantic import BaseModel

from ..config import get_recent_sessions, record_recent_session
from ..core.editor import SESSIONS
from ..core.session_file import (
    SessionFileError,
    encode_session_bytes,
    stage_and_restore_session,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])

# Serializes .eumbra writes/reads in this process: concurrent saves to one path used to share a
# single "<name>.eumbra.tmp" and, on Windows, os.replace fails while another request reads the target.
_SESSION_IO_LOCK = threading.RLock()


def _atomic_write(out_path: Path, raw_bytes: bytes) -> None:
    tmp_path = out_path.with_name(f"{out_path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp_path.write_bytes(raw_bytes)
        for attempt in range(20):
            try:
                os.replace(tmp_path, out_path)
                return
            except PermissionError:
                # Another process (e.g. antivirus / indexer) briefly holds the target open.
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


class SaveSessionRequest(BaseModel):
    path: str
    session: dict[str, Any]
    compress: bool = True


class ExportSessionBytesRequest(BaseModel):
    session: dict[str, Any]
    compress: bool = True


class OpenSessionRequest(BaseModel):
    path: str


def _normalize_session_path(raw_path: str) -> Path:
    p = Path(raw_path.strip().strip('"').strip("'")).expanduser()
    if p.suffix.lower() != ".eumbra":
        p = Path(f"{p}.eumbra")
    return p


@router.get("/recent")
def list_recent_sessions():
    return {"recent_sessions": get_recent_sessions()}


# `.eumbra` file passed on the command line (e.g. a double-click via the Windows file association).
# Set by the desktop launcher; handed to the Workbench once, then cleared.
_LAUNCH_SESSION: dict[str, str | None] = {"path": None}


def set_launch_session_path(path: str | os.PathLike[str] | None) -> None:
    _LAUNCH_SESSION["path"] = str(path) if path else None


@router.post("/launch-file")
def take_launch_session_file():
    """Return (and consume) the `.eumbra` path the app was launched with, if any."""
    with _SESSION_IO_LOCK:
        path = _LAUNCH_SESSION.get("path")
        _LAUNCH_SESSION["path"] = None
    return {"path": path}


@router.post("/save")
def save_workbench_session(req: SaveSessionRequest):
    if not req.path or not req.path.strip():
        raise HTTPException(status_code=400, detail="Session output path cannot be empty")
    try:
        raw_bytes = encode_session_bytes(req.session, compress=req.compress)
    except SessionFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    out_path = _normalize_session_path(req.path)
    if out_path.exists() and out_path.is_dir():
        raise HTTPException(status_code=400, detail=f"Session path is a directory: {out_path}")
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with _SESSION_IO_LOCK:
            _atomic_write(out_path, raw_bytes)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Cannot write session file: {exc}") from exc
    recent = record_recent_session(out_path)
    return {
        "status": "ok",
        "path": str(out_path.resolve()),
        "bytes": len(raw_bytes),
        "recent_sessions": recent,
    }


@router.post("/export-bytes")
def export_workbench_session_bytes(req: ExportSessionBytesRequest):
    try:
        raw_bytes = encode_session_bytes(req.session, compress=req.compress)
    except SessionFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=raw_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="workspace.eumbra"'},
    )


@router.post("/open")
def open_workbench_session(req: OpenSessionRequest):
    raw_p = Path(req.path.strip().strip('"').strip("'")).expanduser()
    if not raw_p.exists() or not raw_p.is_file():
        raise HTTPException(status_code=404, detail=f"Session file not found: {req.path}")
    try:
        with _SESSION_IO_LOCK:
            raw_bytes = raw_p.read_bytes()
        restored = stage_and_restore_session(raw_bytes, SESSIONS)
    except SessionFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to load session: {exc}") from exc

    recent = record_recent_session(raw_p)
    return {
        "status": "ok",
        "path": str(raw_p.resolve()),
        "session": restored,
        "recent_sessions": recent,
    }


@router.post("/upload")
async def upload_workbench_session(file: UploadFile = File(...)):
    try:
        raw_bytes = await file.read()
        restored = stage_and_restore_session(raw_bytes, SESSIONS)
    except SessionFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to load uploaded session: {exc}") from exc

    return {
        "status": "ok",
        "path": "",
        "filename": file.filename or "workspace.eumbra",
        "session": restored,
        "recent_sessions": get_recent_sessions(),
    }
