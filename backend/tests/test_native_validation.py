"""The cross-platform validation must not pass by accident: tolerances, skip rules and the workflow's limits."""

import gzip
import json
import re
import struct
import sys
from argparse import Namespace
from pathlib import Path

import gemmi
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "scripts" / "native_validation"
sys.path.insert(0, str(FOLDER))

import binaries  # noqa: E402
import cases  # noqa: E402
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


# -- Windows findings of 28 December 2026 -----------------------------------------------------------------


ROTATION_7VH5 = ["0x1.74218819165d8p-2", "0x1.2e397ff33c574p-1", "-0x1.7107f32804f2cp-1"]


def test_case_files_do_not_depend_on_blas_or_the_platform_line_ending(tmp_path, monkeypatch):
    """Windows wrote CRLF, and np.linalg.norm rounded the last bit differently: 155 input hashes changed."""
    def forbidden(*_a, **_k):
        raise AssertionError("platform-dependent rounding")

    monkeypatch.setattr(np.linalg, "norm", forbidden)
    rows = cases._rotation(np.random.default_rng([int.from_bytes(b"7VH5", "big") % 10**6, len("rigid")]))
    assert [v.hex() for v in rows[0]] == ROTATION_7VH5
    a, b = np.random.default_rng(3), np.random.default_rng(3)
    assert cases._translation(a) == b.uniform(-60, 60, 3).tolist() and a.random() == b.random()

    st = gemmi.Structure()
    st.add_model(gemmi.Model("1"))
    st[0].add_chain(gemmi.Chain("A"))
    for k in range(1, 6):
        r = gemmi.Residue()
        r.name, r.seqid = "ALA", gemmi.SeqId(k, " ")
        a = gemmi.Atom()
        a.name, a.element, a.pos = "CA", gemmi.Element("C"), gemmi.Position(3.8 * k, 0.1, -0.2)
        r.add_atom(a)
        st[0]["A"].add_residue(r)
    st.setup_entities()
    st.assign_label_seq_id()
    paths = {p for _, native, model, _ in cases.lddt_cases("TEST", st, tmp_path) for p in (native, model)}
    assert len(paths) == 5 and all(b"\r" not in p.read_bytes() and p.read_bytes().endswith(b"\n") for p in paths)


def _pe(path, machine, clr=None):
    """The smallest file with a PE header, one section and, if asked for, a .NET header with these flags."""
    plus = machine != 0x14C
    optional = bytearray(240 if plus else 224)
    struct.pack_into("<H", optional, 0, 0x20B if plus else 0x10B)
    start = 112 if plus else 96
    struct.pack_into("<I", optional, start - 4, 16)
    if clr is not None:
        struct.pack_into("<II", optional, start + 14 * 8, 0x1000, 72)
    head = b"MZ" + bytes(58) + struct.pack("<I", 64) + b"PE\0\0" + struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, len(optional), 0)
    section = b".text\0\0\0" + struct.pack("<IIII", 0x200, 0x1000, 0x200, 0x400) + bytes(16)
    data = (head + bytes(optional) + section).ljust(0x400, b"\0") + bytes(16) + struct.pack("<I", clr or 0) + bytes(0x200 - 20)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


X64, X86, ARM = 0x8664, 0x14C, 0xAA64


def _classes(folder, files):
    for name, spec in files.items():
        _pe(folder / name, *spec)
    return binaries.classify(folder, binaries.scan(folder), "x86_64")


def test_windows_package_architecture_accepts_only_what_an_x64_process_can_use(tmp_path):
    got = _classes(tmp_path, {
        "Eumbra.exe": (X64,),
        "pythonnet/runtime/Python.Runtime.dll": (X86, 9),  # .NET code for any processor, signed
        "clr/dlls/amd64/ClrLoader.dll": (X64, 0), "clr/dlls/x86/ClrLoader.dll": (X86, 2),
        "lib/runtimes/win-x64/native/Loader.dll": (X64,), "lib/runtimes/win-x86/native/Loader.dll": (X86,), "lib/runtimes/win-arm64/native/Loader.dll": (ARM,),
    })
    assert got["wrong"] == {} and list(got["managed"]) == ["pythonnet/runtime/Python.Runtime.dll"] and len(got["native"]) == 3
    assert {k: v["used_instead"] for k, v in got["other_variants"].items()} == {
        "clr/dlls/x86/ClrLoader.dll": "clr/dlls/amd64/ClrLoader.dll",
        "lib/runtimes/win-x86/native/Loader.dll": "lib/runtimes/win-x64/native/Loader.dll",
        "lib/runtimes/win-arm64/native/Loader.dll": "lib/runtimes/win-x64/native/Loader.dll",
    }


