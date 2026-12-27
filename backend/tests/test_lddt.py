"""C-alpha lDDT: normalisation over all reference pairs, coverage, correspondence and limits.

Expected values come from a brute-force reference in this file that shares no code with the engine. The comparison
with OpenStructure is in benchmarks/audit/p1_6 (not in the repository).
"""

from __future__ import annotations

import csv
import io
import math

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.engines.lddt import _score_coords_ca_lddt, compute_ca_lddt
from backend.tests import structgen as sg

LIMITS = (0.5, 1.0, 2.0, 4.0)


def ca_structure(chains: dict[str, list[tuple]], models: int = 1) -> gemmi.Structure:
    """{chain: [(number, icode, name, xyz or None, altloc, occupancy)]}; the last two are optional."""
    st = gemmi.Structure()
    for m in range(models):
        model = gemmi.Model(str(m + 1))
        for name, rows in chains.items():
            ch = gemmi.Chain(name)
            for num, icode, resn, xyz, *rest in rows:
                r = gemmi.Residue()
                r.name, r.seqid, r.het_flag = resn, gemmi.SeqId(num, icode or " "), "A"
                n = gemmi.Atom()
                n.name, n.element, n.pos = "N", gemmi.Element("N"), gemmi.Position(*(np.array(xyz if xyz is not None else (0, 0, 0)) + 1.4))
                r.add_atom(n)
                if xyz is not None:
                    a = gemmi.Atom()
                    a.name, a.element, a.pos, a.occ = "CA", gemmi.Element("C"), gemmi.Position(*map(float, xyz)), 1.0
                    if rest:
                        a.altloc, a.occ = rest
                    r.add_atom(a)
                ch.add_residue(r)
            model.add_chain(ch)
        st.add_model(model)
    st.setup_entities()
    return st


def protein(n=60, seed=5, chain="A", start=1, shift=(0, 0, 0)):
    rng = np.random.default_rng(seed)
    xyz = sg.ca_trace(n, rng) + np.array(shift, float)
    names = [sg.AA3[i] for i in rng.integers(0, 20, n)]
    return {chain: [(start + i, "", names[i], tuple(xyz[i])) for i in range(n)]}


def brute(native: dict, model: dict, chain_of=None):
    """Mariani 2013 with C-alpha atoms: every reference distance below 15 A of all native chains counts."""
    ref = [((c, r[0], r[1]), np.array(r[3], float)) for c, rows in native.items() for r in rows if r[3] is not None]
    back = {v: k for k, v in (chain_of or {c: c for c in model}).items()}
    mod = {(c, r[0], r[1]): np.array(r[3], float) for c, rows in model.items() for r in rows if r[3] is not None}
    total, comparable, kept = 0, 0, [0, 0, 0, 0]
    for i in range(len(ref)):
        for j in range(i):
            d = math.dist(ref[i][1], ref[j][1])
            if d >= 15.0:
                continue
            total += 1
            a, b = (mod.get((back.get(k[0]), k[1], k[2])) for k in (ref[i][0], ref[j][0]))
            if a is None or b is None:
                continue
            comparable += 1
            for t, limit in enumerate(LIMITS):
                kept[t] += abs(math.dist(a, b) - d) <= limit + 1e-9
    return total, comparable, kept


def check(model, native, pairs, chain_of=None, **kw):
    res = compute_ca_lddt(ca_structure(model), ca_structure(native), pairs, **kw)
    total, comparable, kept = brute(native, model, chain_of)
    assert (res.total_pairs, res.comparable_pairs, list(res.conserved)) == (total, comparable, kept)
    assert res.missing_pairs == total - comparable
    assert res.complex_lddt == pytest.approx(sum(kept) / (4 * total), abs=1e-15)
    if comparable:
        assert res.comparable_lddt == pytest.approx(sum(kept) / (4 * comparable), abs=1e-15)
    # Each pair belongs to two residues.
    assert sum(r.reference_pairs for r in res.residues) == 2 * total
    assert sum(sum(r.conserved) for r in res.residues) == 2 * sum(kept)
    return res


def moved(chains, R=np.eye(3), t=(0, 0, 0)):
    return {c: [(r[0], r[1], r[2], None if r[3] is None else tuple(R @ np.array(r[3]) + np.array(t)), *r[4:]) for r in rows]
            for c, rows in chains.items()}


