"""Batch format converter routes (PDB <-> mmCIF and .gz decompression)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..core.structure_io import (
    SUPPORTED_ANALYSIS_FORMATS_LABEL,
    StructureError,
    convert_structure_file,
    is_analysis_structure_file,
)

router = APIRouter(tags=["convert"])


class ConvertRequest(BaseModel):
    paths: list[str]
    target_format: Literal["pdb", "cif"] = "pdb"
    decompress_only: bool = False
    output_dir: str


@router.post("/convert")
def convert_batch(req: ConvertRequest):
    if not req.paths:
        raise HTTPException(status_code=400, detail="Select at least one structure file or folder")
    out_dir = Path(req.output_dir)

    expanded: list[Path] = []
    for raw in req.paths:
        p = Path(raw)
        if p.is_dir():
            expanded.extend(
                sorted(item for item in p.rglob("*") if item.is_file() and is_analysis_structure_file(item))
            )
        elif p.is_file():
            expanded.append(p)

    if not expanded:
        raise HTTPException(
            status_code=400,
            detail=f"No supported structure files ({SUPPORTED_ANALYSIS_FORMATS_LABEL}) found",
        )

    results = []
    for src in expanded:
        try:
            out_path, warnings = convert_structure_file(
                src,
                out_dir,
                req.target_format,
                decompress_only=req.decompress_only,
            )
            results.append(
                {
                    "source": str(src),
                    "output": str(out_path),
                    "status": "ok",
                    "warnings": warnings,
                    "error": None,
                }
            )
        except (StructureError, Exception) as exc:
            results.append(
                {
                    "source": str(src),
                    "output": "",
                    "status": "error",
                    "warnings": [],
                    "error": str(exc),
                }
            )

    ok_count = sum(1 for r in results if r["status"] == "ok")
    return {
        "total": len(results),
        "succeeded": ok_count,
        "failed": len(results) - ok_count,
        "output_dir": str(out_dir),
        "results": results,
    }
