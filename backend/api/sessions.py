"""FastAPI routes for saving, loading, and tracking recent `.eumbra` Workbench sessions."""

from __future__ import annotations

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


@router.post("/save")
def save_workbench_session(req: SaveSessionRequest):
    if not req.path or not req.path.strip():
        raise HTTPException(status_code=400, detail="Session output path cannot be empty")
    try:
        raw_bytes = encode_session_bytes(req.session, compress=req.compress)
    except SessionFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    out_path = _normalize_session_path(req.path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".eumbra.tmp")
    tmp_path.write_bytes(raw_bytes)
    tmp_path.replace(out_path)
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
