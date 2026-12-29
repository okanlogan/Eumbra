"""Settings of an earlier release survive the move to the current data folder, whatever goes wrong on the way."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import config  # noqa: E402

OLD = {
    "tool_paths": {"pymol": "/opt/pymol/bin/pymol"},
    "worker_count": 2,
    "recent_sessions": ["/data/a.eumbra"],
    "console_window": {"x": 5, "on_top": True},
    "console_opacity": 0.7,
}


@pytest.fixture
def share(monkeypatch, tmp_path):
    """The data base of an installed Linux build, with the folder of an earlier release in it."""
    base = tmp_path / "share"
    legacy = base / "Eumbra"
    (legacy / "bin").mkdir(parents=True)
    (legacy / "config.json").write_text(json.dumps(OLD), encoding="utf-8")
    (legacy / "bin" / "tool.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(base))
    monkeypatch.delenv("EUMBRA_DATA_DIR", raising=False)
    monkeypatch.delenv("CHERRY_DATA_DIR", raising=False)
    config._DATA_DIR_CACHE.clear()
    yield base
    config._DATA_DIR_CACHE.clear()


@pytest.fixture
def separate(share, monkeypatch):
    """An earlier folder that is a different one on every file system, as on Windows (Roaming and Local)."""
    legacy = share / "earlier"
    (share / "Eumbra").rename(legacy)
    monkeypatch.setattr(config, "_legacy_data_dirs", lambda: [legacy])
    return share


def assert_old_settings(cfg: config.AppConfig) -> None:
    assert cfg.worker_count == 2
    assert cfg.tool_paths["pymol"] == "/opt/pymol/bin/pymol"
    assert cfg.recent_sessions == ["/data/a.eumbra"]
    assert cfg.console_window == {"x": 5, "on_top": True}
    assert cfg.console_opacity == pytest.approx(0.7)


def test_settings_survive_on_both_kinds_of_file_system(share):
    """`Eumbra` and `eumbra` are one folder on macOS and Windows, two on Linux. Each runner checks its own kind."""
    one_folder = (share / "eumbra").exists()
    old_bytes = (share / "Eumbra" / "config.json").read_bytes()

    assert_old_settings(config.load_config())
    data = config.get_data_dir()
    assert os.path.samefile(share / "Eumbra", data) is one_folder
    assert (data / "config.json").read_bytes() == old_bytes
    assert (data / "bin" / "tool.txt").is_file()

    config.update_config(worker_count=7)
    config._DATA_DIR_CACHE.clear()  # the next start
    assert config.load_config().worker_count == 7
    if not one_folder:
        assert (share / "Eumbra" / "config.json").read_bytes() == old_bytes


def test_one_folder_under_two_names_is_left_alone(share, monkeypatch):
    data = share / "eumbra"
    if not data.exists():
        (share / "Eumbra").rename(data)
    monkeypatch.setattr(config, "_legacy_data_dirs", lambda: [data / "bin" / ".."])
    monkeypatch.setattr(shutil, "copy2", lambda *a, **k: pytest.fail("copied onto itself"))
    before = (data / "config.json").stat()
    assert_old_settings(config.load_config())
    after = (data / "config.json").stat()
    assert (after.st_ino, after.st_mtime_ns, after.st_size) == (before.st_ino, before.st_mtime_ns, before.st_size)


def test_second_thread_waits_for_the_migration(separate, monkeypatch):
    """The window and the server start together. Neither may read, or save over, a half copied file."""
    half, go_on = threading.Event(), threading.Event()
    copy2 = shutil.copy2

    def slow_copy(src, dst, **kwargs):
        if Path(src).name != "config.json":
            return copy2(src, dst, **kwargs)
        Path(dst).write_text(Path(src).read_text(encoding="utf-8")[:20], encoding="utf-8")
        half.set()
        go_on.wait(5)
        return copy2(src, dst, **kwargs)

    monkeypatch.setattr(shutil, "copy2", slow_copy)
    first = threading.Thread(target=config.get_jobs_dir)
    second = threading.Thread(target=lambda: config.update_console_window_prefs(y=9))
    first.start()
    assert half.wait(5)
    second.start()
    second.join(0.3)  # unprotected, it finishes here, with default settings
    go_on.set()
    first.join(5)
    second.join(5)
    cfg = config.load_config()
    assert cfg.worker_count == 2
    assert cfg.console_window == {"x": 5, "y": 9, "on_top": True}


def test_migration_never_replaces_newer_settings(separate, monkeypatch):
    """A second Eumbra process may save its settings while this one is still copying the old ones."""
    copy2 = shutil.copy2
    newer = json.dumps({"worker_count": 11})

    def copy_while_other_process_saves(src, dst, **kwargs):
        if Path(src).name == "config.json":
            (separate / "eumbra" / "config.json").write_text(newer, encoding="utf-8")
        return copy2(src, dst, **kwargs)

    monkeypatch.setattr(shutil, "copy2", copy_while_other_process_saves)
    assert config.load_config().worker_count == 11
    assert (separate / "eumbra" / "config.json").read_text(encoding="utf-8") == newer


def test_interrupted_copy_loses_nothing(separate, monkeypatch):
    """Disk full, or a file locked by another program: the old settings stay in use and the copy is tried again."""
    copy2 = shutil.copy2

    def broken_copy(src, dst, **kwargs):
        if Path(src).name != "config.json":
            return copy2(src, dst, **kwargs)
        Path(dst).write_text('{"worker', encoding="utf-8")
        raise OSError("No space left on device")

    data = separate / "eumbra"
    monkeypatch.setattr(shutil, "copy2", broken_copy)
    assert_old_settings(config.load_config())
    assert not (data / "config.json").exists()
    assert [p.name for p in data.iterdir()] == ["bin"]  # no half copied file stays behind

    monkeypatch.setattr(shutil, "copy2", copy2)
    assert_old_settings(config.load_config())
    assert (data / "config.json").read_bytes() == (separate / "earlier" / "config.json").read_bytes()


def test_saving_after_a_failed_copy_keeps_the_old_settings(separate, monkeypatch):
    def broken_copy(src, dst, **kwargs):
        raise OSError("sharing violation")

    monkeypatch.setattr(shutil, "copy2", broken_copy)
    config.update_console_window_prefs(y=9)
    saved = json.loads((separate / "eumbra" / "config.json").read_text(encoding="utf-8"))
    assert saved["worker_count"] == 2
    assert saved["recent_sessions"] == ["/data/a.eumbra"]
    assert saved["console_window"] == {"x": 5, "y": 9, "on_top": True}


@pytest.mark.parametrize("content", ['{"worker_count": 2, "tool_pa', "", "[1, 2]"])
def test_unreadable_settings_are_kept_when_new_ones_are_saved(monkeypatch, tmp_path, content):
    """Earlier releases could leave a half copied file. Saving must not destroy what is left of it."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path))
    (tmp_path / "config.json").write_text(content, encoding="utf-8")
    assert config.load_config().worker_count == 0
    config.update_config(worker_count=4)
    config.update_config(worker_count=5)
    assert config.load_config().worker_count == 5
    kept = [p for p in tmp_path.iterdir() if p.name != "config.json"]
    assert [p.read_text(encoding="utf-8") for p in kept] == [content]


