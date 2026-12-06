"""Tests for cross-platform icon generation, non-destructive chain styling vs extract, and .eumbra sessions."""

from __future__ import annotations

import gzip
import importlib.util
import json
import struct
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core.editor import EditorSessionStore
from backend.core.structure_io import prepare_mmcif


def _build_5chain_pdb() -> str:
    """Return a clean 5-chain (A..E) synthetic pentamer PDB string."""
    lines: list[str] = ["HEADER    PENTAMER TEST 5FJV"]
    serial = 1
    for c_idx, chain in enumerate(("A", "B", "C", "D", "E")):
        ox = c_idx * 12.0
        for resi in range(1, 3):
            x = ox + resi * 3.8
            for aname, el, dx, dy in (
                ("N", "N", 0.0, 0.0),
                ("CA", "C", 1.45, 0.0),
                ("C", "C", 2.0, 1.4),
                ("O", "O", 1.3, 2.4),
            ):
                lines.append(
                    f"ATOM  {serial:5d} {aname:<4s} ALA {chain}{resi:4d}    "
                    f"{x + dx:8.3f}{dy:8.3f}{10.0:8.3f}  1.00 20.00          {el:>2s}"
                )
                serial += 1
    lines.append("END")
    return "\n".join(lines) + "\n"


def test_ensure_icons_generates_png_ico_icns_and_favicon():
    root = Path(__file__).resolve().parent.parent.parent
    build_script = root / "packaging" / "build.py"
    spec = importlib.util.spec_from_file_location("eumbra_packaging_build_icons", build_script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    out = mod.ensure_icons(root)
    png_bytes = out["png"].read_bytes()
    ico_bytes = out["ico"].read_bytes()
    icns_bytes = out["icns"].read_bytes()
    fav_bytes = out["favicon"].read_bytes()

    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    w_png, h_png = struct.unpack(">II", png_bytes[16:24])
    assert (w_png, h_png) == (512, 512)

    assert ico_bytes[:4] == b"\x00\x00\x01\x00"
    icon_count = struct.unpack("<H", ico_bytes[4:6])[0]
    assert icon_count >= 5

    assert icns_bytes[:4] == b"icns"
    assert len(icns_bytes) > 1024

    assert fav_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    w_fav, h_fav = struct.unpack(">II", fav_bytes[16:24])
    assert (w_fav, h_fav) == (256, 256)


def test_5chain_pentamer_non_destructive_create_vs_explicit_extract(tmp_path: Path):
    pdb_file = tmp_path / "5FJV.pdb"
    pdb_file.write_text(_build_5chain_pdb(), encoding="utf-8")

    client = TestClient(create_app())
    client.delete("/api/editor/sessions")

    r_open = client.post("/api/editor/open", json={"path": str(pdb_file)})
    assert r_open.status_code == 200
    src = r_open.json()
    sid = src["session_id"]
    assert [c["name"] for c in src["chains"]] == ["A", "B", "C", "D", "E"]
    assert src["counts"]["atoms"] == 40

    # `create` (crop) copies chain A non-destructively without touching 5FJV
    chain_a_keys = [{"chain": "A", "seq": 1, "icode": ""}, {"chain": "A", "seq": 2, "icode": ""}]
    r_create = client.post(
        f"/api/editor/{sid}/crop",
        json={"residues": chain_a_keys, "name": "5FJV_chainA_copy"},
    )
    assert r_create.status_code == 200
    assert [c["name"] for c in client.get(f"/api/editor/{sid}").json()["chains"]] == [
        "A",
        "B",
        "C",
        "D",
        "E",
    ]

    # Explicit `extract` creates child AND cuts only chain A out of 5FJV
    r_extract = client.post(
        f"/api/editor/{sid}/extract",
        json={"residues": chain_a_keys, "name": "5FJV_extracted_A"},
    )
    assert r_extract.status_code == 200
    ext_body = r_extract.json()
    assert [c["name"] for c in ext_body["extracted"]["chains"]] == ["A"]
    assert [c["name"] for c in ext_body["source"]["chains"]] == ["B", "C", "D", "E"]
    assert ext_body["source"]["counts"]["atoms"] == 32

    # Undo via sync-sessions restores all 5 chains intact
    r_restore = client.post(
        "/api/editor/sync-sessions",
        json={
            "sessions": [
                {
                    "session_id": sid,
                    "name": "5FJV",
                    "editable": True,
                    "edited": False,
                    "format": "pdb",
                    "data": src["data"],
                }
            ]
        },
    )
    assert r_restore.status_code == 200
    restored = client.get(f"/api/editor/{sid}").json()
    assert [c["name"] for c in restored["chains"]] == ["A", "B", "C", "D", "E"]
    assert restored["counts"]["atoms"] == 40


def test_eumbra_session_multi_protein_roundtrip_and_recent_list(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "app_data"))

    pdb_1 = tmp_path / "5FJV.pdb"
    pdb_1.write_text(_build_5chain_pdb(), encoding="utf-8")

    import gemmi

    st2 = gemmi.read_pdb_string(_build_5chain_pdb())
    st2.name = "model_2"
    cif_2 = tmp_path / "model_2.cif"
    cif_2.write_text(prepare_mmcif(st2, "model_2").as_string(), encoding="utf-8")

    client = TestClient(create_app())
    client.delete("/api/editor/sessions")

    s1 = client.post("/api/editor/open", json={"path": str(pdb_1)}).json()
    s2 = client.post("/api/editor/open", json={"path": str(cif_2)}).json()

    saved_cam = [1.5, -2.0, 0.25, -45.0, 0.0, 0.7071, 0.0, 0.7071]
    session_payload = {
        "schema_version": 1,
        "active_session_id": s2["session_id"],
        "active_preset": "vmd",
        "bg_color": "#0e0b0a",
        "outline_mode": False,
        "show_seq": True,
        "show_console": True,
        "show_axes": True,
        "mouse_mode": "rotate",
        "color_counter": 2,
        "camera_view": saved_cam,
        "custom_colors": {"espresso_gold": "#c68b59"},
        "aliases": {"cbc": "util.cbc"},
        "console_history": ["color teal, chain A", "fetch 5FJV"],
        "selections": {
            "pocket": {
                "name": "pocket",
                "expr": "chain A",
                "residues": [{"chain": "A", "seq": 1, "icode": ""}],
                "visible": True,
            }
        },
        "measurements": [
            {
                "name": "d1",
                "a": {"x": 1.0, "y": 2.0, "z": 3.0, "label": "A:ALA1.CA"},
                "b": {"x": 5.0, "y": 2.0, "z": 3.0, "label": "B:ALA1.CA"},
                "distance": 4.0,
            }
        ],
        "objects": [
            {
                "session": s1,
                "baseColor": "#26e626",
                "paletteIndex": 0,
                "visible": True,
                "labelMode": "none",
                "layers": [
                    {
                        "id": "l1",
                        "selection": "protein",
                        "method": "cartoon",
                        "colorMethod": "chain",
                        "solidColor": "#26e626",
                        "opacity": 1.0,
                        "visible": True,
                    },
                    {
                        "id": "l2",
                        "selection": "chain A",
                        "method": "cartoon",
                        "colorMethod": "solid",
                        "solidColor": "#00bfa5",
                        "opacity": 1.0,
                        "visible": True,
                    },
                ],
            },
            {
                "session": s2,
                "baseColor": "#ff3333",
                "paletteIndex": 1,
                "visible": False,
                "labelMode": "residue",
                "layers": [
                    {
                        "id": "l3",
                        "selection": "protein",
                        "method": "stick",
                        "colorMethod": "solid",
                        "solidColor": "#c68b59",
                        "opacity": 0.9,
                        "visible": True,
                    }
                ],
            },
        ],
    }

    sess_file = tmp_path / "complex_workspace"
    r_save = client.post(
        "/api/sessions/save",
        json={"path": str(sess_file), "session": session_payload, "compress": True},
    )
    assert r_save.status_code == 200
    saved_path = Path(r_save.json()["path"])
    assert saved_path.suffix == ".eumbra"
    assert saved_path.read_bytes()[:2] == b"\x1f\x8b"

    # Save 5 more files so recent_sessions stays capped at 5
    for idx in range(5):
        client.post(
            "/api/sessions/save",
            json={"path": str(tmp_path / f"extra_{idx}.eumbra"), "session": session_payload},
        )
    r_recent = client.get("/api/sessions/recent")
    assert r_recent.status_code == 200
    assert len(r_recent.json()["recent_sessions"]) == 5

    # Reset scene completely (clear backend + simulate reinitialize)
    client.delete("/api/editor/sessions")
    assert client.get("/api/editor/sessions").json()["sessions"] == []

    # Open .eumbra session and verify full state & backend operations
    r_open_sess = client.post("/api/sessions/open", json={"path": str(saved_path)})
    assert r_open_sess.status_code == 200
    restored = r_open_sess.json()["session"]
    assert restored["schema_version"] == 1
    assert restored["active_session_id"] == s2["session_id"]
    assert restored["bg_color"] == "#0e0b0a"
    assert restored["camera_view"] == saved_cam
    assert restored["custom_colors"] == {"espresso_gold": "#c68b59"}
    assert restored["aliases"] == {"cbc": "util.cbc"}
    assert restored["console_history"] == ["color teal, chain A", "fetch 5FJV"]
    assert len(restored["objects"]) == 2
    assert restored["objects"][0]["layers"][1]["solidColor"] == "#00bfa5"
    assert restored["objects"][1]["visible"] is False

    # Backend SESSIONS store is live and ready for SASA / editing
    r_sasa = client.post(f"/api/editor/{s1['session_id']}/sasa", json={})
    assert r_sasa.status_code == 200
    assert r_sasa.json()["complex"] > 0.0

    # Also verify uncompressed JSON .eumbra upload fallback
    raw_json_bytes = json.dumps(session_payload).encode("utf-8")
    r_up = client.post(
        "/api/sessions/upload",
        files={"file": ("plain.eumbra", raw_json_bytes, "application/octet-stream")},
    )
    assert r_up.status_code == 200
    assert len(r_up.json()["session"]["objects"]) == 2


