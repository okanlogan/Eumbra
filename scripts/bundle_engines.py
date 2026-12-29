"""Build the pinned USalign, Reduce and Probe and put them into bin/, from where the package takes them.

Needs a C and C++ compiler (GCC, Clang, or MinGW-w64 on Windows) and a network. Files that are already complete are kept.
"""

import os
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.config import get_bin_dir, get_bundled_bin_dir  # noqa: E402
from backend.engines import molprobity, usalign_distribution  # noqa: E402
from backend.engines.usalign import USALIGN_ENGINE  # noqa: E402

USALIGN = "USalign.exe" if sys.platform == "win32" else "USalign"


def _complete(check, path: Path) -> bool:
    try:
        return check(path) is not False
    except (RuntimeError, OSError):
        return False


def bundle(say=print) -> Path:
    built, bundled = get_bin_dir(), get_bundled_bin_dir()
    bundled.mkdir(parents=True, exist_ok=True)
    if not _complete(usalign_distribution.verify_distribution, bundled / USALIGN):
        if not _complete(usalign_distribution.verify_distribution, built / USALIGN):
            USALIGN_ENGINE.install(say)
        for name in (USALIGN, usalign_distribution.LICENSE_NAME, usalign_distribution.MANIFEST_NAME):
            if built != bundled:
                shutil.copy2(built / name, bundled / name)
    if not _complete(molprobity.verify_distribution, bundled):
        if not _complete(molprobity.verify_distribution, built):
            molprobity.build(say)
        listed = (built / molprobity.MANIFEST).read_text(encoding="ascii").splitlines()
        for name in (*(line.split("  ", 1)[1] for line in listed if not line.startswith("#")), molprobity.MANIFEST):
            if built != bundled:
                shutil.copy2(built / name, bundled / name)
    usalign_distribution.verify_distribution(bundled / USALIGN)
    if not molprobity.verify_distribution(bundled):
        raise RuntimeError(f"Reduce and Probe are missing: {bundled}")
    return bundled


if __name__ == "__main__":
    folder = bundle()
    if os.environ.get("GITHUB_PATH"):
        with open(os.environ["GITHUB_PATH"], "a", encoding="utf-8") as fh:
            fh.write(f"{get_bin_dir()}\n")
    print("Ready for packaging:", *sorted(p.name for p in folder.iterdir()), sep="\n  ")
