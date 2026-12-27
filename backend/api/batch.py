"""Batch analysis, upload, and job polling API routes."""

from __future__ import annotations

import functools
import json
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ..config import get_jobs_dir, get_sample_zip_path
from ..core.analyzer import AnalysisOptions, analyze_structure_pair
from ..core.archives import ArchiveError, is_archive_file
from ..core.jobs import JOB_MANAGER
from ..core.matcher import MatchReport, match_archive, match_file_list, match_folder
from ..core.structure_io import StructureError, load_structure
from ..engines.lddt import compute_ca_lddt, residues_csv

router = APIRouter(tags=["batch"])


MetricName = Literal["tm", "rmsd", "lddt", "sasa"]


class BatchRequest(BaseModel):
    source_type: Literal["sample", "archive", "zip", "folder", "files", "upload"] = "sample"
    path: str | None = None
    paths: list[str] | None = None
    upload_id: str | None = None
    run_async: bool = True
    # Re-use the dataset matched by POST /batch/preview (no second archive extraction).
    preview_id: str | None = None
    # Metrics to compute; Kabsch RMSD is always computed (it defines the chain mapping).
    metrics: list[MetricName] | None = None


# preview_id -> (report, work_dir, source_label, created_at)
_PREVIEWS: dict[str, tuple[MatchReport, Path, str, float]] = {}
_PREVIEW_LOCK = threading.Lock()
_PREVIEW_TTL_SEC = 6 * 3600
_PREVIEW_MAX = 32


