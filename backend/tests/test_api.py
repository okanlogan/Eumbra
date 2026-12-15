"""FastAPI endpoint integration tests (health, tools, batch, viewer superpose, export)."""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_bundled_bin_dir, get_sample_zip_path
from backend.engines.usalign import USALIGN_ENGINE


def test_api_health_and_tools():
    client = TestClient(create_app())

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    health = r_health.json()
    assert health["status"] == "ok"
    assert health["app"] == "Eumbra"
    assert health["version"] == "0.3.6"
    assert isinstance(health["sample_available"], bool)
    assert isinstance(health["usalign_available"], bool)

    exe_name = "USalign.exe" if sys.platform == "win32" else "USalign"
    has_local_usalign = (get_bundled_bin_dir() / exe_name).is_file() or bool(shutil.which("USalign"))
    if has_local_usalign:
        assert health["usalign_available"] is True

    r_tools = client.get("/api/tools")
    assert r_tools.status_code == 200
    tools_payload = r_tools.json()
    tools = tools_payload["tools"]
    assert len(tools) == 8
    assert all(t["id"] != "usalign" for t in tools)
    assert "usalign" not in tools_payload["config"]["tool_paths"]
    assert client.post("/api/tools/usalign/install").status_code == 404


def test_usalign_bundled_resolution_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Frozen and source builds resolve bundled USalign first without config.json; CI install() remains intact."""
    assert callable(USALIGN_ENGINE.install)

    exe_name = "USalign.exe" if sys.platform == "win32" else "USalign"
    meipass_dir = tmp_path / "frozen_internal"
    bundled_exe = meipass_dir / "bin" / exe_name
    bundled_exe.parent.mkdir(parents=True)
    bundled_exe.write_bytes(b"bundled-stub")

    user_data_dir = tmp_path / "user_data"
    user_exe = user_data_dir / "bin" / exe_name
    user_exe.parent.mkdir(parents=True)
    user_exe.write_bytes(b"user-stub")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass_dir), raising=False)
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(user_data_dir))

    found_exe, source = USALIGN_ENGINE.find_executable()
    assert found_exe == bundled_exe
    assert source == "bundled"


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
