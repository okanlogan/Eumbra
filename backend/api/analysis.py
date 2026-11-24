"""Interactive structural analysis plot API routes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from ..core.editor import SESSIONS, EditorError, SessionNotFoundError
from ..core.plots import (
    compute_contact_map,
    compute_ramachandran,
    compute_residue_profiles,
)

router = APIRouter(prefix="/analysis", tags=["analysis"])


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, SessionNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (EditorError, ValueError)):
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
