"""Run every validated analysis of Eumbra on the official panel and write flat results for compare.py.

    python scripts/native_validation/science.py <folder with *.cif.gz> <output folder> [--only 1UBQ 2HHB]

The analyses run through the application's own API (in process), the derived lDDT and mapping cases through the engines
the API calls. Nothing is skipped silently: a missing program is an error, and what is not run on purpose is listed under
"not_run" with the reason. Python may not open a connection to another computer while this runs.
"""
import argparse
import gzip
import hashlib
import json
import os
import platform
import sys
import tempfile
import time
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE)]

ALL_ATOM_LIMIT = 60_000  # Reduce needs over 15 minutes and several GB for the ribosomes
USALIGN_LIMIT = 15_000  # atoms of the pair's native; larger pairs take minutes each
blocked = []


def offline_hook(event, args):
    if event == "socket.connect":
        address = args[1]
        host = address[0] if isinstance(address, tuple) else "local socket"
        if host not in ("127.0.0.1", "::1", "localhost", "local socket"):
            blocked.append(str(address))
            raise OSError(f"native validation runs offline, refused {address}")


def digest(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def peak_memory_mb():
    if sys.platform == "win32":
        import psutil

        return round(psutil.Process().memory_info().peak_wset / 2**20)
    import resource

    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if sys.platform == "darwin" else 2**10))


def number(v):
    return None if v is None else float(v)


def site(a):
    return f"{a['chain']}/{a['seq']}{a['icode']}/{a['resname']}/{a['name']}/{a['altloc']}"


class Collector:
    def __init__(self):
        self.values, self.details, self.not_run, self.seconds = {}, {}, {}, {}

    def put(self, case, **values):
        for key, value in values.items():
            self.values[f"{case}/{key.replace('__', '.')}"] = value

    def listing(self, case, name, rows):
        """rows: [identity, float...]. The identities are hashed, the floats go into the details file."""
        rows = sorted(rows, key=lambda r: json.dumps(r[0]))
        self.details[f"{case}/{name}"] = rows
        self.values[f"{case}/{name}.identity"] = digest([r[0] for r in rows])


def official_dssp(path):
    """mkdssp on the wwPDB file itself, without any code of Eumbra: {(chain, number, insertion code): letter}.

    The second result tells whether the backbone has alternative locations: there mkdssp and Eumbra choose differently.
    """
    import gemmi
    from backend.engines import dssp

    text = gemmi.cif.as_string
    raw = gzip.decompress(path.read_bytes())
    sites, first, alternates = {}, None, False
    for asym, seq, chain, number, icode, model, atom, alt in gemmi.cif.read_string(raw).sole_block().find("_atom_site.", [
        "label_asym_id", "label_seq_id", "auth_asym_id", "auth_seq_id", "pdbx_PDB_ins_code", "pdbx_PDB_model_num",
        "label_atom_id", "label_alt_id",
    ]):
        first = first or model
        if model == first and text(seq):
            sites[text(asym), text(seq)] = (text(chain), int(number), text(icode))
            alternates |= bool(text(alt)) and text(atom) in ("N", "CA", "C", "O")
    with tempfile.TemporaryDirectory(prefix="eumbra-official-", ignore_cleanup_errors=True) as td:
        source, target = Path(td) / "official.cif", Path(td) / "dssp.cif"
        source.write_bytes(raw)
        reply = dssp._run(dssp.resolve_dssp(), [
            "--output-format=mmcif", f"--min-pp-stretch={dssp.DSSP_MIN_PP_STRETCH}", str(source), str(target)], timeout=300)
        if not target.is_file():
            raise RuntimeError(f"mkdssp failed on the official file {path.name}: {reply.stderr[-300:]}")
        rows = gemmi.cif.read_file(str(target)).sole_block().find(
            "_dssp_struct_summary.", ["label_asym_id", "label_seq_id", "secondary_structure"])
        return {sites[text(a), text(n)]: "C" if code == "." else text(code) for a, n, code in rows}, alternates


