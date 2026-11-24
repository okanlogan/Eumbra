"""Tool Manager API routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..config import load_config, update_config
from ..engines import get_engine, list_engines

router = APIRouter(prefix="/tools", tags=["tools"])


class ToolsConfigUpdate(BaseModel):
    tool_paths: dict[str, str] | None = None
    use_pymol_rmsd: bool | None = None
    use_vmd_sasa: bool | None = None
    worker_count: int | None = None


@router.get("")
def get_tools():
    cfg = load_config()
    return {
        "tools": [eng.detect(cfg).to_dict() for eng in list_engines()],
        "config": cfg.to_dict(),
    }


@router.post("/config")
def save_tools_config(payload: ToolsConfigUpdate):
    cfg = update_config(
        tool_paths=payload.tool_paths,
        use_pymol_rmsd=payload.use_pymol_rmsd,
        use_vmd_sasa=payload.use_vmd_sasa,
        worker_count=payload.worker_count,
    )
    return {
        "tools": [eng.detect(cfg).to_dict() for eng in list_engines()],
        "config": cfg.to_dict(),
    }


@router.post("/redetect")
def redetect_tools():
    cfg = load_config()
    return {
        "tools": [eng.detect(cfg).to_dict() for eng in list_engines()],
        "config": cfg.to_dict(),
    }


@router.post("/{tool_id}/install")
def install_tool(tool_id: str):
    try:
        eng = get_engine(tool_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not eng.installable:
        raise HTTPException(status_code=400, detail=f"{eng.display_name} does not support auto-install")
    try:
        status = eng.install()
        return {"tool": status.to_dict()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
