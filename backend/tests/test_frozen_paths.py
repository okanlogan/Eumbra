"""Frozen-build path rules for the native installers (Windows setup.exe, macOS .dmg, Linux .deb):
writable data and relative user paths never land in the read-only install directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import eumbra  # noqa: E402
from backend import config  # noqa: E402
from backend.api import sessions as sessions_api  # noqa: E402
from backend.app import create_app  # noqa: E402


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    install = tmp_path / "Program Files" / "Eumbra"
    (install / "_internal").mkdir(parents=True)
    exe = install / "Eumbra.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(install / "_internal"), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.delenv("EUMBRA_DATA_DIR", raising=False)
    monkeypatch.delenv("CHERRY_DATA_DIR", raising=False)
    # Without these a test that sets no folder of its own would use the real one of whoever runs it.
    for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "user"))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    config._DATA_DIR_CACHE.clear()
    yield install
    config._DATA_DIR_CACHE.clear()


def test_frozen_windows_data_dir_is_localappdata_and_migrates_roaming(frozen, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    local = tmp_path / "Local"
    roaming = tmp_path / "Roaming"
    (roaming / "Eumbra" / "bin").mkdir(parents=True)
    (roaming / "Eumbra" / "config.json").write_text('{"worker_count": 3}', encoding="utf-8")
    (roaming / "Eumbra" / "bin" / "tool.txt").write_text("x", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))

    d = config.get_data_dir()
    assert d == local / "Eumbra"
    assert (d / "config.json").read_text(encoding="utf-8") == '{"worker_count": 3}'
    assert (d / "bin" / "tool.txt").is_file()
    for p in (config.get_jobs_dir(), config.get_bin_dir(), config.get_config_path()):
        assert frozen not in p.parents, p
    # Resource root stays the read-only bundle.
    assert config.get_resource_root() == frozen / "_internal"


def test_frozen_cwd_moves_out_of_install_dir(frozen, monkeypatch, tmp_path):
    docs = tmp_path / "home" / "Documents"
    docs.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    old = os.getcwd()
    try:
        os.chdir(frozen)
        eumbra._prepare_frozen_cwd()
        assert Path.cwd().resolve() == docs.resolve()

        elsewhere = tmp_path / "work"
        elsewhere.mkdir()
        os.chdir(elsewhere)
        eumbra._prepare_frozen_cwd()  # a terminal-chosen cwd is kept
        assert Path.cwd().resolve() == elsewhere.resolve()
    finally:
        os.chdir(old)


def test_installer_script_and_build_integration(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "packaging"))
    import build  # noqa: PLC0415

    iss = (ROOT / "packaging" / "eumbra.iss").read_text(encoding="utf-8")
    for needle in (
        "AppId={{348922AE-6874-4D88-AEA4-B7F9255499E2}",
        "PrivilegesRequired=lowest",
        "PrivilegesRequiredOverridesAllowed=dialog",
        "DefaultDirName={autopf}\\{#MyAppName}",
        "WizardStyle=modern",
        "Compression=lzma2",
        "SolidCompression=yes",
        "CloseApplications=yes",
        "RestartApplications=no",
        "SetupIconFile=assets\\eumbra.ico",
        "Root: HKA; Subkey: \"Software\\Classes\\.eumbra\"",
        "[UninstallDelete]",
        "function InitializeUninstall",
    ):
        assert needle in iss, needle
    # User data must never be removed by the uninstaller.
    assert "{localappdata}" not in iss.split("[UninstallDelete]", 1)[1]
    assert (ROOT / "packaging" / "assets" / "eumbra.ico").is_file()

    assert build.resolve_installer_name("0.3.2") == "Eumbra-v0.3.2-win64-setup"
    assert build.resolve_installer_name("v1.0.0") == "Eumbra-v1.0.0-win64-setup"
    monkeypatch.setattr(build.shutil, "which", lambda *_a, **_k: None)  # ignore this machine's PATH
    nowhere = {"PATH": "", "ProgramFiles": str(tmp_path / "pf"), "ProgramFiles(x86)": str(tmp_path / "pf86")}
    fake = tmp_path / "ISCC.exe"
    fake.write_bytes(b"")
    assert build.find_iscc({**nowhere, "ISCC": str(fake)}) == fake
    local = tmp_path / "Local"
    per_user = local / "Programs" / "Inno Setup 6" / "ISCC.exe"
    per_user.parent.mkdir(parents=True)
    per_user.write_bytes(b"")
    assert build.find_iscc({**nowhere, "LOCALAPPDATA": str(local)}) == per_user

    # Missing ISCC: logged and skipped, never a build failure.
    monkeypatch.setattr(build, "find_iscc", lambda env=None: None)
    assert build.build_windows_installer("v0.0.0", tmp_path, tmp_path) is None


def test_launch_session_argument_and_endpoint(tmp_path):
    sess = tmp_path / "Öğrenci dir" / "demo.EUMBRA"
    sess.parent.mkdir()
    sess.write_bytes(b"{}")
    assert eumbra._launch_session_arg(["-psn_0_1", str(tmp_path / "missing.eumbra"), str(sess)]) == str(
        sess.resolve()
    )
    assert eumbra._launch_session_arg(["--dev", str(tmp_path)]) is None

    client = TestClient(create_app())
    sessions_api.set_launch_session_path(sess)
    assert client.post("/api/sessions/launch-file").json() == {"path": str(sess)}
    assert client.post("/api/sessions/launch-file").json() == {"path": None}  # consumed once


# --------------------------------------------------------------------------- macOS / Linux


def _fake_home(monkeypatch, home: Path, documents: bool = True) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    if documents:
        (home / "Documents").mkdir(exist_ok=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return home


def test_frozen_macos_data_dir_is_application_support(frozen, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    home = _fake_home(monkeypatch, tmp_path / "Users" / "lab")
    d = config.get_data_dir()
    assert d == home / "Library" / "Application Support" / "Eumbra"
    assert d.is_dir()
    for p in (config.get_jobs_dir(), config.get_bin_dir(), config.get_config_path()):
        assert home / "Library" / "Application Support" / "Eumbra" in [p, *p.parents]
        assert frozen not in p.parents


def test_frozen_linux_data_dir_follows_xdg(frozen, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    home = _fake_home(monkeypatch, tmp_path / "home" / "lab")

    xdg = tmp_path / "xdg-data"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    assert config.get_data_dir() == xdg / "eumbra"

    # Relative XDG_DATA_HOME is invalid per the XDG spec -> default ~/.local/share.
    config._DATA_DIR_CACHE.clear()
    monkeypatch.setenv("XDG_DATA_HOME", "relative/share")
    assert config.get_data_dir() == home / ".local" / "share" / "eumbra"

    config._DATA_DIR_CACHE.clear()
    monkeypatch.delenv("XDG_DATA_HOME")
    d = config.get_data_dir()
    assert d == home / ".local" / "share" / "eumbra"
    assert frozen not in d.parents


def test_frozen_linux_migrates_capitalised_legacy_dir(frozen, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    home = _fake_home(monkeypatch, tmp_path / "home" / "lab")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    legacy = home / ".local" / "share" / "Eumbra"
    (legacy / "bin").mkdir(parents=True)
    (legacy / "config.json").write_text('{"worker_count": 2}', encoding="utf-8")
    (legacy / "bin" / "USalign").write_text("x", encoding="utf-8")

    d = config.get_data_dir()
    # On case-insensitive filesystems `Eumbra` and `eumbra` are one folder; either way the
    # config is reachable from the new location and the legacy folder is left intact.
    assert (d / "config.json").read_text(encoding="utf-8") == '{"worker_count": 2}'
    assert (d / "bin" / "USalign").is_file()
    assert (legacy / "config.json").is_file()


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_frozen_unix_cwd_falls_back_to_documents(monkeypatch, tmp_path, platform):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    if platform == "darwin":
        bundle = tmp_path / "Applications" / "Eumbra.app"
        exe = bundle / "Contents" / "MacOS" / "Eumbra"
        inside = bundle / "Contents" / "Resources"
        install_root = bundle
    else:
        install_root = tmp_path / "opt" / "eumbra"
        exe = install_root / "Eumbra"
        inside = install_root / "_internal"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    inside.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(sys, "executable", str(exe))
    home = _fake_home(monkeypatch, tmp_path / "home")
    docs = home / "Documents"

    assert eumbra._frozen_install_root() == install_root

    unwritable = tmp_path / "root_like"  # stands in for `/` (Finder/LaunchServices cwd)
    unwritable.mkdir()
    real_access = os.access

    def fake_access(path, mode, *a, **k):
        if Path(path).resolve() == unwritable.resolve() and mode & os.W_OK:
            return False
        return real_access(path, mode, *a, **k)

    monkeypatch.setattr(os, "access", fake_access)
    old = os.getcwd()
    try:
        for start in (install_root, inside, unwritable):
            os.chdir(start)
            eumbra._prepare_frozen_cwd()
            assert Path.cwd().resolve() == docs.resolve(), start

        terminal = tmp_path / "work"  # writable cwd outside the install dir is kept
        terminal.mkdir()
        os.chdir(terminal)
        eumbra._prepare_frozen_cwd()
        assert Path.cwd().resolve() == terminal.resolve()
    finally:
        os.chdir(old)


def test_documents_dir_falls_back_to_home(monkeypatch, tmp_path):
    home = _fake_home(monkeypatch, tmp_path / "bare", documents=False)
    assert config.get_user_documents_dir() == home
    (home / "Documents").mkdir()
    assert config.get_user_documents_dir() == home / "Documents"


def test_native_installer_names():
    sys.path.insert(0, str(ROOT / "packaging"))
    import build  # noqa: PLC0415

    assert build.resolve_native_installer_filename("0.3.3", "win32") == "Eumbra-v0.3.3-win64-setup.exe"
    assert build.resolve_native_installer_filename("v0.3.3", "darwin") == "Eumbra-v0.3.3-macos-arm64.dmg"
    assert build.resolve_native_installer_filename("v0.3.3", "linux") == "Eumbra-v0.3.3-linux-x64.deb"
    assert build.resolve_native_installer_filename("v0.3.3", "sunos5") is None
    assert build._debian_version("0.3.3") == "0.3.3"
    assert build._debian_version("v0.4.0-rc1") == "0.4.0~rc1"


def test_macos_bundle_registers_eumbra_document_type():
    spec = (ROOT / "packaging" / "eumbra.spec").read_text(encoding="utf-8")
    assert "argv_emulation=is_darwin" in spec  # Finder open-document event -> sys.argv
    for needle in (
        '"CFBundleDocumentTypes"',
        '"CFBundleTypeExtensions": ["eumbra"]',
        '"LSItemContentTypes": ["org.eumbra.session"]',
        '"UTExportedTypeDeclarations"',
        '"public.filename-extension": ["eumbra"]',
        '"LSHandlerRank": "Owner"',
    ):
        assert needle in spec, needle


def test_deb_staging_layout(tmp_path):
    sys.path.insert(0, str(ROOT / "packaging"))
    import build  # noqa: PLC0415

    dist = tmp_path / "dist" / "Eumbra"
    (dist / "_internal" / "bin").mkdir(parents=True)
    (dist / "_internal" / "frontend").mkdir()
    (dist / "Eumbra").write_bytes(b"\x7fELF")
    (dist / "_internal" / "bin" / "USalign").write_bytes(b"\x7fELF")
    (dist / "_internal" / "frontend" / "index.html").write_text("<html>", encoding="utf-8")

    stage = build.stage_deb_tree(
        dist, tmp_path / "stage", "0.3.3", ROOT / "packaging" / "assets" / "eumbra_icon.png", maintainer="Test <t@example.org>"
    )
    for rel in (
        "opt/eumbra/Eumbra",
        "opt/eumbra/_internal/frontend/index.html",
        "usr/bin/eumbra",
        "usr/share/applications/eumbra.desktop",
        "usr/share/mime/packages/eumbra.xml",
        "usr/share/icons/hicolor/256x256/apps/eumbra.png",
        "DEBIAN/control",
    ):
        assert (stage / rel).is_file(), rel

    control = (stage / "DEBIAN" / "control").read_text(encoding="utf-8")
    for line in ("Package: eumbra", "Version: 0.3.3", "Architecture: amd64", "Maintainer: Test <t@example.org>", "Depends: libgl1"):
        assert line in control, line
    assert control.endswith("\n") and "\r" not in control
    assert all(ln.startswith(" ") for ln in control.split("Description:", 1)[1].splitlines()[1:])

    desktop = (stage / "usr/share/applications/eumbra.desktop").read_text(encoding="utf-8")
    assert "Exec=/usr/bin/eumbra %f" in desktop and "MimeType=application/x-eumbra;" in desktop and "Icon=eumbra" in desktop

    mime = (stage / "usr/share/mime/packages/eumbra.xml").read_text(encoding="utf-8")
    assert 'type="application/x-eumbra"' in mime and 'pattern="*.eumbra"' in mime

    launcher = (stage / "usr/bin/eumbra").read_bytes()
    assert launcher.startswith(b"#!/bin/sh\n") and b'exec /opt/eumbra/Eumbra "$@"' in launcher and b"\r" not in launcher

    from PIL import Image

    with Image.open(stage / "usr/share/icons/hicolor/256x256/apps/eumbra.png") as icon:
        assert icon.size == (256, 256)

    if sys.platform != "win32":  # POSIX modes are meaningful only off Windows
        mode = lambda rel: (stage / rel).stat().st_mode & 0o777  # noqa: E731
        assert mode("opt/eumbra/Eumbra") == 0o755
        assert mode("opt/eumbra/_internal/bin/USalign") == 0o755
        assert mode("usr/bin/eumbra") == 0o755
        assert mode("opt/eumbra/_internal") == 0o755
        assert mode("usr/share/applications/eumbra.desktop") == 0o644
        assert mode("usr/share/icons/hicolor/256x256/apps/eumbra.png") == 0o644
        assert mode("opt/eumbra/_internal/frontend/index.html") == 0o644
        assert mode("DEBIAN/control") == 0o644


# --- Child processes and the bundled USalign ---------------------------------------------------


@pytest.fixture
def frozen_linux(frozen, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("LD_LIBRARY_PATH", str(frozen / "_internal"))
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    return frozen


def _captured_env(monkeypatch, call):
    """Run ``call`` with subprocess.run replaced and return the env each child would get."""
    import subprocess

    seen = []

    def fake_run(args, **kwargs):
        seen.append(kwargs.get("env"))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    call()
    assert len(seen) == 1
    return seen[0]


@pytest.mark.parametrize("original", [None, "/opt/site/lib"])
def test_frozen_linux_tools_get_the_users_library_path(frozen_linux, monkeypatch, original):
    from backend.engines.dssp import DSSP_ENGINE, DsspRuntime, _run

    if original:
        monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", original)
    tool = Path("/usr/bin/mkdssp")
    runtime = DsspRuntime(tool, Path("/data/libcifpp"), ())
    for call in (lambda: DSSP_ENGINE.probe_version(tool), lambda: _run(runtime, ["--version"], 5)):
        env = _captured_env(monkeypatch, call)
        assert env.get("LD_LIBRARY_PATH") == original
        assert "LD_LIBRARY_PATH_ORIG" not in env
        assert env["PATH"] == os.environ["PATH"]
    assert env["LIBCIFPP_DATA_DIR"] == str(Path("/data/libcifpp"))
    # The app itself still needs the bundled libraries.
    assert os.environ["LD_LIBRARY_PATH"] == str(frozen_linux / "_internal")


def test_frozen_linux_bundled_usalign_keeps_the_bundled_libraries(frozen_linux, monkeypatch):
    from backend.engines.usalign import USALIGN_ENGINE

    bundled = frozen_linux / "_internal" / "bin" / "USalign"
    env = _captured_env(monkeypatch, lambda: USALIGN_ENGINE._run_usalign([str(bundled)]))
    assert env is None  # inherited unchanged
    env = _captured_env(monkeypatch, lambda: USALIGN_ENGINE._run_usalign(["/usr/bin/USalign"]))
    assert "LD_LIBRARY_PATH" not in env


def test_source_run_leaves_the_library_path_alone(monkeypatch):
    from backend.engines.base import subprocess_hidden_kwargs

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/site/lib")
    assert subprocess_hidden_kwargs() == {}
    assert subprocess_hidden_kwargs({"A": "1"}) == {"env": {"A": "1"}}


@pytest.mark.parametrize("platform, name", [("win32", "USalign.exe"), ("linux", "USalign"), ("darwin", "USalign")])
def test_frozen_bundle_reports_missing_usalign(frozen, monkeypatch, platform, name):
    from backend.platform_support import missing_bundle_assets

    monkeypatch.setattr(sys, "platform", platform)
    bin_dir = frozen / "_internal" / "bin"
    bin_dir.mkdir()
    (bin_dir / ("USalign" if platform == "win32" else "USalign.exe")).write_bytes(b"x")  # wrong platform
    assert f"bin/{name}" in missing_bundle_assets()
    (bin_dir / name).write_bytes(b"x")
    assert f"bin/{name}" not in missing_bundle_assets()


def test_build_stops_before_packaging_without_usalign(monkeypatch, tmp_path):
    import importlib.util
    import subprocess

    spec = importlib.util.spec_from_file_location("eumbra_build_usalign", ROOT / "packaging" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build, "ensure_icons", lambda *_: None)
    monkeypatch.setattr(build, "generate_command_reference_pdf", lambda *_: pytest.fail("build continued"))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("build continued"))
    with pytest.raises(RuntimeError, match="USalign"):
        build.main([])
    assert build.main(["--icons-only"]) == 0


@pytest.mark.parametrize("original", [None, "/opt/kde/plugins"])
def test_frozen_linux_tools_do_not_get_the_bundled_qt(frozen_linux, monkeypatch, original):
    """PyInstaller points these at the package. PyMOL and other Qt programs have a Qt of their own."""
    from backend.engines.base import subprocess_hidden_kwargs

    names = ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH")
    for name in names:
        monkeypatch.setenv(name, str(frozen_linux / "_internal" / "PyQt6"))
        if original:
            monkeypatch.setenv(f"{name}_ORIG", original)
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", str(frozen_linux / "Eumbra.exe"))
    env = subprocess_hidden_kwargs()["env"]
    for name in names:
        assert env.get(name) == original
        assert f"{name}_ORIG" not in env
    assert "_PYI_ARCHIVE_FILE" not in env
    monkeypatch.setenv("QT_PLUGIN_PATH", "/user/own")  # not from the package: left alone
    monkeypatch.delenv("QT_PLUGIN_PATH_ORIG", raising=False)
    assert subprocess_hidden_kwargs()["env"]["QT_PLUGIN_PATH"] == "/user/own"
