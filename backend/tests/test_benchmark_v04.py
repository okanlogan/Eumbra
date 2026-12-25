"""Structural Benchmark v0.4: preview/run flow, metric selection, USalign-free fallback, nested
archives, cancellation, KPI summary and edge-case accuracy (from the benchmark stress test)."""

from __future__ import annotations

import math
import tarfile
import time
import zipfile
from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core.analyzer import AnalysisOptions, analyze_structure_pair
from backend.core.jobs import summarize_results
from backend.core.matcher import match_folder
from backend.config import load_config
from backend.tests import structgen as sg


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    # Force the "no USalign" path so the test is deterministic on every machine.
    from backend.engines import usalign as us

    monkeypatch.setattr(us.USALIGN_ENGINE, "find_executable", lambda cfg=None: (None, ""))
    return TestClient(create_app(), raise_server_exceptions=False)


def _pair(folder: Path, pdb_id: str, native: gemmi.Structure, model: gemmi.Structure) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    sg.write(native, folder / f"{pdb_id}.pdb")
    sg.write(model, folder / f"fold_{pdb_id}_model_0.cif")


def _perturbed(chains, sigma: float, seed: int, rename: dict[str, str] | None = None, rigid=None):
    rng = np.random.default_rng(seed)
    out = []
    for ch in chains:
        res = []
        for r in ch.residues:
            atoms = [(a, xyz + rng.normal(scale=sigma, size=3), alt, occ) for a, xyz, alt, occ in r.atoms]
            res.append(sg.Res(r.name, r.num, atoms, r.icode, r.het))
        c = sg.Chain((rename or {}).get(ch.name, ch.name), res)
        if rigid is not None:
            c = sg.transform_chain(c, *rigid)
        out.append(c)
    return out


def _dataset(root: Path) -> Path:
    chains, _, _ = sg.oligomer(4, 60, seed=11)
    native = sg.build([chains])
    R = sg.rot([1, 2, 3], 47.0)
    t = np.array([12.0, -4.0, 30.0])
    # 1 rigidly moved + slightly perturbed model (RMSD ~ sigma * sqrt(3))
    _pair(root / "Rigid", "1abc", native, sg.build([_perturbed(chains, 0.2, 1, rigid=(R, t))]))
    # 2 chain labels permuted A<->C, B<->D
    _pair(root / "Permuted", "1abd", native, sg.build([_perturbed(chains, 0.2, 1, rename={"A": "C", "C": "A", "B": "D", "D": "B"})]))
    # 3 model lacks chain D
    _pair(root / "MissingChain", "1abe", native, sg.build([_perturbed(chains[:3], 0.2, 1)]))
    # 4 identical
    _pair(root / "Identical", "1abf", native, native)
    # 5 corrupt model
    (root / "Broken").mkdir(parents=True)
    sg.write(native, root / "Broken" / "1abg.pdb")
    (root / "Broken" / "fold_1abg_model_0.cif").write_text("data_x\n_cell.length_a 1\n")
    (root / "Broken" / "README.txt").write_text("not a structure")
    return root


def test_tm_requires_unambiguous_reference_normalization():
    from backend.engines.usalign import _parse_tm_norm_ref

    native = "TM-score= 0.875 (normalized by length of Structure_2: L=50)"
    mobile = "TM-score= 0.425 (normalized by length of Structure_1: L=100)"
    assert _parse_tm_norm_ref(native + "\n" + mobile) == 0.875
    assert _parse_tm_norm_ref(mobile + "\n" + native) == 0.875
    for wrong in (mobile, "TM-score= 0.3", native.replace("Structure_2", "Structure_20"),
                  native.replace("0.875", "1.25"), native + "\n" + native.replace("0.875", "0.4")):
        with pytest.raises(RuntimeError, match="Structure_2"):
            _parse_tm_norm_ref(wrong)


