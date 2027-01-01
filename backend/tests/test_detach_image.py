"""scripts/detach_image.py: how release.yml detaches the .dmg. Most tests use a model of macOS; the last ones, a real image."""

from pathlib import Path
import plistlib
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import detach_image  # noqa: E402

BUSY = (16, 'hdiutil: couldn\'t unmount "disk31" - Resource busy\n')
DONE = (0, '"disk31" ejected.\n')
LSOF = "COMMAND   PID   USER   FD   TYPE DEVICE SIZE/OFF NODE NAME\nReportCra 812 runner  txt    REG   1,31   119344   31 {mount}/Eumbra.app/Contents/MacOS/EumbraScript\n"


def _pause_with(monkeypatch, sleep):
    """Only for detach_image: subprocess waits with the same time.sleep."""
    monkeypatch.setattr(detach_image, "time", SimpleNamespace(sleep=sleep, monotonic=time.monotonic))


class Mac:
    """Answers of hdiutil, lsof and ps. `replies`: one for each normal detach; the image is gone after DONE."""

    def __init__(self, monkeypatch, mount, replies, holders="", programs=None, leaves_after_busy=False):
        self.mount, self.replies, self.holders, self.leaves = str(mount), list(replies), holders, leaves_after_busy
        self.attached, self.commands, self.pauses = True, [], []
        monkeypatch.setattr(detach_image, "call", self.call)
        monkeypatch.setattr(detach_image, "SETTLE", 0)
        _pause_with(monkeypatch, self.pauses.append)
        monkeypatch.setattr(detach_image, "processes", lambda: programs or {})
        monkeypatch.setattr(detach_image.os.path, "ismount", lambda path: self.attached)

    def call(self, *command, seconds=60):
        self.commands.append(command)
        if command[:2] == ("hdiutil", "info"):
            other = {"image-path": "/Users/runner/other.dmg", "system-entities": [{"dev-entry": "/dev/disk7"}, {"dev-entry": "/dev/disk7s1", "mount-point": "/Volumes/Other"}]}
            ours = {"image-path": "/release/Eumbra.dmg", "system-entities": [{"dev-entry": "/dev/disk31s1", "mount-point": self.mount}, {"dev-entry": "/dev/disk31"}]}
            return 0, plistlib.dumps({"images": [other] + ([ours] if self.attached else [])}).decode()
        if command[:2] == ("hdiutil", "detach"):
            assert command[2] == "/dev/disk31"
            if "-force" in command:
                self.attached = False
                return DONE
            code, text = self.replies.pop(0)
            if code == 0 or self.leaves:
                self.attached = False
            return code, text
        if "lsof" in command:
            return (0 if self.holders else 1), self.holders.format(mount=self.mount)
        assert command[0] == "ps"
        return 0, "  PID  PPID USER   STAT ELAPSED COMMAND\n  812     1 runner S       00:02 /System/Library/CoreServices/ReportCrash agent\n    1     0 root   Ss      20:00 /sbin/launchd\n"

    def detaches(self, force=False):
        return [c for c in self.commands if c[:2] == ("hdiutil", "detach") and ("-force" in c) == force]


def test_free_image_is_detached_at_once(monkeypatch, tmp_path, capsys):
    mac = Mac(monkeypatch, tmp_path, [DONE])
    assert detach_image.detach(tmp_path) == 0
    assert (len(mac.detaches()), mac.detaches(force=True), mac.pauses) == (1, [], [])
    assert not [c for c in mac.commands if "lsof" in c]
    assert "warning" not in capsys.readouterr().out


def test_busy_image_is_tried_again_and_the_holder_is_named(monkeypatch, tmp_path, capsys):
    mac = Mac(monkeypatch, tmp_path, [BUSY, BUSY, DONE], holders=LSOF)
    assert detach_image.detach(tmp_path) == 0
    assert (len(mac.detaches()), mac.detaches(force=True), len(mac.pauses)) == (3, [], 2)
    out = capsys.readouterr().out
    assert "EumbraScript" in out and "/System/Library/CoreServices/ReportCrash agent" in out
    assert "::warning::" in out and "3 attempts" in out  # a retry stays visible in the run


def test_image_that_stays_busy_fails_and_force_only_cleans_up(monkeypatch, tmp_path, capsys):
    mac = Mac(monkeypatch, tmp_path, [BUSY] * 50, holders=LSOF)
    assert detach_image.detach(tmp_path) == 1
    assert len(mac.detaches()) == detach_image.ATTEMPTS and len(mac.pauses) == detach_image.ATTEMPTS - 1
    assert sum(mac.pauses) <= 60
    assert len(mac.detaches(force=True)) == 1 and mac.commands.index(mac.detaches(force=True)[0]) > mac.commands.index(mac.detaches()[-1])
    out = capsys.readouterr().out
    assert "::error::" in out and "ReportCra" in out and not mac.attached


@pytest.mark.parametrize("reply", [(1, "hdiutil: detach failed - No such file or directory\n"), (16, "hdiutil: detach failed - Operation not permitted\n"), (1, "hdiutil: Resource busy\n"), (None, "no end after 120 s")])
def test_other_errors_are_not_tried_again(monkeypatch, tmp_path, reply):
    mac = Mac(monkeypatch, tmp_path, [reply, DONE])
    assert detach_image.detach(tmp_path) == 1
    assert len(mac.detaches()) == 1 and mac.pauses == [] and len(mac.detaches(force=True)) == 1


def test_running_program_of_the_image_is_not_waited_for(monkeypatch, tmp_path, capsys):
    """That is a process that Eumbra or a check left behind, not a busy system."""
    program = f"{tmp_path}/Eumbra.app/Contents/MacOS/EumbraScript"
    mac = Mac(monkeypatch, tmp_path, [BUSY, DONE], programs={4711: program, 1: "/sbin/launchd"})
    assert detach_image.detach(tmp_path) == 1
    assert len(mac.detaches()) == 1 and mac.pauses == []
    out = capsys.readouterr().out
    assert "4711" in out and program in out and "::error::" in out


def test_success_needs_the_image_to_be_gone(monkeypatch, tmp_path, capsys):
    """Exit code 0 is not enough."""
    mac = Mac(monkeypatch, tmp_path, [(0, "")])
    monkeypatch.setattr(detach_image.os.path, "ismount", lambda path: True)
    assert detach_image.detach(tmp_path) == 1
    assert "still there" in capsys.readouterr().out
    mac = Mac(monkeypatch, tmp_path, [(0, "")])
    really_call = mac.call
    monkeypatch.setattr(detach_image, "call", lambda *c, **k: (setattr(mac, "attached", True), really_call(*c, **k))[1])
    monkeypatch.setattr(detach_image.os.path, "ismount", lambda path: False)
    assert detach_image.detach(tmp_path) == 1  # no longer mounted, but the disk is still attached


def test_list_of_images_may_lag_behind_a_successful_detach(monkeypatch, tmp_path):
    mac, looks = Mac(monkeypatch, tmp_path, [DONE]), []
    monkeypatch.setattr(detach_image, "SETTLE", 60)
    really_gone = detach_image.gone
    monkeypatch.setattr(detach_image, "gone", lambda *image: looks.append(1) or (len(looks) > 2 and really_gone(*image)))
    assert detach_image.detach(tmp_path) == 0
    assert len(looks) == 3 and len(mac.detaches()) == 1


def test_image_that_leaves_after_a_busy_answer_is_not_an_error(monkeypatch, tmp_path):
    """The volume is unmounted and the disk follows later (JDK-8259570); a second detach would only find nothing."""
    mac = Mac(monkeypatch, tmp_path, [(16, 'hdiutil: couldn\'t eject "disk31" - Resource busy\n')], leaves_after_busy=True)
    assert detach_image.detach(tmp_path) == 0
    assert len(mac.detaches()) == 1 and mac.detaches(force=True) == []


