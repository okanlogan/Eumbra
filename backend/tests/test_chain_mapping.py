"""Chain mapping of multimers: sequence rules, the search for the lowest RMSD, and what is reported about it (P1.7)."""

from __future__ import annotations

import itertools
import string
from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.core import chain_mapping as cm
from backend.core.correction import build_correction_report
from backend.core.superpose import compute_optimal_rmsd, kabsch
from backend.engines.lddt import compute_ca_lddt
from backend.engines.usalign import USALIGN_ENGINE, complete_chain_map

AA = {"A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE", "L": "LEU", "K": "LYS",
      "M": "MET", "F": "PHE", "P": "PRO", "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL", "C": "CYS"}
Chain = tuple[str, np.ndarray]


def _rot(axis, deg: float) -> np.ndarray:
    x, y, z = np.asarray(axis, float) / np.linalg.norm(axis)
    K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    a = np.radians(deg)
    return np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K


def _fold(seed: int, length: int = 60) -> Chain:
    """Random sequence and a compact C-alpha walk with 3.8 A steps."""
    rng = np.random.default_rng(seed)
    pts = [np.zeros(3)]
    while len(pts) < length:
        step = rng.normal(size=3) - 0.15 * pts[-1]
        new = pts[-1] + 3.8 * step / np.linalg.norm(step)
        if min(np.linalg.norm(new - p) for p in pts) > 3.0:
            pts.append(new)
    return "".join(rng.choice(list(AA), length)), np.array(pts)


def _ring(chain: Chain, n: int, radius: float = 30.0, dihedral: bool = False) -> list[Chain]:
    seq, xyz = chain
    base = xyz + [radius, 0, 14.0 if dihedral else 0.0]
    turns = [_rot([0, 0, 1], 360 * k / n) for k in range(n)]
    out = [(seq, base @ R.T) for R in turns]
    return out + [(seq, base @ _rot([1, 0, 0], 180).T @ R.T) for R in turns] if dihedral else out


def _st(chains: dict[str, Chain], *, skip: dict[str, set[int]] | None = None) -> gemmi.Structure:
    st = gemmi.Structure()
    model = gemmi.Model("1")
    for name, (seq, xyz) in chains.items():
        ch = gemmi.Chain(name)
        for k, (aa, pos) in enumerate(zip(seq, xyz)):
            if k in (skip or {}).get(name, ()):
                continue
            r = gemmi.Residue()
            r.name, r.seqid = AA[aa], gemmi.SeqId(k + 1, " ")
            a = gemmi.Atom()
            a.name, a.element, a.pos, a.occ = "CA", gemmi.Element("C"), gemmi.Position(*pos), 1.0
            r.add_atom(a)
            ch.add_residue(r)
        model.add_chain(ch)
    st.add_model(model)
    st.setup_entities()
    return st


def _named(chains: list[Chain], names: str = string.ascii_uppercase) -> dict[str, Chain]:
    return dict(zip(names, chains))


def _moved(chains: dict[str, Chain], *, noise: float = 0.0, seed: int = 0) -> dict[str, Chain]:
    rng = np.random.default_rng(seed)
    R, t = _rot(rng.normal(size=3), 77), rng.uniform(-40, 40, 3)
    return {k: (s, x @ R.T + t + rng.normal(size=x.shape) * noise) for k, (s, x) in chains.items()}


def _exhaustive(model: dict[str, Chain], native: dict[str, Chain]) -> float:
    """Lowest RMSD over all assignments between chains of equal sequence, without any code of the search."""
    m, n = list(model), list(native)
    if len(m) > len(n):
        return _exhaustive(native, model)
    best = np.inf
    for perm in itertools.permutations(n, len(m)):
        if any(model[a][0] != native[b][0] for a, b in zip(m, perm)):
            continue
        # The structures are read with three decimals.
        P, Q = (np.round(np.vstack(x), 3) for x in ([model[a][1] for a in m], [native[b][1] for b in perm]))
        R, t = kabsch(P, Q)
        best = min(best, float(np.sqrt(np.mean(np.sum((P @ R.T + t - Q) ** 2, axis=1)))))
    return best