def test_corrupted_or_missing_eumbra_session_preserves_existing_scene(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "app_data"))
    pdb_file = tmp_path / "5FJV.pdb"
    pdb_file.write_text(_build_5chain_pdb(), encoding="utf-8")

    client = TestClient(create_app())
    client.delete("/api/editor/sessions")
    s1 = client.post("/api/editor/open", json={"path": str(pdb_file)}).json()
    sid = s1["session_id"]

    # 1. Missing session file -> 404
    r_missing = client.post("/api/sessions/open", json={"path": str(tmp_path / "nope.eumbra")})
    assert r_missing.status_code == 404

    # 2. Corrupted gzip -> 400
    bad_gz = tmp_path / "corrupt.eumbra"
    bad_gz.write_bytes(b"\x1f\x8b\x08\x00not_valid_gzip_stream")
    r_bad_gz = client.post("/api/sessions/open", json={"path": str(bad_gz)})
    assert r_bad_gz.status_code == 400

    # 3. Unsupported schema_version -> 400
    bad_ver = tmp_path / "future.eumbra"
    bad_ver.write_bytes(gzip.compress(json.dumps({"schema_version": 99, "objects": []}).encode("utf-8")))
    r_bad_ver = client.post("/api/sessions/open", json={"path": str(bad_ver)})
    assert r_bad_ver.status_code == 400

    # 4. Empty/invalid structure payload inside an object -> 400 without wiping 5FJV
    bad_struct = tmp_path / "bad_struct.eumbra"
    bad_struct.write_bytes(
        json.dumps(
            {
                "schema_version": 1,
                "objects": [
                    {
                        "session": {
                            "session_id": "bad1",
                            "name": "bad",
                            "format": "pdb",
                            "editable": True,
                            "data": "NOT_A_VALID_STRUCTURE_AT_ALL",
                        }
                    }
                ],
            }
        ).encode("utf-8")
    )
    r_bad_struct = client.post("/api/sessions/open", json={"path": str(bad_struct)})
    assert r_bad_struct.status_code == 400

    # Existing 5FJV scene must remain completely intact!
    live_sessions = client.get("/api/editor/sessions").json()["sessions"]
    assert len(live_sessions) == 1
    assert live_sessions[0]["session_id"] == sid


