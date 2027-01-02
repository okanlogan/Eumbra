"""What `*_corrected` files do and do not do, measured with the real USalign binary.

A corrected export renames chain IDs (Batch Analysis) and may carry one rigid-body superposition of
the whole model (Fovea 3D). It never moves or swaps a subunit, so a quaternary mismatch survives it
and Complex TM stays the same. The fixtures are synthetic. The real pairs (6RS1 and others) are too large for the repository.
"""

from __future__ import annotations

from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import load_config
from backend.core.correction import build_correction_report
from backend.core.jobs import ChainResult, PairResult
from backend.engines.usalign import USALIGN_ENGINE
from backend.tests import structgen as sg

G_R = sg.rot([0.2, 0.9, -0.4], 121.0)
G_T = np.array([-60.0, 33.0, 80.0])
MODEL = "fold_syn4_model_0"

pytestmark = pytest.mark.skipif(
    USALIGN_ENGINE.find_executable(load_config())[0] is None, reason="USalign not available"
)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    c = TestClient(create_app())
    c.delete("/api/editor/sessions")
    yield c
    c.delete("/api/editor/sessions")


def _fixture(tmp: Path, *, n: int, seed: int, symmetric: bool, rotate_b=0.0, shift_b=(0, 0, 0), swap=None):
    """Native homo-oligomer + globally moved model; optionally misplace subunit B or swap IDs."""
    chains, _, _ = sg.oligomer(n, 70, seed=seed, symmetric=symmetric)
    native = sg.write(sg.build([chains]), tmp / "SYN4.pdb")
    out = []
    for c in chains:
        moved = c
        if c.name == "B" and (rotate_b or any(shift_b)):
            cen = np.array([a[1] for r in c.residues for a in r.atoms]).mean(axis=0)
            R = sg.rot([1, 0.3, 0.2], rotate_b)
            moved = sg.transform_chain(c, R, cen - R @ cen + np.array(shift_b, float))
        out.append(sg.transform_chain(moved, G_R, G_T, name=(swap or {}).get(c.name, c.name)))
    return native, sg.write(sg.build([out]), tmp / f"{MODEL}.pdb")


CASES = {
    # IDs swapped, arrangement correct: relabelling is the whole fix.
    "ids_swapped": (dict(n=4, seed=3, symmetric=False, swap={"A": "B", "B": "A"}), "chain_ids_swapped", False),
    # One subunit misplaced; both maps agree.
    "mismatch_same_maps": (dict(n=4, seed=3, symmetric=False, shift_b=(60, 0, 0)), "quaternary_mismatch", False),
    # One subunit misplaced and TM map A->A;B->B;C->C vs RMSD map C->A;A->B;B->C.
    "mismatch_maps_differ": (
        dict(n=3, seed=1, symmetric=True, rotate_b=90.0, shift_b=(25, 10, 0)), "quaternary_mismatch", True
    ),
}


def _batch(client, native: Path, model: Path) -> tuple[str, dict]:
    r = client.post("/api/batch", json={"source_type": "files", "paths": [str(native), str(model)], "run_async": False, "metrics": ["tm"]})
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    pair = client.get(f"/api/jobs/{job_id}").json()["results"][0]
    assert pair["status"] == "ok" and pair["complex_tm"] is not None, pair
    return job_id, pair


def _atoms(path: Path) -> np.ndarray:
    return np.array([a.pos.tolist() for ch in gemmi.read_structure(str(path))[0] for r in ch for a in r])


