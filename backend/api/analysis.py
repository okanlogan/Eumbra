"""Interactive structural analysis plot API routes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

from . import interactions

from ..core.editor import SESSIONS, EditorError, SessionNotFoundError
from ..core.pae import PAEError, parse_pae_json
from ..core.plots import (
    compute_ca_deviation,
    compute_contact_map,
    compute_plddt_summary,
    compute_ramachandran,
    compute_residue_profiles,
)

router = APIRouter(prefix="/analysis", tags=["analysis"])
router.include_router(interactions.router)


class PaeJsonPayloadRequest(BaseModel):
    data: str
    session_id: str | None = None


class CaDeviationRequest(BaseModel):
    native_sid: str
    model_sid: str
    fit: bool = False
    chain_mapping: dict[str, str] | None = None
    objective: Literal["rmsd", "tm"] = "rmsd"


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, SessionNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (EditorError, ValueError, PAEError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.get("/{sid}/ramachandran")
def get_ramachandran(sid: str):
    try:
        sess, st = SESSIONS.get_editable_clone(sid)
        return compute_ramachandran(st, sess.session_id, sess.name)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{sid}/contact-map")
def get_contact_map(
    sid: str,
    cutoff: float = Query(default=8.0, ge=2.0, le=30.0),
    atom: Literal["CA", "CB"] = Query(default="CA"),
    chain_a: str = Query(default=""),
    chain_b: str = Query(default=""),
):
    try:
        sess, st = SESSIONS.get_editable_clone(sid)
        return compute_contact_map(
            st,
            sess.session_id,
            sess.name,
            cutoff=cutoff,
            atom=atom,
            chain_a=chain_a,
            chain_b=chain_b,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{sid}/secondary-structure")
def get_secondary_structure(sid: str):
    from ..core.secondary_structure import annotate_secondary_structure

    try:
        _, st = SESSIONS.get_editable_clone(sid)
        return annotate_secondary_structure(st).response()
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{sid}/profiles")
def get_residue_profiles(sid: str):
    try:
        sess, st = SESSIONS.get_editable_clone(sid)
        return compute_residue_profiles(
            st,
            sess.session_id,
            sess.name,
            source_path=sess.source_path,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{sid}/plddt")
def get_plddt_summary(sid: str):
    try:
        _sess, st = SESSIONS.get_editable_clone(sid)
        return compute_plddt_summary(st)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/pae")
async def parse_pae_upload(
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
):
    raw = await file.read()
    expected: int | None = None
    if session_id:
        try:
            _sess, st = SESSIONS.get_editable_clone(session_id)
            if len(st) > 0:
                expected = sum(len(ch.get_polymer()) for ch in st[0])
        except Exception:
            expected = None
    try:
        return parse_pae_json(raw, expected_residues=expected)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/pae-text")
def parse_pae_text(req: PaeJsonPayloadRequest):
    expected: int | None = None
    if req.session_id:
        try:
            _sess, st = SESSIONS.get_editable_clone(req.session_id)
            if len(st) > 0:
                expected = sum(len(ch.get_polymer()) for ch in st[0])
        except Exception:
            expected = None
    try:
        return parse_pae_json(req.data, expected_residues=expected)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/ca-deviation")
def post_ca_deviation(req: CaDeviationRequest):
    try:
        nat_sess, nat_st = SESSIONS.get_editable_clone(req.native_sid)
        mod_sess, mod_st = SESSIONS.get_editable_clone(req.model_sid)
        return compute_ca_deviation(
            nat_st,
            mod_st,
            native_name=nat_sess.name,
            model_name=mod_sess.name,
            fit=req.fit,
            chain_mapping=req.chain_mapping,
            objective=req.objective,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc
