"""Detach a disk image on macOS in the normal way and prove that it is gone. Used by release.yml.

    python scripts/detach_image.py /tmp/eumbra_dmg.abc123

Right after the checks, macOS itself can still have a file of the image open. Then hdiutil says "Resource busy", and only
then it is asked again, a few times. Each time the output shows who holds the image. A program of the image that still
runs is an error at once: nobody else would end it. "-force" only cleans up after a failure, which stays a failure.
"""

import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_scripts import processes, until, within  # noqa: E402

ATTEMPTS = 8  # with the pauses below: about half a minute
PAUSES = (0.5, 1, 2, 4, 8)  # the last one is repeated
SETTLE = 10  # seconds that the list of hdiutil may lag behind a detach that it has reported as done


def call(*command, seconds=60):
    """Exit code (None: it did not start or end) and output."""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=seconds)
    except subprocess.TimeoutExpired:
        return None, f"no end after {seconds} s"
    except OSError as exc:
        return None, str(exc)
    return done.returncode, done.stdout.decode("utf-8", errors="replace")


def images():
    """{file of the image: its entries}, or None if that is not known."""
    code, text = call("hdiutil", "info", "-plist")
    text = text[max(text.find("<?xml"), 0) : text.rfind("</plist>") + 8]  # without warnings of hdiutil around it
    try:
        return {i.get("image-path"): i.get("system-entities", []) for i in plistlib.loads(text.encode())["images"]} if code == 0 else None
    except Exception as exc:  # plistlib passes on errors of several classes
        print(f"hdiutil info cannot be read: {exc!r}", flush=True)
        return None


def find(mount):
    """File and device of the image that is mounted at `mount`."""
    for image, entries in (images() or {}).items():
        if any(os.path.realpath(e["mount-point"]) == os.path.realpath(mount) for e in entries if e.get("mount-point")):
            return image, min((e["dev-entry"] for e in entries), key=len)  # /dev/disk31, not /dev/disk31s1
    return None, None


def gone(mount, image):
    """Neither mounted nor attached. Not being able to tell is not enough."""
    now = images()
    return now is not None and image not in now and not os.path.ismount(mount)


def show_holders(mount):
    """Print who has files of the image open. Returns the programs of the image that still run."""
    # Without sudo, lsof shows only processes of the same user. "-n" never asks for a password.
    for command in (("sudo", "-n", "lsof"), ("lsof",)):
        code, text = call(*command, "-nP", "+f", "--", os.path.realpath(mount))
        if code is not None and "sudo:" not in text:
            break
    lines = text.splitlines()
    print(f"{' '.join(command)}, open files of the image:", *(lines[:60] or ["none"]), sep="\n  ", flush=True)
    own = {pid: program for pid, program in processes().items() if within(program, mount)}
    pids = {line.split()[1] for line in lines if len(line.split()) > 1} | {str(pid) for pid in own}
    _, table = call("ps", "-axwwo", "pid,ppid,user,stat,etime,command")
    known = ("Eumbra", "WebKit", "ReportCrash", "osanalytics", "XProtect", "syspolicyd", "/mds", "fsck", "diskimages")
    print("These processes, and others that often hold an image:", flush=True)
    for n, line in enumerate(table.splitlines()):
        if n == 0 or (line.split() or [""])[0] in pids or any(name in line for name in known):
            print(f"  {line[:300]}", flush=True)
    return own


def detach(mount):
    image, device = find(mount)
    if not device:
        print(f"::error::no attached image at {mount}", flush=True)
        return 1
    start, problem = time.monotonic(), None
    for attempt in range(1, ATTEMPTS + 1):
        code, text = call("hdiutil", "detach", device, seconds=120)
        print(f"hdiutil detach {device}, attempt {attempt}, {time.monotonic() - start:.1f} s: exit code {code}: {text.strip()}", flush=True)
        if code == 0:
            problem = None if until(lambda: gone(mount, image), SETTLE) else "hdiutil reported success, but the image is still there"
            break
        if code != 16 or "Resource busy" not in text:
            problem = f"hdiutil detach failed: {text.strip()}"
            break
        own = show_holders(mount)
        if own:
            problem = "programs of the image still run: " + ", ".join(f"{pid} {program}" for pid, program in own.items())
            break
        problem = f"still busy after {attempt} attempts"
        if attempt < ATTEMPTS:
            time.sleep(PAUSES[min(attempt, len(PAUSES)) - 1])
            if gone(mount, image):  # unmounted by the last attempt, and the disk followed a little later
                problem = None
                break
    if problem is None:
        if attempt > 1 or code != 0:
            print(f"::warning::{device} was busy and is detached now, without force: {attempt} attempts, {time.monotonic() - start:.1f} s. The log shows who held it.", flush=True)
        print(f"{device} is detached: not mounted at {mount}, and {image} is not attached.", flush=True)
        return 0
    print(f"::error::{device} was not detached: {problem}", flush=True)
    code, text = call("hdiutil", "detach", device, "-force", seconds=120)
    print(f"Only to clean up, hdiutil detach -force: exit code {code}: {text.strip()}", flush=True)
    return 1


if __name__ == "__main__":
    os.chdir("/")  # this program must not hold the image itself
    sys.exit(detach(Path(sys.argv[1])))
