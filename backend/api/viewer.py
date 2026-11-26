"""3D structure viewer superposition and local file loading routes."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from ..config import get_jobs_dir, load_config
from ..core.chain_relabel import ChainRelabelError, describe_mapping, relabel_chains_atomic
from ..core.jobs import JOB_MANAGER
from ..core.structure_io import (
    prepare_mmcif,
    pdb_text_is_lossless,
    StructureError,
    classify_viewer_file,
    load_structure,
    read_raw_text,
    strip_gz_suffix,
)
from ..engines.usalign import USALIGN_ENGINE

router = APIRouter(prefix="/viewer", tags=["viewer"])


class SuperposeRequest(BaseModel):
    job_id: str
    pair_id: str
    mode: Literal["complex", "chain"] = "complex"
    model_chain: str | None = None
    native_chain: str | None = None


class LocalPathRequest(BaseModel):
    path: str


def _serialize_loaded_for_viewer(path: Path) -> dict:
    kind = classify_viewer_file(path)
    if kind == "md_placeholder":
        return {
            "kind": "md_placeholder",
            "filename": path.name,
            "message": (
                f"{path.name} is an MD topology/trajectory file. "
                "Interactive trajectory playback will arrive in Phase 2/3 (MD / VMD Tools)."
            ),
        }
    if kind == "unsupported":
        raise HTTPException(status_code=400, detail=f"Unsupported structure format: {path.name}")

    if kind == "viewer_extra":
        text, warnings = read_raw_text(path)
        inner, _ = strip_gz_suffix(path.name)
        fmt = Path(inner).suffix.lstrip(".").lower()
        return {
            "kind": "structure",
            "filename": path.name,
            "format": fmt,
            "data": text,
            "warnings": warnings,
        }

    loaded = load_structure(path)
    st = loaded.gemmi_structure
    if pdb_text_is_lossless(st):
        data = st.make_pdb_string()
        fmt = "pdb"
    else:
        data = st.make_mmcif_document().as_string()
        fmt = "cif"
    return {
        "kind": "structure",
        "filename": path.name,
        "format": fmt,
        "data": data,
        "warnings": loaded.warnings,
    }


@router.post("/superpose")
def superpose_pair(req: SuperposeRequest):
    job = JOB_MANAGER.get_job(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    pair_res = JOB_MANAGER.get_pair(req.job_id, req.pair_id)
    if not pair_res:
        raise HTTPException(status_code=404, detail="Pair not found")

    try:
        nat_loaded = load_structure(Path(pair_res.native_path))
        mod_loaded = load_structure(Path(pair_res.model_path))
        sup_dir = job.work_dir / "viewer" / req.pair_id / req.mode
        cfg = load_config()

        m_ch = req.model_chain
        n_ch = req.native_chain
        if req.mode == "chain" and (not m_ch or not n_ch) and pair_res.chains:
            m_ch = pair_res.chains[0].model_chain
            n_ch = pair_res.chains[0].native_chain

        payload = USALIGN_ENGINE.superpose_structures(
            mod_loaded,
            nat_loaded,
            sup_dir,
            mode=req.mode,
            model_chain=m_ch,
            native_chain=n_ch,
            cfg=cfg,
        )
        payload.update(
            {
                "pdb_id": pair_res.pdb_id,
                "category": pair_res.category,
                "complex_tm": pair_res.complex_tm,
                "complex_rmsd": pair_res.complex_rmsd,
                "chain_mapping": pair_res.chain_mapping,
                "chains": [
                    {
                        "model_chain": c.model_chain,
                        "native_chain": c.native_chain,
                        "tm_score": c.tm_score,
                        "rmsd": c.rmsd,
                    }
                    for c in pair_res.chains
                ],
            }
        )
        return payload
    except StructureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/load-local")
def load_local_structure(req: LocalPathRequest):
    p = Path(req.path)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {p}")
    try:
        return _serialize_loaded_for_viewer(p)
    except StructureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/upload-local")
async def upload_local_structure(file: UploadFile = File(...)):
    tmp_dir = get_jobs_dir() / "_viewer_uploads"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "structure.pdb").name
    tmp_path = tmp_dir / safe_name
    tmp_path.write_bytes(await file.read())
    try:
        return _serialize_loaded_for_viewer(tmp_path)
    except StructureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class CorrectedModelRequest(BaseModel):
    job_id: str
    pair_id: str
    output_path: str | None = None
    format: Literal["pdb", "cif"] | None = None


@router.post("/corrected-model")
def corrected_model(req: CorrectedModelRequest):
    """Relabel the model's chain IDs to the optimal native mapping in one atomic step.

    Coordinates, HETATMs and residue order are unchanged; swaps/cycles (A<->B, A->B->C->A) are
    handled simultaneously. Returns the corrected text and, with ``output_path``, writes it to disk.
    """
    job = JOB_MANAGER.get_job(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    pair_res = JOB_MANAGER.get_pair(req.job_id, req.pair_id)
    if not pair_res:
        raise HTTPException(status_code=404, detail="Pair not found")
    if not pair_res.chains:
        raise HTTPException(status_code=400, detail="Pair has no chain mapping (analysis failed?)")
    mapping = {c.model_chain: c.native_chain for c in pair_res.chains}
    try:
        loaded = load_structure(Path(pair_res.model_path))
        st = loaded.gemmi_structure.clone()
        displaced = relabel_chains_atomic(st, mapping)
    except (StructureError, ChainRelabelError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stem = Path(pair_res.model_path).name
    for suffix in (".gz", ".cif", ".mmcif", ".pdb", ".ent"):
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
    out_path = Path(req.output_path) if req.output_path else None
    fmt = req.format
    if fmt is None and out_path is not None:
        fmt = "cif" if out_path.suffix.lower() in (".cif", ".mmcif") else "pdb"
    if fmt is None:
        fmt = "pdb" if pdb_text_is_lossless(st) else "cif"
    if fmt == "pdb" and not pdb_text_is_lossless(st):
        fmt = "cif"  # chain IDs / atom count / coordinates do not fit PDB columns
    st.setup_entities()
    text = st.make_pdb_string() if fmt == "pdb" else prepare_mmcif(st, f"{stem}_corrected").as_string()
    filename = f"{stem}_corrected.{fmt}"
    written = None
    if out_path is not None:
        if out_path.exists() and out_path.is_dir():
            out_path = out_path / filename
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"Cannot write {out_path}: {exc}") from exc
        written = str(out_path)
    return {
        "name": f"{stem}_corrected",
        "filename": filename,
        "format": fmt,
        "data": text,
        "mapping": mapping,
        "description": describe_mapping(mapping) or "already matches native IDs",
        "displaced": displaced,
        "path": written,
    }
