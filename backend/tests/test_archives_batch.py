"""Tests for universal compressed archive support in Batch Analysis."""

from __future__ import annotations

import builtins
import gzip
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_bin_dir, load_config
from backend.core import archives
from backend.engines.usalign import USALIGN_ENGINE
from backend.core.archives import (
    ArchiveError,
    detect_archive_kind,
    is_archive_file,
    safe_extract_archive,
)
from backend.core.structure_io import (
    classify_viewer_file,
    is_analysis_structure_file,
    strip_gz_suffix,
)
from backend.tests import structgen as sg


def _build_dimer_pair_assembly_pdb1_and_cif() -> tuple[bytes, bytes, bytes, bytes]:
    """Return (pdb1_bytes, cif_bytes, pdb1_gz_bytes, cif_gz_bytes) for an 8wwe assembly pair."""
    chains, _, _ = sg.oligomer(4, 45, seed=303)
    st_full = sg.build([chains])

    st_m1 = sg.build([chains[:2]])
    m2_a = sg.transform_chain(chains[2], np.eye(3), np.zeros(3), name="A")
    m2_b = sg.transform_chain(chains[3], np.eye(3), np.zeros(3), name="B")
    st_m2 = sg.build([[m2_a, m2_b]])

    def _body(st) -> list[str]:
        return [
            ln
            for ln in st.make_pdb_string().splitlines()
            if ln.startswith(("ATOM  ", "HETATM", "TER   "))
        ]

    pdb1_text = "\n".join([
        "HEADER    BIOLOGICAL ASSEMBLY ARCHIVE TEST",
        "MODEL        1",
        *_body(st_m1),
        "ENDMDL",
        "MODEL        2",
        *_body(st_m2),
        "ENDMDL",
        "END",
        "",
    ])
    pdb1_bytes = pdb1_text.encode("utf-8")

    # Permute & rigidly transform full model for realistic AF mmCIF prediction
    R = sg.rot([0.4, -0.7, 0.5], 45.0)
    t = np.array([15.0, -8.0, 22.0])
    model_chains = [
        sg.transform_chain(chains[1], R, t, name="A"),
        sg.transform_chain(chains[0], R, t, name="B"),
        sg.transform_chain(chains[3], R, t, name="C"),
        sg.transform_chain(chains[2], R, t, name="D"),
    ]
    st_model = sg.build([model_chains])
    cif_bytes = st_model.make_mmcif_document().as_string().encode("utf-8")

    return (
        pdb1_bytes,
        cif_bytes,
        gzip.compress(pdb1_bytes),
        gzip.compress(cif_bytes),
    )


def _write_tar_archive(
    dest: Path, mode: str, entries: dict[str, bytes]
) -> Path:
    with tarfile.open(dest, mode) as tf:
        for rel_name, data in entries.items():
            info = tarfile.TarInfo(name=rel_name)
            info.size = len(data)
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(data))
    return dest


def _setup_isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> bool:
    """Point EUMBRA_DATA_DIR at tmp_path/data while preserving any detected USalign binary."""
    import shutil

    usalign_exe, _ = USALIGN_ENGINE.find_executable(load_config())
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    if usalign_exe is not None:
        if USALIGN_ENGINE.find_executable()[0] is None:
            dst = get_bin_dir() / usalign_exe.name
            shutil.copy2(usalign_exe, dst)
        return True
    return False


def test_archive_detection_priority_over_gz():
    for name, expected_kind in [
        ("MBG428_OLVN.tar.gz", "tar"),
        ("dataset.TGZ", "tar"),
        ("dataset.tar.bz2", "tar"),
        ("dataset.TBZ2", "tar"),
        ("dataset.tar.xz", "tar"),
        ("dataset.txz", "tar"),
        ("dataset.tar", "tar"),
        ("dataset.ZIP", "zip"),
        ("dataset.7z", "7z"),
        ("dataset.rar", "rar"),
    ]:
        assert is_archive_file(name) is True
        assert detect_archive_kind(name) == expected_kind
        # Must NEVER treat .tar.gz or other archives as single gzipped structures
        assert strip_gz_suffix(name) == (name, False)
        assert is_analysis_structure_file(Path(name)) is False
        assert classify_viewer_file(Path(name)) == "unsupported"

    for struct_gz in [
        "8wwe.pdb1.gz",
        "fold_8wwe_af_model_0.cif.gz",
        "4hhb.ent.gz",
        "4hhb.mmcif.gz",
        "4hhb.bcif.gz",
        "4hhb.xml.gz",
    ]:
        assert is_archive_file(struct_gz) is False
        assert detect_archive_kind(struct_gz) is None
        inner, is_gz = strip_gz_suffix(struct_gz)
        assert is_gz is True
        assert inner == struct_gz[:-3]
        assert is_analysis_structure_file(Path(struct_gz)) is True
        assert classify_viewer_file(Path(struct_gz)) == "analysis"