@pytest.mark.parametrize("case", list(CASES))
@pytest.mark.parametrize("objective", ["rmsd", "tm"])
def test_batch_corrected_export_only_renames_chains(client, tmp_path, case, objective):
    spec, status, diverge = CASES[case]
    native, model = _fixture(tmp_path, **spec)
    job_id, pair = _batch(client, native, model)
    assert (pair["topology"]["status"], pair["mappings_diverge"]) == (status, diverge)

    out = tmp_path / "out" / f"{MODEL}.pdb"
    res = client.post(
        "/api/viewer/corrected-model",
        json={"job_id": job_id, "pair_id": pair["pair_id"], "output_path": str(out), "objective": objective},
    )
    assert res.status_code == 200, res.text
    assert np.array_equal(_atoms(out), _atoms(model))  # same atoms, same order, not even superposed

    _, again = _batch(client, native, out)
    assert again["complex_tm"] == pytest.approx(pair["complex_tm"], abs=1e-3)
    assert again["complex_rmsd"] == pytest.approx(pair["complex_rmsd"], abs=1e-3)
    assert again["topology"]["status"] == ("topology_match" if case == "ids_swapped" else "quaternary_mismatch")

    info = res.json()["correction"]
    mismatch = status == "quaternary_mismatch"
    assert info["operation"] == "chain_id_relabel" and info["coordinate_frame"] == "input_model"
    assert info["subunits_moved"] is False
    assert info["quaternary_mismatch"] is mismatch and info["mappings_diverge"] is diverge
    assert info["chain_id_objective"] == objective
    assert any("Quaternary mismatch" in w for w in info["warnings"]) is mismatch
    remarks = "\n".join(gemmi.read_structure(str(out)).raw_remarks)
    assert "SUBUNITS_MOVED: NO" in remarks and "COORDINATE_FRAME: INPUT_MODEL" in remarks
    assert f"QUATERNARY_MISMATCH: {'YES' if mismatch else 'NO'}" in remarks
    assert all(len(ln) <= 80 for ln in out.read_text(encoding="utf-8").splitlines() if ln.startswith("REMARK"))


@pytest.mark.parametrize("fmt", ["pdb", "cif"])
def test_workbench_corrected_export_is_one_rigid_move_plus_labels(client, tmp_path, fmt):
    spec, _, _ = CASES["mismatch_maps_differ"]
    native, model = _fixture(tmp_path, **spec)
    job_id, pair = _batch(client, native, model)
    ref = {"job_id": job_id, "pair_id": pair["pair_id"]}
    sup = client.post("/api/viewer/superpose", json={**ref, "open_sessions": True}).json()
    assert sup["topology_status"] == "quaternary_mismatch"
    msid = sup["model_session"]["session_id"]
    client.post(
        "/api/editor/apply-chain-mapping",
        json={"mobile_sid": msid, "target_sid": sup["native_session"]["session_id"]},
    )
    out = tmp_path / "out" / f"{MODEL}.{fmt}"
    saved = client.post(f"/api/editor/{msid}/save", json={"path": str(out), "format": fmt, "corrected_pair": ref})
    assert saved.status_code == 200, saved.text
    assert any("Quaternary mismatch" in w for w in saved.json()["warnings"])

    before, after = _atoms(model), _atoms(out)
    assert np.abs(after - before).max() > 10.0  # superposed onto the native ...
    probe = slice(None, None, 25)
    d0 = np.linalg.norm(before[probe][:, None] - before[probe][None], axis=2)
    d1 = np.linalg.norm(after[probe][:, None] - after[probe][None], axis=2)
    assert np.abs(d0 - d1).max() < 0.01  # ... as one rigid body: no subunit moved relative to another
    _, again = _batch(client, native, out)
    assert again["complex_tm"] == pytest.approx(pair["complex_tm"], abs=1e-3)
    assert again["topology"]["status"] == "quaternary_mismatch"

    if fmt == "pdb":
        text = "\n".join(gemmi.read_structure(str(out)).raw_remarks)
        assert "COORDINATE_FRAME: WORKBENCH_SESSION" in text and "QUATERNARY_MISMATCH: YES" in text
    else:
        block = gemmi.cif.read(str(out)).sole_block()
        assert gemmi.cif.as_string(block.find_value("_eumbra_correction.coordinate_frame")) == "workbench_session"
        assert gemmi.cif.as_string(block.find_value("_eumbra_correction.quaternary_mismatch")) == "yes"
        assert gemmi.cif.as_string(block.find_value("_eumbra_correction.subunits_moved")) == "no"

    # Browser download path carries the same metadata; an ordinary save stays unannotated.
    dl = client.post(f"/api/editor/{msid}/export", json={"filename": "x_corrected.pdb", "format": "pdb", "corrected_pair": ref})
    assert "QUATERNARY_MISMATCH: YES" in dl.text
    plain = client.post(f"/api/editor/{msid}/export", json={"filename": "x.pdb", "format": "pdb"})
    assert "EUMBRA" not in plain.text