def test_identical_and_rigidly_moved_structures_score_exactly_one():
    nat = {**protein(), **protein(seed=5, chain="B", shift=(12, 3, 0))}
    for R, t in ((np.eye(3), (0, 0, 0)), (np.eye(3), (431.7, -88.2, 5000.1)), (sg.rot([1, 2, 3], 77.7), (0, 0, 0)), (sg.rot([3, -1, 1], 200), (-9000.5, 12.25, 7.0))):
        res = check(moved(nat, R, t), nat, [("A", "A"), ("B", "B")])
        assert res.complex_lddt == 1.0 and res.residue_coverage == res.pair_coverage == 1.0
        assert all(r.lddt == 1.0 and r.status == "matched" for r in res.residues)
    assert res.inter_chain_pairs > 0


@pytest.mark.parametrize("sigma", [0.1, 0.5, 1.5, 6.0])
def test_perturbed_coordinates_match_brute_force(sigma):
    nat, rng = protein(80), np.random.default_rng(1)
    mod = {"A": [(*r[:3], tuple(np.array(r[3]) + rng.normal(0, sigma, 3))) for r in nat["A"]]}
    assert (check(mod, nat, [("A", "A")]).complex_lddt < 1.0) == (sigma > 0.1)


def test_missing_residues_and_atoms_lower_the_score_and_not_only_the_coverage():
    nat = protein()
    cut = {"A": nat["A"][:20] + nat["A"][35:]}
    res = check(cut, nat, [("A", "A")])
    assert res.complex_lddt == res.pair_coverage < 0.75  # the present part is exact
    assert res.comparable_lddt == 1.0
    assert (res.reference_residues, res.matched_residues, res.missing_residues) == (60, 45, 15)
    assert [r.seq for r in res.residues if r.status == "missing"] == list(range(21, 36))
    assert all(r.lddt is None and r.reference_pairs > 0 for r in res.residues if r.status == "missing")
    edge = next(r for r in res.residues if r.seq == 20)
    assert edge.lddt == edge.comparable_pairs / edge.reference_pairs < 1.0

    no_ca = {"A": [(*r[:3], None) if 21 <= r[0] <= 35 else r for r in nat["A"]]}
    res2 = check(no_ca, nat, [("A", "A")])
    assert res2.complex_lddt == res.complex_lddt
    assert res2.model_residues_without_ca == 15 and [r.status for r in res2.residues].count("no_model_ca") == 15


def test_missing_reference_atoms_are_not_the_models_fault():
    nat = protein()
    holes = {"A": [(*r[:3], None) if r[0] in (10, 11) else r for r in nat["A"]]}
    res = check(nat, holes, [("A", "A")])
    assert res.complex_lddt == 1.0 and res.reference_residues == 58 and res.reference_residues_without_ca == 2
    assert res.unmapped_model_residues == 2


def test_missing_chain_counts_and_extra_model_chain_is_only_reported():
    nat = {**protein(), **protein(chain="B", shift=(12, 3, 0))}
    res = check({"A": nat["A"]}, nat, [("A", "A")])
    assert res.complex_lddt == res.pair_coverage < 0.5 and res.unmapped_native_chains == ["B"]
    assert res.per_chain[0].lddt == 1.0  # the present chain itself is exact
    res = check(nat, {"A": nat["A"]}, [("A", "A")])
    assert res.complex_lddt == 1.0 and res.unmapped_model_chains == ["B"] and res.unmapped_model_residues == 60


def test_chain_permutation_uses_the_given_mapping():
    nat = {**protein(), **protein(seed=8, chain="B", shift=(12, 3, 0))}
    swapped = {"B": nat["A"], "A": nat["B"]}
    assert check(swapped, nat, [("B", "A"), ("A", "B")], {"B": "A", "A": "B"}).complex_lddt == 1.0
    with pytest.raises(ValueError, match="more than once"):
        compute_ca_lddt(ca_structure(nat), ca_structure(nat), [("A", "A"), ("B", "A")])


def test_numbering_offsets_insertion_codes_and_gaps():
    nat = protein(50)
    offset = {"A": [(r[0] + 300, *r[1:]) for r in nat["A"]]}
    res = compute_ca_lddt(ca_structure({"A": offset["A"][:20] + offset["A"][28:]}), ca_structure(nat), [("A", "A")])
    assert [r.seq for r in res.residues if r.status != "matched"] == list(range(21, 29))
    assert all(r.model_seq == r.seq + 300 for r in res.residues if r.status == "matched")
    assert res.per_chain[0].correspondence == "numbering"

    icodes = {"A": [(10, "ABCDE"[i - 10], *r[2:]) if 10 <= i < 15 else r for i, r in enumerate(nat["A"])]}
    res = compute_ca_lddt(ca_structure(icodes), ca_structure(icodes), [("A", "A")])
    assert res.complex_lddt == 1.0 and [r.icode for r in res.residues[10:15]] == list("ABCDE")


