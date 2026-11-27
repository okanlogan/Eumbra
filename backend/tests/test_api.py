"""FastAPI endpoint integration tests (health, tools, batch, viewer superpose, export)."""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_bin_dir, get_sample_zip_path


def test_api_health_and_tools():
    client = TestClient(create_app())

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    health = r_health.json()
    assert health["status"] == "ok"
    assert health["app"] == "Eumbra"
    assert health["version"] == "0.3.2"
    assert isinstance(health["sample_available"], bool)

    r_tools = client.get("/api/tools")
    assert r_tools.status_code == 200
    tools = r_tools.json()["tools"]
    assert len(tools) == 9
    usalign = next(t for t in tools if t["id"] == "usalign")
    exe_name = "USalign.exe" if sys.platform == "win32" else "USalign"
    has_local_usalign = (get_bin_dir() / exe_name).is_file() or bool(shutil.which("USalign"))
    if has_local_usalign:
        assert usalign["found"] is True
    else:
        assert isinstance(usalign["found"], bool)


@pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)
def test_api_sample_batch_superpose_and_export(tmp_path: Path):
    client = TestClient(create_app())

    # Run synchronous sample batch via API
    r_batch = client.post("/api/batch", json={"source_type": "sample", "run_async": False})
    assert r_batch.status_code == 200
    job_id = r_batch.json()["job_id"]

    r_job = client.get(f"/api/jobs/{job_id}")
    assert r_job.status_code == 200
    job_data = r_job.json()
    assert job_data["status"] == "completed"
    assert len(job_data["results"]) == 21

    # Superpose 2snw in both complex and chain modes
    pair_2snw = next(r for r in job_data["results"] if r["pdb_id"] == "2snw")
    for mode in ("complex", "chain"):
        r_sup = client.post(
            "/api/viewer/superpose",
            json={"job_id": job_id, "pair_id": pair_2snw["pair_id"], "mode": mode},
        )
        assert r_sup.status_code == 200
        sup = r_sup.json()
        assert len(sup["native_data"]) > 100
        assert len(sup["model_data"]) > 100

    # Export XLSX via API to path
    out_xlsx = tmp_path / "api_export.xlsx"
    r_exp = client.post(
        "/api/export/xlsx",
        json={"job_id": job_id, "output_path": str(out_xlsx)},
    )
    assert r_exp.status_code == 200
    assert out_xlsx.exists() and out_xlsx.stat().st_size > 1000
