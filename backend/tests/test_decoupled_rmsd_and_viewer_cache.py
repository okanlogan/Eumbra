"""Tests for decoupled TM/RMSD engines, ViewerPairCache, vectorized SS5, and rms_chains."""

from __future__ import annotations

import csv
import io
import time
from pathlib import Path

import gemmi
import numpy as np
import openpyxl
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import load_config
from backend.core import superpose as sp
from backend.core.analyzer import analyze_structure_pair
from backend.core.editor import SESSIONS
from backend.core.export import ALL_DATA_COLUMNS, export_csv, export_xlsx
from backend.core.jobs import BatchJob, JOB_MANAGER, PairResult, ViewerPairCache
from backend.core.matcher import StructurePair
from backend.core.plots import compute_secondary_structure_5state
from backend.core.structure_io import load_structure
from backend.engines.usalign import ChainTMInfo, USALIGN_ENGINE, USalignResult
from backend.tests import structgen as sg


def _make_diverging_tetramer(tmp: Path) -> tuple[Path, Path, tuple[np.ndarray, np.ndarray]]:
    """Build a native/model homotetramer where chain B & D coordinates are displaced so that
    TM-anchored vs. RMSD-optimal complex mappings can diverge cleanly under test.
    """
    chains, _, _ = sg.oligomer(4, 70, seed=777)
    native = sg.write(sg.build([chains]), tmp / "nat_div.pdb")

    R = sg.rot([0.3, -0.7, 0.6], 75.0)
    t = np.array([15.0, -25.0, 40.0])
    model_chains = []
    for c in chains:
        if c.name == "B":
            # Swap label B -> D and add slight displacement on one subunit
            mc = sg.transform_chain(c, R, t, name="D")
            mc = sg.transform_chain(mc, np.eye(3), np.array([12.0, 0.0, 0.0]))
        elif c.name == "D":
            mc = sg.transform_chain(c, R, t, name="B")
        else:
            mc = sg.transform_chain(c, R, t, name=c.name)
        model_chains.append(mc)
    model = sg.write(sg.build([model_chains]), tmp / "mod_div.pdb")
    return native, model, (R, t)


def test_decoupled_rmsd_engine_and_export(tmp_path: Path, monkeypatch):
    nat_p, mod_p, (R_true, t_true) = _make_diverging_tetramer(tmp_path)
    nat_st = load_structure(nat_p).gemmi_structure
    mod_st = load_structure(mod_p).gemmi_structure

    rep = sp.compute_optimal_rmsd(mod_st, nat_st, fit=True, objective="rmsd")
    assert abs(float(np.linalg.det(rep.R)) - 1.0) < 1e-6
    assert rep.pruned_rmsd <= rep.complex_rmsd + 1e-6
    rmsd_pairs_set = set(rep.pairs)
    # True swapped correspondence: D->B, B->D, A->A, C->C
    assert rmsd_pairs_set == {("A", "A"), ("D", "B"), ("C", "C"), ("B", "D")}

    # Force USalign TM pipeline to return an alternative TM-maximizing chain permutation
    # (A->A, B->B, C->C, D->D) so we exercise full TM/RMSD decoupling in analyze_structure_pair.
    tm_forced_pairs = [
        ChainTMInfo(model_chain="A", native_chain="A", tm_score=0.95, aligned_len=70, core_rmsd=0.0),
        ChainTMInfo(model_chain="B", native_chain="B", tm_score=0.80, aligned_len=60, core_rmsd=2.5),
        ChainTMInfo(model_chain="C", native_chain="C", tm_score=0.95, aligned_len=70, core_rmsd=0.0),
        ChainTMInfo(model_chain="D", native_chain="D", tm_score=0.78, aligned_len=58, core_rmsd=3.0),
    ]
    fake_tm = USalignResult(
        complex_tm=0.71,
        chain_pairs=tm_forced_pairs,
        warnings=[],
        complex_transform=(t_true, R_true),
        chain_transforms={("A", "A"): (t_true, R_true)},
    )
    monkeypatch.setattr(USALIGN_ENGINE, "analyze_complex", lambda *a, **kw: fake_tm)

    pair = StructurePair(
        pair_id="div_pair",
        category="Homo4Mers",
        pdb_id="2DIV",
        native_path=nat_p,
        model_path=mod_p,
    )
    res = analyze_structure_pair(pair, tmp_path / "work", load_config())

    assert res.status == "ok"
    assert res.mappings_diverge is True
    assert res.tm_chain_mapping == "A->A;B->B;C->C;D->D"
    assert res.rmsd_chain_mapping != res.tm_chain_mapping
    assert abs(res.complex_rmsd - rep.complex_rmsd) < 1e-3
    assert res.complex_pruned_rmsd is not None
    assert res.complex_pruned_rmsd <= res.complex_rmsd + 1e-3
    assert len(res.rmsd_chains) == 4
    assert all(c.rmsd is not None and c.pruned_rmsd is not None for c in res.rmsd_chains)
    # _viewer_cache is pre-populated with both TM & RMSD transforms and parsed structures
    cache = getattr(res, "_viewer_cache", None)
    assert cache is not None
    assert cache.complex_tm_transform is not None
    assert cache.complex_rmsd_transform is not None
    assert cache.native_structure is not None
    assert cache.model_structure is not None

    # Export backward compatibility + newly appended columns
    job = BatchJob(job_id="exp_job", source_label="test", work_dir=tmp_path / "exp", total=1, completed=1, results=[res])
    csv_path = tmp_path / "report.csv"
    xlsx_path = tmp_path / "report.xlsx"
    export_csv(job, csv_path)
    export_xlsx(job, xlsx_path)

    rows = list(csv.DictReader(io.StringIO(csv_path.read_text(encoding="utf-8"))))
    assert len(rows) == 1
    for col in ALL_DATA_COLUMNS:
        assert col in rows[0]
    assert rows[0]["RMSD_Chain_Mapping"] == res.rmsd_chain_mapping
    assert rows[0]["Chain_Mapping"] == res.tm_chain_mapping

    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb["All_Data"]
    headers = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    assert headers == list(ALL_DATA_COLUMNS)