@router.post("/upload")
async def upload_files(
    files: list[UploadFile] = File(...),
    relative_paths: str | None = Form(default=None),
):
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")

    upload_id = uuid.uuid4().hex[:12]
    upload_dir = get_jobs_dir() / "_uploads" / upload_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    upload_resolved = upload_dir.resolve()

    rel_list: list[str] = []
    if relative_paths:
        try:
            parsed = json.loads(relative_paths)
            if isinstance(parsed, list):
                rel_list = [str(x) for x in parsed]
        except Exception:
            rel_list = []

    saved_paths: list[str] = []
    for idx, uf in enumerate(files):
        raw_rel = rel_list[idx] if idx < len(rel_list) and rel_list[idx] else (uf.filename or f"file_{idx}")
        rel_path = Path(raw_rel.replace("\\", "/"))
        if rel_path.is_absolute() or ".." in rel_path.parts:
            rel_path = Path(rel_path.name)
        target = (upload_resolved / rel_path).resolve()
        if not str(target).startswith(str(upload_resolved)):
            raise HTTPException(status_code=400, detail=f"Invalid filename: {raw_rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        content = await uf.read()
        target.write_bytes(content)
        saved_paths.append(str(target))

    is_archive = len(saved_paths) == 1 and is_archive_file(saved_paths[0])
    return {
        "upload_id": upload_id,
        "count": len(saved_paths),
        "files": [Path(p).name for p in saved_paths],
        "is_archive": is_archive,
        "is_zip": is_archive,
    }


def _resolve_source(req: BatchRequest, work_dir: Path) -> tuple[MatchReport, str]:
    """Extract / scan the requested dataset and match Native vs Model pairs."""

    if req.source_type == "sample":
        sample_zip = get_sample_zip_path()
        if not sample_zip.exists():
            raise HTTPException(status_code=404, detail=f"Sample dataset not found: {sample_zip}")
        report = match_archive(sample_zip, work_dir / "extracted")
        source_label = sample_zip.name

    elif req.source_type in {"archive", "zip"}:
        if not req.path:
            raise HTTPException(status_code=400, detail="Archive path is required")
        arch_path = Path(req.path)
        if not arch_path.exists() or not arch_path.is_file():
            raise HTTPException(status_code=404, detail=f"Archive file not found: {arch_path}")
        try:
            report = match_archive(arch_path, work_dir / "extracted")
        except ArchiveError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        source_label = arch_path.name

    elif req.source_type == "folder":
        if not req.path:
            raise HTTPException(status_code=400, detail="Folder path is required")
        fp = Path(req.path)
        if not fp.exists() or not fp.is_dir():
            raise HTTPException(status_code=404, detail=f"Folder not found: {fp}")
        report = match_folder(fp)
        source_label = fp.name

    elif req.source_type == "files":
        if not req.paths or len(req.paths) < 2:
            raise HTTPException(status_code=400, detail="At least 2 structure files are required")
        file_paths = [Path(p) for p in req.paths]
        missing = [str(p) for p in file_paths if not p.exists()]
        if missing:
            raise HTTPException(status_code=404, detail=f"File(s) not found: {', '.join(missing)}")
        report = match_file_list(file_paths)
        source_label = f"{len(file_paths)} selected files"

    elif req.source_type == "upload":
        if not req.upload_id:
            raise HTTPException(status_code=400, detail="upload_id is required")
        up_dir = get_jobs_dir() / "_uploads" / req.upload_id
        if not up_dir.exists():
            raise HTTPException(status_code=404, detail="Uploaded files expired or not found")
        uploaded_files = [p for p in up_dir.rglob("*") if p.is_file()]
        if len(uploaded_files) == 1 and is_archive_file(uploaded_files[0]):
            try:
                report = match_archive(uploaded_files[0], work_dir / "extracted")
            except ArchiveError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            source_label = uploaded_files[0].name
        elif any(len(p.relative_to(up_dir).parts) >= 2 for p in uploaded_files):
            report = match_folder(up_dir)
            source_label = f"{len(uploaded_files)} uploaded files"
        else:
            report = match_file_list(uploaded_files)
            source_label = f"{len(uploaded_files)} uploaded files"
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported source_type: {req.source_type}")
    return report, source_label


def _preview_payload(preview_id: str, report: MatchReport, source_label: str) -> dict:
    return {
        "preview_id": preview_id,
        "source_label": source_label,
        "pairs": [
            {
                "pair_id": p.pair_id,
                "category": p.category,
                "pdb_id": p.pdb_id,
                "native": Path(p.native_path).name,
                "model": Path(p.model_path).name,
                "native_path": str(p.native_path),
                "model_path": str(p.model_path),
            }
            for p in report.pairs
        ],
        "unpaired": list(report.unpaired),
        "ignored": list(report.ignored),
    }


def _store_preview(preview_id: str, report: MatchReport, work_dir: Path, label: str) -> None:
    now = time.time()
    with _PREVIEW_LOCK:
        for key in [k for k, v in _PREVIEWS.items() if now - v[3] > _PREVIEW_TTL_SEC]:
            _PREVIEWS.pop(key, None)
        while len(_PREVIEWS) >= _PREVIEW_MAX:
            _PREVIEWS.pop(next(iter(_PREVIEWS)))
        _PREVIEWS[preview_id] = (report, work_dir, label, now)


@router.post("/batch/preview")
def preview_batch(req: BatchRequest):
    """Match Native vs Model pairs without analysing them (dataset step of the benchmark UI)."""
    preview_id, work_dir = JOB_MANAGER.create_work_dir()
    report, label = _resolve_source(req, work_dir)
    _store_preview(preview_id, report, work_dir, label)
    return _preview_payload(preview_id, report, label)


@router.post("/batch")
def start_batch(req: BatchRequest):
    cached = None
    if req.preview_id:
        with _PREVIEW_LOCK:
            cached = _PREVIEWS.pop(req.preview_id, None)
        if cached is None:
            raise HTTPException(status_code=404, detail="Dataset preview expired; load the dataset again")
    if cached is not None:
        report, work_dir, source_label, _ = cached
        job_id = work_dir.name
    else:
        job_id, work_dir = JOB_MANAGER.create_work_dir()
        report, source_label = _resolve_source(req, work_dir)

    if not report.pairs:
        extra = ""
        if report.ignored:
            sample = ", ".join(report.ignored[:5])
            extra = f" Ignored (unsupported or no 3D atomic coordinates): {sample}."
        raise HTTPException(
            status_code=400,
            detail=(
                "No valid Native/Model pairs could be matched. "
                f"Unpaired: {len(report.unpaired)}; Ignored: {len(report.ignored)}.{extra}"
            ),
        )

    job = JOB_MANAGER.submit_batch(
        job_id=job_id,
        work_dir=work_dir,
        source_label=source_label,
        match_report=report,
        analyzer=functools.partial(analyze_structure_pair, options=AnalysisOptions.from_metrics(req.metrics)),
        run_async=req.run_async,
        metrics=["rmsd", *[m for m in (req.metrics or ["tm", "lddt", "sasa"]) if m != "rmsd"]],
    )
    return {
        "job_id": job.job_id,
        "status": job.status,
        "total": job.total,
        "unpaired": job.unpaired,
        "ignored": job.ignored,
    }


@router.get("/jobs/{job_id}/pairs/{pair_id}/lddt")
def get_pair_lddt(job_id: str, pair_id: str, format: Literal["json", "csv"] = "json"):
    """Per-residue C-alpha lDDT of a finished pair, with the chain mapping and method of the batch result."""
    pair = JOB_MANAGER.get_pair(job_id, pair_id)
    if pair is None or pair.status != "ok":
        raise HTTPException(status_code=404, detail="No finished result for this pair")
    try:
        result = compute_ca_lddt(
            load_structure(Path(pair.model_path)).analysis_structure,
            load_structure(Path(pair.native_path)).analysis_structure,
            [(c.model_chain, c.native_chain) for c in pair.rmsd_chains],
        )
    except (StructureError, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if format == "csv":
        return Response(content=residues_csv(result), media_type="text/csv; charset=utf-8")
    return {**result.summary(), "residues": [asdict(r) for r in result.residues]}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    job = JOB_MANAGER.cancel_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return {"job_id": job_id, "status": job.status, "cancel_requested": job.cancel_requested}


@router.get("/jobs/{job_id}")
def get_job_status(job_id: str, since: int | None = None):
    """Omit since for input order. Otherwise append results from the returned result_start cursor."""
    if since is not None and since < 0:
        raise HTTPException(status_code=400, detail="since must be a non-negative result count")
    job = JOB_MANAGER.snapshot(job_id, since)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return job.to_dict(since)