HEMOGLOBIN = [_ring(_fold(1), 2)[0], _ring(_fold(2), 2, 34)[0], _ring(_fold(1), 2)[1], _ring(_fold(2), 2, 34)[1]]
ASSEMBLIES = {
    "homodimer C2": _ring(_fold(1), 2),
    "homotrimer C3": _ring(_fold(1), 3),
    "homotetramer C4": _ring(_fold(1), 4),
    "homotetramer D2": _ring(_fold(1), 2, dihedral=True),
    "hexamer D3": _ring(_fold(1), 3, dihedral=True),
    "heptamer C7": _ring(_fold(1), 7, 45),
    "heterodimer": [_fold(1), (_fold(2)[0], _fold(2)[1] + [30, 0, 0])],
    "A2B2": HEMOGLOBIN,
    "A3B1": [*_ring(_fold(1), 3), (_fold(2)[0], _fold(2)[1] + [0, 0, 40])],
}


# -- Search ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(ASSEMBLIES))
def test_renamed_complex_is_recovered_exactly(name):
    native = _named(ASSEMBLIES[name])
    names = list(native)
    order = np.random.default_rng(3).permutation(names)
    model = _moved({str(order[i]): native[n] for i, n in enumerate(names)})
    rep = compute_optimal_rmsd(_st(model), _st(native))
    assert rep.complex_rmsd < 1e-3 and rep.mapping["optimal"] and len(rep.pairs) == len(names)
    assert compute_ca_lddt(_st(model), _st(native), rep.pairs).complex_lddt == pytest.approx(1.0)
    for m, n in rep.pairs:
        assert model[m][0] == native[n][0]


@pytest.mark.parametrize("name", list(ASSEMBLIES))
@pytest.mark.parametrize("damage", ["noise", "moved subunit", "missing chain", "extra chain"])
def test_search_equals_exhaustive_enumeration(name, damage):
    native = _named(ASSEMBLIES[name])
    model = _moved(native, noise=1.0, seed=5)
    if damage == "moved subunit":
        s, x = model["B"]
        model["B"] = (s, (x - x.mean(0)) @ _rot([1, 2, 3], 130).T + x.mean(0) + [18, 9, -12])
    elif damage == "missing chain":
        del model["A"]
    elif damage == "extra chain":
        del native["A"]
    rep = compute_optimal_rmsd(_st(model), _st(native))
    assert rep.mapping["optimal"]
    assert rep.complex_rmsd == pytest.approx(_exhaustive(model, native), abs=2e-5)
    assert len(rep.pairs) == min(len(model), len(native))
    assert len({m for m, _ in rep.pairs}) == len({n for _, n in rep.pairs}) == len(rep.pairs)


def test_misplaced_subunit_is_not_hidden_by_the_map():
    native = _named(ASSEMBLIES["homotrimer C3"])
    model = _moved(native)
    model["B"] = (model["B"][0], model["B"][1] + [40, 0, 0])
    rep = compute_optimal_rmsd(_st(model), _st(native))
    assert rep.complex_rmsd > 8.0
    assert max(c.rmsd for c in rep.per_chain) < 1e-3  # every chain alone is perfect


def test_symmetry_equivalent_maps_are_reported_and_ties_are_deterministic():
    native = _named(ASSEMBLIES["heptamer C7"])
    rep = compute_optimal_rmsd(_st(native), _st(native))
    assert all(m == n for m, n in rep.pairs)
    assert rep.mapping["equivalent_count"] == 6
    assert all(e["rmsd"] < 0.01 for e in rep.mapping["equivalent"])
    # The order of the chains in the file does not matter.
    turned = dict(reversed(list(native.items())))
    assert set(compute_optimal_rmsd(_st(turned), _st(native)).pairs) == set(rep.pairs)