# --------------------------------------------------------------------------- several Eumbra processes at once

SAVED = {"worker_count": 2, "recent_sessions": ["/data/a.eumbra"]}


@pytest.fixture
def data(monkeypatch, tmp_path):
    """A data folder with settings in it, which child processes use too."""
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "config.json").write_text(json.dumps(SAVED), encoding="utf-8")
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(folder))
    return folder


def other_process(code: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", f"from backend import config\n{code}"], cwd=ROOT)


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_another_process_saving_meanwhile_does_not_take_the_temporary_file(data, monkeypatch):
    write_text = Path.write_text

    def write_then_other_process_saves(path, *args, **kwargs):
        written = write_text(path, *args, **kwargs)
        monkeypatch.setattr(Path, "write_text", write_text)
        assert other_process("config.update_config(worker_count=3)").wait(60) == 0
        return written

    monkeypatch.setattr(Path, "write_text", write_then_other_process_saves)
    config.update_config(worker_count=4)
    assert config.load_config().worker_count == 4
    assert names(data) == ["config.json"]


def test_processes_saving_together_never_publish_half_a_file(data):
    code = "for i in range(60): config.update_console_window_prefs(x=i)\nassert config.load_config().worker_count == 2"
    children = [other_process(code) for _ in range(3)]
    while any(child.poll() is None for child in children):
        cfg = config.load_config()
        assert not cfg.unreadable
        assert (cfg.worker_count, cfg.recent_sessions) == (2, ["/data/a.eumbra"])
        time.sleep(0.005)
    assert [child.returncode for child in children] == [0, 0, 0]
    assert names(data) == ["config.json"]


@pytest.mark.parametrize("content", [json.dumps(SAVED), '{"worker'])
@pytest.mark.parametrize("step", ["write", "replace"])
def test_failed_save_leaves_the_settings_as_they_were(data, monkeypatch, step, content):
    (data / "config.json").write_text(content, encoding="utf-8")
    write_text = Path.write_text

    def full_disk(path, text, **kwargs):
        write_text(path, text[:10], **kwargs)
        raise OSError("No space left on device")

    def refuse(*args):
        raise OSError("refused")

    with monkeypatch.context() as patch:
        if step == "write":
            patch.setattr(Path, "write_text", full_disk)
        else:
            patch.setattr(Path, "replace", refuse)
            patch.setattr(os, "replace", refuse)
        with pytest.raises(OSError):
            config.update_config(worker_count=9)
    assert (data / "config.json").read_text(encoding="utf-8") == content
    assert not [n for n in names(data) if n.endswith(".tmp")]


def test_temporary_files_of_a_killed_process_are_removed(data):
    abandoned = data / "config.json.1.dead.tmp"
    in_use = data / "config.json.2.live.tmp"
    for path in (abandoned, in_use):
        path.write_text("{", encoding="utf-8")
    os.utime(abandoned, (time.time() - 7200,) * 2)
    config.update_config(worker_count=5)
    assert names(data) == ["config.json", in_use.name]


@pytest.mark.parametrize("call", ["read_text", "replace"])
def test_file_in_use_for_a_moment_is_tried_again(data, monkeypatch, call):
    """Windows refuses to open a file that another process is replacing, and to replace one that is being read."""
    real, refused = getattr(Path, call), []

    def busy_twice(path, *args, **kwargs):
        if len(refused) < 2:
            refused.append(path)
            raise PermissionError("sharing violation")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, call, busy_twice)
    config.update_config(worker_count=6)
    cfg = config.load_config()
    assert (cfg.worker_count, cfg.recent_sessions) == (6, ["/data/a.eumbra"])
    assert names(data) == ["config.json"]
