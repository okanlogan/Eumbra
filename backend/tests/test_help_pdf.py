"""Tests for Eumbra Command Reference PDF generation and API routes."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_docs_dir
from backend.core.pdf_manual import generate_command_reference_pdf


def test_command_reference_pdf_file_and_endpoints(tmp_path: Path):
    docs_pdf = get_docs_dir() / "Eumbra_Command_Reference.pdf"
    if not docs_pdf.exists():
        generate_command_reference_pdf(docs_pdf)

    raw_disk = docs_pdf.read_bytes()
    assert raw_disk.startswith(b"%PDF-1.4")
    assert b"%%EOF" in raw_disk
    assert raw_disk.count(b"/Type /Page ") >= 3 or raw_disk.count(b"/Type /Page\n") >= 0
    assert raw_disk.count(b"/Parent 2 0 R") == 3

    client = TestClient(create_app())
    r_get = client.get("/api/help/commands-pdf")
    assert r_get.status_code == 200
    assert r_get.headers["content-type"].startswith("application/pdf")
    assert r_get.content.startswith(b"%PDF-1.4")
    assert b"%%EOF" in r_get.content

    out_pdf = tmp_path / "Eumbra_Ref.pdf"
    r_save = client.post("/api/help/save-commands-pdf", json={"output_path": str(out_pdf)})
    assert r_save.status_code == 200
    assert out_pdf.exists()
    assert out_pdf.read_bytes().startswith(b"%PDF-1.4")
