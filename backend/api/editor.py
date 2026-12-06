"""Interactive single-structure editing and analysis API routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..core.editor import SESSIONS, EditorError, SessionNotFoundError
from ..core.structure_io import StructureError

router = APIRouter(prefix="/editor", tags=["editor"])


class OpenPathRequest(BaseModel):
    path: str
    name: str | None = None


class FromTextRequest(BaseModel):
    name: str
    data: str
    format: str = "pdb"


class EditOpRequest(BaseModel):
    op: Literal[
        "remove_solvent",
        "remove_hydrogens",
        "remove_ligands",
        "keep_standard_aa",
        "delete_chains",
        "rename_chain",
        "delete_residues",
        "relabel_chains",
        "alter_chain",
    ]
    chains: list[str] | None = None
    old: str | None = None
    new: str | None = None
    residues: list[dict[str, Any]] | None = None
    mapping: dict[str, str] | None = None


class RenameChainsRequest(BaseModel):
    mapping: dict[str, str]


class CropRequest(BaseModel):
    residues: list[dict[str, Any]]
    name: str | None = None


class SaveRequest(BaseModel):
    path: str
    format: Literal["pdb", "cif"] | None = None


class InterfaceRequest(BaseModel):
    cutoff: float = Field(default=4.5, gt=0.0, le=30.0)


class SasaRequest(BaseModel):
    residues: list[dict[str, Any]] | None = None


class RmsdRequest(BaseModel):
    sid_a: str
    sid_b: str
    chain_a: str | None = None
    chain_b: str | None = None
    objective: Literal["rmsd", "tm"] = "rmsd"


class RmsdChainsRequest(BaseModel):
    sid_a: str
    sid_b: str
    objective: Literal["rmsd", "tm"] = "rmsd"


class AlignRequest(BaseModel):
    mobile_sid: str
    target_sid: str
    objective: Literal["rmsd", "tm"] = "rmsd"


class SyncSessionItem(BaseModel):
    session_id: str
    name: str
    editable: bool = True
    edited: bool = False
    source_path: str | None = ""
    format: str | None = "pdb"
    data: str | None = None
    warnings: list[str] | None = None
    history: list[str] | None = None


class SyncSessionsRequest(BaseModel):
    sessions: list[SyncSessionItem]


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, SessionNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (EditorError, StructureError, ValueError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.post("/open")
def editor_open_path(req: OpenPathRequest):
    try:
        return SESSIONS.open_path(Path(req.path), display_name=req.name)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/upload")
async def editor_upload(file: UploadFile = File(...)):
    try:
        raw = await file.read()
        return SESSIONS.open_upload(file.filename or "structure.pdb", raw)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/from-text")
def editor_from_text(req: FromTextRequest):
    try:
        return SESSIONS.open_text(req.name, req.data, req.format)
    except Exception as exc:
        raise _handle_err(exc) from exc


# IMPORTANT: declare /sessions, /rmsd, /rms-cur, and /align before /{sid} routes
@router.get("/sessions")
def editor_list_sessions():
    return {"sessions": SESSIONS.list_summaries()}


@router.delete("/sessions")
def editor_clear_sessions():
    deleted = SESSIONS.clear_all()
    return {"status": "cleared", "deleted": deleted}


@router.post("/sync-sessions")
def editor_sync_sessions(req: SyncSessionsRequest):
    try:
        items = [s.model_dump() for s in req.sessions]
        return {"sessions": SESSIONS.sync_sessions(items)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/rmsd")
def editor_rmsd(req: RmsdRequest):
    try:
        return SESSIONS.compute_rmsd(
            req.sid_a,
            req.sid_b,
            chain_a=req.chain_a,
            chain_b=req.chain_b,
            objective=req.objective,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/rms-cur")
def editor_rms_cur(req: RmsdRequest):
    try:
        return SESSIONS.compute_rms_cur(
            req.sid_a,
            req.sid_b,
            chain_a=req.chain_a,
            chain_b=req.chain_b,
            objective=req.objective,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/rmsd-chains")
def editor_rmsd_chains(req: RmsdChainsRequest):
    try:
        return SESSIONS.compute_rmsd_chains(req.sid_a, req.sid_b, objective=req.objective)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/align")
def editor_align(req: AlignRequest):
    try:
        return SESSIONS.align_session(req.mobile_sid, req.target_sid, objective=req.objective)
    except Exception as exc:
        raise _handle_err(exc) from exc


class ApplyMappingRequest(BaseModel):
    mobile_sid: str
    target_sid: str
    objective: Literal["rmsd", "tm"] = "rmsd"


@router.post("/apply-chain-mapping")
def editor_apply_chain_mapping(req: ApplyMappingRequest):
    """Relabel the mobile's chain IDs to its optimal partners in the target (undoable)."""
    try:
        return SESSIONS.apply_chain_mapping(req.mobile_sid, req.target_sid, objective=req.objective)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{sid}")
def editor_get(sid: str):
    try:
        return SESSIONS.get_summary(sid)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.delete("/{sid}")
def editor_delete(sid: str):
    try:
        SESSIONS.delete_session(sid)
        return {"status": "deleted", "session_id": sid}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/op")
def editor_op(sid: str, req: EditOpRequest):
    try:
        return SESSIONS.apply_op(
            sid,
            req.op,
            chains=req.chains,
            old_chain=req.old,
            new_chain=req.new,
            residues=req.residues,
            mapping=req.mapping,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/rename-chains")
def editor_rename_chains(sid: str, req: RenameChainsRequest):
    try:
        return SESSIONS.rename_chains(sid, req.mapping)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/crop")
def editor_crop(sid: str, req: CropRequest):
    try:
        return SESSIONS.crop(sid, req.residues, new_name=req.name)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/extract")
def editor_extract(sid: str, req: CropRequest):
    try:
        return SESSIONS.extract(sid, req.residues, new_name=req.name)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/split-chains")
def editor_split_chains(sid: str):
    try:
        return {"objects": SESSIONS.split_chains(sid)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/undo")
def editor_undo(sid: str):
    try:
        return SESSIONS.undo(sid)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/redo")
def editor_redo(sid: str):
    try:
        return SESSIONS.redo(sid)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/save")
def editor_save(sid: str, req: SaveRequest):
    try:
        return SESSIONS.save_to_path(sid, Path(req.path), fmt=req.format)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{sid}/download")
def editor_download(sid: str, format: Literal["pdb", "cif"] | None = Query(default=None)):
    try:
        sess = SESSIONS.get_summary(sid)
        raw, fmt, _ = SESSIONS.export_bytes(sid, fmt=format)
        filename = f"{sess['name']}.{fmt}"
        media = "chemical/x-cif" if fmt == "cif" else "chemical/x-pdb"
        # One body, not StreamingResponse(BytesIO): that iterates the buffer line by line (one ASGI
        # send per PDB/mmCIF record, ~0.5 s for a 1,200-atom structure).
        return Response(
            content=raw,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/interface")
def editor_interface(sid: str, req: InterfaceRequest):
    try:
        return {"residues": SESSIONS.interface_residues(sid, cutoff=req.cutoff)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{sid}/sasa")
def editor_sasa(sid: str, req: SasaRequest):
    try:
        return SESSIONS.compute_sasa(sid, residues=req.residues)
    except Exception as exc:
        raise _handle_err(exc) from exc