@pytest.mark.parametrize(
    "ext,tar_mode",
    [
        (".tar.gz", "w:gz"),
        (".tgz", "w:gz"),
        (".tar.bz2", "w:bz2"),
        (".tbz2", "w:bz2"),
        (".tar.xz", "w:xz"),
        (".txz", "w:xz"),
        (".tar", "w"),
        (".zip", None),
    ],
)
def test_batch_upload_and_run_all_archive_formats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ext: str, tar_mode: str | None
):
    has_usalign = _setup_isolated_data_dir(tmp_path, monkeypatch)
    app = create_app()
    client = TestClient(app)

    pdb1_b, cif_b, pdb1_gz_b, cif_gz_b = _build_dimer_pair_assembly_pdb1_and_cif()
    entries = {
        "MBG428_OLVN/Homo4Mers/8wwe.pdb1": pdb1_b,
        "MBG428_OLVN/Homo4Mers/fold_8wwe_af_model_0.cif": cif_b,
        "MBG428_OLVN/Compressed/9xyz.pdb1.gz": pdb1_gz_b,
        "MBG428_OLVN/Compressed/fold_9xyz_af_model_0.cif.gz": cif_gz_b,
        "MBG428_OLVN/README.txt": b"benchmark notes\n",
    }

    arch_name = f"MBG428_OLVN{ext}"
    arch_path = tmp_path / arch_name
    if tar_mode is None:
        with zipfile.ZipFile(arch_path, "w") as zf:
            for k, v in entries.items():
                zf.writestr(k, v)
    else:
        _write_tar_archive(arch_path, tar_mode, entries)

    up_resp = client.post(
        "/api/upload",
        files=[("files", (arch_name, arch_path.read_bytes(), "application/octet-stream"))],
    )
    assert up_resp.status_code == 200, up_resp.text
    up = up_resp.json()
    assert up["is_archive"] is True
    assert up["is_zip"] is True

    run_resp = client.post(
        "/api/batch",
        json={"source_type": "upload", "upload_id": up["upload_id"], "run_async": False},
    )
    assert run_resp.status_code == 200, run_resp.text
    job_summary = run_resp.json()
    assert job_summary["status"] == "completed"
    assert job_summary["total"] == 2
    assert job_summary["unpaired"] == []
    assert job_summary["ignored"] == ["README.txt"]
    job = client.get(f"/api/jobs/{job_summary['job_id']}").json()
    assert job["status"] == "completed"
    assert len(job["results"]) == 2
    by_cat = {r["category"]: r for r in job["results"]}
    assert set(by_cat.keys()) == {"Homo4Mers", "Compressed"}
    assert by_cat["Homo4Mers"]["pdb_id"].lower() == "8wwe"
    assert by_cat["Compressed"]["pdb_id"].lower() == "9xyz"
    if has_usalign:
        for cat in ("Homo4Mers", "Compressed"):
            assert by_cat[cat]["status"] == "ok", by_cat[cat]
            assert by_cat[cat]["complex_tm"] is not None and by_cat[cat]["complex_tm"] > 0.95
            assert by_cat[cat]["complex_rmsd"] is not None and by_cat[cat]["complex_rmsd"] < 0.05
    else:
        # Without USalign the built-in metrics still run; TM-score is reported as unavailable.
        for cat in ("Homo4Mers", "Compressed"):
            assert by_cat[cat]["status"] == "ok", by_cat[cat]
            assert by_cat[cat]["complex_tm"] is None
            assert by_cat[cat]["complex_rmsd"] is not None and by_cat[cat]["complex_rmsd"] < 0.05
            assert any("USalign" in w for w in by_cat[cat]["warnings"])

    # Also test native-picker direct path launch via source_type="archive"
    direct_resp = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(arch_path), "run_async": False},
    )
    assert direct_resp.status_code == 200, direct_resp.text
    direct_job = client.get(f"/api/jobs/{direct_resp.json()['job_id']}").json()
    assert len(direct_job["results"]) == 2