def test_symmetric_match_with_diverging_maps_is_not_a_quaternary_mismatch(client, tmp_path):
    # Perfect C2 dimer: A->A;B->B and B->A;A->B are equivalent, so the engines may pick different ones.
    native, model = _fixture(tmp_path, n=2, seed=2, symmetric=True)
    job_id, pair = _batch(client, native, model)
    assert pair["complex_tm"] == 1.0 and pair["mappings_diverge"] is True
    info = client.post("/api/viewer/corrected-model", json={"job_id": job_id, "pair_id": pair["pair_id"]}).json()["correction"]
    assert info["quaternary_mismatch"] is False
    assert len(info["warnings"]) == 1 and "chain maps differ" in info["warnings"][0]
    assert "Quaternary mismatch" not in info["warnings"][0]


def test_re_exporting_a_corrected_file_replaces_its_metadata(client, tmp_path):
    native, model = _fixture(tmp_path, **CASES["mismatch_same_maps"][0])
    for i in range(2):
        job_id, pair = _batch(client, native, model)
        model = tmp_path / f"r{i}" / f"{MODEL}.pdb"
        client.post("/api/viewer/corrected-model", json={"job_id": job_id, "pair_id": pair["pair_id"], "output_path": str(model)})
    text = model.read_text(encoding="utf-8")
    assert text.count("QUATERNARY_MISMATCH:") == 1


def test_workbench_save_survives_an_expired_batch_job(client, tmp_path):
    native, _ = _fixture(tmp_path, n=2, seed=1, symmetric=True)
    sid = client.post("/api/editor/open", json={"path": str(native)}).json()["session_id"]
    out = tmp_path / "gone_corrected.pdb"
    r = client.post(f"/api/editor/{sid}/save", json={"path": str(out), "corrected_pair": {"job_id": "gone", "pair_id": "x"}})
    assert r.status_code == 200, r.text
    assert "QUATERNARY_MISMATCH: UNKNOWN" in out.read_text(encoding="utf-8")


def _pair(**kw):
    chains = [ChainResult(m, n, 0.99, 0.4, None, 100, None, None, auto_paired=auto) for m, n, auto in kw.pop("chains", [])]
    return PairResult(pair_id="p", category="c", pdb_id="X", native_path="n", model_path="m", chains=chains, **kw)


def test_chain_pairs_that_usalign_did_not_align_are_named():
    # As in 6RS1: USalign aligns B and C of a tetramer, Eumbra completes the map from single-chain TM-scores.
    pair = _pair(tm_chain_mapping="A->A;B->B;C->C;D->D", chains=[("A", "A", True), ("B", "B", False), ("C", "C", False), ("D", "D", True)])
    report = build_correction_report(pair, coordinate_frame="input_model")
    assert report["tm_map_auto_paired"] == "A->A;D->D"
    assert any("A->A;D->D" in w and "single-chain" in w for w in report["warnings"])
    plain = build_correction_report(_pair(chains=[("A", "A", False)]), coordinate_frame="input_model")
    assert plain["tm_map_auto_paired"] == "none" and plain["warnings"] == []


def test_mismatch_warning_does_not_blame_the_arrangement_alone():
    # In 3O0L the status comes from chains that differ internally (9.8 A), their centroids line up.
    report = build_correction_report(_pair(topology={"status": "quaternary_mismatch"}), coordinate_frame="input_model")
    assert "chain conformation" in report["warnings"][0] and "does not repair" in report["warnings"][0]


def test_batch_corrected_pdb_renames_the_chains_of_its_annotations(client, tmp_path):
    """A swapped chain ID must not leave the biological assembly of the other subunit behind."""
    native, model = _fixture(tmp_path, n=2, seed=3, symmetric=False, swap={"A": "B", "B": "A"})
    lines = model.read_text().splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith(("CRYST1", "MODEL", "ATOM")))
    lines[first:first] = [
        "REMARK 350 BIOMOLECULE: 1", "REMARK 350 APPLY THE FOLLOWING TO CHAINS: A",
        "REMARK 350   BIOMT1   1  1.000000  0.000000  0.000000        0.00000",
        "REMARK 350   BIOMT2   1  0.000000  1.000000  0.000000        0.00000",
        "REMARK 350   BIOMT3   1  0.000000  0.000000  1.000000        0.00000",
    ]
    model.write_text("\n".join(lines) + "\n")
    job_id, pair = _batch(client, native, model)
    res = client.post("/api/viewer/corrected-model", json={"job_id": job_id, "pair_id": pair["pair_id"], "format": "pdb"})
    assert res.status_code == 200, res.text
    st = gemmi.read_pdb_string(res.json()["data"])
    assert pair["topology"]["status"] == "chain_ids_swapped"
    assert [list(g.chains) for a in st.assemblies for g in a.generators] == [["B"]]