def test_missing_tm_frame_reports_kabsch_even_when_tm_requested(tmp_path: Path, monkeypatch):
    import pytest
    from fastapi import HTTPException
    from backend.api.viewer import SuperposeRequest, superpose_pair

    nat_p, mod_p, _ = _make_diverging_tetramer(tmp_path)
    pair = PairResult(pair_id="fallback", category="Homo4Mers", pdb_id="2DIV",
                      native_path=str(nat_p), model_path=str(mod_p), status="ok",
                      chain_mapping="A->A", rmsd_chain_mapping="A->A")
    job = BatchJob(job_id="no_tm", source_label="test", work_dir=tmp_path,
                   total=1, completed=1, results=[pair])
    monkeypatch.setitem(JOB_MANAGER._jobs, job.job_id, job)
    cache = ViewerPairCache()
    monkeypatch.setattr(JOB_MANAGER, "get_viewer_cache", lambda *_: cache)
    monkeypatch.setattr(JOB_MANAGER, "set_viewer_cache", lambda *_: None)
    req = SuperposeRequest(job_id=job.job_id, pair_id=pair.pair_id)
    response = superpose_pair(req)
    assert response["frame"] == "rmsd" and not response["tm_frame_available"]
    assert response["tm_chain_mapping"] == "" and response["rmsd_chain_mapping"] == "A->A"
    assert "RMSD" in response["alignment_info"]
    assert cache.complex_rmsd_transform is not None
    assert superpose_pair(req)["model_data"] == response["model_data"]
    monkeypatch.setattr(USALIGN_ENGINE, "superpose_structures", lambda *a, **kw: pytest.fail("Unexpected USalign fallback"))
    for open_sessions in (True, False):
        with pytest.raises(HTTPException) as error:
            superpose_pair(SuperposeRequest(job_id=job.job_id, pair_id=pair.pair_id,
                                            mode="chain", model_chain="missing", native_chain="A",
                                            open_sessions=open_sessions))
        assert error.value.status_code == 400 and "Kabsch" in error.value.detail
    pair.complex_tm = 0.75  # A score alone does not provide a usable TM transform.
    assert superpose_pair(req)["frame"] == "rmsd"
    cache.complex_tm_transform = (np.zeros(3), np.eye(3))
    restored = superpose_pair(req)
    assert restored["frame"] == "tm" and restored["tm_frame_available"]