def test_analyzer_without_usalign_still_reports_builtin_metrics(tmp_path: Path, monkeypatch):
    from backend.engines import usalign as us

    monkeypatch.setattr(us.USALIGN_ENGINE, "find_executable", lambda cfg=None: (None, ""))
    rep = match_folder(_dataset(tmp_path / "ds"))
    rigid = next(p for p in rep.pairs if p.category == "Rigid")
    r = analyze_structure_pair(rigid, tmp_path / "w", load_config())
    assert r.status == "ok" and r.complex_tm is None
    assert any("USalign" in w for w in r.warnings)
    assert 0.2 < r.complex_rmsd < 0.6  # ~0.2*sqrt(3) after removing the rigid motion
    assert r.complex_lddt is not None and r.complex_lddt > 0.9
    assert r.native_interface_sasa is not None
    assert len(r.chains) == 4 and all(c.tm_score is None and c.rmsd is not None for c in r.chains)
    lite = analyze_structure_pair(rigid, tmp_path / "w2", load_config(), AnalysisOptions(tm=False, lddt=False, sasa=False))
    assert lite.complex_rmsd == pytest.approx(r.complex_rmsd)
    for result in (r, lite):
        assert result.rmsd_chain_mapping
        assert not result.tm_chain_mapping and not result.chain_mapping
        assert not result.mappings_diverge
    assert lite.complex_lddt is None and lite.native_complex_sasa is None and lite.sasa_engine == "skipped"


def test_edge_cases_permuted_missing_identical(tmp_path: Path, monkeypatch):
    from backend.engines import usalign as us

    monkeypatch.setattr(us.USALIGN_ENGINE, "find_executable", lambda cfg=None: (None, ""))
    rep = match_folder(_dataset(tmp_path / "ds"))
    res = {p.category: analyze_structure_pair(p, tmp_path / p.category, load_config(), AnalysisOptions(sasa=False)) for p in rep.pairs if p.category != "Broken"}
    assert res["Permuted"].complex_rmsd == pytest.approx(res["Rigid"].complex_rmsd, abs=1e-6)
    assert set(res["Permuted"].rmsd_chain_mapping.split(";")) == {"C->A", "D->B", "A->C", "B->D"}
    assert res["MissingChain"].status == "ok" and res["MissingChain"].chain_count == 3
    assert res["Identical"].complex_rmsd < 1e-6 and res["Identical"].complex_lddt == pytest.approx(1.0)


def test_homo_oligomer_copies_map_to_their_own_positions(tmp_path: Path, monkeypatch):
    """Stress-test regression: many identical copies must keep the globally optimal mapping."""
    from backend.engines import usalign as us

    monkeypatch.setattr(us.USALIGN_ENGINE, "find_executable", lambda cfg=None: (None, ""))
    base, _, _ = sg.oligomer(2, 40, seed=5)
    chains = []
    for k in range(6):
        for ch in base:
            name = chr(ord("A") + len(chains))
            chains.append(sg.transform_chain(ch, np.eye(3), np.array([k * 55.0, 0.0, 0.0]), name))
    native = sg.build([chains])
    model = sg.build([_perturbed(chains, 0.15, 3)])
    _pair(tmp_path / "ds" / "Copies", "1aaj", native, model)
    pair = match_folder(tmp_path / "ds").pairs[0]
    r = analyze_structure_pair(pair, tmp_path / "w", load_config(), AnalysisOptions(sasa=False))
    assert r.chain_count == 12
    assert r.rmsd_chain_mapping == ";".join(f"{c}->{c}" for c in "ABCDEFGHIJKL")
    assert r.complex_rmsd < 0.4


