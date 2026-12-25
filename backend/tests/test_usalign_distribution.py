from pathlib import Path

import httpx
import pytest

from backend.engines import usalign, usalign_distribution as distribution


def test_wrong_source_hash_fails_before_compiling_or_replacing_binary(tmp_path, monkeypatch):
    binary = tmp_path / "USalign"
    binary.write_bytes(b"prior install")
    monkeypatch.setattr(usalign, "get_bin_dir", lambda: tmp_path)
    monkeypatch.setattr(usalign.shutil, "which", lambda name: "g++")

    def corrupt_response(url, **kwargs):
        assert url.endswith(distribution.REVISION)
        return httpx.Response(200, request=httpx.Request("GET", url), content=b"corrupt archive")

    monkeypatch.setattr(usalign.httpx, "get", corrupt_response)
    with pytest.raises(RuntimeError, match="archive SHA-256"):
        usalign.USALIGN_ENGINE.install()
    assert binary.read_bytes() == b"prior install"


@pytest.mark.parametrize("name", ["USalign", "USalign.exe"])
def test_distribution_checks_binary_license_and_revision(tmp_path: Path, monkeypatch, name):
    binary = tmp_path / name
    binary.write_bytes(b"compiled")
    notice = tmp_path / distribution.LICENSE_NAME
    notice.write_bytes(b"notice")
    monkeypatch.setattr(distribution, "LICENSE_SHA256", distribution.hashlib.sha256(b"notice").hexdigest())
    manifest = tmp_path / distribution.MANIFEST_NAME
    manifest.write_text(distribution.build_manifest(binary), encoding="ascii")
    distribution.verify_distribution(binary)
    binary.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="checksum"):
        distribution.verify_distribution(binary)
    binary.write_bytes(b"compiled")
    manifest.write_text("wrong revision", encoding="ascii")
    with pytest.raises(RuntimeError, match="checksum"):
        distribution.verify_distribution(binary)
    notice.unlink()
    with pytest.raises(RuntimeError, match="license"):
        distribution.verify_distribution(binary)