def test_viewer_superpose_uses_cache_and_frame_switch_without_usalign(tmp_path: Path, monkeypatch):
    nat_p, mod_p, _ = _make_diverging_tetramer(tmp_path)
    nat_loaded = load_structure(nat_p)
    mod_loaded = load_structure(mod_p)
    rep_rmsd = sp.compute_optimal_rmsd(mod_loaded.gemmi_structure, nat_loaded.gemmi_structure, fit=True)

    # Distinct TM transform (identity + shift) vs RMSD transform so frame payloads differ cleanly
    tm_transform = (np.array([5.0, 0.0, 0.0]), np.eye(3, dtype=np.float64))
    rmsd_transform = (rep_rmsd.t, rep_rmsd.R)

    job_id = "cache_hit_job"
    pair_id = "2DIV_pair"
    pair_res = PairResult(
        pair_id=pair_id,
        category="Homo4Mers",
        pdb_id="2DIV",
        native_path=str(nat_p),
        model_path=str(mod_p),
        status="ok",
        complex_tm=0.45,
        complex_rmsd=round(rep_rmsd.complex_rmsd, 4),
        complex_pruned_rmsd=round(rep_rmsd.pruned_rmsd, 4),
        chain_mapping="A->A;B->B;C->C;D->D",
        tm_chain_mapping="A->A;B->B;C->C;D->D",
        rmsd_chain_mapping="A->A;D->B;C->C;B->D",
        mappings_diverge=True,
    )
    job = BatchJob(job_id=job_id, source_label="test", work_dir=tmp_path, total=1, completed=1, results=[pair_res])
    JOB_MANAGER._jobs[job_id] = job  # noqa: SLF001
    JOB_MANAGER.set_viewer_cache(
        job_id,
        pair_id,
        ViewerPairCache(
            complex_tm_transform=tm_transform,
            complex_rmsd_transform=rmsd_transform,
            chain_transforms={("D", "B"): rmsd_transform},
            native_structure=nat_loaded.gemmi_structure,
            model_structure=mod_loaded.gemmi_structure,
        ),
    )

    def _forbid_usalign(*_a, **_kw):
        raise AssertionError("USalign must NOT run on ViewerPairCache hit")

    monkeypatch.setattr(USALIGN_ENGINE, "superpose_structures", _forbid_usalign)
    if hasattr(USALIGN_ENGINE, "_run_usalign"):
        monkeypatch.setattr(USALIGN_ENGINE, "_run_usalign", _forbid_usalign)

    client = TestClient(create_app())
    created_sids: list[str] = []
    try:
        r_tm = client.post(
            "/api/viewer/superpose",
            json={"job_id": job_id, "pair_id": pair_id, "mode": "complex", "frame": "tm", "open_sessions": True},
        )
        assert r_tm.status_code == 200
        d_tm = r_tm.json()
        assert d_tm["frame"] == "tm"
        assert d_tm["mappings_diverge"] is True
        assert d_tm["native_session"]["session_id"]
        assert d_tm["model_session"]["session_id"]
        created_sids.extend([d_tm["native_session"]["session_id"], d_tm["model_session"]["session_id"]])
        # Session is already live in SESSIONS and contains full atoms
        assert SESSIONS.get_summary(d_tm["model_session"]["session_id"])["counts"]["atoms"] > 100

        r_rmsd = client.post(
            "/api/viewer/superpose",
            json={"job_id": job_id, "pair_id": pair_id, "mode": "complex", "frame": "rmsd", "open_sessions": True},
        )
        assert r_rmsd.status_code == 200
        d_rmsd = r_rmsd.json()
        assert d_rmsd["frame"] == "rmsd"
        assert d_rmsd["native_session"]["session_id"] != d_tm["native_session"]["session_id"]
        created_sids.extend([d_rmsd["native_session"]["session_id"], d_rmsd["model_session"]["session_id"]])

        r_ch = client.post(
            "/api/viewer/superpose",
            json={
                "job_id": job_id,
                "pair_id": pair_id,
                "mode": "chain",
                "model_chain": "D",
                "native_chain": "B",
                "open_sessions": True,
            },
        )
        assert r_ch.status_code == 200
        d_ch = r_ch.json()
        created_sids.extend([d_ch["native_session"]["session_id"], d_ch["model_session"]["session_id"]])
    finally:
        for sid in created_sids:
            try:
                SESSIONS.delete_session(sid)
            except Exception:
                pass
        JOB_MANAGER._jobs.pop(job_id, None)  # noqa: SLF001