def test_7z_archive_extraction_and_batch_when_backend_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Test real .7z extraction if bsdtar/7z is installed; otherwise verify clear error."""
    has_usalign = _setup_isolated_data_dir(tmp_path, monkeypatch)
    bsdtar = archives._find_bsdtar()
    src_dir = tmp_path / "src_7z"
    (src_dir / "AssemblyPair").mkdir(parents=True)
    pdb1_b, cif_b, _, _ = _build_dimer_pair_assembly_pdb1_and_cif()
    (src_dir / "AssemblyPair" / "8wwe.pdb1").write_bytes(pdb1_b)
    (src_dir / "AssemblyPair" / "fold_8wwe_af_model_0.cif").write_bytes(cif_b)

    archive_7z = tmp_path / "MBG428_OLVN.7z"
    if bsdtar:
        res = subprocess.run(
            [bsdtar, "--format", "7zip", "-cf", str(archive_7z), "-C", str(src_dir), "AssemblyPair"],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and archive_7z.exists():
            client = TestClient(create_app())
            resp = client.post(
                "/api/batch",
                json={"source_type": "archive", "path": str(archive_7z), "run_async": False},
            )
            assert resp.status_code == 200, resp.text
            job = client.get(f"/api/jobs/{resp.json()['job_id']}").json()
            assert len(job["results"]) == 1
            assert job["results"][0]["pdb_id"].lower() == "8wwe"
            if has_usalign:
                assert job["results"][0]["status"] == "ok", job["results"][0]
                assert job["results"][0]["complex_rmsd"] < 0.05
            else:
                assert job["results"][0]["status"] == "ok", job["results"][0]
                assert job["results"][0]["complex_tm"] is None
                assert any("USalign" in w for w in job["results"][0]["warnings"])
            return

    # Fallback check: verify error message if no 7z extractor exists
    archive_7z.write_bytes(b"7z\xbc\xaf\x27\x1c")
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    with pytest.raises(ArchiveError, match="no .7z extractor"):
        safe_extract_archive(archive_7z, tmp_path / "out_7z")


def test_missing_rar_and_7z_backend_raises_clear_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    rar_file = tmp_path / "dataset.rar"
    rar_file.write_bytes(b"Rar!\x1a\x07\x01\x00")
    sz_file = tmp_path / "dataset.7z"
    sz_file.write_bytes(b"7z\xbc\xaf\x27\x1c")

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in {"py7zr", "rarfile"}:
            raise ImportError(f"mock missing {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)

    client = TestClient(create_app())
    r_rar = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(rar_file), "run_async": False},
    )
    assert r_rar.status_code == 400
    assert "no RAR extractor" in r_rar.json()["detail"]

    r_7z = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(sz_file), "run_async": False},
    )
    assert r_7z.status_code == 400
    assert "no .7z extractor" in r_7z.json()["detail"]


def test_archive_rejects_path_traversal_and_symlinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    escaped = tmp_path / "evil.pdb"
    assert not escaped.exists()

    # 1. TAR with '..' traversal
    trav_tar = tmp_path / "traversal.tar.gz"
    _write_tar_archive(trav_tar, "w:gz", {"../../evil.pdb": b"ATOM\n"})
    with pytest.raises(ArchiveError, match="Unsafe archive entry path"):
        safe_extract_archive(trav_tar, tmp_path / "ext_trav")
    assert not escaped.exists()

    # 2. TAR with absolute member path
    abs_tar = tmp_path / "abs.tar"
    _write_tar_archive(abs_tar, "w", {"/etc/evil.pdb": b"ATOM\n"})
    with pytest.raises(ArchiveError, match="Unsafe archive entry path"):
        safe_extract_archive(abs_tar, tmp_path / "ext_abs")

    # 3. TAR with symlink member
    sym_tar = tmp_path / "sym.tar.gz"
    with tarfile.open(sym_tar, "w:gz") as tf:
        sinfo = tarfile.TarInfo(name="badlink.pdb")
        sinfo.type = tarfile.SYMTYPE
        sinfo.linkname = "../evil.pdb"
        tf.addfile(sinfo)
    with pytest.raises(ArchiveError, match="Symlink"):
        safe_extract_archive(sym_tar, tmp_path / "ext_sym")

    # 4. ZIP with Windows backslash traversal and API returns HTTP 400
    trav_zip = tmp_path / "trav.zip"
    with zipfile.ZipFile(trav_zip, "w") as zf:
        zf.writestr("..\\..\\evil.pdb", b"ATOM\n")
    client = TestClient(create_app())
    resp = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(trav_zip), "run_async": False},
    )
    assert resp.status_code == 400
    assert "Unsafe archive entry path" in resp.json()["detail"]
    assert not escaped.exists()


def test_viewer_rejects_archive_with_helpful_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    arch = tmp_path / "MBG428_OLVN.tar.gz"
    _write_tar_archive(arch, "w:gz", {"a.txt": b"hello"})

    client = TestClient(create_app())
    resp = client.post("/api/viewer/load-local", json={"path": str(arch)})
    assert resp.status_code == 400
    assert "Batch Analysis" in resp.json()["detail"]


def test_pywebview_accepts_native_archive_filter():
    try:
        from webview.util import parse_file_type
    except ImportError:
        pytest.skip("pywebview not installed in test environment")

    archive_filter = (
        "Compressed Archives "
        "(*.tar.gz;*.tgz;*.tar.bz2;*.tbz2;*.tar.xz;*.txz;*.tar;*.zip;*.7z;*.rar)"
    )
    desc, exts = parse_file_type(archive_filter)
    assert desc == "Compressed Archives"
    assert "*.tar.gz" in exts and "*.rar" in exts


def test_isolated_data_dir_preserves_outer_usalign_and_missing_usalign_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify outer EUMBRA_DATA_DIR/bin USalign discovery and clean pair matching without USalign."""
    import sys

    outer_dir = tmp_path / "outer_data"
    exe_name = "USalign.exe" if sys.platform == "win32" else "USalign"
    fake_exe = outer_dir / "bin" / exe_name
    fake_exe.parent.mkdir(parents=True, exist_ok=True)
    fake_exe.write_text("stub", encoding="utf-8")

    monkeypatch.setenv("EUMBRA_DATA_DIR", str(outer_dir))
    inner_tmp = tmp_path / "inner_case"
    inner_tmp.mkdir()
    assert _setup_isolated_data_dir(inner_tmp, monkeypatch) is True
    assert "usalign" not in load_config().tool_paths
    assert USALIGN_ENGINE.find_executable()[0] is not None

    # When USalign is completely unavailable, archive extraction and pairing still succeed
    monkeypatch.setattr(USALIGN_ENGINE, "find_executable", lambda _cfg=None: (None, ""))
    pdb1_b, cif_b, pdb1_gz_b, cif_gz_b = _build_dimer_pair_assembly_pdb1_and_cif()
    arch_path = tmp_path / "offline_check.tar.gz"
    _write_tar_archive(
        arch_path,
        "w:gz",
        {
            "MBG428_OLVN/Homo4Mers/8wwe.pdb1": pdb1_b,
            "MBG428_OLVN/Homo4Mers/fold_8wwe_af_model_0.cif": cif_b,
            "MBG428_OLVN/Compressed/9xyz.pdb1.gz": pdb1_gz_b,
            "MBG428_OLVN/Compressed/fold_9xyz_af_model_0.cif.gz": cif_gz_b,
        },
    )
    client = TestClient(create_app())
    run_resp = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(arch_path), "run_async": False},
    )
    assert run_resp.status_code == 200, run_resp.text
    job_summary = run_resp.json()
    assert job_summary["total"] == 2
    job = client.get(f"/api/jobs/{job_summary['job_id']}").json()
    by_cat = {r["category"]: r for r in job["results"]}
    assert set(by_cat.keys()) == {"Homo4Mers", "Compressed"}
    for cat in ("Homo4Mers", "Compressed"):
        # Missing USalign no longer fails the pair: built-in RMSD/lDDT/SASA still run.
        assert by_cat[cat]["status"] == "ok", by_cat[cat]
        assert by_cat[cat]["complex_tm"] is None and by_cat[cat]["complex_rmsd"] is not None
        assert any("USalign" in w for w in by_cat[cat]["warnings"])