def structure_checks(c, client, code, path, entry, work):
    import gemmi
    from backend.core.structure_io import load_structure

    def ok(reply):
        if reply.status_code != 200:
            raise RuntimeError(f"{code}: {reply.request.url.path} answered {reply.status_code}: {reply.text[:300]}")
        return reply.json()

    session = ok(client.post("/api/editor/open", json={"path": str(path)}))
    sid = session["session_id"]
    try:
        # P0: what was read, what the B column is called, and whether files survive a round trip
        def atoms(st):
            return [[f"{ch.name}/{r.seqid}/{r.name}/{a.name}/{a.altloc}/{a.element.name}", *a.pos.tolist(), a.occ, a.b_iso]
                    for ch in st[0] for r in ch for a in r]

        source = atoms(load_structure(path).gemmi_structure)
        saved = work / f"{code}.cif"
        ok(client.post(f"/api/editor/{sid}/save", json={"path": str(saved), "format": "cif"}))
        again = atoms(gemmi.read_structure(str(saved)))
        saved.unlink()
        plddt = ok(client.get(f"/api/analysis/{sid}/plddt"))
        counts, b = session["counts"], session["bfactor"]
        c.put(code, integrity__atoms=counts["atoms"], integrity__residues=counts["residues"], integrity__waters=counts["waters"],
              integrity__hydrogens=counts["hydrogens"], integrity__chains=len(session["chains"]), integrity__format=session["format"],
              integrity__atom_table=digest([[r[0], *(f"{v:.3f}" for v in r[1:])] for r in source]),
              integrity__roundtrip_same_atoms=sorted(r[0] for r in source) == sorted(r[0] for r in again),
              integrity__roundtrip_max=float(max((abs(x - y) for p, q in zip(sorted(source), sorted(again)) for x, y in zip(p[1:4], q[1:4])), default=0.0)),
              integrity__bfactor_kind=b["kind"], integrity__bfactor_mean=number(b["mean"]), integrity__plddt_available=plddt["available"],
              integrity__atoms_match_panel=len(source) == entry["atoms"])

        r = ok(client.get(f"/api/analysis/{sid}/ramachandran"))
        c.put(code, rama__evaluated=r["total_evaluated"], rama__favored=r["favored_count"], rama__allowed=r["allowed_count"], rama__outliers=r["outlier_count"],
              rama__favored_pct=number(r["favored_pct"]), rama__skipped=json.dumps(r["skip_reasons"], sort_keys=True))
        c.listing(code, "rama", [[[p["chain"], p["seq"], p["icode"], p["altloc"], p["resn"], p["type"], p["region"]], p["phi"], p["psi"], p["omega"], p["score"]] for p in r["points"]])

        r = ok(client.get(f"/api/analysis/{sid}/secondary-structure"))
        ss, polymer = r["residues"], r["ss_method"]["status"]
        c.put(code, dssp__status=polymer, dssp__version=r["ss_method"].get("version"), **{f"dssp__{k}": sum(x["ss"] == k for x in ss) for k in "HGIEBTSPC?"})
        c.listing(code, "dssp", [[[x["chain"], x["seq"], x["icode"], x["ss"]]] for x in ss])
        # The reference only tells that the platforms agree; this tells that the session analyses what the file holds
        official, alternates = official_dssp(path)
        shown = {(x["chain"], x["seq"], x["icode"]): x["ss"] for x in ss}
        wrong = [k for k in official.keys() | shown.keys() if (k in official) != (k in shown) or (not alternates and official[k] != shown[k])]
        if wrong:
            raise RuntimeError(f"{code}: DSSP of the session and of the official file differ at {len(wrong)} residues: {sorted(wrong)[:5]}")

        r = ok(client.post(f"/api/analysis/{sid}/hbonds", json={}))
        s = r["summary"]
        c.put(code, hbonds__count=s["count"], hbonds__explicit=s["explicit"], hbonds__calculated=s["calculated"], hbonds__candidate=s["candidate"],
              hbonds__inter_chain=s["inter_chain"], hbonds__categories=json.dumps(s["categories"], sort_keys=True))
        c.listing(code, "hbonds", [[[site(p["a"]), site(p["b"]), p["method"], p["category"]], p["distance"], p["angle"]] for p in r["pairs"]])

        r = ok(client.post(f"/api/analysis/{sid}/saltbridges", json={}))
        s = r["summary"]
        c.put(code, saltbridges__count=s["count"], saltbridges__salt_bridge=s["salt_bridge"], saltbridges__n_o_bridge=s["n_o_bridge"], saltbridges__ion_pair=s["ion_pair"], saltbridges__atom_contacts=s["atom_contacts"])
        c.listing(code, "saltbridges", [[[site(p["a"]), site(p["b"]), p["geometry"], p["state"], p["atom_contacts"]], p["distance"], p["centroid_distance"]] for p in r["pairs"]])

        r = ok(client.post(f"/api/analysis/{sid}/clashes", json={}))
        s = r["summary"]
        c.put(code, clashes__count=s["count"], clashes__severe=s["severe"], clashes__moderate=s["moderate"], clashes__atoms=s["atoms_checked"], clashes__covered=s["covered_contacts"])
        c.listing(code, "clashes", [[[site(p["a"]), site(p["b"]), p["severity"]], p["distance"], p["overlap"]] for p in r["pairs"]])

        if len(source) > ALL_ATOM_LIMIT:
            c.not_run[f"{code}/clashscore"] = f"{len(source)} atoms, limit {ALL_ATOM_LIMIT}"
        else:
            r = ok(client.post(f"/api/analysis/{sid}/clashes", json={"method": "all_atom"}))
            s = r["summary"]
            if s.get("engine") != "probe" or s.get("clashscore") is None:
                raise RuntimeError(f"{code}: no Clashscore: {s.get('fallback_message')}")
            c.put(code, clashscore__score=float(s["clashscore"]), clashscore__clashes=s["clashscore_clashes"], clashscore__atoms=s["clashscore_atoms"],
                  clashscore__hydrogens_added=s["hydrogens"]["added"], clashscore__probe=s["tools"]["probe"], clashscore__reduce=s["tools"]["reduce"])
            c.listing(code, "clashscore", [[[site(p["a"]), site(p["b"])], p["overlap"]] for p in r["pairs"]])

        r = ok(client.post(f"/api/editor/{sid}/sasa", json={}))
        c.put(code, sasa__complex=float(r["complex"]), sasa__interface=float(r["interface"]))
        for chain, value in r["per_chain"].items():
            c.put(code, **{f"sasa__chain_{chain}": float(value)})
        r = ok(client.get(f"/api/analysis/{sid}/profiles"))
        c.put(code, rsa__residues=len(r["residues"]), rsa__buried=r["buried_count"], rsa__exposed=r["exposed_count"], rsa__bfactor_mode=r["bfactor_mode"])
        c.listing(code, "rsa", [[[x["chain"], x["seq"], x["icode"], x["resn"]], x["sasa"], x["rsa"]] for x in r["residues"]])

        r = ok(client.get(f"/api/analysis/{sid}/contact-map"))
        x, y = r["residues_x"], r["residues_y"]
        c.put(code, contacts__count=r["contact_count"], contacts__residues=len(x), contacts__sparse=r["sparse"])
        cells = ([(k["x"], k["y"], k["d"]) if isinstance(k, dict) else tuple(k[:3]) for k in r["contacts"]] if r["sparse"] else
                 [(i, j, d) for i, row in enumerate(r["matrix"]) for j, d in enumerate(row) if i < j and d is not None and d <= r["cutoff"]])
        name = lambda k: f"{k['chain']}/{k['seq']}{k['icode']}"  # noqa: E731
        c.listing(code, "contacts", [[[name(x[i]), name(y[j])], d] for i, j, d in cells])

        r = ok(client.post(f"/api/analysis/{sid}/inertia", json={}))
        c.put(code, mass__atoms=r["atom_count"], mass__unknown=r["unknown_mass_count"], mass__total=float(r["total_mass"]), mass__rg=float(r["rg"]),
              **{f"mass__center_{k}": float(v) for k, v in zip("xyz", r["center_of_mass"])}, **{f"mass__moment_{k + 1}": float(v) for k, v in enumerate(r["principal_moments"])})
    finally:
        client.delete(f"/api/editor/{sid}")