def test_gap_in_a_repeat_is_placed_by_the_numbering():
    # In poly-ALA every gap position has the same alignment score. The numbers say which residues are missing.
    nat = {"A": [(r[0], "", "ALA", r[3]) for r in protein(40)["A"]]}
    res = check({"A": nat["A"][:12] + nat["A"][20:]}, nat, [("A", "A")])
    assert res.comparable_lddt == 1.0


def test_insertion_in_an_unrelated_numbering_falls_back_to_the_alignment():
    nat = protein(50)
    rows = nat["A"][:25] + [(0, "", "TRP", (90, 90, 90 + 4 * i)) for i in range(4)] + nat["A"][29:]
    mod = {"A": [(1000 + 7 * i, *r[1:]) for i, r in enumerate(rows)]}
    res = compute_ca_lddt(ca_structure(mod), ca_structure(nat), [("A", "A")])
    assert res.per_chain[0].correspondence == "alignment"
    assert res.residues[0].model_seq == 1000 and res.residues[-1].model_seq == 1000 + 7 * 49


def test_altlocs_modified_residues_microheterogeneity_and_duplicates():
    base = protein(30)["A"]
    far = lambda r: tuple(np.array(r[3]) + 30)
    alt = base[:5] + [(*base[5][:3], far(base[5]), "A", 0.3), (*base[5][:3], base[5][3], "B", 0.7)] + base[6:]
    assert compute_ca_lddt(ca_structure({"A": alt}), ca_structure({"A": base}), [("A", "A")]).complex_lddt == 1.0
    het = base[:5] + [(6, "", "SER", base[5][3], "A", 0.6), (6, "", "PRO", far(base[5]), "B", 0.4)] + base[6:]
    res = compute_ca_lddt(ca_structure({"A": het}), ca_structure({"A": base}), [("A", "A")])
    assert res.complex_lddt == 1.0 and res.model_residues == 30
    mse = {"A": [(r[0], "", "MSE" if r[0] % 7 == 0 else r[2], r[3]) for r in base]}
    met = {"A": [(r[0], "", "MET" if r[0] % 7 == 0 else r[2], r[3]) for r in base]}
    assert compute_ca_lddt(ca_structure(mse), ca_structure(met), [("A", "A")]).complex_lddt == 1.0
    twice = base[:6] + [base[5]] + base[6:]  # the same residue recorded twice
    res = compute_ca_lddt(ca_structure({"A": base}), ca_structure({"A": twice}), [("A", "A")])
    assert res.complex_lddt == 1.0 and res.reference_residues == 30 and res.duplicate_residues == 1


def test_first_model_is_used():
    nat = protein(20)
    assert compute_ca_lddt(ca_structure(nat, models=3), ca_structure(nat, models=2), [("A", "A")]).complex_lddt == 1.0


def test_undefined_scores_are_none_with_a_reason():
    nat, far = protein(20), {"A": [(1, "", "ALA", (0, 0, 0)), (2, "", "GLY", (40, 0, 0)), (3, "", "SER", (80, 0, 0))]}
    res = compute_ca_lddt(ca_structure(far), ca_structure(far), [("A", "A")])
    assert res.complex_lddt is None and res.pair_coverage is None and res.status == "no_reference_pairs"
    assert res.residue_coverage == 1.0 and all(r.lddt is None for r in res.residues)
    res = compute_ca_lddt(ca_structure(nat), ca_structure(nat), [])
    assert res.complex_lddt is None and res.status == "no_matched_residues"
    dna = gemmi.Structure()
    model, chain = gemmi.Model("1"), gemmi.Chain("A")
    for i in range(8):
        r, a = gemmi.Residue(), gemmi.Atom()
        r.name, r.seqid = "DA", gemmi.SeqId(i + 1, " ")
        a.name, a.element, a.pos = "C3'", gemmi.Element("C"), gemmi.Position(i * 6.0, 0, 0)
        r.add_atom(a)
        chain.add_residue(r)
    model.add_chain(chain)
    dna.add_model(model)
    dna.setup_entities()
    res = compute_ca_lddt(dna, dna, [("A", "A")])
    assert res.complex_lddt is None and res.status == "no_protein" and res.reference_residues == 0


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_coordinates_are_rejected(bad):
    nat = protein(20)
    mod = {"A": nat["A"][:4] + [(5, "", nat["A"][4][2], (bad, 0, 0))] + nat["A"][5:]}
    for m, n in ((mod, nat), (nat, mod)):
        with pytest.raises(ValueError, match="A/5"):
            compute_ca_lddt(ca_structure(m), ca_structure(n), [("A", "A")])