@pytest.mark.parametrize("files,wrong", [
    ({"bin/reduce.exe": (X86,)}, "bin/reduce.exe"),  # native 32-bit program
    ({"bin/USalign.exe": (ARM,)}, "bin/USalign.exe"),
    ({"lib/only32.dll": (X86, 3)}, "lib/only32.dll"),  # .NET, but marked as 32-bit only
    ({"lib/mixed.dll": (X86, 0)}, "lib/mixed.dll"),  # .NET with 32-bit machine code
    ({"dlls/x86/Loader.dll": (X86,)}, "dlls/x86/Loader.dll"),  # no x64 library next to it
    ({"dlls/x86/Loader.dll": (X86,), "dlls/amd64/Other.dll": (X64,)}, "dlls/x86/Loader.dll"),
    ({"dlls/x86/Loader.dll": (ARM,), "dlls/amd64/Loader.dll": (X64,)}, "dlls/x86/Loader.dll"),  # folder name is not true
    ({"dlls/amd64/Loader.dll": (X86,)}, "dlls/amd64/Loader.dll"),
])
def test_windows_package_architecture_still_rejects_real_errors(tmp_path, files, wrong):
    assert list(_classes(tmp_path, {"Eumbra.exe": (X64,), **files})["wrong"]) == [wrong]


def test_resume_repeats_a_step_that_failed_or_whose_inputs_changed(tmp_path, monkeypatch):
    args, state = Namespace(out=tmp_path, only=[]), {"value": "a"}
    monkeypatch.setattr(run, "fingerprint", lambda step, _args: state["value"])
    path = tmp_path / "science.json"
    assert run.is_current("science", args) is False
    path.write_text('{"status": "failed", "fingerprint": "a"}', encoding="utf-8")
    assert run.is_current("science", args) is False
    path.write_text('{"status": "passed"}', encoding="utf-8")  # written before fingerprints existed
    assert run.is_current("science", args) is False
    path.write_text('{"status": "passed", "fingerprint": "a"}', encoding="utf-8")
    assert run.is_current("science", args) is True
    state["value"] = "b"
    assert run.is_current("science", args) is False


def test_report_does_not_accept_results_of_other_code(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "fingerprint", lambda step, _args: "now")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    for step in run.STEPS:
        (tmp_path / f"{step}.json").write_text('{"status": "passed", "fingerprint": "now"}', encoding="utf-8")
    args = Namespace(out=tmp_path, only=[])
    assert set(run.step_report(args)["steps"].values()) == {"passed"}
    (tmp_path / "science.json").write_text('{"status": "passed", "fingerprint": "before"}', encoding="utf-8")
    with pytest.raises(run.Failed, match="science"):
        run.step_report(args)


def test_fingerprint_changes_with_the_code_a_step_uses():
    args = Namespace(out=ROOT / "does-not-exist", only=[])
    if run.output("git", "-C", ROOT, "rev-parse", "HEAD")[0] != 0:
        with pytest.raises(run.Failed):  # source archive without git: never treated as up to date
            run.fingerprint("frontend", args)
        return
    assert run.fingerprint("frontend", args) == run.fingerprint("frontend", args) != run.fingerprint("data", args)
    assert run.fingerprint("data", args) != run.fingerprint("data", Namespace(out=args.out, only=["1UBQ"]))
    assert set(run.SOURCES) == set(run.STEPS)


def test_package_result_depends_on_every_script_that_checks_it(monkeypatch):
    """`--resume` must not keep a passed package after a change of the check itself."""
    text = (ROOT / "scripts" / "check_package.py").read_text(encoding="utf-8")
    own = [f"scripts/{name}.py" for name in re.findall(r"^import (\w+)", text, re.M) if (ROOT / "scripts" / f"{name}.py").is_file()]
    assert "scripts/check_scripts.py" in own
    for path in ("scripts/check_package.py", *own):
        assert path.startswith(run.SOURCES["package"]), path
    if run.output("git", "-C", ROOT, "rev-parse", "HEAD")[0] != 0:
        return
    monkeypatch.setattr(run, "NEEDS_PROGRAMS", ())
    args, changed = Namespace(out=ROOT / "does-not-exist", only=[]), []
    monkeypatch.setattr(run, "sha", lambda path: "changed" if Path(path).relative_to(ROOT).as_posix() in changed else "same")
    before = run.fingerprint("package", args)
    for path in ("scripts/check_package.py", *own):
        changed[:] = [path]
        assert run.fingerprint("package", args) != before, path


# -- release_check: the report of scripts/check_package.py ------------------------------------------------


def _release_report(**changes):
    report = {"--smoke-test": dict(problems=[], exit_code=0, result={"ok": True}), "--smoke": dict(problems=[], exit_code=0, result={"title": "Eumbra"}),
              "scripts": dict(problems=[], result={"peak_memory_mb": 51})}
    for name, value in changes.items():
        name = {"smoke_test": "--smoke-test", "smoke": "--smoke"}.get(name, name)
        if value is None:
            del report[name]
        else:
            report[name] = {**report.get(name, {}), **value} if isinstance(value, dict) else value
    return report


def _release_check(monkeypatch, tmp_path, report, exit_code=0):
    """run.release_check with `report` (text or data; None: no file) in place of the real check_package.py."""
    def call(*command, check=True, **_):
        assert "--window" in command and not check
        if report is not None:
            (tmp_path / "release_check.json").write_text(report if isinstance(report, str) else json.dumps(report), encoding="utf-8")
        return exit_code, "the output"

    monkeypatch.setattr(run, "call", call)
    return run.attempt(run.release_check, Namespace(out=tmp_path), tmp_path / "Eumbra")