@pytest.mark.parametrize("info", [(0, plistlib.dumps({"images": []}).decode()), (1, "hdiutil: info failed"), (0, "not a list")])
def test_unknown_image_is_an_error(monkeypatch, tmp_path, info):
    monkeypatch.setattr(detach_image, "call", lambda *command, seconds=60: info)
    assert detach_image.detach(tmp_path) == 1


def test_warnings_around_the_list_of_images_do_not_matter(monkeypatch, tmp_path):
    mac = Mac(monkeypatch, tmp_path, [DONE])
    really_call = mac.call
    monkeypatch.setattr(detach_image, "call", lambda *c, **k: (0, f"hdiutil: a warning\n{really_call(*c, **k)[1]}\nanother one\n") if c[:2] == ("hdiutil", "info") else really_call(*c, **k))
    assert detach_image.detach(tmp_path) == 0


def test_state_that_cannot_be_read_is_not_a_success(monkeypatch, tmp_path):
    mac = Mac(monkeypatch, tmp_path, [DONE])
    really_call = mac.call
    monkeypatch.setattr(detach_image, "call", lambda *c, **k: (1, "hdiutil: info failed") if c[:2] == ("hdiutil", "info") and not mac.attached else really_call(*c, **k))
    assert detach_image.detach(tmp_path) == 1


def test_call_gives_exit_code_and_both_outputs():
    code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(16)"
    status, text = detach_image.call(sys.executable, "-c", code)
    assert status == 16 and {"out", "err"} == set(text.split())
    assert detach_image.call("eumbra-no-such-program")[0] is None
    assert detach_image.call(sys.executable, "-c", "import time; time.sleep(60)", seconds=0.5) == (None, "no end after 0.5 s")


if sys.platform == "darwin":  # not "skipif": a skipped test would have to be explained in every run on other systems

    @pytest.fixture
    def image(tmp_path):
        """A real disk image with a program, attached as release.yml does it."""
        content, dmg, mount = tmp_path / "content", tmp_path / "small.dmg", tmp_path / "mount"
        content.mkdir()
        mount.mkdir()
        (content / "note.txt").write_text("text", encoding="utf-8")
        for attempt in range(3):  # "create" has the same "Resource busy" (packaging/build.py)
            made = subprocess.run(["hdiutil", "create", "-srcfolder", content, "-volname", "Eumbra test", "-fs", "HFS+", "-format", "UDZO", "-ov", dmg], capture_output=True, text=True)
            if made.returncode == 0:
                break
            time.sleep(3 * (attempt + 1))
        assert made.returncode == 0, made.stderr
        subprocess.run(["hdiutil", "attach", dmg, "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount], check=True, capture_output=True)
        yield mount
        subprocess.run(["hdiutil", "detach", mount, "-force"], capture_output=True)

    @pytest.fixture
    def holder(image):
        code = f"import sys\nfile = open({str(image / 'note.txt')!r})\nprint('open', flush=True)\nsys.stdin.read()"
        with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            assert process.stdout.readline() == "open\n"
            yield process
            process.kill()

    def test_real_image_is_detached_when_its_file_is_closed(image, holder, monkeypatch, capsys):
        pauses = []

        def sleep(seconds):
            if not pauses:
                holder.kill()
                holder.wait(30)
            pauses.append(seconds)
            time.sleep(seconds)

        _pause_with(monkeypatch, sleep)
        assert detach_image.detach(image) == 0
        out = capsys.readouterr().out
        assert pauses and "note.txt" in out and str(holder.pid) in out
        assert not detach_image.os.path.ismount(image)

    def test_real_image_with_an_open_file_fails(image, holder, monkeypatch, capsys):
        monkeypatch.setattr(detach_image, "ATTEMPTS", 2)
        assert detach_image.detach(image) == 1
        out = capsys.readouterr().out
        assert "note.txt" in out and str(holder.pid) in out and "::error::" in out
        assert not detach_image.os.path.ismount(image)  # cleaned up
