"""Unit & integration tests for Eumbra v0.3.0 features."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.app import create_app
from backend.core.editor import EditorSessionStore, SessionNotFoundError
from backend.core.pdf_manual import generate_command_reference_pdf
from backend.tests.test_editor import SYNTHETIC_PDB


def _load_resolve_release_archive_name():
    root = Path(__file__).resolve().parent.parent.parent
    build_script = root / "packaging" / "build.py"
    spec = importlib.util.spec_from_file_location("eumbra_packaging_build", build_script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.resolve_release_archive_name


def test_editor_split_chains_crop_replace_and_clear_all(tmp_path: Path):
    pdb_file = tmp_path / "synth.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")

    store = EditorSessionStore()
    s = store.open_path(pdb_file)
    sid = s["session_id"]

    # Split chains produces synth_chain_A and synth_chain_B
    split_res = store.split_chains(sid)
    names = [obj["name"] for obj in split_res]
    assert names == ["synth_chain_A", "synth_chain_B"]
    assert len(split_res[0]["chains"]) == 1
    assert split_res[0]["chains"][0]["name"] == "A"
    assert len(split_res[1]["chains"]) == 1
    assert split_res[1]["chains"][0]["name"] == "B"

    # Re-running split_chains reuses existing child sessions without duplicating
    split_again = store.split_chains(sid)
    assert [obj["session_id"] for obj in split_again] == [obj["session_id"] for obj in split_res]
    assert len(store.list_summaries()) == 3

    # Explicit crop name reuses matching session cleanly
    chain_a_id = split_res[0]["session_id"]
    recrop = store.crop(
        sid,
        [{"chain": "A", "seq": 1, "icode": ""}],
        new_name="synth_chain_A",
    )
    assert recrop["session_id"] == chain_a_id
    assert recrop["counts"]["residues"] == 1
    assert len(store.list_summaries()) == 3

    # clear_all removes everything
    cleared = store.clear_all()
    assert cleared == 3
    assert store.list_summaries() == []


def test_editor_api_split_chains_and_clear_sessions(tmp_path: Path):
    pdb_file = tmp_path / "synth.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")

    client = TestClient(create_app())
    r_clear0 = client.delete("/api/editor/sessions")
    assert r_clear0.status_code == 200

    r_open = client.post("/api/editor/open", json={"path": str(pdb_file)})
    assert r_open.status_code == 200
    sid = r_open.json()["session_id"]

    r_split = client.post(f"/api/editor/{sid}/split-chains")
    assert r_split.status_code == 200
    objs = r_split.json()["objects"]
    assert [o["name"] for o in objs] == ["synth_chain_A", "synth_chain_B"]

    r_sessions = client.get("/api/editor/sessions")
    assert r_sessions.status_code == 200
    assert len(r_sessions.json()["sessions"]) == 3

    r_clear = client.delete("/api/editor/sessions")
    assert r_clear.status_code == 200
    assert r_clear.json()["status"] == "cleared"
    assert r_clear.json()["deleted"] == 3

    r_after = client.get("/api/editor/sessions")
    assert r_after.status_code == 200
    assert r_after.json()["sessions"] == []

    # Splitting a view-only session raises 400
    sdf_file = tmp_path / "mol.sdf"
    sdf_file.write_text(
        "mol\n  Eumbra\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0\nM  END\n$$$$\n",
        encoding="utf-8",
    )
    r_sdf = client.post("/api/editor/open", json={"path": str(sdf_file)})
    assert r_sdf.status_code == 200
    r_bad_split = client.post(f"/api/editor/{r_sdf.json()['session_id']}/split-chains")
    assert r_bad_split.status_code == 400


def test_split_chains_empty_store_raises():
    store = EditorSessionStore()
    with pytest.raises(SessionNotFoundError):
        store.split_chains("nonexistent")


def test_pdf_manual_v030_and_cross_platform_archive_names(tmp_path: Path):
    out_pdf = tmp_path / "Eumbra_Command_Reference.pdf"
    generate_command_reference_pdf(out_pdf)
    raw = out_pdf.read_bytes()
    assert raw.startswith(b"%PDF-1.4")
    assert b"/Count 3" in raw

    resolve_release_archive_name = _load_resolve_release_archive_name()
    assert resolve_release_archive_name("v0.3.0", "win32") == "Eumbra-v0.3.0-win64.zip"
    assert resolve_release_archive_name("0.3.0", "linux") == "Eumbra-v0.3.0-linux-x64.tar.gz"
    assert resolve_release_archive_name("v0.3.0", "darwin") == "Eumbra-v0.3.0-macos-arm64.zip"


def test_frontend_selection_and_commands_self_test(tmp_path: Path):
    root = Path(__file__).resolve().parent.parent.parent
    node_bin = shutil.which("node")
    esbuild_dir = root / "frontend" / "node_modules" / "esbuild"
    if not node_bin or not esbuild_dir.exists():
        pytest.skip("Node or frontend/node_modules/esbuild not available")

    entry = root / "frontend" / "src" / "lib" / "v030SelfTest.ts"
    bundle_out = tmp_path / "v030SelfTest.mjs"

    runner = (
        "const esbuild = require(" + repr(str(esbuild_dir)) + ");"
        "esbuild.buildSync({"
        f"entryPoints: [{repr(str(entry))}], "
        "bundle: true, format: 'esm', platform: 'node', "
        f"outfile: {repr(str(bundle_out))}"
        "});"
    )
    build_proc = subprocess.run(
        [node_bin, "-e", runner],
        capture_output=True,
        text=True,
        check=False,
    )
    assert build_proc.returncode == 0, (
        f"esbuild failed (exit {build_proc.returncode}):\n"
        f"STDOUT:\n{build_proc.stdout}\nSTDERR:\n{build_proc.stderr}"
    )
    exec_script = (
        f"import {{ runV030SelfTest }} from {bundle_out.as_uri()!r}; "
        "console.log(runV030SelfTest());"
    )
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", exec_script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"v030SelfTest failed (exit {proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    assert "v030SelfTest: all assertions passed" in proc.stdout


def test_editor_sync_sessions_restores_deleted_and_edited_structures(tmp_path: Path):
    pdb_file = tmp_path / "synth.pdb"
    pdb_file.write_text(SYNTHETIC_PDB, encoding="utf-8")

    client = TestClient(create_app())
    client.delete("/api/editor/sessions")

    r_open = client.post("/api/editor/open", json={"path": str(pdb_file)})
    assert r_open.status_code == 200
    snap = r_open.json()

    # Delete all sessions from backend
    r_clear = client.delete("/api/editor/sessions")
    assert r_clear.status_code == 200
    assert client.get("/api/editor/sessions").json()["sessions"] == []

    # Undo/Redo sync restores the exact session_id and coordinates back into backend SESSIONS
    r_sync = client.post(
        "/api/editor/sync-sessions",
        json={
            "sessions": [
                {
                    "session_id": snap["session_id"],
                    "name": snap["name"],
                    "format": snap["format"],
                    "editable": snap["editable"],
                    "edited": True,
                    "data": snap["data"],
                    "source_path": snap.get("source_path"),
                    "warnings": snap.get("warnings", []),
                }
            ]
        },
    )
    assert r_sync.status_code == 200
    restored_list = r_sync.json()["sessions"]
    assert len(restored_list) == 1
    assert restored_list[0]["session_id"] == snap["session_id"]
    assert restored_list[0]["name"] == snap["name"]
    assert restored_list[0]["edited"] is True

    # Subsequent structure ops (RMSD, SASA, edit) work immediately against the restored session
    r_sasa = client.post(f"/api/editor/{snap['session_id']}/sasa", json={})
    assert r_sasa.status_code == 200
    assert r_sasa.json()["complex"] > 0.0

    # Sync empty list clears store cleanly
    r_empty = client.post("/api/editor/sync-sessions", json={"sessions": []})
    assert r_empty.status_code == 200
    assert client.get("/api/editor/sessions").json()["sessions"] == []


def test_repo_layout_and_zero_stale_script_references():
    root = Path(__file__).resolve().parent.parent.parent

    required_files = [
        root / "eumbra.py",
        root / "packaging" / "build.py",
        root / "packaging" / "eumbra.spec",
        root / "packaging" / "eumbra.bat",
        root / "CITATION.cff",
        root / "CHANGELOG.md",
        root / "CONTRIBUTING.md",
        root / ".github" / "ISSUE_TEMPLATE" / "bug_report.md",
        root / ".github" / "ISSUE_TEMPLATE" / "feature_request.md",
    ]
    for path in required_files:
        assert path.is_file(), f"Missing expected repo file: {path}"

    # packaging/ must remain a namespace dir without __init__.py so PyPI `packaging` stays unshadowed
    assert not (root / "packaging" / "__init__.py").exists()

    removed_root_files = [
        root / "run_app.py",
        root / "build_exe.py",
        root / "eumbra.spec",
        root / "start.bat",
    ]
    for stale in removed_root_files:
        assert not stale.exists(), f"Legacy root file still exists: {stale}"

    files_to_scan = [
        root / "README.md",
        root / "CONTRIBUTING.md",
        root / ".github" / "workflows" / "release.yml",
        root / "packaging" / "build.py",
        root / "packaging" / "eumbra.spec",
        root / "packaging" / "eumbra.bat",
    ]
    for path in files_to_scan:
        content = path.read_text(encoding="utf-8")
        for forbidden in ("run_app", "build_exe", "start.bat"):
            assert forbidden not in content, f"Stale reference '{forbidden}' found in {path}"
