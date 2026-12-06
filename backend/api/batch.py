"""Batch analysis, upload, and job polling API routes."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..config import get_jobs_dir, get_sample_zip_path
from ..core.analyzer import analyze_structure_pair
from ..core.archives import ArchiveError, is_archive_file
from ..core.jobs import JOB_MANAGER
from ..core.matcher import match_archive, match_file_list, match_folder

router = APIRouter(tags=["batch"])


class BatchRequest(BaseModel):
    source_type: Literal["sample", "archive", "zip", "folder", "files", "upload"]
    path: str | None = None
    paths: list[str] | None = None
    upload_id: str | None = None
    run_async: bool = True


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


@router.post("/batch")
def start_batch(req: BatchRequest):
    job_id, work_dir = JOB_MANAGER.create_work_dir()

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
        analyzer=analyze_structure_pair,
        run_async=req.run_async,
    )
    return {
        "job_id": job.job_id,
        "status": job.status,
        "total": job.total,
        "unpaired": job.unpaired,
        "ignored": job.ignored,
    }


@router.get("/jobs/{job_id}")
def get_job_status(job_id: str):
    job = JOB_MANAGER.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return job.to_dict()