def test_large_and_wrong_assembly_stops_and_is_labelled_heuristic(monkeypatch):
    ring = _ring(_fold(1), 6, 45, dihedral=True)
    rng = np.random.default_rng(0)
    wrong = [(s, (x - x.mean(0)) @ _rot(rng.normal(size=3), rng.uniform(0, 180)).T + rng.normal(size=3) * 40) for s, x in ring]
    monkeypatch.setattr(cm.search, "__kwdefaults__", {**cm.search.__kwdefaults__, "max_evaluations": 500})
    rep = compute_optimal_rmsd(_st(_named(wrong)), _st(_named(ring)))
    assert rep.mapping["method"] == "heuristic" and not rep.mapping["optimal"] and len(rep.pairs) == 12
    assert rep.mapping["evaluated"] < 600
    # A correct model of the same size is still solved exactly within the same limit.
    exact = compute_optimal_rmsd(_st(_moved(_named(ring), noise=0.5)), _st(_named(ring)))
    assert exact.mapping["method"] == "branch_and_bound" or exact.complex_rmsd < 1.0


# -- Sequence rules ------------------------------------------------------------------------------------------


def _mutated(chain: Chain, positions: list[int]) -> Chain:
    seq = list(chain[0])
    for p in positions:
        seq[p] = "W" if seq[p] != "W" else "G"
    return "".join(seq), chain[1]


def test_paralogues_never_replace_each_other():
    # B is 50 % identical to A, like alpha and beta globin. Swapping A and B in space gives a perfect fit of the wrong chains.
    a = _fold(1)
    b = (_mutated(a, list(range(0, 60, 2)))[0], a[1])
    ring = [c for pair in zip(_ring(a, 2), [(b[0], x) for _, x in _ring(a, 4)[1::2]]) for c in pair]
    native = _named(ring)
    wrong = _moved({k: (ring[(i + 1) % 4][0], native[k][1]) for i, k in enumerate(native)})  # sequences moved by one place
    rep = compute_optimal_rmsd(_st(wrong), _st(native))
    assert all(wrong[m][0] == native[n][0] for m, n in rep.pairs)
    assert len(rep.mapping["chain_groups"]) == 2


def test_near_identical_chains_follow_the_substitution_before_geometry():
    a = _fold(1)
    native = _named([_ring(a, 2)[0], _mutated(_ring(a, 2)[1], [30])])
    model = _moved({"A": native["B"], "B": native["A"]}, noise=0.3)
    rep = compute_optimal_rmsd(_st(model), _st(native))
    assert set(rep.pairs) == {("A", "B"), ("B", "A")} and rep.mapping["substituted_pairs"] == ""
    # A model with two unmutated chains still maps both; the substitution is reported.
    both = compute_optimal_rmsd(_st(_moved(_named(_ring(a, 2)))), _st(native))
    assert len(both.pairs) == 2 and both.mapping["substituted_pairs"].endswith("->B")


def test_unrelated_chains_stay_unmapped_and_are_named():
    native = _named([_fold(1), (_fold(2)[0], _fold(2)[1] + [40, 0, 0])])
    model = _named([_fold(1), (_fold(9)[0], _fold(2)[1] + [40, 0, 0])])
    rep = compute_optimal_rmsd(_st(model), _st(native))
    assert rep.pairs == [("A", "A")]
    assert rep.mapping["unmapped_model_chains"] == ["B"] and rep.mapping["unmapped_native_chains"] == ["B"]


def test_unequal_lengths_and_gaps_keep_the_register():
    s, x = _fold(1)
    native = _named([(s, x), (s, x @ _rot([0, 1, 0], 70).T + [35, 0, 0]), (s, x @ _rot([1, 1, 0], 160).T + [0, 50, 10])])  # no symmetry
    model = {"X": native["B"], "Y": native["C"], "Z": native["A"]}
    skip = {"X": set(range(20, 28)), "Y": set(range(0, 15)), "Z": set(range(50, 60))}
    rep = compute_optimal_rmsd(_st(_moved(model), skip=skip), _st(native, skip={"C": {40, 41}}))
    assert set(rep.pairs) == {("X", "B"), ("Y", "C"), ("Z", "A")}
    assert rep.complex_rmsd < 1.0 and rep.mapping["substituted_pairs"] == ""