def test_boundaries_of_radius_and_thresholds():
    def pair(d):
        return np.array([[0.0, 0, 0], [d, 0, 0]])

    # Reference distances below 15 A count, 15 A itself does not (Mariani: "closer than").
    assert _score_coords_ca_lddt(pair(15.0), pair(15.0)) == (None, 0)
    assert _score_coords_ca_lddt(pair(14.999), pair(14.999)) == (1.0, 1)
    # A deviation equal to the threshold is still within it (as in OpenStructure).
    for k, limit in enumerate(LIMITS):
        assert _score_coords_ca_lddt(pair(5 + limit), pair(5.0))[0] == (4 - k) / 4
        assert _score_coords_ca_lddt(pair(5 + limit + 1e-3), pair(5.0))[0] == (3 - k) / 4
        # The same deviation built from decimals that have no exact binary form, far from the origin
        far = np.array([700.1, -300.3, 41.7])
        assert _score_coords_ca_lddt(pair(5.1 + limit) + far, pair(5.1))[0] == (4 - k) / 4


def test_batch_csv_and_workbench_report_one_method(tmp_path, monkeypatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    client = TestClient(create_app())
    chains, _, _ = sg.oligomer(2, 60, seed=3)
    nat = sg.write(sg.build([chains]), tmp_path / "SYN2.pdb")
    cut = [sg.Chain(c.name, [r for r in c.residues if not 20 <= r.num < 32]) for c in chains]
    mod = sg.write(sg.build([[sg.transform_chain(c, sg.rot([1, 1, 0], 40), np.array([5.0, 6, 7])) for c in cut]]), tmp_path / "fold_syn2_model_0.pdb")
    job = client.post("/api/batch", json={"source_type": "files", "paths": [str(nat), str(mod)], "run_async": False, "metrics": ["rmsd", "lddt"]}).json()["job_id"]
    pair = client.get(f"/api/jobs/{job}").json()["results"][0]
    detail = pair["lddt_detail"]
    assert pair["complex_lddt"] == pytest.approx(detail["pair_coverage"], abs=0.02)  # rigid copy, PDB rounding
    assert pair["complex_lddt"] < 0.9 < detail["comparable_lddt"]
    assert (detail["reference_residues"], detail["matched_residues"], detail["missing_residues"]) == (120, 96, 24)

    got = client.get(f"/api/jobs/{job}/pairs/{pair['pair_id']}/lddt").json()
    assert got["complex_lddt"] == pair["complex_lddt"] and len(got["residues"]) == 120
    text = client.get(f"/api/jobs/{job}/pairs/{pair['pair_id']}/lddt", params={"format": "csv"}).text
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 120 and sum(r["status"] == "missing" for r in rows) == 24
    assert float(rows[0]["lddt"]) == got["residues"][0]["lddt"]

    from backend.core.export import build_export_dataframes
    from backend.core.jobs import JOB_MANAGER

    sheets = build_export_dataframes(JOB_MANAGER.get_job(job))
    line = sheets["All_Data"].iloc[0]
    assert line["Complex_lDDT"] == pair["complex_lddt"] and line["lDDT_Pair_Coverage"] == detail["pair_coverage"]
    assert sheets["Per_Chain"].iloc[0]["lDDT"] == pair["rmsd_chains"][0]["lddt"]

    sids = [client.post("/api/editor/open", json={"path": str(p)}).json()["session_id"] for p in (nat, mod)]
    dev = client.post("/api/analysis/ca-deviation", json={"native_sid": sids[0], "model_sid": sids[1], "fit": True}).json()
    assert dev["lddt"]["complex_lddt"] == pytest.approx(pair["complex_lddt"], abs=1e-12)
    assert dev["lddt"]["missing_residues"] == 24
    by_res = {(r["chain"], r["seq"]): r["lddt"] for r in got["residues"]}
    for ch in dev["chains"]:
        assert all(p["lddt"] == pytest.approx(by_res[(ch["native_chain"], p["seq"])], abs=1e-12) for p in ch["points"])
