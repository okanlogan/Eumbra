"""The cross-platform validation must not pass by accident: tolerances, skip rules and the workflow's limits."""

import gzip
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "scripts" / "native_validation"
sys.path.insert(0, str(FOLDER))

import binaries  # noqa: E402
import collect  # noqa: E402
import compare  # noqa: E402
import run  # noqa: E402

REFERENCE = json.loads((FOLDER / "reference.json").read_text(encoding="utf-8"))
PANEL = json.loads((FOLDER / "panel.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("key,want,got,status", [
    ("2HHB/hbonds.count", 960, 960, "identical"),
    ("2HHB/hbonds.count", 960, 961, "DIFFERENT"),
    ("2HHB/hbonds.count", 960, 960.0, "DIFFERENT"),  # a count must stay an integer
    ("mapping/2HHB/permuted/mapping.map", "A->A", "A->B", "DIFFERENT"),
    ("mapping/2HHB/permuted/mapping.optimal", True, 1, "DIFFERENT"),
    ("mapping/2HHB/permuted/mapping.rmsd", 0.872206, 0.872207, "within_tolerance"),
    ("mapping/2HHB/permuted/mapping.rmsd", 0.872206, 0.8723, "DIFFERENT"),
    ("2HHB/sasa.chain_A", 10.0, None, "DIFFERENT"),
    ("2HHB/sasa.chain_A", 10.0, float("nan"), "DIFFERENT"),
    ("2HHB/something.new", 1.0, 1.0, "DIFFERENT"),  # floats need a deliberate tolerance
])
def test_exact_and_tolerance_values(key, want, got, status):
    assert compare.judge(key, want, got)[-1] == status


def test_a_missing_value_or_an_empty_result_is_not_a_pass():
    assert [r[-1] for r in compare.compare({"a/x.count": 1}, {"b/x.count": 1})] == ["MISSING", "UNEXPECTED"]
    assert compare.summary(compare.compare({"a/x.count": 1}, {}))["ok"] is False
    assert compare.summary([])["ok"] is False


def test_only_tests_that_need_private_data_may_be_skipped():
    allowed, forbidden = run.skip_policy([("a", "sample_data/Part III.zip not present"), ("b", "Homo4Mers dataset not present"), ("c", "mkdssp is not installed"), ("d", "USalign not available")])
    assert {k: len(v) for k, v in allowed.items()} == {"Part III.zip": 1, "Homo4Mers dataset not present": 1}
    assert [name for name, _ in forbidden] == ["c", "d"]


def test_architecture_is_read_from_the_file(tmp_path):
    assert binaries.architectures(Path(sys.executable).resolve()) in {("x86_64",), ("arm64",), ("x86_64", "arm64"), ("arm64", "x86_64")}
    macho = tmp_path / "arm"
    macho.write_bytes(b"\xcf\xfa\xed\xfe" + (0x0100000C).to_bytes(4, "little") + bytes(24))
    java = tmp_path / "A.class"
    java.write_bytes(b"\xca\xfe\xba\xbe" + bytes((0, 0, 0, 52)) + bytes(40))
    assert binaries.architectures(macho) == ("arm64",) and binaries.architectures(java) == ()


def test_reference_covers_the_whole_official_panel():
    assert len(PANEL) == 21 and REFERENCE["meta"]["structures"] == list(PANEL) and REFERENCE["meta"]["partial"] is False
    assert all(e["url"] == f"https://files.rcsb.org/download/{c}.cif.gz" and re.fullmatch("[0-9a-f]{64}", e["sha256"]) for c, e in PANEL.items())
    cases = {kind: {k.rpartition("/")[0] for k in REFERENCE["values"] if k.startswith(kind + "/")} for kind in ("lddt", "mapping", "usalign")}
    assert len(cases["lddt"]) == 94 and len(cases["mapping"]) == 61 and cases["usalign"]
    for code, entry in PANEL.items():
        analysed = {k.split("/")[1].split(".")[0] for k in REFERENCE["values"] if k.startswith(code + "/")}
        assert {"integrity", "rama", "dssp", "hbonds", "saltbridges", "clashes", "sasa", "rsa", "contacts", "mass"} <= analysed
        assert ("clashscore" in analysed) is not (f"{code}/clashscore" in REFERENCE["meta"]["not_run"])
    assert all(compare.rule(k) for k, v in REFERENCE["values"].items() if isinstance(v, float))


def test_workflow_uses_standard_runners_and_cannot_publish():
    text = (ROOT / ".github" / "workflows" / "native-validation.yml").read_text(encoding="utf-8")
    assert re.findall(r"runner: ([\w.-]+)", text) == ["windows-latest", "ubuntu-24.04", "macos-15"]
    assert re.search(r"^permissions:\n  contents: read\n", text, re.M) and "write" not in text.split("jobs:")[1]
    assert "secrets." not in text and "gh-release" not in text and "continue-on-error" not in text
    assert 'branches: ["ci/**"]' in text and "tags:" not in text
    for step in run.STEPS:
        assert f"run.py {step}\n" in text


def _platform(folder, target, change=None):
    path = folder / f"native-{target}"
    path.mkdir(parents=True)
    for step in run.STEPS:
        (path / f"{step}.json").write_text('{"status": "passed", "seconds": 1, "details": {}}', encoding="utf-8")
    values = {**REFERENCE["values"], **(change or {})}
    (path / "science_values.json").write_text(json.dumps(dict(meta={}, values=values)), encoding="utf-8")
    with gzip.open(path / "science_details.json.gz", "wt", encoding="utf-8") as fh:
        json.dump({"2HHB/hbonds": [[["a", "b"], 2.9 if not change else 2.95]]}, fh)


def test_platform_comparison_needs_all_three_platforms_and_equal_results(tmp_path):
    source = tmp_path / "in"
    _platform(source, "linux-x64")
    _platform(source, "win-x64")
    assert collect.collect(source, tmp_path / "two") is False
    matrix = json.loads((tmp_path / "two" / "platform_matrix.json").read_text(encoding="utf-8"))
    assert set(s["status"] for s in matrix["platforms"]["macos-arm64"]["steps"].values()) == {"not_run"}
    _platform(source, "macos-arm64")
    assert collect.collect(source, tmp_path / "three") is True
    other = tmp_path / "in2"
    for target in ("linux-x64", "win-x64"):
        _platform(other, target)
    _platform(other, "macos-arm64", {"2HHB/hbonds.count": 961})
    assert collect.collect(other, tmp_path / "changed") is False
    text = (tmp_path / "changed" / "SUMMARY.md").read_text(encoding="utf-8")
    assert "2HHB/hbonds.count: 961 / 960" in text and "win-x64 against macos-arm64" in text