def test_insertion_codes_altlocs_and_further_models_do_not_disturb_the_map():
    native = _named(ASSEMBLIES["heterodimer"])
    st = _st({"B": native["A"], "A": native["B"]})
    for r in list(st[0]["A"])[10:13]:
        r.seqid = gemmi.SeqId(10, "ABC"[r.seqid.num - 11])
    r = st[0]["B"][5]
    r["CA"][0].altloc, r["CA"][0].occ = "A", 0.7
    other = r["CA"][0].clone()
    other.altloc, other.occ, other.pos = "B", 0.3, gemmi.Position(0, 0, 0)
    r.add_atom(other)
    second = _st(_moved(native))[0]
    second.num = 2
    st.add_model(second)
    rep = compute_optimal_rmsd(st, _st(native))
    assert set(rep.pairs) == {("A", "B"), ("B", "A")} and rep.complex_rmsd < 1e-3


@pytest.mark.parametrize("offset", [0, 40])
def test_residue_numbers_place_a_repeated_end_residue(offset):
    # As in 2B0J: the native ends at E50, the model continues to another E. The alignment pairs the native's last residue
    # with the far one, 14 residues further on; the numbers name the right one.
    seq, xyz = _fold(4, 80)
    seq = seq[:49] + "E" + "GSGSGSGSGSGSG" + "E" + seq[64:66]
    model = {"A": (seq[:64], xyz[:64])}
    st_n = _st({"A": (seq[:50], xyz[:50])}, skip={"A": {46, 47, 48}})
    for r in st_n[0]["A"]:
        r.seqid = gemmi.SeqId(r.seqid.num + offset, " ")
    rep = compute_optimal_rmsd(_st(_moved(model)), st_n)
    last = rep.pair_data[("A", "A")]
    assert last.target_atoms[-1].get_parent().id[1] == 50 + offset and last.mobile_atoms[-1].get_parent().id[1] == 50
    assert rep.complex_rmsd < 1e-3 and rep.aligned_ca == 47
    lddt = compute_ca_lddt(_st(_moved(model)), st_n, rep.pairs)
    assert [(r.seq - offset, r.model_seq) for r in lddt.residues] == [
        (b.get_parent().id[1] - offset, a.get_parent().id[1]) for a, b in zip(last.mobile_atoms, last.target_atoms)
    ]


def test_wrong_numbers_do_not_override_the_sequence():
    chain = _fold(1)
    st = _st({"A": chain})
    for k, r in enumerate(st[0]["A"]):  # numbering restarts in the middle, as in badly prepared files
        r.seqid = gemmi.SeqId(k + 1 if k < 30 else k + 501, " ")
    native = _st({"A": chain}, skip={"A": {10, 11}})
    rep = compute_optimal_rmsd(st, native)
    assert rep.aligned_ca == 58 and rep.complex_rmsd < 1e-3


# -- USalign map ---------------------------------------------------------------------------------------------


def test_chains_left_out_by_usalign_are_completed_by_position():
    native = _named(ASSEMBLIES["homotetramer C4"])
    model = {"A": native["C"], "B": native["B"], "C": native["A"], "D": native["D"]}
    called = []
    tm = lambda m, n: called.append((m, n)) or 0.5  # noqa: E731
    identity = (np.zeros(3), np.eye(3))
    pairs = complete_chain_map(_st(model), _st(native), ["A", "C"], ["A", "C"], identity, tm)
    assert sorted(pairs) == [("A", "C", "position"), ("C", "A", "position")] and not called
    assert {p[2] for p in complete_chain_map(_st(model), _st(native), ["A", "C"], ["A", "C"], None, tm)} == {"monomer_tm"}
    other = {**model, "D": _fold(9)}
    assert complete_chain_map(_st(other), _st(native), ["D"], ["D"], identity, tm) == []


# -- Batch, export and workbench -----------------------------------------------------------------------------


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    from backend.app import create_app

    return TestClient(create_app())


def _batch(client, tmp: Path, native: dict[str, Chain], model: dict[str, Chain]) -> tuple[str, dict]:
    paths = []
    for tag, chains in (("native", native), ("model", model)):
        paths.append(tmp / f"1ABC_{tag}.pdb")
        _st(chains).write_pdb(str(paths[-1]))
    job = client.post("/api/batch", json={"source_type": "files", "paths": [str(p) for p in paths], "run_async": False}).json()["job_id"]
    pair = client.get(f"/api/jobs/{job}").json()["results"][0]
    assert pair["status"] == "ok", pair
    return job, pair