# ---------------------------------------------------------------------------
# Cross-platform icon resolution & Windows-only guards (sys.platform mocked)
# ---------------------------------------------------------------------------

import ast  # noqa: E402
import ctypes  # noqa: E402
import sys  # noqa: E402

import pytest  # noqa: E402

from backend import platform_support  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ALL_PLATFORMS = ("win32", "darwin", "linux")


def _fake_resource_root(tmp_path: Path) -> Path:
    root = tmp_path / "res"
    assets = root / "packaging" / "assets"
    assets.mkdir(parents=True)
    for name in ("eumbra.ico", "eumbra.icns", "eumbra_icon.png"):
        (assets / name).write_bytes(b"icon")
    dist = root / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")
    (dist / "assets" / "index.js").write_text("", encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "platform, native_name, window_name",
    [
        ("win32", "eumbra.ico", "eumbra.ico"),
        ("darwin", "eumbra.icns", "eumbra_icon.png"),
        ("linux", "eumbra_icon.png", "eumbra_icon.png"),
    ],
)
def test_platform_icon_resolution_with_mocked_sys_platform(
    tmp_path: Path, monkeypatch, platform: str, native_name: str, window_name: str
):
    root = _fake_resource_root(tmp_path)
    monkeypatch.setattr(sys, "platform", platform)

    assert platform_support.platform_icon_path(root=root).name == native_name
    win_icon = platform_support.runtime_window_icon(root=root)
    assert win_icon is not None and win_icon.name == window_name
    assert platform_support.missing_bundle_assets(root=root) == []

    (root / "packaging" / "assets" / native_name).unlink()
    assert f"packaging/assets/{native_name}" in platform_support.missing_bundle_assets(root=root)


