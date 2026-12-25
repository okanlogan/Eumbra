"""Install or verify the supported native mkdssp environment from conda-forge."""

import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.config import get_data_dir  # noqa: E402
from backend.engines.dssp import DSSP_VERSION, DsspRuntime, dssp_executable_in, dssp_version  # noqa: E402


PACKAGES = {
    ("win32", "amd64"): ("win-64", "np2py314h66c4908_5",
                         "ec20b1b6d54ad8629eb04d2701eacf46fc0ed9db09a0072de508ae498790b60f"),
    ("darwin", "arm64"): ("osx-arm64", "np2py314ha29fee4_5",
                         "0ac8873ab3bbdb79e8f69a03b179f175fc8545c6c5a4e46664d328613d67619d"),
    ("linux", "x86_64"): ("linux-64", "np2py314h8313f8a_5",
                          "4cd91c7c709bcc6ab06ecd13694617793fb84d60ee7ee2ab993e9c7cf5ff6b2e"),
}


def verify(prefix: Path, subdir: str, build: str, sha256: str) -> None:
    metadata = prefix / "conda-meta" / f"dssp-{DSSP_VERSION}-{build}.json"
    record = json.loads(metadata.read_text(encoding="utf-8"))
    if record.get("sha256") != sha256 or record.get("subdir") != subdir:
        raise ValueError("mkdssp package metadata does not match the pinned release")
    data = prefix / "share" / "libcifpp"
    extension = data / "dssp-extension.dic"
    if sys.platform == "win32" and not extension.is_file():
        # The Windows Conda recipe also installs native resources under Library/share.
        shutil.copyfile(prefix / "Library" / "share" / "libcifpp" / extension.name, extension)
    for filename in ("components.cif", "mmcif_pdbx.dic", extension.name):
        if not (data / filename).is_file():
            raise FileNotFoundError(data / filename)
    runtime = DsspRuntime(dssp_executable_in(prefix), data, ())
    if dssp_version(runtime) != DSSP_VERSION:
        raise ValueError(f"Expected mkdssp {DSSP_VERSION}")
    print(f"Verified mkdssp {DSSP_VERSION} in {prefix}")
    print(f"Executable: {runtime.executable}")
    print(f"Dictionary directory: {data}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=None)
    parser.add_argument("--manager", help="Path or command name of conda, mamba, or micromamba")
    parser.add_argument("--offline", action="store_true", help="Install from the package manager's cache")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    platform_key = (sys.platform, platform.machine().lower())
    if platform_key not in PACKAGES:
        parser.error(f"Unsupported platform: {platform_key}")
    subdir, build, sha256 = PACKAGES[platform_key]
    prefix = (args.prefix or get_data_dir() / "tools" / "dssp").expanduser().resolve()
    if not prefix.exists() and not args.verify_only:
        manager = args.manager or next(
            (path for name in ("micromamba", "mamba", "conda") if (path := shutil.which(name))),
            None,
        )
        if not manager:
            parser.error("Install a conda-compatible package manager or pass --manager.")
        command = [
            manager, "create", "--prefix", str(prefix), "--yes", "--override-channels",
            "--channel", "conda-forge", "--strict-channel-priority",
        ]
        if args.offline:
            command.append("--offline")
        command.append(f"dssp={DSSP_VERSION}={build}")
        subprocess.run(command, check=True)
    try:
        verify(prefix, subdir, build, sha256)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Could not verify mkdssp in {prefix}: {exc}\n")


if __name__ == "__main__":
    main()
