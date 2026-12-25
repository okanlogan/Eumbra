"""mkdssp runtime handling, residue mapping and the secondary-structure endpoint."""

import os
from pathlib import Path
import subprocess
import sys

import gemmi
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.core import secondary_structure as ss
from backend.core.editor import SESSIONS
from backend.engines import dssp

NATIVE = dssp.resolve_dssp()
needs_mkdssp = pytest.mark.skipif(NATIVE.executable is None, reason="mkdssp is not installed")
FAKE = dssp.DsspRuntime(Path("mkdssp-test-double"), None, (("test", 1, 1),))


def helix(n: int = 12) -> gemmi.Structure:
    """Ideal poly-Ala alpha helix built from cylindrical backbone coordinates."""
    from math import cos, radians, sin

    st = gemmi.Structure()
    model = gemmi.Model(1)
    chain = gemmi.Chain("A")
    for i in range(n):
        residue = gemmi.Residue()
        residue.name = "ALA"
        residue.seqid = gemmi.SeqId(str(i + 1))
        for name, element, radius, phase, z in (
            ("N", "N", 1.55, -27.9, -0.87), ("CA", "C", 2.28, 0.0, 0.0),
            ("C", "C", 1.68, 26.2, 1.11), ("O", "O", 2.03, 20.0, 2.30),
        ):
            atom = gemmi.Atom()
            atom.name, atom.element, atom.occ = name, gemmi.Element(element), 1.0
            angle = radians(100 * i + phase)
            atom.pos = gemmi.Position(radius * cos(angle), radius * sin(angle), z + 1.5 * i)
            residue.add_atom(atom)
        chain.add_residue(residue)
    model.add_chain(chain)
    st.add_model(model)
    st.setup_entities()
    return st


@pytest.fixture(autouse=True)
def clean_cache():
    ss._cache.clear()
    dssp.dssp_version.cache_clear()
    yield
    ss._cache.clear()
    dssp.dssp_version.cache_clear()


def test_missing_mkdssp_is_labelled_as_an_estimate():
    result = ss.annotate_secondary_structure(helix(), dssp.DsspRuntime(None, None, ()))
    assert result.method["name"] == "eumbra_5state"
    assert (result.method["status"], result.method["reason"]) == ("fallback", "mkdssp_not_found")
    assert len(result.assignments) == 12


def test_fallback_leaves_incomplete_backbone_unassigned():
    st = helix()
    st[0]["A"][4].remove_atom("O", "\0", gemmi.Element("O"))
    result = ss.annotate_secondary_structure(st, dssp.DsspRuntime(None, None, ()))
    assert ("A", 5, "") not in result.assignments


def test_structure_without_protein_is_not_applicable():
    st = gemmi.Structure()
    st.add_model(gemmi.Model(1))
    assert ss.annotate_secondary_structure(st, FAKE).method["status"] == "not_applicable"


def test_deferred_call_never_starts_mkdssp(monkeypatch):
    monkeypatch.setattr(dssp.subprocess, "run", lambda *a, **k: pytest.fail("mkdssp was started"))
    result = ss.annotate_secondary_structure(helix(), FAKE, defer_native=True)
    assert (result.method["status"], result.assignments) == ("pending", {})


@pytest.mark.parametrize("failure, reason", [
    (ValueError("mkdssp calculation failed (exit 1)"), "exit 1"),
    (subprocess.TimeoutExpired("mkdssp", 60), "time limit"),
])
def test_failed_run_falls_back_to_a_labelled_estimate(monkeypatch, failure, reason):
    def fail(*_):
        raise failure

    monkeypatch.setattr(ss, "dssp_version", lambda _: dssp.DSSP_VERSION)
    monkeypatch.setattr(ss, "run_dssp", fail)
    result = ss.annotate_secondary_structure(helix(), FAKE)
    estimate = ss.annotate_secondary_structure(helix(), dssp.DsspRuntime(None, None, ()))
    assert (result.method["name"], result.method["status"]) == ("eumbra_5state", "fallback")
    assert reason in result.method["reason"]
    assert result.method["parameters"] == {}
    assert result.assignments == estimate.assignments
    assert "H" in result.assignments.values()
    assert not ss._cache


def test_other_mkdssp_version_is_rejected(monkeypatch):
    monkeypatch.setattr(ss, "dssp_version", lambda _: "4.4.0")
    monkeypatch.setattr(ss, "run_dssp", lambda *_: pytest.fail("unsupported version was run"))
    result = ss.annotate_secondary_structure(helix(), FAKE)
    assert (result.method["status"], result.method["version"]) == ("fallback", "4.4.0")
    assert dssp.DSSP_VERSION in result.method["reason"]


def test_failure_without_a_backbone_stays_failed(monkeypatch):
    monkeypatch.setattr(ss, "dssp_version", lambda _: "4.4.0")
    st = helix()
    for residue in st[0]["A"]:
        for index in range(len(residue) - 1, -1, -1):
            if residue[index].name != "CA":
                del residue[index]
    result = ss.annotate_secondary_structure(st, FAKE)
    assert (result.method["name"], result.method["status"], result.assignments) == ("mkdssp", "failed", {})