@pytest.mark.parametrize("platform", ALL_PLATFORMS)
def test_icons_resolve_under_frozen_meipass(tmp_path: Path, monkeypatch, platform: str):
    root = _fake_resource_root(tmp_path)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(root), raising=False)

    native = platform_support.platform_icon_path()
    assert native.parent == root / "packaging" / "assets"
    assert native.is_file()
    assert platform_support.missing_bundle_assets() == []


@pytest.mark.parametrize("platform", ("darwin", "linux"))
def test_windows_only_calls_are_skipped_off_windows(tmp_path: Path, monkeypatch, platform: str):
    root = _fake_resource_root(tmp_path)
    monkeypatch.setattr(sys, "platform", platform)

    class _Boom:
        def __getattr__(self, name):
            raise AssertionError(f"ctypes.windll.{name} touched on {platform}")

    monkeypatch.setattr(ctypes, "windll", _Boom(), raising=False)
    assert platform_support.set_windows_app_user_model_id() is False
    ico = root / "packaging" / "assets" / "eumbra.ico"
    assert platform_support.apply_windows_icon_async("Eumbra", ico) is None


def test_windows_aumid_uses_guarded_shell32_call(monkeypatch):
    calls: list[str] = []

    class _Shell32:
        def SetCurrentProcessExplicitAppUserModelID(self, app_id):
            calls.append(app_id)
            return 0

    class _Windll:
        shell32 = _Shell32()

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", _Windll(), raising=False)
    assert platform_support.set_windows_app_user_model_id() is True
    assert calls == ["org.eumbra.desktop"]


def test_windows_icon_fallback_runs_off_ui_thread_and_never_blocks(tmp_path: Path, monkeypatch):
    root = _fake_resource_root(tmp_path)
    ico = root / "packaging" / "assets" / "eumbra.ico"
    seen: list[tuple] = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(platform_support, "_post_window_icon", lambda *a: seen.append(a))

    t = platform_support.apply_windows_icon_async("Eumbra", ico, timeout=0.1)
    assert t is not None and t.daemon
    t.join(timeout=2.0)
    assert seen == [("Eumbra", ico, 0.1)]