def test_batch_reports_provenance_and_keeps_usalign_score(client, tmp_path):
    native = _named(ASSEMBLIES["homotrimer C3"])
    model = _moved({"A": native["B"], "B": native["C"], "C": native["A"]})
    job, pair = _batch(client, tmp_path, native, model)
    detail = pair["mapping_detail"]
    assert detail["rmsd"]["objective"] == "rmsd" and detail["rmsd"]["optimal"] is True and detail["rmsd"]["engine"] == "Eumbra"
    R, t = (np.array(detail["rmsd"]["transform"][k]) for k in ("rotation", "translation"))
    P = np.vstack([model[m][1] for m, _ in (p.split("->") for p in pair["rmsd_chain_mapping"].split(";"))])
    Q = np.vstack([native[n][1] for _, n in (p.split("->") for p in pair["rmsd_chain_mapping"].split(";"))])
    assert np.abs(P @ R.T + t - Q).max() < 0.01  # one transform for the whole complex
    if USALIGN_ENGINE.detect().found:
        assert pair["complex_tm"] > 0.99 and detail["tm"]["engine"].startswith("USalign")
        assert detail["tm"]["equivalent_to_rmsd_map"] is True
    csv = client.post("/api/export/csv", json={"job_id": job}).text
    assert "RMSD_Map_Proven_Optimal" in csv and "Maps_Equivalent" in csv
    export = client.post("/api/viewer/corrected-model", json={"job_id": job, "pair_id": pair["pair_id"]}).json()
    assert "RMSD_MAP_METHOD" in export["data"] and export["correction"]["rmsd_map_method"].endswith(", optimal")


def test_symmetric_partner_ids_are_not_called_swapped(client, tmp_path):
    native = _named(ASSEMBLIES["homodimer C2"])
    # A->B;B->A fits 0.00 A better than A->A;B->B: both are right.
    model = _moved({"A": native["B"], "B": native["A"]})
    _, pair = _batch(client, tmp_path, native, model)
    assert pair["complex_rmsd"] < 0.01 and pair["topology"]["status"] == "topology_match"


def test_workbench_applies_the_given_map(client, tmp_path):
    native = _named(ASSEMBLIES["homotrimer C3"])
    model = _moved({"A": native["B"], "B": native["C"], "C": native["A"]})
    _batch(client, tmp_path, native, model)
    sids = [client.post("/api/editor/open", json={"path": str(tmp_path / f"1ABC_{t}.pdb")}).json()["session_id"] for t in ("model", "native")]
    body = {"mobile_sid": sids[0], "target_sid": sids[1]}
    bad = client.post("/api/editor/apply-chain-mapping", json={**body, "mapping": {"A": "B", "C": "B"}})
    assert bad.status_code == 400 and "used twice" in bad.json()["detail"]
    assert client.post("/api/editor/apply-chain-mapping", json={**body, "mapping": {"A": "Q"}}).status_code == 400
    done = client.post("/api/editor/apply-chain-mapping", json={**body, "mapping": {"A": "B", "B": "C", "C": "A"}}).json()
    assert done["changed"] and done["mapping"] == {"A": "B", "B": "C", "C": "A"} and done["mapping_detail"] is None
    own = client.post("/api/editor/apply-chain-mapping", json=body).json()
    assert own["mapping_detail"]["optimal"] is True


def test_correction_report_tells_equivalent_maps_from_different_ones():
    from backend.core.jobs import PairResult

    def report(equivalent):
        pair = PairResult(pair_id="p", category="c", pdb_id="X", native_path="n", model_path="m", mappings_diverge=True,
                          mapping_detail={"rmsd": {"method": "branch_and_bound", "optimal": True, "equivalent_count": 1},
                                          "tm": {"equivalent_to_rmsd_map": equivalent, "completed_by": []}})
        return build_correction_report(pair, coordinate_frame="input_model")

    assert report(True)["maps_equivalent"] is True and "same arrangement" in report(True)["warnings"][0]
    assert "not equivalent" in report(False)["warnings"][0]