def test_profiles_retry_mkdssp_after_a_failure(monkeypatch):
    from backend.core import plots

    def fail(*_):
        raise subprocess.TimeoutExpired("mkdssp", 60)

    monkeypatch.setattr(dssp, "resolve_dssp", lambda: FAKE)
    monkeypatch.setattr(ss, "dssp_version", lambda _: dssp.DSSP_VERSION)
    monkeypatch.setattr(ss, "run_dssp", fail)
    plots.clear_residue_profile_cache()
    st = helix()
    assert plots.compute_residue_profiles(st, "s", "h")["ss_method"]["status"] == "fallback"
    monkeypatch.setattr(ss, "run_dssp", lambda *_: {("A", i, ""): "H" for i in range(1, 13)})
    again = plots.compute_residue_profiles(st, "s", "h")
    plots.clear_residue_profile_cache()
    assert again["ss_method"]["status"] == "assigned"


def test_installer_runs_as_a_plain_script(tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts" / "install_dssp.py"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    process = subprocess.run([sys.executable, str(script), "--help"], cwd=tmp_path, env=env,
                             capture_output=True, text=True, timeout=60)
    assert process.returncode == 0, process.stderr


def test_cache_follows_coordinates_and_returns_copies(monkeypatch):
    calls = []
    monkeypatch.setattr(ss, "dssp_version", lambda _: dssp.DSSP_VERSION)
    monkeypatch.setattr(ss, "run_dssp", lambda *_: calls.append(1) or {("A", 1, ""): "H"})
    st = helix()
    ss.annotate_secondary_structure(st, FAKE).assignments.clear()
    assert ss.annotate_secondary_structure(st, FAKE).assignments == {("A", 1, ""): "H"}
    assert len(calls) == 1
    st[0]["A"][0][0].pos.x += 0.5
    ss.annotate_secondary_structure(st, FAKE)
    assert len(calls) == 2


def test_parser_rejects_unmapped_and_unknown_codes():
    def block(code, seq=1):
        return gemmi.cif.read_string(
            "data_x\nloop_\n_dssp_struct_summary.label_asym_id\n_dssp_struct_summary.label_seq_id\n"
            f"_dssp_struct_summary.secondary_structure\nA {seq} {code}\n").sole_block()

    keys = {("A", 1): ("A", 10, "B")}
    assert dssp._parse_assignments(block("."), keys) == {("A", 10, "B"): "C"}
    assert dssp._parse_assignments(block("P"), keys) == {("A", 10, "B"): "P"}
    for bad in (block("X"), block("?"), block("H", 2)):
        with pytest.raises(ValueError):
            dssp._parse_assignments(bad, keys)


def test_altloc_selection_prefers_complete_backbone():
    st = helix(1)
    residue = st[0]["A"][0]
    for atom in residue:
        atom.altloc, atom.occ = "B", 0.3
    ca = residue["CA"][0].clone()
    ca.altloc, ca.occ = "A", 0.7
    residue.add_atom(ca)
    dssp._select_altloc(residue)
    assert sorted(a.name for a in residue) == ["C", "CA", "N", "O"]
    assert {a.altloc for a in residue} == {"\0"}
    assert residue["CA"][0].occ == pytest.approx(0.3)


@needs_mkdssp
def test_native_helix_keeps_author_numbering_and_insertion_codes():
    st = helix()
    for index, residue in enumerate(st[0]["A"]):
        residue.seqid = gemmi.SeqId(5, "ABCDEFGHIJKL"[index])
    result = ss.annotate_secondary_structure(st, NATIVE)
    assert result.method["status"] == "assigned", result.method
    assert result.method["version"] == dssp.DSSP_VERSION
    assert set(result.assignments) == {("A", 5, letter) for letter in "ABCDEFGHIJKL"}
    assert all(result.assignments[("A", 5, letter)] == "H" for letter in "CDEFGHIJ")


@needs_mkdssp
def test_native_endpoint_resolves_a_pending_session():
    sid = None
    with TestClient(app) as client:
        try:
            sent = client.post("/api/editor/upload", files={"file": ("h.pdb", helix().make_pdb_string())})
            assert sent.status_code == 200, sent.text
            summary = sent.json()
            sid = summary["session_id"]
            assert summary["ss_method"]["status"] == "pending"
            got = client.get(f"/api/analysis/{sid}/secondary-structure").json()
            assert got["ss_method"]["status"] == "assigned", got
            assert len(got["residues"]) == 12
        finally:
            if sid:
                SESSIONS.delete_session(sid)


def _five_state(st):
    from backend.core.plots import compute_secondary_structure_5state

    st.setup_entities()
    return compute_secondary_structure_5state(st)


def test_5state_reads_backbones_modelled_only_as_alternates():
    expected = _five_state(helix())
    assert "H" in expected.values()
    st = helix()
    for atom in st[0][0][5]:
        atom.altloc = "B"
    assert _five_state(st) == expected


def test_5state_header_ranges_respect_insertion_codes():
    # Residues 5, 5A, 5B, 6...: a HELIX record ending at 5A must not annotate 5B.
    st = helix()
    chain = st[0][0]
    for index, (num, icode) in enumerate([*((n, " ") for n in range(1, 6)), (5, "A"), (5, "B"), *((n, " ") for n in range(6, 11))]):
        chain[index].seqid = gemmi.SeqId(num, icode)
        # Spread the residues so only the header can assign a helix.
        for atom in chain[index]:
            atom.pos = gemmi.Position(atom.pos.x, atom.pos.y, atom.pos.z + 20.0 * index)
    record = gemmi.Helix()
    for address, residue in ((record.start, chain[2]), (record.end, chain[5])):
        address.chain_name = "A"
        address.res_id.seqid = residue.seqid
    record.pdb_helix_class = gemmi.Helix.HelixClass.RAlpha
    st.helices.append(record)
    states = _five_state(st)
    assert [key[1:] for key, code in states.items() if code == "H"] == [(3, ""), (4, ""), (5, ""), (5, "A")]