def test_preview_then_run_reuses_dataset_and_reports_kpis(client: TestClient, tmp_path: Path):
    ds = _dataset(tmp_path / "ds")
    pv = client.post("/api/batch/preview", json={"source_type": "folder", "path": str(ds)})
    assert pv.status_code == 200, pv.text
    body = pv.json()
    assert {p["category"] for p in body["pairs"]} == {"Rigid", "Permuted", "MissingChain", "Identical", "Broken"}
    assert any("README.txt" in x for x in body["ignored"])
    run = client.post("/api/batch", json={"preview_id": body["preview_id"], "run_async": False, "metrics": ["rmsd", "lddt"]})
    assert run.status_code == 200, run.text
    job = client.get(f"/api/jobs/{run.json()['job_id']}").json()
    assert job["status"] == "completed" and job["metrics"] == ["rmsd", "lddt"]
    by = {r["category"]: r for r in job["results"]}
    assert by["Broken"]["status"] == "error"
    assert by["Rigid"]["native_complex_sasa"] is None  # SASA not requested
    s = job["summary"]
    assert (s["pairs"], s["succeeded"], s["failed"]) == (5, 4, 1)
    assert s["complex_rmsd"]["n"] == 4 and s["complex_tm"] is None
    assert s["complex_rmsd"]["min"] < 1e-6 and s["complex_lddt"]["max"] == pytest.approx(1.0)
    assert set(s["by_category"]) == {"Rigid", "Permuted", "MissingChain", "Identical", "Broken"}
    assert "elapsed_sec" in job and job["eta_sec"] is None
    # A preview id is single-use.
    again = client.post("/api/batch", json={"preview_id": body["preview_id"], "run_async": False})
    assert again.status_code == 404


def test_nested_archives_are_expanded(client: TestClient, tmp_path: Path):
    ds = _dataset(tmp_path / "ds")
    inner = tmp_path / "inner.tar.gz"
    with tarfile.open(inner, "w:gz") as tf:
        tf.add(ds / "Identical", arcname="Deep/Identical")
    corrupt = tmp_path / "bad.zip"
    corrupt.write_bytes(b"PK\x03\x04 truncated")
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as zf:
        zf.write(inner, "level1/inner.tar.gz")
        zf.write(corrupt, "level1/bad.zip")
        for f in (ds / "Rigid").iterdir():
            zf.write(f, f"level1/Rigid/{f.name}")
    pv = client.post("/api/batch/preview", json={"source_type": "archive", "path": str(outer)})
    assert pv.status_code == 200, pv.text
    pairs = pv.json()["pairs"]
    # The nested bundle becomes its own top-level category (named after the inner archive).
    assert sorted(p["category"] for p in pairs) == ["Rigid", "inner"]
    assert {p["pdb_id"].lower() for p in pairs} == {"1abc", "1abf"}
    assert any("bad.zip" in x for x in pv.json()["ignored"] + pv.json()["unpaired"])


def test_cancel_and_summary_helpers(client: TestClient, tmp_path: Path):
    ds = _dataset(tmp_path / "ds")
    r = client.post("/api/batch", json={"source_type": "folder", "path": str(ds), "run_async": True, "metrics": ["rmsd"]})
    jid = r.json()["job_id"]
    c = client.post(f"/api/jobs/{jid}/cancel")
    assert c.status_code == 200 and c.json()["cancel_requested"] is True
    t0 = time.time()
    while time.time() - t0 < 60:
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] in {"completed", "cancelled"}:
            break
        time.sleep(0.2)
    assert st["status"] in {"completed", "cancelled"}
    assert client.post("/api/jobs/nope/cancel").status_code == 404
    assert summarize_results([])["complex_rmsd"] is None
    nan_safe = summarize_results([])
    assert nan_safe["pairs"] == 0 and not math.isnan(float(nan_safe["failed"]))


def test_tools_config_has_no_external_engine_overrides(client: TestClient):
    cfg = client.get("/api/tools").json()["config"]
    assert "use_pymol_rmsd" not in cfg and "use_vmd_sasa" not in cfg
    r = client.post("/api/tools/config", json={"use_pymol_rmsd": True, "use_vmd_sasa": True})
    assert r.status_code == 200
    assert "use_pymol_rmsd" not in r.json()["config"]
