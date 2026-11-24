"""Help and documentation endpoints serving Eumbra_Command_Reference.pdf."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..config import get_data_dir, get_docs_dir
from ..core.pdf_manual import generate_command_reference_pdf

router = APIRouter(prefix="/help", tags=["help"])


class SavePdfRequest(BaseModel):
    output_path: str


def _ensure_pdf_path() -> Path:
    bundled = get_docs_dir() / "Eumbra_Command_Reference.pdf"
    if bundled.exists() and bundled.is_file():
        return bundled
    writable = get_data_dir() / "docs" / "Eumbra_Command_Reference.pdf"
    return generate_command_reference_pdf(writable)


@router.get("/commands-pdf")
def get_commands_pdf():
    pdf_path = _ensure_pdf_path()
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename="Eumbra_Command_Reference.pdf",
    )


@router.post("/save-commands-pdf")
def save_commands_pdf(req: SavePdfRequest):
    pdf_path = _ensure_pdf_path()
    raw = pdf_path.read_bytes()
    out = Path(req.output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw)
    return {"status": "ok", "path": str(out), "bytes": len(raw)}