def test_release_check_accepts_a_complete_report(monkeypatch, tmp_path):
    result = _release_check(monkeypatch, tmp_path, _release_report())
    assert result["ok"] is True and "error" not in result
    assert set(result["results"]) == {"--smoke-test", "--smoke", "scripts"}


@pytest.mark.parametrize("report, exit_code, word", [
    (_release_report(scripts=None), 0, "scripts"),  # the report of an older check_package.py
    (_release_report(smoke=None), 0, "--smoke"),
    (_release_report(smoke_test=None), 0, "--smoke-test"),
    (_release_report(scripts=dict(problems=["a crash of a script ended Eumbra"])), 0, "a crash of a script ended Eumbra"),
    (_release_report(scripts=dict(problems=["a crash of a script ended Eumbra"])), 1, "a crash of a script ended Eumbra"),
    (_release_report(smoke=dict(problems=["no plot"])), 0, "no plot"),
    (_release_report(smoke_test=dict(exit_code=1)), 0, "--smoke-test"),
    (_release_report(smoke=dict(exit_code=None)), 0, "--smoke"),
    (_release_report(scripts=dict(result={})), 0, "scripts"),  # nothing was measured
    (_release_report(scripts={"problems": None}), 0, "scripts"),
    (_release_report(scripts="passed"), 0, "scripts"),
    (_release_report(unknown=dict(problems=[], result={"a": 1})), 0, "unknown"),
    (_release_report(), 1, "exit code 1"),
    ({}, 0, "scripts"),
    ([], 0, "report"),
    ('{"--smoke-test": {"problems": [', 0, "report"),  # cut off
    ("", 0, "report"),
    (None, 0, "report"),
])
def test_release_check_refuses_everything_else(monkeypatch, tmp_path, report, exit_code, word):
    result = _release_check(monkeypatch, tmp_path, report, exit_code)
    assert result["ok"] is False
    assert word in result["error"]


def test_release_check_does_not_use_an_old_report(monkeypatch, tmp_path):
    (tmp_path / "release_check.json").write_text(json.dumps(_release_report()), encoding="utf-8")
    assert _release_check(monkeypatch, tmp_path, None)["ok"] is False


def test_release_check_expects_what_check_package_writes(monkeypatch, tmp_path):
    """The two files must change together: here the report comes from the real check_package.py."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_package

    monkeypatch.setattr(check_package, "start", lambda *_: (0, {"molprobity": None}, ""))
    monkeypatch.setattr(check_package, "headless_problems", lambda _: [])
    monkeypatch.setattr(check_package, "window_problems", lambda _: [])
    monkeypatch.setattr(check_package.check_scripts, "check", lambda *_: ([], {"peak_memory_mb": 51}))
    target = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["check_package.py", str(tmp_path / "Eumbra"), "--window", "--report", str(target)])
    assert check_package.main() == 0
    result = _release_check(monkeypatch, tmp_path, target.read_text(encoding="utf-8"))
    assert result["ok"] is True, result.get("error")


# -- First GitHub run: the Linux package could not open its window ----------------------------------------


def test_workflow_installs_the_libraries_of_the_qt_window_plugin():
    text = (ROOT / ".github" / "workflows" / "native-validation.yml").read_text(encoding="utf-8")
    installed = set(re.search(r"apt-get install -y (.+)", text).group(1).split())
    assert {"libxcb-cursor0", "libxcb-icccm4", "libxcb-keysyms1", "libxcb-shape0", "libxkbcommon-x11-0"} <= installed


def test_missing_window_libraries_are_named(tmp_path, monkeypatch):
    plugin, engine = tmp_path / "PyQt6/Qt6/plugins/platforms/libqxcb.so", tmp_path / "PyQt6/Qt6/lib/libQt6WebEngineCore.so.6"
    assert set(binaries.missing_window_libraries(tmp_path)) == {"PyQt6/Qt6/plugins/platforms/libqxcb.so", "PyQt6/Qt6/lib/libQt6WebEngineCore.so.6"}
    for path in (plugin, engine):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")

    def ldd(program, path, env):
        assert program == "/lib64/ld-linux-x86-64.so.2" and env["LD_TRACE_LOADED_OBJECTS"] == "1"  # not ldd, which needs Bash
        assert env["LD_LIBRARY_PATH"] == str(tmp_path)
        lost = "\tlibxcb-shape.so.0 => not found\n\tlibxcb-icccm.so.4 => not found\n" if Path(path) == plugin else ""
        return Namespace(stdout="\tlibc.so.6 => /lib/libc.so.6 (0x0)\n" + lost)

    monkeypatch.setattr(binaries, "run", ldd)
    assert binaries.missing_window_libraries(tmp_path) == {"PyQt6/Qt6/plugins/platforms/libqxcb.so": ["libxcb-icccm.so.4", "libxcb-shape.so.0"]}
    monkeypatch.setattr(binaries, "run", lambda *_, **__: Namespace(stdout=""))  # it did not start: that is no good result
    assert len(binaries.missing_window_libraries(tmp_path)) == 2