def prediction_check(c, client, path):
    """P0, the other direction: a file that says it holds an AlphaFold prediction does get a pLDDT."""
    import gemmi

    st = gemmi.Structure()  # coordinates only, without the experimental metadata of the source
    st.add_model(gemmi.read_structure(str(path))[0])
    for ch in st[0]:
        for r in ch:
            for a in r:
                a.b_iso = 87.5
    plain = st.make_pdb_string(gemmi.PdbWriteOptions(minimal=True))
    title = "TITLE     ALPHAFOLD MONOMER V2.0 PREDICTION FOR PLATFORM CHECK\n"
    for name, text in (("plain", plain), ("labelled", title + plain)):
        sid = client.post("/api/editor/from-text", json={"name": name, "data": text, "format": "pdb"}).json()["session_id"]
        r = client.get(f"/api/analysis/{sid}/plddt").json()
        c.put(f"prediction-{name}", plddt__available=r["available"], plddt__residues=r["residue_count"], plddt__mean=number(r["mean_plddt"]))
        client.delete(f"/api/editor/{sid}")


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def derived_checks(c, client, code, path, foreign, work):
    import gemmi
    import cases
    from backend.core.structure_io import load_structure, load_structure_bytes
    from backend.core.superpose import compute_optimal_rmsd, format_map
    from backend.engines.lddt import compute_ca_lddt

    full = load_structure_bytes(gzip.decompress(path.read_bytes()), f"{code}.cif").gemmi_structure
    small = sum(len(r) for ch in full[0] for r in ch) <= USALIGN_LIMIT
    batches = []
    for case, native, model, pairs in cases.lddt_cases(code, full, work):
        r = compute_ca_lddt(load_structure(model).analysis_structure, load_structure(native).analysis_structure, pairs)
        d, case = r.summary(), f"lddt/{case}"
        c.put(case, lddt__input=file_sha(model), lddt__status=d["status"], lddt__score=number(d["complex_lddt"]),
              lddt__reference_pairs=d["reference_pairs"], lddt__comparable_pairs=d["comparable_pairs"], lddt__conserved=json.dumps(list(d["conserved"] or [])))
        c.listing(case, "lddt", [[[x.chain, x.seq, x.icode, x.resn, x.status, x.model_chain, x.reference_pairs, x.comparable_pairs, list(x.conserved)], x.lddt] for x in r.residues])
        if small and pairs and case.endswith(("/noise1", "/model2")):
            batches.append((case, native, model, None))
    for case, native, model, truth in cases.mapping_cases(code, work / f"{code}.native.cif", foreign, work):
        m, n = (load_structure(p).analysis_structure for p in (model, native))
        r = compute_optimal_rmsd(m, n)
        case = f"mapping/{case}"
        c.put(case, mapping__input=file_sha(model), mapping__map=format_map(sorted(r.pairs, key=lambda p: p[1])), mapping__rmsd=round(float(r.complex_rmsd), 6),
              mapping__optimal=r.mapping["optimal"], mapping__method=r.mapping["method"], mapping__equivalent=r.mapping["equivalent"],
              mapping__lddt=float(compute_ca_lddt(m, n, r.pairs).complex_lddt))
        if small and case.endswith(("/permuted", "/misplaced")):
            batches.append((case, native, model, truth))

    # USalign, batch analysis and the corrected export, through the same requests as the user interface
    if not small and len([x for x in full[0] if cases._has_ca(x)]):
        c.not_run[f"{code}/usalign and corrected export"] = f"more than {USALIGN_LIMIT} atoms"
    for case, native, model, _ in batches:
        folder = work / "pair"
        folder.mkdir(exist_ok=True)
        nat, mod = folder / f"{code}.cif", folder / f"fold_{code.lower()}_model_0.cif"
        nat.write_bytes(native.read_bytes())
        mod.write_bytes(model.read_bytes())
        reply = client.post("/api/batch", json={"source_type": "files", "paths": [str(nat), str(mod)], "run_async": False, "metrics": ["tm", "lddt"]})
        job = reply.json()["job_id"]
        pair = client.get(f"/api/jobs/{job}").json()["results"][0]
        if pair["status"] != "ok" or pair["complex_tm"] is None:
            raise RuntimeError(f"{case}: {pair['error'] or pair['warnings']}")
        case = "usalign/" + case.split("/", 1)[1]
        c.put(case, usalign__tm=float(pair["complex_tm"]), usalign__rmsd=round(float(pair["complex_rmsd"]), 6), usalign__map=pair["tm_chain_mapping"], usalign__topology=(pair["topology"] or {}).get("status"))
        for ch in pair["chains"]:
            c.put(case, **{f"usalign__tm_{ch['native_chain']}": float(ch["tm_score"])})
        out = folder / "corrected.cif"
        r = client.post("/api/viewer/corrected-model", json={"job_id": job, "pair_id": pair["pair_id"], "output_path": str(out), "format": "cif"}).json()
        before, after = gemmi.read_structure(str(mod)), gemmi.read_structure(str(out))
        moved = max(abs(p - q) for x, y in zip((a for ch in before[0] for q in ch for a in q), (a for ch in after[0] for q in ch for a in q)) for p, q in zip(x.pos.tolist(), y.pos.tolist()))
        c.put(case, export__largest_move=float(moved), export__chains=json.dumps([ch.name for ch in after[0]]), export__subunits_moved=r["correction"]["subunits_moved"],
              export__quaternary_mismatch=r["correction"]["quaternary_mismatch"], export__operation=r["correction"]["operation"], export__same_atoms=before[0].count_atom_sites() == after[0].count_atom_sites())


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("data", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="*", default=[])
    args = ap.parse_args()
    args.data, args.out = args.data.resolve(), args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    warnings.simplefilter("ignore")
    os.environ.setdefault("EUMBRA_DATA_DIR", str(ROOT / ".native_validation" / "data"))
    from fastapi.testclient import TestClient
    import cases
    from backend.app import create_app
    from backend.config import load_config
    from backend.core.structure_io import load_structure_bytes
    from backend.engines.dssp import DSSP_ENGINE
    from backend.engines.molprobity import PROBE_ENGINE, REDUCE_ENGINE
    from backend.engines.usalign import USALIGN_ENGINE

    panel = json.loads((HERE / "panel.json").read_text(encoding="utf-8"))
    codes = [k for k in panel if not args.only or k in args.only]
    tools = {}
    for name, engine in dict(usalign=USALIGN_ENGINE, mkdssp=DSSP_ENGINE, reduce=REDUCE_ENGINE, probe=PROBE_ENGINE).items():
        status = engine.detect(load_config())
        if not status.found:
            sys.exit(f"{name} was not found. Run the 'tools' step first; the scientific check needs it.")
        tools[name] = dict(path=str(status.path), version=status.version)
    sys.addaudithook(offline_hook)
    c, begin = Collector(), time.time()
    client = TestClient(create_app())
    with tempfile.TemporaryDirectory(prefix="eumbra-native-", ignore_cleanup_errors=True) as td:
        work = Path(td)
        ubq = load_structure_bytes(gzip.decompress((args.data / "1ubq.cif.gz").read_bytes()), "1UBQ.cif").gemmi_structure
        list(cases.lddt_cases("1UBQ", ubq, work))
        foreign = cases.protein(work / "1UBQ.native.cif")[0]["A"].clone()
        prediction_check(c, client, args.data / "1ubq.cif.gz")
        for code in codes:
            path = args.data / f"{code.lower()}.cif.gz"
            t = time.time()
            structure_checks(c, client, code, path, panel[code], work)
            half = time.time()
            derived_checks(c, client, code, path, foreign, work)
            c.seconds[code] = [round(half - t, 1), round(time.time() - half, 1)]
            print(f"{code}: analyses {half - t:.0f} s, derived cases {time.time() - half:.0f} s", flush=True)
            for f in work.glob(f"{code}.*.cif"):
                if code != "1UBQ":
                    f.unlink()
    if blocked:
        sys.exit(f"Python tried to reach other computers: {sorted(set(blocked))}")
    import gemmi
    import numpy
    import scipy
    import Bio

    meta = dict(platform=platform.platform(), machine=platform.machine(), python=platform.python_version(),
                packages=dict(numpy=numpy.__version__, scipy=scipy.__version__, gemmi=gemmi.__version__, biopython=Bio.__version__),
                tools=tools, structures=codes, partial=bool(args.only), not_run=c.not_run, seconds=c.seconds, total_seconds=round(time.time() - begin), python_offline=True, peak_memory_mb=peak_memory_mb())
    text = json.dumps(dict(meta=meta, values=c.values), indent=0, ensure_ascii=False)
    (args.out / "science_values.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    with gzip.open(args.out / "science_details.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(c.details, fh)
    print(f"{len(c.values)} values in {meta['total_seconds']} s")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
