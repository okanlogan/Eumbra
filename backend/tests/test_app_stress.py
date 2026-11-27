"""End-to-end application stress tests: scale, memory, cache eviction, undo/redo storms, hostile inputs
and concurrent API traffic. Measurements are printed (run with ``-s``) and, when
``EUMBRA_STRESS_REPORT=<path>`` is set, appended to that JSON-lines file.
"""

from __future__ import annotations

import gc
import hashlib
import json
import os
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core import superpose as sp
from backend.core.editor import SESSIONS
from backend.core.jobs import JOB_MANAGER, MAX_VIEWER_STRUCT_CACHE, BatchJob, PairResult, ViewerPairCache
from backend.core.plots import compute_secondary_structure_5state
from backend.core.structure_io import load_structure, pdb_text_is_lossless
from backend.engines.usalign import USALIGN_ENGINE, serialize_for_viewer
from backend.tests import structgen as sg

HOMO4 = Path(os.environ.get("EUMBRA_HOMO4MERS") or "__eumbra_homo4mers_unset__")


def _report(name: str, **metrics) -> None:
    line = {"scenario": name, **metrics}
    print(f"\n[stress] {json.dumps(line)}")
    out = os.environ.get("EUMBRA_STRESS_REPORT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    with TestClient(create_app()) as c:
        yield c


def _atoms(st: gemmi.Structure) -> int:
    return sum(len(r) for ch in st[0] for r in ch)


def _coord_hash(st: gemmi.Structure) -> str:
    h = hashlib.sha1()
    for ch in st[0]:
        h.update(ch.name.encode())
        for r in ch:
            h.update(f"{r.name}{r.seqid.num}{r.seqid.icode}".encode())
            for a in r:
                h.update(np.round(np.array([a.pos.x, a.pos.y, a.pos.z]), 3).tobytes())
    return h.hexdigest()


def _permuted_model(chains: list[sg.Chain], perm: dict[str, str], R: np.ndarray, t: np.ndarray) -> gemmi.Structure:
    """Model = native moved rigidly, with chain IDs permuted (model chain perm[x] is native chain x)."""
    moved = [sg.transform_chain(ch, R, t, perm[ch.name]) for ch in chains]
    moved.sort(key=lambda c: c.name)
    return sg.build([moved])


# --------------------------------------------------------------------------------------------- scale


@pytest.mark.parametrize("n_chains,length", [(8, 800), (12, 860)])
def test_large_oligomer_mapping_speed_and_memory(n_chains: int, length: int):
    chains, _, _ = sg.oligomer(n_chains, length, seed=100 + n_chains)
    native = sg.build([chains])
    ids = [c.name for c in chains]
    rng = np.random.default_rng(7)
    shuffled = list(rng.permutation(ids))
    perm = dict(zip(ids, shuffled))
    model = _permuted_model(chains, perm, sg.rot([1, 2, 3], 63.0), np.array([40.0, -25.0, 12.0]))
    n_atoms = _atoms(native)
    assert n_atoms >= 30_000

    gc.collect()
    tracemalloc.start()
    t0 = time.perf_counter()
    rep = sp.compute_optimal_rmsd(model, native, fit=True, objective="rmsd")
    t_map = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert rep.complex_rmsd < 1e-3
    assert set(rep.pairs) == {(perm[n], n) for n in ids}, "heuristic mapping must recover the permutation"
    assert t_map < 60.0

    gc.collect()
    tracemalloc.start()
    t1 = time.perf_counter()
    ss = compute_secondary_structure_5state(native)
    t_ss = time.perf_counter() - t1
    _, ss_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(ss) == n_chains * length
    assert t_ss < 10.0
    # Sparse H-bonds: no n x n matrices (10k residues would need >1 GB dense).
    assert ss_peak < 150e6, f"SS peak {ss_peak / 1e6:.0f} MB"
    _report(
        f"oligomer_{n_chains}mer",
        atoms=n_atoms,
        mapping_s=round(t_map, 2),
        mapping_peak_mb=round(peak / 1e6, 1),
        ss5_s=round(t_ss, 2),
        ss5_peak_mb=round(ss_peak / 1e6, 1),
        rmsd=round(rep.complex_rmsd, 6),
    )


def test_extreme_coordinates_swapped_ids_hetatm_icodes(tmp_path: Path):
    chains, _, _ = sg.oligomer(4, 120, seed=11)
    # Insertion codes and a HETATM ligand on chain A.
    a = chains[0]
    a.residues[10].icode = "A"
    a.residues[11].icode = "B"
    lig = sg.Res("ATP", 900, [("PG", np.array(a.residues[5].atoms[1][1]) + 4.0, "", 1.0)], " ", het=True)
    a.residues.append(lig)
    far = np.array([50_000.0, -50_000.0, 49_999.0])
    native = sg.build([[sg.transform_chain(c, np.eye(3), far) for c in chains]])
    perm = {"A": "B", "B": "A", "C": "D", "D": "C"}
    model = _permuted_model(chains, perm, sg.rot([0, 1, 0], 120.0), np.array([-50_000.0, 50_000.0, 0.0]))
    assert not pdb_text_is_lossless(native)

    nat_p = sg.write(native, tmp_path / "far_native.cif")
    mod_p = sg.write(model, tmp_path / "far_model.cif")
    nat = load_structure(nat_p).gemmi_structure
    mod = load_structure(mod_p).gemmi_structure
    rep = sp.compute_optimal_rmsd(mod, nat, fit=True, objective="rmsd")
    assert rep.complex_rmsd < 1e-2
    assert set(rep.pairs) == {(perm[n], n) for n in "ABCD"}
    text, fmt = serialize_for_viewer(nat)
    assert fmt == "cif" and "50000" in text.replace(" ", "")[:10_000_000]
    het = [r for ch in nat[0] for r in ch if r.het_flag == "H"]
    assert het and het[0].name == "ATP"
    _report("extreme_coords_mmcif", rmsd=round(rep.complex_rmsd, 6), fmt=fmt, hetatm=len(het))


# ------------------------------------------------------------------------------- viewer cache storm


def _register_pairs(tmp_path: Path, n_pairs: int) -> tuple[str, list[str]]:
    chains, _, _ = sg.oligomer(4, 90, seed=5)
    native = sg.build([chains])
    perm = {"A": "B", "B": "A", "C": "C", "D": "D"}
    R, t = sg.rot([0, 0, 1], 33.0), np.array([3.0, 1.0, -2.0])
    model = _permuted_model(chains, perm, R, t)
    nat_p = sg.write(native, tmp_path / "n.pdb")
    mod_p = sg.write(model, tmp_path / "m.pdb")
    rep = sp.compute_optimal_rmsd(load_structure(mod_p).gemmi_structure, load_structure(nat_p).gemmi_structure, fit=True)
    job_id = f"stress_{os.getpid()}_{threading.get_ident()}"
    results, pair_ids = [], []
    for i in range(n_pairs):
        pid = f"P{i:03d}"
        pair_ids.append(pid)
        results.append(
            PairResult(
                pair_id=pid,
                category="Stress",
                pdb_id=f"S{i:03d}",
                native_path=str(nat_p),
                model_path=str(mod_p),
                complex_tm=0.99,
                complex_rmsd=rep.complex_rmsd,
                chain_mapping="A->B;B->A;C->C;D->D",
            )
        )
    JOB_MANAGER._jobs[job_id] = BatchJob(  # noqa: SLF001
        job_id=job_id, source_label="stress", work_dir=tmp_path, total=n_pairs, completed=n_pairs, results=results
    )
    for pid in pair_ids:
        # Transforms cached, structures NOT: every first View must parse from disk and enter the LRU.
        JOB_MANAGER.set_viewer_cache(job_id, pid, ViewerPairCache(complex_tm_transform=(rep.t, rep.R)))
    return job_id, pair_ids


def test_viewer_cache_lru_eviction_storm(tmp_path: Path, client, monkeypatch):
    def _forbid(*_a, **_kw):
        raise AssertionError("USalign must not run when transforms are cached")

    monkeypatch.setattr(USALIGN_ENGINE, "superpose_structures", _forbid)
    n_pairs = 36
    job_id, pair_ids = _register_pairs(tmp_path, n_pairs)
    baseline = len(SESSIONS.list_summaries())
    lat: list[float] = []

    def view(pid: str, frame: str) -> dict:
        t0 = time.perf_counter()
        r = client.post(
            "/api/viewer/superpose",
            json={"job_id": job_id, "pair_id": pid, "mode": "complex", "frame": frame, "open_sessions": True},
        )
        lat.append(time.perf_counter() - t0)
        assert r.status_code == 200, r.text
        d = r.json()
        for key in ("native_session", "model_session"):
            client.delete(f"/api/editor/{d[key]['session_id']}")  # what the Workbench now does on replace
        return d

    gc.collect()
    tracemalloc.start()
    try:
        for pid in pair_ids:  # sequential sweep
            d = view(pid, "tm")
            assert d["complex_rmsd"] is not None and d["complex_tm"] is not None
        _, peak_seq = tracemalloc.get_traced_memory()
        seq_ms = sorted(x * 1000 for x in lat)
        with ThreadPoolExecutor(max_workers=8) as pool:  # concurrent storm, both frames
            futs = [pool.submit(view, pid, "rmsd" if i % 2 else "tm") for i, pid in enumerate(pair_ids * 2)]
            for f in as_completed(futs, timeout=300):
                f.result()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    with JOB_MANAGER._lock:  # noqa: SLF001
        live = [
            k
            for k, c in JOB_MANAGER._viewer_cache.items()  # noqa: SLF001
            if k[0] == job_id and (c.native_structure is not None or c.model_structure is not None)
        ]
        lru = [k for k in JOB_MANAGER._viewer_struct_lru if k[0] == job_id]  # noqa: SLF001
    assert len(live) <= MAX_VIEWER_STRUCT_CACHE, f"{len(live)} caches still hold structures"
    assert len(lru) == len(set(lru)) <= MAX_VIEWER_STRUCT_CACHE
    assert len(SESSIONS.list_summaries()) == baseline, "superpose storm leaked editor sessions"
    lat_ms = sorted(x * 1000 for x in lat)
    _report(
        "viewer_cache_storm",
        calls=len(lat),
        seq_p50_ms=round(seq_ms[len(seq_ms) // 2], 1),
        concurrent_p50_ms=round(lat_ms[len(lat_ms) // 2], 1),
        concurrent_p95_ms=round(lat_ms[int(len(lat_ms) * 0.95)], 1),
        cached_structs=len(live),
        peak_seq_mb=round(peak_seq / 1e6, 1),
        peak_mb=round(peak / 1e6, 1),
    )
    for pid in pair_ids:
        JOB_MANAGER._viewer_cache.pop((job_id, pid), None)  # noqa: SLF001
    JOB_MANAGER._viewer_struct_lru[:] = [k for k in JOB_MANAGER._viewer_struct_lru if k[0] != job_id]  # noqa: SLF001
    JOB_MANAGER._jobs.pop(job_id, None)  # noqa: SLF001


def test_lru_eviction_never_breaks_inflight_request(tmp_path: Path, client, monkeypatch):
    """An entry evicted by other traffic mid-request must still be served (structures reloaded)."""
    monkeypatch.setattr("backend.core.jobs.MAX_VIEWER_STRUCT_CACHE", 2)
    job_id, pair_ids = _register_pairs(tmp_path, 6)
    errors: list[str] = []

    def hammer(pid: str):
        for frame in ("tm", "rmsd", "tm"):
            r = client.post(
                "/api/viewer/superpose",
                json={"job_id": job_id, "pair_id": pid, "mode": "complex", "frame": frame, "open_sessions": False},
            )
            if r.status_code != 200 or not r.json()["model_data"]:
                errors.append(f"{pid}/{frame}: {r.status_code} {r.text[:200]}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(hammer, pair_ids * 3))
    assert not errors, errors
    JOB_MANAGER._jobs.pop(job_id, None)  # noqa: SLF001


# ------------------------------------------------------------------------------------ undo/redo storm


def test_undo_redo_storm_exact_integrity(tmp_path: Path, client):
    """32 chained mutations (match_chains, relabel, alter, delete, rename, align), then undo to the
    oldest retained state and redo back, comparing an exact coordinate/chain hash at every step."""
    from backend.core.editor import MAX_UNDO

    chains, _, _ = sg.oligomer(4, 60, seed=21)
    native = sg.build([chains])
    model = _permuted_model(chains, {"A": "C", "B": "D", "C": "A", "D": "B"}, sg.rot([1, 0, 0], 50.0), np.array([9.0, 0, 0]))
    nat_p = sg.write(native, tmp_path / "native.pdb")
    mod_p = sg.write(model, tmp_path / "model.pdb")
    nat = client.post("/api/editor/open", json={"path": str(nat_p)}).json()["session_id"]
    mod = client.post("/api/editor/open", json={"path": str(mod_p)}).json()["session_id"]

    def snapshot() -> tuple[str, list[str], int]:
        r = client.get(f"/api/editor/{mod}/download", params={"format": "cif"})
        assert r.status_code == 200
        st = gemmi.make_structure_from_block(gemmi.cif.read_string(r.text)[0])
        return _coord_hash(st), sorted(ch.name for ch in st[0]), _atoms(st)

    states = [snapshot()]
    t0 = time.perf_counter()
    n_ops = 0

    def mutate(kind: str, body: dict | None = None):
        nonlocal n_ops
        if kind == "map":
            r = client.post("/api/editor/apply-chain-mapping", json={"mobile_sid": mod, "target_sid": nat})
            assert r.status_code == 200, r.text
            if not r.json()["changed"]:
                return  # identity mapping pushes no undo step
        elif kind == "align":
            r = client.post("/api/editor/align", json={"mobile_sid": mod, "target_sid": nat})
            assert r.status_code == 200, r.text
        else:
            r = client.post(f"/api/editor/{mod}/op", json=body)
            assert r.status_code == 200, f"{body}: {r.text}"
        n_ops += 1
        states.append(snapshot())

    mutate("map")
    for i in range(9):
        mutate("op", {"op": "relabel_chains", "mapping": {"A": "B", "B": "A"}})
        mutate("op", {"op": "alter_chain", "residues": [{"chain": "C", "seq": s, "icode": ""} for s in range(5 * i + 1, 5 * i + 6)], "new": "Q"})
        mutate("align")
    mutate("op", {"op": "delete_chains", "chains": ["Q"]})
    mutate("op", {"op": "rename_chain", "old": "D", "new": "Z"})
    mutate("map")
    assert n_ops >= 30, n_ops
    # split_chains copies (never mutates the source, never adds an undo step)
    split = client.post(f"/api/editor/{mod}/split-chains")
    assert split.status_code == 200, split.text
    child_ids = [c["session_id"] for c in split.json()["objects"]]
    assert snapshot() == states[-1]

    retained = min(n_ops, MAX_UNDO)
    for k in range(1, retained + 1):
        r = client.post(f"/api/editor/{mod}/undo")
        assert r.status_code == 200, f"undo {k}: {r.text}"
        assert snapshot() == states[-1 - k], f"undo mismatch at step {k}"
    assert client.post(f"/api/editor/{mod}/undo").status_code == 400  # history exhausted cleanly
    for k in range(retained - 1, -1, -1):
        r = client.post(f"/api/editor/{mod}/redo")
        assert r.status_code == 200, f"redo: {r.text}"
        assert snapshot() == states[-1 - k], f"redo mismatch at {k}"
    assert client.post(f"/api/editor/{mod}/redo").status_code == 400
    elapsed = time.perf_counter() - t0
    _report("undo_redo_storm", ops=n_ops, undo_steps=retained, redo_steps=retained, seconds=round(elapsed, 2))
    for sid in [nat, mod, *child_ids]:
        client.delete(f"/api/editor/{sid}")


def test_sync_sessions_snapshot_storm(tmp_path: Path, client):
    """Frontend-style undo (50 snapshots restored via sync-sessions) back to 0 and forward again."""
    chains, _, _ = sg.oligomer(2, 50, seed=3)
    p = sg.write(sg.build([chains]), tmp_path / "s.pdb")
    sid = client.post("/api/editor/open", json={"path": str(p)}).json()["session_id"]
    snaps = []
    for i in range(35):
        txt = client.get(f"/api/editor/{sid}/download", params={"format": "pdb"}).text
        snaps.append(txt)
        body = {"op": "relabel_chains", "mapping": {"A": "B", "B": "A"}} if i % 2 == 0 else {"op": "remove_solvent"}
        assert client.post(f"/api/editor/{sid}/op", json=body).status_code == 200
    for txt in reversed(snaps):
        r = client.post("/api/editor/sync-sessions", json={"sessions": [{"session_id": sid, "name": "s", "data": txt, "format": "pdb"}]})
        assert r.status_code == 200, r.text
        assert client.get(f"/api/editor/{sid}/download", params={"format": "pdb"}).text == txt
    for txt in snaps:
        r = client.post("/api/editor/sync-sessions", json={"sessions": [{"session_id": sid, "name": "s", "data": txt, "format": "pdb"}]})
        assert r.status_code == 200
    # A corrupt snapshot must be rejected without touching the live store.
    bad = client.post("/api/editor/sync-sessions", json={"sessions": [{"session_id": sid, "name": "s", "data": "garbage", "format": "pdb"}]})
    assert bad.status_code == 400
    assert client.get(f"/api/editor/{sid}/download", params={"format": "pdb"}).text == snaps[-1]
    client.delete(f"/api/editor/{sid}")


# ------------------------------------------------------------------------------------ hostile inputs


def test_hostile_inputs_never_500(tmp_path: Path, client):
    chains, _, _ = sg.oligomer(2, 30, seed=9)
    good = sg.write(sg.build([chains]), tmp_path / "good.pdb").read_text()
    good_cif = sg.build([chains]).make_mmcif_document().as_string()
    no_ca = "\n".join(l for l in good.splitlines() if " CA " not in l)
    single = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 20.00           C\n"
        "ATOM      3  CA  GLY B   1       9.000   0.000   0.000  1.00 20.00           C\nEND\n"
    )
    cases = {
        "empty.pdb": b"",
        "truncated.pdb": good[: len(good) // 3].encode()[:-7],
        "truncated.cif": good_cif[: len(good_cif) // 2].encode(),
        "binary.pdb": os.urandom(4096),
        "noca.pdb": no_ca.encode(),
        "single.pdb": single.encode(),
        "../../../evil.pdb": good.encode(),
        "..\\..\\evil2.pdb": good.encode(),
    }
    codes = {}
    opened = []
    for name, data in cases.items():
        r = client.post("/api/editor/upload", files={"file": (name, data, "application/octet-stream")})
        codes[name] = r.status_code
        assert r.status_code < 500, f"{name}: {r.status_code} {r.text[:300]}"
        if r.status_code == 200:
            sess = r.json()
            opened.append(sess["session_id"])
            src = Path(sess.get("source_path") or "")
            if "evil" in name and src:
                assert "_editor_uploads" in src.parts, f"upload escaped the uploads dir: {src}"
    assert codes["empty.pdb"] >= 400 and codes["binary.pdb"] >= 400

    # Operations on the odd-but-valid structures must fail cleanly, not 500.
    for sid in opened:
        for body in (
            {"op": "relabel_chains", "mapping": {"A": "!!"}},
            {"op": "relabel_chains", "mapping": {"A": "B", "C": "B"}},
            {"op": "alter_chain", "residues": [{"chain": "A", "seq": 1, "icode": ""}], "new": "TOOLONGID"},
            {"op": "rename_chain", "old": "NOPE", "new": "X"},
            {"op": "delete_chains", "chains": ["A", "B", "C", "D"]},
        ):
            r = client.post(f"/api/editor/{sid}/op", json=body)
            assert r.status_code < 500, f"{body}: {r.status_code} {r.text[:300]}"
        for sid_b in opened:
            for path in ("/api/editor/rmsd-chains", "/api/editor/rms-cur"):
                payload = {"sid_a": sid, "sid_b": sid_b}
                r = client.post(path, json=payload)
                assert r.status_code < 500, f"{path} {r.status_code} {r.text[:300]}"
            r = client.post("/api/editor/apply-chain-mapping", json={"mobile_sid": sid, "target_sid": sid_b})
            assert r.status_code < 500, r.text[:300]

    r = client.post(
        "/api/upload",
        files=[("files", ("a.pdb", good.encode(), "text/plain")), ("files", ("b.pdb", good.encode(), "text/plain"))],
        data={"relative_paths": json.dumps(["../../../../escape.pdb", "C:/Windows/evil.pdb"])},
    )
    assert r.status_code < 500, r.text
    if r.status_code == 200:
        assert set(r.json()["files"]) == {"escape.pdb", "evil.pdb"}

    # Unknown ids / traversal paths in session + viewer endpoints.
    assert client.post("/api/editor/nope/undo").status_code == 404
    assert client.post("/api/sessions/open", json={"path": str(tmp_path / ".." / "missing.eumbra")}).status_code == 404
    bad_sess = tmp_path / "bad.eumbra"
    bad_sess.write_bytes(b"\x1f\x8b\x08garbage")
    assert client.post("/api/sessions/open", json={"path": str(bad_sess)}).status_code == 400
    r = client.post("/api/sessions/save", json={"path": str(tmp_path), "session": {"schema_version": 1, "objects": []}})
    assert r.status_code < 500, r.text
    r = client.post("/api/viewer/superpose", json={"job_id": "../../x", "pair_id": "y", "mode": "complex"})
    assert r.status_code == 404
    _report("hostile_inputs", uploads=len(cases), opened=len(opened), codes=codes)
    for sid in opened:
        client.delete(f"/api/editor/{sid}")


# ------------------------------------------------------------------------------------ concurrency mix


def test_concurrent_mixed_api_traffic(tmp_path: Path, client, monkeypatch):
    monkeypatch.setattr(USALIGN_ENGINE, "superpose_structures", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no USalign")))
    job_id, pair_ids = _register_pairs(tmp_path, 6)
    chains, _, _ = sg.oligomer(4, 80, seed=31)
    native = sg.build([chains])
    model = _permuted_model(chains, {"A": "D", "B": "C", "C": "B", "D": "A"}, sg.rot([0, 1, 1], 75.0), np.array([1.0, 2, 3]))
    nat_p = sg.write(native, tmp_path / "cn.pdb")
    mod_p = sg.write(model, tmp_path / "cm.pdb")
    nat = client.post("/api/editor/open", json={"path": str(nat_p)}).json()
    mod = client.post("/api/editor/open", json={"path": str(mod_p)}).json()
    sess_path = tmp_path / "sessions" / "storm.eumbra"
    payload = {
        "schema_version": 1,
        "active_session_id": nat["session_id"],
        "objects": [
            {"session_id": nat["session_id"], "name": "cn", "format": "pdb", "data": nat_p.read_text(), "editable": True, "visible": True}
        ],
    }
    errors: list[str] = []
    lock = threading.Lock()

    def req(i: int):
        k = i % 6
        if k == 0:
            r = client.post("/api/viewer/superpose", json={"job_id": job_id, "pair_id": pair_ids[i % 6], "mode": "complex", "frame": "rmsd"})
        elif k == 1:
            r = client.post("/api/editor/rmsd-chains", json={"sid_a": mod["session_id"], "sid_b": nat["session_id"]})
        elif k == 2:
            r = client.post("/api/sessions/save", json={"path": str(sess_path), "session": payload})
        elif k == 3:
            r = client.post("/api/sessions/open", json={"path": str(sess_path)})
            if r.status_code == 404:  # not written yet by a save
                return
            if r.status_code == 200:
                for o in r.json()["session"].get("objects", []):
                    if o.get("session_id") and o["session_id"] != nat["session_id"]:
                        client.delete(f"/api/editor/{o['session_id']}")
        elif k == 4:
            r = client.post("/api/editor/rms-cur", json={"sid_a": mod["session_id"], "sid_b": nat["session_id"]})
        else:
            r = client.get("/api/editor/sessions")
        if r.status_code >= 500 or r.status_code == 409:
            with lock:
                errors.append(f"{k}: {r.status_code} {r.text[:200]}")

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(req, i) for i in range(120)]
        for f in as_completed(futs, timeout=300):
            f.result()
    elapsed = time.perf_counter() - t0
    assert not errors, errors[:5]
    _report("concurrent_api_mix", requests=120, workers=12, seconds=round(elapsed, 2), errors=len(errors))
    for s in (nat, mod):
        client.delete(f"/api/editor/{s['session_id']}")
    JOB_MANAGER._jobs.pop(job_id, None)  # noqa: SLF001


# ------------------------------------------------------------------------------------ real Homo4Mers


@pytest.mark.skipif(not HOMO4.exists(), reason="Homo4Mers dataset not present")
@pytest.mark.parametrize("pdb", ["2F0A", "4M6R", "8WWE"])
def test_real_homo4mers_rmsd_and_ss5(pdb: str):
    nat = load_structure(HOMO4 / f"{pdb}.pdb").gemmi_structure
    mod = load_structure(HOMO4 / f"fold_{pdb.lower()}_af_model_0.cif").gemmi_structure
    t0 = time.perf_counter()
    rep = sp.compute_optimal_rmsd(mod, nat, fit=True, objective="rmsd")
    t_map = time.perf_counter() - t0
    t1 = time.perf_counter()
    ss = compute_secondary_structure_5state(mod)
    t_ss = time.perf_counter() - t1
    assert rep.complex_rmsd is not None and np.isfinite(rep.complex_rmsd)
    assert len(rep.pairs) == 4 and ss
    assert t_map < 30 and t_ss < 10
    _report(f"real_{pdb}", atoms=_atoms(mod) + _atoms(nat), rmsd=round(rep.complex_rmsd, 3), mapping_s=round(t_map, 2), ss5_s=round(t_ss, 2))


def test_download_is_single_body_and_frame_switch_flags_native(tmp_path: Path, client):
    """Regression: /download used StreamingResponse(BytesIO) (one ASGI send per line, ~0.5 s for
    1,200 atoms); viewer open_sessions responses flag the untouched native so the UI can reuse it."""
    chains, _, _ = sg.oligomer(4, 60, seed=4)
    p = sg.write(sg.build([chains]), tmp_path / "dl.pdb")
    sid = client.post("/api/editor/open", json={"path": str(p)}).json()["session_id"]
    for fmt in ("pdb", "cif"):
        r = client.get(f"/api/editor/{sid}/download", params={"format": fmt})
        assert r.status_code == 200
        assert int(r.headers["content-length"]) == len(r.content) > 10_000
    client.delete(f"/api/editor/{sid}")

    job_id, pair_ids = _register_pairs(tmp_path, 1)
    r = client.post(
        "/api/viewer/superpose",
        json={"job_id": job_id, "pair_id": pair_ids[0], "mode": "complex", "frame": "tm", "open_sessions": True},
    )
    assert r.status_code == 200 and r.json()["native_untransformed"] is True
    for key in ("native_session", "model_session"):
        client.delete(f"/api/editor/{r.json()[key]['session_id']}")
    JOB_MANAGER._jobs.pop(job_id, None)  # noqa: SLF001