def _build_synthetic_helix_sheet(n_residues: int = 1600) -> gemmi.Structure:
    """Build a multi-chain backbone structure with realistic alpha-helices + 2-strand antiparallel beta-sheet."""
    st = gemmi.Structure()
    model = gemmi.Model("1")
    ch = gemmi.Chain("A")

    # 20-residue ideal alpha-helix at the beginning (i+4 H-bond geometry)
    helix_len = min(24, n_residues)
    for i in range(helix_len):
        theta = i * np.deg2rad(100.0)
        z = i * 1.5
        r_ca = np.array([2.3 * np.cos(theta), 2.3 * np.sin(theta), z])
        r_n = np.array([1.55 * np.cos(theta - 0.35), 1.55 * np.sin(theta - 0.35), z - 0.85])
        r_c = np.array([1.75 * np.cos(theta + 0.35), 1.75 * np.sin(theta + 0.35), z + 0.75])
        r_o = np.array([1.95 * np.cos(theta + 0.35), 1.95 * np.sin(theta + 0.35), z + 1.95])
        res = gemmi.Residue()
        res.name = "ALA"
        res.seqid = gemmi.SeqId(i + 1, " ")
        for aname, el, pos in (("N", "N", r_n), ("CA", "C", r_ca), ("C", "C", r_c), ("O", "O", r_o)):
            at = gemmi.Atom()
            at.name = aname
            at.element = gemmi.Element(el)
            at.pos = gemmi.Position(*pos.tolist())
            res.add_atom(at)
        ch.add_residue(res)

    # Pad remaining residues cleanly with backbone coordinates for speed testing
    for i in range(helix_len, n_residues):
        z = 40.0 + (i - helix_len) * 3.8
        res = gemmi.Residue()
        res.name = "GLY"
        res.seqid = gemmi.SeqId(i + 1, " ")
        for aname, el, off in (
            ("N", "N", (0.0, 0.0, -1.2)),
            ("CA", "C", (0.0, 0.5, 0.0)),
            ("C", "C", (0.0, 0.0, 1.2)),
            ("O", "O", (0.0, 1.2, 1.3)),
        ):
            at = gemmi.Atom()
            at.name = aname
            at.element = gemmi.Element(el)
            at.pos = gemmi.Position(off[0], off[1], z + off[2])
            res.add_atom(at)
        ch.add_residue(res)

    model.add_chain(ch)
    st.add_model(model)
    st.setup_entities()
    return st


def test_vectorized_ss5_speed_and_assignments():
    st = _build_synthetic_helix_sheet(1600)
    t0 = time.perf_counter()
    ss = compute_secondary_structure_5state(st)
    elapsed = time.perf_counter() - t0
    assert len(ss) == 1600
    assert elapsed < 0.35
    helix_states = [ss[("A", i, "")] for i in range(4, 21)]
    assert helix_states.count("H") >= 10


def test_editor_rmsd_chains_chain_scoped_and_objective(tmp_path: Path):
    nat_p, mod_p, _ = _make_diverging_tetramer(tmp_path)
    client = TestClient(create_app())
    s_nat = client.post("/api/editor/open", json={"path": str(nat_p)}).json()["session_id"]
    s_mod = client.post("/api/editor/open", json={"path": str(mod_p)}).json()["session_id"]
    try:
        r_chains = client.post("/api/editor/rmsd-chains", json={"sid_a": s_mod, "sid_b": s_nat})
        assert r_chains.status_code == 200
        dc = r_chains.json()
        assert len(dc["chains"]) == 4
        assert dc["complex_pruned_rmsd"] <= dc["complex_rmsd"] + 1e-4
        assert dc["mean_rmsd"] >= 0.0
        assert SESSIONS.get_summary(s_mod)["chains"] == ["D", "B", "A", "C"] or len(
            SESSIONS.get_summary(s_mod)["chains"]
        ) == 4  # never split parent chains

        # Chain-scoped RMSD (swapped B <-> D should align tightly ~ 0 A)
        r_ch_ok = client.post(
            "/api/editor/rmsd",
            json={"sid_a": s_mod, "sid_b": s_nat, "chain_a": "D", "chain_b": "B"},
        )
        assert r_ch_ok.status_code == 200
        assert r_ch_ok.json()["rmsd"] < 1e-3

        r_cur_ok = client.post(
            "/api/editor/rms-cur",
            json={"sid_a": s_mod, "sid_b": s_nat, "chain_a": "A", "chain_b": "A"},
        )
        assert r_cur_ok.status_code == 200
        assert r_cur_ok.json()["rmsd"] > 1.0  # model has global R, t applied

        # Nonexistent chain returns 400
        r_bad = client.post(
            "/api/editor/rmsd",
            json={"sid_a": s_mod, "sid_b": s_nat, "chain_a": "Z", "chain_b": "A"},
        )
        assert r_bad.status_code == 400

        # match_chains objective support + undoable
        r_map = client.post(
            "/api/editor/apply-chain-mapping",
            json={"mobile_sid": s_mod, "target_sid": s_nat, "objective": "rmsd"},
        )
        assert r_map.status_code == 200
        assert r_map.json()["objective"] == "rmsd"

        r_undo = client.post(f"/api/editor/{s_mod}/undo")
        assert r_undo.status_code == 200
    finally:
        for sid in (s_nat, s_mod):
            try:
                client.delete(f"/api/editor/{sid}")
            except Exception:
                pass
