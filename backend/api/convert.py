"""Batch format converter routes (macromolecular, small-molecule, docking and MD formats)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..core.converter import (
    CONVERTER_INPUT_LABEL,
    TARGET_FORMATS,
    ConversionError,
    convert_file,
    is_convertible_file,
    reserved_paths,
)
from ..core.structure_io import StructureError

router = APIRouter(tags=["convert"])

TargetLiteral = Literal["pdb", "cif", "mmcif", "bcif", "xml", "mol2", "sdf", "mol", "pdbqt", "pqr", "gro", "xyz"]


class ConvertRequest(BaseModel):
    paths: list[str]
    target_format: TargetLiteral = "pdb"
    decompress_only: bool = False
    compress_output: bool = False
    output_dir: str


@router.get("/convert/formats")
def convert_formats():
    return {
        "inputs": CONVERTER_INPUT_LABEL,
        "targets": [{"id": k, **v} for k, v in TARGET_FORMATS.items()],
    }


@router.post("/convert")
def convert_batch(req: ConvertRequest):
    if not req.paths:
        raise HTTPException(status_code=400, detail="Select at least one structure file or folder")
    if not req.output_dir.strip():
        raise HTTPException(status_code=400, detail="Choose an output folder")
    out_dir = Path(req.output_dir)

    expanded: list[Path] = []
    missing: list[str] = []
    for raw in req.paths:
        p = Path(raw)
        if p.is_dir():
            expanded.extend(sorted(item for item in p.rglob("*") if item.is_file() and is_convertible_file(item)))
        elif p.is_file():
            expanded.append(p)
        else:
            missing.append(raw)

    if not expanded and not missing:
        raise HTTPException(status_code=400, detail=f"No supported structure files ({CONVERTER_INPUT_LABEL}) found")

    try:
        taken = reserved_paths(expanded, out_dir)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Cannot reserve conversion paths: {exc}") from exc
    results = []
    for raw in missing:
        results.append(_error_result(raw, f"File not found: {raw}"))
    for src in expanded:
        try:
            res = convert_file(
                src,
                out_dir,
                req.target_format,
                compress=req.compress_output,
                decompress_only=req.decompress_only,
                taken=taken,
            )
            results.append(
                {
                    "source": str(src),
                    "output": res.outputs[0] if res.outputs else "",
                    "outputs": res.outputs,
                    "status": "ok",
                    "warnings": res.warnings,
                    "error": None,
                    "atoms": res.atoms,
                    "records": res.records,
                    "source_format": res.source_format,
                    "target_format": res.target_format,
                }
            )
        except (ConversionError, StructureError, ValueError, OSError) as exc:
            results.append(_error_result(str(src), str(exc)))
        except Exception as exc:  # never let one bad file abort the batch
            results.append(_error_result(str(src), f"Unexpected error: {exc}"))

    ok_count = sum(1 for r in results if r["status"] == "ok")
    warn_counts = Counter(w for r in results for w in r["warnings"])
    return {
        "total": len(results),
        "succeeded": ok_count,
        "failed": len(results) - ok_count,
        "with_warnings": sum(1 for r in results if r["status"] == "ok" and r["warnings"]),
        "atoms_written": sum(r.get("atoms", 0) for r in results if r["status"] == "ok"),
        "target_format": "decompress" if req.decompress_only else req.target_format,
        "compressed": bool(req.compress_output and not req.decompress_only),
        "output_dir": str(out_dir),
        "common_warnings": [{"warning": w, "count": c} for w, c in warn_counts.most_common(8)],
        "results": results,
    }


def _error_result(source: str, error: str) -> dict:
    return {
        "source": source,
        "output": "",
        "outputs": [],
        "status": "error",
        "warnings": [],
        "error": error,
        "atoms": 0,
        "records": 0,
        "source_format": Path(source).suffix.lstrip(".").lower(),
        "target_format": "",
    }
