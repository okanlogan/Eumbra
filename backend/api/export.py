"""Export routes for Excel (.xlsx), CSV, and high-res chart PNG/SVG/ZIP files."""

from __future__ import annotations

import base64
import io
import urllib.parse
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from ..core.export import export_csv, export_latex, export_markdown, export_xlsx
from ..core.jobs import JOB_MANAGER

router = APIRouter(prefix="/export", tags=["export"])


class ExportDataRequest(BaseModel):
    job_id: str
    output_path: str | None = None


class ExportChartRequest(BaseModel):
    data_url: str
    output_path: str


class ChartBundleItem(BaseModel):
    filename: str
    data_url: str


class ExportChartsBundleRequest(BaseModel):
    items: list[ChartBundleItem]
    output_dir: str | None = None
    zip_name: str = "plots.zip"


def _decode_data_url(data_url: str) -> bytes:
    if "," not in data_url:
        raise HTTPException(status_code=400, detail="Invalid data URL")
    header, payload = data_url.split(",", 1)
    try:
        if ";base64" in header.lower():
            return base64.b64decode(payload)
        return urllib.parse.unquote(payload).encode("utf-8")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid chart data payload: {exc}") from exc


@router.post("/xlsx")
def export_job_xlsx(req: ExportDataRequest):
    job = JOB_MANAGER.snapshot(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.results:
        raise HTTPException(status_code=400, detail="Job has no results to export")

    if req.output_path:
        out_path = Path(req.output_path)
        export_xlsx(job, out_path)
        return {"status": "ok", "path": str(out_path)}

    tmp_path = job.work_dir / f"eumbra_{job.job_id}.xlsx"
    export_xlsx(job, tmp_path)
    return FileResponse(
        path=str(tmp_path),
        filename=f"eumbra_results_{job.job_id}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.post("/csv")
def export_job_csv(req: ExportDataRequest):
    job = JOB_MANAGER.snapshot(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.results:
        raise HTTPException(status_code=400, detail="Job has no results to export")

    if req.output_path:
        out_path = Path(req.output_path)
        export_csv(job, out_path)
        return {"status": "ok", "path": str(out_path)}

    tmp_path = job.work_dir / f"eumbra_{job.job_id}.csv"
    export_csv(job, tmp_path)
    return FileResponse(
        path=str(tmp_path),
        filename=f"eumbra_results_{job.job_id}.csv",
        media_type="text/csv",
    )


@router.post("/markdown")
def export_job_markdown(req: ExportDataRequest):
    job = JOB_MANAGER.snapshot(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.results:
        raise HTTPException(status_code=400, detail="Job has no results to export")

    out_path = Path(req.output_path) if req.output_path else None
    content = export_markdown(job, out_path)
    return {
        "status": "ok",
        "filename": f"eumbra_results_{job.job_id}.md",
        "path": str(out_path) if out_path else None,
        "content": content,
    }


@router.post("/latex")
def export_job_latex(req: ExportDataRequest):
    job = JOB_MANAGER.snapshot(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.results:
        raise HTTPException(status_code=400, detail="Job has no results to export")

    out_path = Path(req.output_path) if req.output_path else None
    content = export_latex(job, out_path)
    return {
        "status": "ok",
        "filename": f"eumbra_results_{job.job_id}.tex",
        "path": str(out_path) if out_path else None,
        "content": content,
    }


@router.post("/chart")
def export_chart_file(req: ExportChartRequest):
    raw_bytes = _decode_data_url(req.data_url)
    out_path = Path(req.output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw_bytes)
    return {"status": "ok", "path": str(out_path), "bytes": len(raw_bytes)}


@router.post("/charts-bundle")
def export_charts_bundle(req: ExportChartsBundleRequest):
    if not req.items:
        raise HTTPException(status_code=400, detail="No charts supplied for bundle export")

    decoded: list[tuple[str, bytes]] = []
    for idx, item in enumerate(req.items):
        safe_name = Path(item.filename).name.strip() or f"plot_{idx + 1}.png"
        decoded.append((safe_name, _decode_data_url(item.data_url)))

    if req.output_dir:
        out_dir = Path(req.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        written: list[str] = []
        for safe_name, raw_bytes in decoded:
            target = out_dir / safe_name
            target.write_bytes(raw_bytes)
            written.append(str(target))
        return {"status": "ok", "output_dir": str(out_dir), "files": written}

    safe_zip = Path(req.zip_name or "plots.zip").name or "plots.zip"
    if not safe_zip.lower().endswith(".zip"):
        safe_zip += ".zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for safe_name, raw_bytes in decoded:
            zf.writestr(safe_name, raw_bytes)
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_zip}"'},
    )