def _module_level_windll_or_sendmessage(path: Path) -> list[str]:
    """Return offending lines: windll/SendMessageW usage, or Form.Icon assignment."""
    src = path.read_text(encoding="utf-8")
    bad: list[str] = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Attribute) and node.attr in ("SendMessageW", "windll"):
            bad.append(f"{path.name}:{node.lineno} uses {node.attr}")
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Attribute) and tgt.attr == "Icon":
                    bad.append(f"{path.name}:{node.lineno} assigns .Icon")
    return bad


def test_launcher_has_no_blocking_or_cross_thread_win32_calls():
    # All Win32 access lives in backend/platform_support.py behind win32 guards.
    assert _module_level_windll_or_sendmessage(REPO_ROOT / "eumbra.py") == []
    tree = ast.parse((REPO_ROOT / "backend" / "platform_support.py").read_text(encoding="utf-8"))
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "SendMessageW" not in attrs
    assert "PostMessageW" in attrs


def test_packaging_windows_only_code_is_guarded():
    spec_src = (REPO_ROOT / "packaging" / "eumbra.spec").read_text(encoding="utf-8")
    for win_only in ('collect_data_files("pythonnet")', '"webview.platforms.winforms"'):
        idx = spec_src.index(win_only)
        assert "if is_win" in spec_src[max(0, idx - 400) : idx], win_only
    build_src = (REPO_ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
    assert "windll" not in build_src


@pytest.mark.parametrize("platform", ALL_PLATFORMS)
def test_release_archive_name_per_platform(platform: str):
    spec = importlib.util.spec_from_file_location(
        "eumbra_packaging_build_names", REPO_ROOT / "packaging" / "build.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    expected = {
        "win32": "Eumbra-v0.0.1-win64.zip",
        "darwin": "Eumbra-v0.0.1-macos-arm64.zip",
        "linux": "Eumbra-v0.0.1-linux-x64.tar.gz",
    }[platform]
    assert mod.resolve_release_archive_name("0.0.1", platform=platform) == expected


@pytest.mark.skipif(
    not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file(),
    reason="frontend/dist not built (run npm --prefix frontend run build)",
)
def test_headless_smoke_test_flag_exits_zero(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "app_data"))
    spec = importlib.util.spec_from_file_location("eumbra_launcher", REPO_ROOT / "eumbra.py")
    assert spec is not None and spec.loader is not None
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)

    def _no_gui(*_a, **_k):
        raise AssertionError("--smoke-test must not open a GUI window")

    monkeypatch.setattr(launcher.webview, "create_window", _no_gui)
    monkeypatch.setattr(launcher.webview, "start", _no_gui)

    # Unknown macOS LaunchServices flags must not break the check.
    assert launcher.main(["--smoke-test", "-psn_0_4242"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["checks"]["GET /"] == 200
    assert report["checks"]["GET /api/sessions/recent"] == 200
    assert report["clean_shutdown"] is True


def test_spec_bundles_biopython_substitution_matrices_and_smoke_checks_it(tmp_path: Path):
    from PyInstaller.utils.hooks import collect_data_files

    spec_src = (REPO_ROOT / "packaging" / "eumbra.spec").read_text(encoding="utf-8")
    assert 'collect_data_files("Bio.Align.substitution_matrices")' in spec_src
    collected = collect_data_files("Bio.Align.substitution_matrices")
    assert any(
        Path(src).name == "BLOSUM62" and dst.replace("\\", "/") == "Bio/Align/substitution_matrices/data"
        for src, dst in collected
    ), "PyInstaller hook did not collect BLOSUM62 substitution matrix"

    root = _fake_resource_root(tmp_path)
    (root / "Bio").mkdir()
    assert "Bio/Align/substitution_matrices/data/BLOSUM62" in platform_support.missing_bundle_assets(
        root=root
    )
    blosum = root / "Bio" / "Align" / "substitution_matrices" / "data" / "BLOSUM62"
    blosum.parent.mkdir(parents=True, exist_ok=True)
    blosum.write_text("# mock BLOSUM62\n", encoding="utf-8")
    assert platform_support.missing_bundle_assets(root=root) == []
