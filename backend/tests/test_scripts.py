"""Tests for .pml/.py/.tcl script execution routes and rms_cur endpoint."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_sample_zip_path

SKIP_NO_SAMPLE = pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)


def _extract_4l0p(tmp_path: Path) -> Path:
    with zipfile.ZipFile(get_sample_zip_path()) as zf:
        data = zf.read("Hetero2Mers/4L0P.pdb")
    out = tmp_path / "4L0P.pdb"
    out.write_bytes(data)
    return out


def test_pml_reader_strips_comments_preserves_hex_and_splits_semicolons(tmp_path: Path):
    pml_file = tmp_path / "macro.pml"
    pml_file.write_text(
        "# Top level comment\n"
        "\n"
        "color #ff3333, chain A  # inline color comment\n"
        "show sticks, \\\n"
        "  hetatm\n"
        "bg_color black; preset vmd\n",
        encoding="utf-8",
    )

    client = TestClient(create_app())
    r = client.post("/api/scripts/read", json={"path": str(pml_file)})
    assert r.status_code == 200
    data = r.json()
    assert data["name"] == "macro.pml"
    assert data["commands"] == [
        "color #ff3333, chain A",
        "show sticks, hetatm",
        "bg_color black",
        "preset vmd",
    ]


@SKIP_NO_SAMPLE
def test_python_script_runner_with_active_structure(tmp_path: Path):
    p_4l0p = _extract_4l0p(tmp_path)
    client = TestClient(create_app())

    r_open = client.post("/api/editor/open", json={"path": str(p_4l0p)})
    assert r_open.status_code == 200
    sid = r_open.json()["session_id"]

    py_script = tmp_path / "inspect_active.py"
    py_script.write_text(
        "import os\n"
        "assert active_structure is not None\n"
        "assert os.path.exists(EUMBRA_ACTIVE_PATH)\n"
        "assert '4L0P' in EUMBRA_SESSIONS\n"
        "assert os.path.exists(CHERRY_ACTIVE_PATH)\n"
        "assert '4L0P' in CHERRY_SESSIONS\n"
        "ca_pts = np.array([\n"
        "    [a.pos.x, a.pos.y, a.pos.z]\n"
        "    for ch in active_structure[0]\n"
        "    for r in ch\n"
        "    for a in r\n"
        "    if a.name == 'CA'\n"
        "])\n"
        "print(f'chains={len(active_structure[0])} ca_count={len(ca_pts)}')\n",
        encoding="utf-8",
    )

    r_run = client.post(
        "/api/scripts/run-python",
        json={"path": str(py_script), "active_sid": sid},
    )
    assert r_run.status_code == 200
    res = r_run.json()
    assert res["status"] == "ok", res["stderr"]
    assert res["returncode"] == 0
    assert "chains=2" in res["stdout"]


def test_vmd_and_pymol_script_routes_graceful_response(tmp_path: Path, monkeypatch):
    from backend.api import scripts as scripts_mod

    monkeypatch.setattr(scripts_mod.VMD_ENGINE, "find_executable", lambda cfg=None: (None, ""))
    monkeypatch.setattr(scripts_mod.PYMOL_ENGINE, "find_executable", lambda cfg=None: (None, ""))

    tcl_path = tmp_path / "test.tcl"
    tcl_path.write_text("mol new test.pdb\nquit\n", encoding="utf-8")
    pml_path = tmp_path / "test.pml"
    pml_path.write_text("bg_color black\n", encoding="utf-8")

    client = TestClient(create_app())
    r_vmd = client.post("/api/scripts/run-vmd", json={"path": str(tcl_path)})
    assert r_vmd.status_code == 200
    assert r_vmd.json()["found"] is False
    assert "Tool Manager" in r_vmd.json()["stderr"]

    r_pymol = client.post("/api/scripts/run-pymol", json={"path": str(pml_path)})
    assert r_pymol.status_code == 200
    assert r_pymol.json()["found"] is False
    assert "Tool Manager" in r_pymol.json()["stderr"]


@SKIP_NO_SAMPLE
def test_rms_cur_vs_rmsd_on_shifted_4l0p(tmp_path: Path):
    p_tgt = _extract_4l0p(tmp_path)
    st_tgt = gemmi.read_pdb_string(p_tgt.read_text(encoding="utf-8"))
    st_mob = st_tgt.clone()
    theta = math.radians(35.0)
    rot = np.array(
        [
            [math.cos(theta), -math.sin(theta), 0.0],
            [math.sin(theta), math.cos(theta), 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    shift = np.array([20.0, -10.0, 5.0])
    for model in st_mob:
        for ch in model:
            for res in ch:
                for atom in res:
                    p = rot @ np.array([atom.pos.x, atom.pos.y, atom.pos.z]) + shift
                    atom.pos = gemmi.Position(float(p[0]), float(p[1]), float(p[2]))
    p_mob = tmp_path / "4L0P_shifted.pdb"
    p_mob.write_text(st_mob.make_pdb_string(), encoding="utf-8")

    client = TestClient(create_app())
    tgt_sid = client.post("/api/editor/open", json={"path": str(p_tgt)}).json()["session_id"]
    mob_sid = client.post("/api/editor/open", json={"path": str(p_mob)}).json()["session_id"]

    # Before alignment: rms_cur is huge, aligned rmsd is ~0
    r_cur_before = client.post("/api/editor/rms-cur", json={"sid_a": mob_sid, "sid_b": tgt_sid})
    assert r_cur_before.status_code == 200
    assert r_cur_before.json()["rmsd"] > 10.0

    r_rmsd = client.post("/api/editor/rmsd", json={"sid_a": mob_sid, "sid_b": tgt_sid})
    assert r_rmsd.status_code == 200
    assert r_rmsd.json()["rmsd"] < 0.01

    # After alignment: rms_cur drops to ~0
    r_aln = client.post("/api/editor/align", json={"mobile_sid": mob_sid, "target_sid": tgt_sid})
    assert r_aln.status_code == 200
    r_cur_after = client.post("/api/editor/rms-cur", json={"sid_a": mob_sid, "sid_b": tgt_sid})
    assert r_cur_after.status_code == 200
    assert r_cur_after.json()["rmsd"] < 0.05
