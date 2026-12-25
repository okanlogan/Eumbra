"""Aggressive stress tests and bug-hunting suite for Phase 1 features & edge cases."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import gzip
import io
import json
from pathlib import Path
import shutil
import tarfile
import time
import zipfile

import gemmi
import httpx
import numpy as np
import openpyxl
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import get_bin_dir, load_config
from backend.core.analyzer import analyze_structure_pair
from backend.core.archives import safe_extract_archive
from backend.core.editor import EditorSessionStore
from backend.core.export import ALL_DATA_COLUMNS, export_csv, export_latex, export_markdown, export_xlsx
from backend.core.jobs import BatchJob, ChainResult, PairResult
from backend.core.matcher import StructurePair
from backend.core.pae import PAEError, parse_pae_json
from backend.core.plots import compute_ca_deviation, compute_plddt_summary
from backend.core.structure_io import StructureError, load_structure
from backend.engines.lddt import compute_ca_lddt
from backend.engines.sasa import compute_sasa
from backend.engines.usalign import USALIGN_ENGINE
from backend.tests import structgen as sg


def _pdb_atom_lines(st: gemmi.Structure) -> list[str]:
    return [
        ln
        for ln in st.make_pdb_string().splitlines()
        if ln.startswith(("ATOM  ", "HETATM", "TER   "))
    ]


def _make_chain(cid: str, length: int, seed: int) -> sg.Chain:
    chains, _, _ = sg.oligomer(1, length, seed=seed)
    return sg.transform_chain(chains[0], np.eye(3), np.zeros(3), name=cid)


def _jitter_transform_chain(
    ch: sg.Chain,
    R: np.ndarray,
    t: np.ndarray,
    *,
    name: str | None = None,
    noise: float = 0.0,
    rng: np.random.Generator | None = None,
) -> sg.Chain:
    out = sg.transform_chain(ch, R, t, name=name)
    if noise > 0.0 and rng is not None:
        for r in out.residues:
            shift = rng.normal(0.0, noise, size=3)
            r.atoms = [(a, xyz + shift, alt, occ) for a, xyz, alt, occ in r.atoms]
    return out


def _make_messy_complex_cif_and_pdb(seed: int = 999) -> tuple[str, str]:
    """Build a messy heteromer with 2-char chain IDs, missing residues, insertion codes,
    altlocs (A/B), and HETATM ligands + water."""
    ch1 = _make_chain("A", 35, seed=seed)
    ch2 = _make_chain("B", 35, seed=seed + 1)
    # Offset chain 2 away from chain 1 so interface/no-clash is clean
    ch2 = sg.transform_chain(ch2, np.eye(3), np.array([25.0, 0.0, 0.0]), name="B")

    # Apply messy features on clones: missing residues, insertion codes, altlocs, ligands
    st = sg.build([[ch1, ch2]])
    st.name = "MESSY"
    model = st[0]
    # Rename chain B -> B1 (2-char chain ID -> requires mmCIF lossless)
    model[1].name = "B1"

    # Insert an insertion code residue and delete residue 10 (missing internal residue)
    if len(model[0]) > 15:
        model[0][5].seqid.icode = "A"
        model[0][6].seqid.num = model[0][5].seqid.num
        model[0][6].seqid.icode = "B"
        del model[0][10]

    # Add altloc A/B to residue 0 CA
    ca = model[0][0].find_atom("CA", "\0")
    if ca is not None:
        ca.altloc = "A"
        ca.occ = 0.65
        ca2 = ca.clone()
        ca2.altloc = "B"
        ca2.occ = 0.35
        ca2.pos = gemmi.Position(ca.pos.x + 0.15, ca.pos.y, ca.pos.z)
        model[0][0].add_atom(ca2)

    # Add a HETATM ligand and water
    lig = gemmi.Residue()
    lig.name = "ATP"
    lig.seqid = gemmi.SeqId(901, " ")
    lig.het_flag = "H"
    a_lig = gemmi.Atom()
    a_lig.name = "PG"
    a_lig.element = gemmi.Element("P")
    a_lig.pos = gemmi.Position(12.0, 4.0, 4.0)
    a_lig.occ = 1.0
    a_lig.b_iso = 45.0
    lig.add_atom(a_lig)
    model[0].add_residue(lig)

    wat = gemmi.Residue()
    wat.name = "HOH"
    wat.seqid = gemmi.SeqId(950, " ")
    wat.het_flag = "H"
    a_w = gemmi.Atom()
    a_w.name = "O"
    a_w.element = gemmi.Element("O")
    a_w.pos = gemmi.Position(15.0, 15.0, 15.0)
    wat.add_atom(a_w)
    model[0].add_residue(wat)

    # Perturbed model copy in PDB/mmCIF (delete 1 N-term residue to simulate terminal trim)
    st_mod = sg.build([[
        sg.transform_chain(ch1, sg.rot([0.2, 0.9, -0.3], 35), np.array([10, -5, 7]), name="B"),
        sg.transform_chain(ch2, sg.rot([0.2, 0.9, -0.3], 35), np.array([10, -5, 7]), name="A"),
    ]])
    del st_mod[0][0][0]
    st_mod[0][0].name = "9"  # numeric chain ID

    return st.make_mmcif_document().as_string(), st_mod.make_mmcif_document().as_string()


def test_monomer_sasa_zero_and_lddt_bounds(tmp_path: Path):
    """Single-chain monomer must yield exact delta-SASA == 0.0 without div-by-zero, and bounded lDDT."""
    ch_nat = _make_chain("A", 40, seed=11)
    R = sg.rot([1, 2, 3], 72)
    t = np.array([40.0, -12.0, 8.0])
    ch_mod = _jitter_transform_chain(ch_nat, R, t, name="X", noise=0.4, rng=np.random.default_rng(7))
    nat_p = tmp_path / "1mno.pdb"
    mod_p = tmp_path / "fold_1mno_af_model_0.cif"
    nat_p.write_text(sg.build([[ch_nat]]).make_pdb_string(), encoding="utf-8")
    mod_p.write_text(sg.build([[ch_mod]]).make_mmcif_document().as_string(), encoding="utf-8")

    n_loaded = load_structure(nat_p)
    m_loaded = load_structure(mod_p)
    sasa = compute_sasa(m_loaded, n_loaded, tmp_path / "sasa_work")
    assert sasa.native.interface_sasa == 0.0
    assert sasa.model.interface_sasa == 0.0
    assert sasa.native.norm_interface_sasa == 0.0
    assert sasa.model.norm_interface_sasa == 0.0
    assert sasa.native.complex_sasa > 100.0

    lddt = compute_ca_lddt(m_loaded.analysis_structure, n_loaded.analysis_structure, [("X", "A")])
    assert lddt.complex_lddt is not None
    assert 0.5 < lddt.complex_lddt <= 1.0
    assert lddt.per_chain_lddt_mean is not None


@pytest.mark.parametrize("n_chains", [6, 8, 12])
def test_multimodel_biological_assembly_6_to_12_chains(tmp_path: Path, n_chains: int):
    """Multi-MODEL .pdb1 / .pdb1.gz biological assemblies with 6, 8, 12 chains preserve all subunits
    and compute interface delta-SASA & C-alpha lDDT cleanly."""
    chains, _, _ = sg.oligomer(n_chains, 30, seed=500 + n_chains, spacing=8.0)
    # Pack 2 chains per MODEL inside .pdb1.gz with colliding chain IDs A, B across every MODEL
    lines = ["HEADER    MULTIMODEL ASSEMBLY STRESS"]
    mdl_idx = 0
    for i in range(0, len(chains), 2):
        mdl_idx += 1
        chunk = []
        for slot_i, c in enumerate(chains[i : i + 2]):
            chunk.append(sg.transform_chain(c, np.eye(3), np.zeros(3), name=chr(ord("A") + slot_i)))
        st_part = sg.build([chunk])
        lines.append(f"MODEL     {mdl_idx:4d}")
        lines.extend(_pdb_atom_lines(st_part))
        lines.append("ENDMDL")
    lines.append("END\n")

    asm_path = tmp_path / f"6m{n_chains:02d}.pdb1.gz"
    asm_path.write_bytes(gzip.compress("\n".join(lines).encode("utf-8")))

    loaded = load_structure(asm_path)
    assert len(loaded.analysis_structure) == 1
    assert len(loaded.analysis_structure[0]) == n_chains

    # Slightly noisy rotated model in mmCIF
    R = sg.rot([0.3, -0.5, 0.8], 63.0)
    rng = np.random.default_rng(100 + n_chains)
    mod_chains = [
        _jitter_transform_chain(
            chains[(j + 1) % n_chains],
            R,
            np.array([15.0, 20.0, -5.0]),
            name=chains[j].name,
            noise=0.15,
            rng=rng,
        )
        for j in range(n_chains)
    ]
    mod_path = tmp_path / f"fold_6m{n_chains:02d}_af_model_0.cif"
    mod_path.write_text(sg.build([mod_chains]).make_mmcif_document().as_string(), encoding="utf-8")
    mod_loaded = load_structure(mod_path)

    # Pair in shifted cyclic order and evaluate lDDT + interface delta-SASA
    pairs = [(mod_chains[j].name, loaded.analysis_structure[0][(j + 1) % n_chains].name) for j in range(n_chains)]
    lddt = compute_ca_lddt(mod_loaded.analysis_structure, loaded.analysis_structure, pairs)
    assert lddt.complex_lddt is not None and lddt.complex_lddt > 0.85

    if n_chains == 6:
        sasa = compute_sasa(mod_loaded, loaded, tmp_path / "sasa6")
        assert sasa.native.interface_sasa > 0.0
        assert sasa.model.interface_sasa > 0.0


def test_messy_chains_icodes_altlocs_hetatms_end_to_end(tmp_path: Path):
    """2-char & numeric chain IDs, insertion codes, missing residues, altlocs, HETATMs survive analysis."""
    nat_cif, mod_cif = _make_messy_complex_cif_and_pdb()
    nat_p = tmp_path / "2msy.cif"
    mod_p = tmp_path / "fold_2msy_af_model_0.cif"
    nat_p.write_text(nat_cif, encoding="utf-8")
    mod_p.write_text(mod_cif, encoding="utf-8")

    cfg = load_config()
    if USALIGN_ENGINE.find_executable(cfg)[0] is None:
        pytest.skip("USalign binary not available")

    pair = StructurePair(
        pair_id="p_messy",
        category="Messy",
        pdb_id="2msy",
        native_path=nat_p,
        model_path=mod_p,
    )
    res = analyze_structure_pair(pair, tmp_path / "work", cfg)
    assert res.status == "ok"
    assert res.chain_count == 2
    assert res.complex_lddt is not None and 0.0 <= res.complex_lddt <= 1.0
    assert res.native_interface_sasa is not None
    assert res.model_interface_sasa is not None


def test_large_10k_plus_atom_complex_performance(tmp_path: Path):
    """Benchmark 10,000+ atom / 8-chain complex: C-alpha lDDT, deviation, and analysis finish fast."""
    # ~260 residues * 5 backbone/CB atoms * 8 chains = ~10,400 atoms
    chains, _, _ = sg.oligomer(8, 260, seed=777)
    st_nat = sg.build([chains])
    total_atoms = sum(len(r) for ch in st_nat[0] for r in ch)
    assert total_atoms >= 10000, f"Expected >=10000 atoms, got {total_atoms}"

    R = sg.rot([0.7, 0.2, -0.6], 55.0)
    rng = np.random.default_rng(777)
    mod_chains = [
        _jitter_transform_chain(c, R, np.array([-30.0, 12.0, 9.0]), name=c.name, noise=0.25, rng=rng)
        for c in reversed(chains)
    ]
    st_mod = sg.build([mod_chains])

    t0 = time.perf_counter()
    pairs = [(c.name, c.name) for c in chains]
    lddt = compute_ca_lddt(st_mod, st_nat, pairs)
    dev = compute_ca_deviation(st_nat, st_mod, fit=True)
    dt = time.perf_counter() - t0

    assert lddt.aligned_ca >= 2000
    assert lddt.complex_lddt is not None and lddt.complex_lddt > 0.8
    assert dev["total_residues"] >= 2000
    assert dev["rmsd"] < 1.0
    assert dt < 20.0, f"10k+ atom lDDT + Ca deviation took too long: {dt:.2f}s"


def test_corrupt_malformed_and_non_coordinate_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Graceful failures across truncated structures, corrupt archives, empty archives, non-coords."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    client = TestClient(app)

    # Truncated / garbage PDB & CIF & corrupt GZ
    bad_pdb = tmp_path / "trunc.pdb"
    bad_pdb.write_text("HEADER    TRUNCATED NO ATOMS\n", encoding="utf-8")
    with pytest.raises(StructureError):
        load_structure(bad_pdb)

    corrupt_gz = tmp_path / "bad.cif.gz"
    corrupt_gz.write_bytes(b"\x1f\x8bnot-actually-gzip")
    with pytest.raises(StructureError):
        load_structure(corrupt_gz)

    fasta_f = tmp_path / "seq.fasta"
    fasta_f.write_text(">1ABC_A\nACDEFGHIKLMNPQRSTVWY\n", encoding="utf-8")
    with pytest.raises(StructureError, match="FASTA"):
        load_structure(fasta_f)

    pdf_f = tmp_path / "val.pdf"
    pdf_f.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n")
    with pytest.raises(StructureError, match="PDF"):
        load_structure(pdf_f)

    # Corrupt tar.gz and empty zip via Batch API -> clean 400 (never 500)
    corrupt_targz = tmp_path / "broken.tar.gz"
    corrupt_targz.write_bytes(b"corrupt tar gz bytes")
    r_bad_arch = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(corrupt_targz), "run_async": False},
    )
    assert r_bad_arch.status_code == 400

    empty_zip = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty_zip, "w"):
        pass
    r_empty = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(empty_zip), "run_async": False},
    )
    assert r_empty.status_code == 400

    # Path traversal in tar.gz
    trav = tmp_path / "evil.tar.gz"
    with tarfile.open(trav, "w:gz") as tf:
        info = tarfile.TarInfo("../../escaped.pdb")
        data = b"ATOM\n"
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    r_trav = client.post(
        "/api/batch",
        json={"source_type": "archive", "path": str(trav), "run_async": False},
    )
    assert r_trav.status_code == 400
    assert not (tmp_path / "escaped.pdb").exists()


def test_pae_rejects_duplicate_and_invalid_values_preserves_direction():
    data = {"residue1": [1, 1, 2, 2], "residue2": [1, 2, 1, 2], "distance": [0, 1.123456, 2, 0]}
    result = parse_pae_json(json.dumps(data))
    assert result["matrix"] == [[0, 1.123456], [2, 0]]
    assert result["mean_pae"] == pytest.approx(3.123456 / 4)
    for bad in [
        dict(data, max_predicted_aligned_error=-1), dict(data, max_predicted_aligned_error=True),
        dict(data, max_predicted_aligned_error=10**500),
        dict(data, residue1=[1, 1, 1, 2]), dict(data, residue2=[1, 2, 1.5, 2]),
        dict(data, distance=[0, 1, -1, 0]), dict(data, residue2=[True, 2, 1, 2]),
        {"pae": [[-1]]}, {"pae": [[True]]}, {"pae": [["3"]]}, [data, data],
    ]:
        with pytest.raises(PAEError):
            parse_pae_json(json.dumps(bad))


def test_pae_json_stress_all_schemas_and_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Stress PAE parser and API with AF2, AF3, sparse triplets, downsampling, NaN/Inf, malformed, oversized."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    client = TestClient(app)

    # 1. AF3 multi-chain + downsampling on 700x700 matrix
    n_big = 700
    rng = np.random.default_rng(42)
    mat_big = np.round(rng.uniform(0.0, 28.0, size=(n_big, n_big)), 2).tolist()
    af3_payload = json.dumps({
        "pae": mat_big,
        "token_chain_ids": ["A"] * 350 + ["B"] * 350,
    })
    parsed_big = parse_pae_json(af3_payload, expected_residues=400)
    assert parsed_big["schema"] == "af3"
    assert parsed_big["length"] == 700
    assert parsed_big["display_dim"] <= 450
    assert len(parsed_big["chain_boundaries"]) == 2
    assert parsed_big["length_mismatch_warning"] is not None

    # 2. Corrupt / malformed / NaN / oversized PAE payloads -> HTTP 400
    for bad in [
        b"",
        b"{not json",
        b"{}",
        json.dumps({"pae": []}).encode(),
        json.dumps({"pae": [[0.0, 1.0], [1.0]]}).encode(),
        b'{"pae": [[0.0, NaN], [1.0, 0.0]]}',
        json.dumps({"pae": "not a list"}).encode(),
    ]:
        r = client.post(
            "/api/analysis/pae",
            files={"file": ("bad_pae.json", bad, "application/json")},
        )
        assert r.status_code == 400, f"Expected 400 for {bad!r}, got {r.status_code}"

    with pytest.raises(PAEError, match="size limit"):
        parse_pae_json(b"x" * 1024, max_bytes=128)


def test_exports_csv_xlsx_markdown_latex_stress(tmp_path: Path):
    """Verify Excel, CSV, Markdown, and LaTeX exports handle metrics, lDDT, special chars, and errors."""
    job = BatchJob(
        job_id="stress1",
        source_label="Set_A & B % test",
        work_dir=tmp_path,
        status="completed",
        total=2,
        completed=2,
        results=[
            PairResult(
                pair_id="p1",
                category="Cat_1 & #1",
                pdb_id="8WWE",
                native_path="8wwe.pdb1",
                model_path="fold_8wwe.cif",
                status="ok",
                chain_count=4,
                complex_tm=0.981,
                per_chain_tm_mean=0.992,
                per_chain_tm_list="0.992/0.992",
                complex_rmsd=0.84,
                complex_pruned_rmsd=0.71,
                per_chain_rmsd_mean=0.52,
                per_chain_rmsd_list="0.50/0.54",
                complex_lddt=0.915,
                per_chain_lddt_mean=0.931,
                per_chain_lddt_list="0.930/0.932",
                native_complex_sasa=14200.0,
                model_complex_sasa=14350.0,
                native_per_chain_sasa_mean=4200.0,
                model_per_chain_sasa_mean=4250.0,
                native_interface_sasa=1300.0,
                model_interface_sasa=1280.0,
                native_norm_interface_sasa=0.0915,
                chain_mapping="B->A;A->B",
                rmsd_chain_mapping="B->A;A->B",
                chains=[ChainResult(model_chain="B", native_chain="A", tm_score=0.992, rmsd=0.50, lddt=0.930)],
            ),
            PairResult(
                pair_id="p2",
                category="Cat_1 & #1",
                pdb_id="9ERR",
                native_path="9err.pdb",
                model_path="9err_m.pdb",
                status="error",
                error="corrupt_file & failure",
                chain_count=0,
            ),
        ],
    )

    xlsx_p = export_xlsx(job, tmp_path / "out.xlsx")
    wb = openpyxl.load_workbook(xlsx_p)
    assert {"All_Data", "Per_Chain", "Category_Summary"}.issubset(set(wb.sheetnames))
    all_headers = [c.value for c in wb["All_Data"][1]]
    assert all_headers == ALL_DATA_COLUMNS
    assert "Complex_lDDT" in all_headers and "Per_Chain_lDDT" in all_headers

    csv_p = export_csv(job, tmp_path / "out.csv")
    assert "Complex_lDDT" in csv_p.read_text(encoding="utf-8")

    md = export_markdown(job, tmp_path / "out.md")
    assert "Complex lDDT" in md and "0.915" in md and "Native ΔSASA" in md and "ERROR:" in md

    tex = export_latex(job, tmp_path / "out.tex")
    assert r"\toprule" in tex and r"Cat\_1 \& \#1" in tex and r"8WWE" in tex and r"\bottomrule" in tex


def test_fetch_endpoint_stress_rcsb_alphafold_and_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Test case-insensitive PDB fetch (bioassembly1 vs asymmetric), AlphaFold DB + PAE, 404, 504 timeout."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    client = TestClient(app)

    chains, _, _ = sg.oligomer(2, 16, seed=88)
    asm_pdb1 = "\n".join([
        "HEADER    MOCK BIOASM",
        "MODEL        1",
        *_pdb_atom_lines(sg.build([[sg.transform_chain(chains[0], np.eye(3), np.zeros(3), name="A")]])),
        "ENDMDL",
        "MODEL        2",
        *_pdb_atom_lines(sg.build([[sg.transform_chain(chains[1], np.eye(3), np.zeros(3), name="A")]])),
        "ENDMDL",
        "END",
    ]) + "\n"
    asym_cif = sg.build([[chains[0]]]).make_mmcif_document().as_string()
    af_cif = sg.build([[chains[0]]]).make_mmcif_document().as_string()
    af_pae = json.dumps([{"predicted_aligned_error": np.zeros((16, 16)).tolist()}]).encode("utf-8")

    class _MockResp:
        def __init__(self, status_code: int, content: bytes):
            self.status_code = status_code
            self.content = content
            self.text = content.decode("utf-8", errors="ignore")

        def json(self):
            return json.loads(self.text)

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=None, response=None)  # type: ignore[arg-type]

    def fake_get(url: str, **_kwargs):
        if url.endswith("8WWE.pdb1.gz"):
            return _MockResp(200, gzip.compress(asm_pdb1.encode("utf-8")))
        if url.endswith("8WWE-assembly1.cif.gz"):
            return _MockResp(404, b"")
        if url.endswith("8WWE.cif.gz"):
            return _MockResp(200, gzip.compress(asym_cif.encode("utf-8")))
        if "alphafold.ebi.ac.uk/api/prediction/P00533" in url:
            return _MockResp(
                200,
                json.dumps([
                    {
                        "entryId": "AF-P00533-F1",
                        "cifUrl": "https://mock.af/AF-P00533-F1.cif",
                        "paeDocUrl": "https://mock.af/AF-P00533-F1_pae.json",
                        "organismScientificName": "Homo sapiens",
                        "gene": "EGFR",
                    }
                ]).encode("utf-8"),
            )
        if url == "https://mock.af/AF-P00533-F1.cif":
            return _MockResp(200, af_cif.encode("utf-8"))
        if url == "https://mock.af/AF-P00533-F1_pae.json":
            return _MockResp(200, af_pae)
        if "9TIM" in url:
            raise httpx.ReadTimeout("simulated timeout")
        if "9ERR" in url:
            raise httpx.ConnectError("simulated disconnect")
        return _MockResp(404, b"")

    monkeypatch.setattr(httpx, "get", fake_get)

    # 1. Case-insensitive bioassembly1 fallback to .pdb1.gz preserves all 2 assembly chains
    r_asm = client.get("/api/fetch", params={"query": "8wwe", "source": "rcsb", "assembly": "assembly1"})
    assert r_asm.status_code == 200, r_asm.text
    d_asm = r_asm.json()
    assert d_asm["id"] == "8WWE" and d_asm["assembly"] == "assembly1"
    st_back = gemmi.read_pdb_string(d_asm["data"]) if d_asm["format"] == "pdb" else gemmi.make_structure_from_block(gemmi.cif.read_string(d_asm["data"])[0])
    assert len(st_back[0]) == 2

    # 2. Asymmetric unit returns 1 chain
    r_asym = client.get("/api/fetch", params={"query": "8wwe", "source": "rcsb", "assembly": "asymmetric"})
    assert r_asym.status_code == 200
    assert r_asym.json()["assembly"] == "asymmetric"

    # 3. AlphaFold DB auto-fetches CIF + PAE JSON
    r_af = client.get("/api/fetch", params={"query": "p00533"})
    assert r_af.status_code == 200, r_af.text
    d_af = r_af.json()
    assert d_af["source"] == "AlphaFold DB" and d_af["pae"] is not None and d_af["pae"]["length"] == 16

    # 4. Invalid query -> 400, Missing -> 404, Timeout -> 504, Network -> 502
    assert client.get("/api/fetch", params={"query": "!bad!"}).status_code == 400
    assert client.get("/api/fetch", params={"query": "1ZZZ"}).status_code == 404
    assert client.get("/api/fetch", params={"query": "9TIM"}).status_code == 504
    assert client.get("/api/fetch", params={"query": "9ERR"}).status_code == 502


def test_concurrent_api_stress_sessions_batch_convert_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Fire simultaneous batch jobs, editor opens, C-alpha deviation, PAE parses, conversions, and exports."""
    usalign_exe, _ = USALIGN_ENGINE.find_executable(load_config())
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    if usalign_exe is not None and USALIGN_ENGINE.find_executable()[0] is None:
        shutil.copy2(usalign_exe, get_bin_dir() / usalign_exe.name)
    app = create_app()
    client = TestClient(app)

    chains, _, _ = sg.oligomer(2, 24, seed=404)
    st_nat = sg.build([chains])
    R = sg.rot([0.1, 0.8, 0.5], 30)
    mod_chains = [sg.transform_chain(c, R, np.array([5, -4, 3]), name=c.name) for c in chains]
    st_mod = sg.build([mod_chains])
    nat_pdb = st_nat.make_pdb_string()
    mod_cif = st_mod.make_mmcif_document().as_string()

    # Seed one completed batch job for concurrent exports + concurrent superpose/CA deviation
    arch = tmp_path / "conc.tar.gz"
    with tarfile.open(arch, "w:gz") as tf:
        for nm, txt in [
            ("G1/4con.pdb", nat_pdb),
            ("G1/fold_4con_af_model_0.cif", mod_cif),
        ]:
            b = txt.encode("utf-8")
            ti = tarfile.TarInfo(nm)
            ti.size = len(b)
            tf.addfile(ti, io.BytesIO(b))

    rb = client.post("/api/batch", json={"source_type": "archive", "path": str(arch), "run_async": False})
    assert rb.status_code == 200, rb.text
    job_id = rb.json()["job_id"]

    # Seed two editor sessions for concurrent C-alpha deviation & pLDDT calls
    s1 = client.post("/api/editor/from-text", json={"name": "nat", "data": nat_pdb, "format": "pdb"}).json()["session_id"]
    s2 = client.post("/api/editor/from-text", json={"name": "mod", "data": mod_cif, "format": "cif"}).json()["session_id"]

    conv_src = tmp_path / "conv_in.pdb"
    conv_src.write_text(nat_pdb, encoding="utf-8")
    conv_out = tmp_path / "conv_out"
    pae_bytes = json.dumps({"pae": np.zeros((48, 48)).tolist()}).encode("utf-8")

    def worker(idx: int) -> None:
        r1 = client.post("/api/export/markdown", json={"job_id": job_id})
        assert r1.status_code == 200 and "4con" in r1.json()["content"]
        r2 = client.post("/api/export/latex", json={"job_id": job_id})
        assert r2.status_code == 200 and "4con" in r2.json()["content"]
        r3 = client.post("/api/export/csv", json={"job_id": job_id})
        assert r3.status_code == 200
        r4 = client.post(
            "/api/analysis/ca-deviation",
            json={"native_sid": s1, "model_sid": s2, "fit": True},
        )
        assert r4.status_code == 200 and r4.json()["rmsd"] < 0.05
        r5 = client.get(f"/api/analysis/{s1}/plddt")
        assert r5.status_code == 200 and r5.json()["mean_plddt"] is None
        r6 = client.post(
            "/api/analysis/pae",
            files={"file": (f"p_{idx}.json", pae_bytes, "application/json")},
            data={"session_id": s1},
        )
        assert r6.status_code == 200 and r6.json()["length"] == 48
        r7 = client.post(
            "/api/convert",
            json={
                "paths": [str(conv_src)],
                "target_format": "cif",
                "decompress_only": False,
                "output_dir": str(conv_out / f"w{idx}"),
            },
        )
        assert r7.status_code == 200 and r7.json()["succeeded"] == 1

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(worker, i) for i in range(16)]
        for f in futs:
            f.result()


def _first_ca_by_chain(data: str, fmt: str) -> dict[str, tuple[float, float, float]]:
    st = (
        gemmi.make_structure_from_block(gemmi.cif.read_string(data)[0])
        if fmt.lower() in {"cif", "mmcif"}
        else gemmi.read_pdb_string(data)
    )
    out: dict[str, tuple[float, float, float]] = {}
    for ch in st[0]:
        for r in ch:
            ca = r.find_atom("CA", "*")
            if ca is not None:
                out[ch.name] = (round(ca.pos.x, 3), round(ca.pos.y, 3), round(ca.pos.z, 3))
                break
    return out


def test_rename_chains_swap_cycle_order_and_undo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """2-way swap (A<->B), 3-way cycle (A->B->C->A), chain ordering preservation, and undo restore."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    client = TestClient(app)

    chains, _, _ = sg.oligomer(3, 12, seed=611)
    st = sg.build([chains])
    pdb_text = st.make_pdb_string()

    r_open = client.post("/api/editor/from-text", json={"name": "tri", "data": pdb_text, "format": "pdb"})
    assert r_open.status_code == 200, r_open.text
    s0 = r_open.json()
    sid = s0["session_id"]
    ca0 = _first_ca_by_chain(s0["data"], s0["format"])
    assert [c["name"] for c in s0["chains"]] == ["A", "B", "C"]

    # 2-way atomic swap A <-> B
    r_swap = client.post(f"/api/editor/{sid}/rename-chains", json={"mapping": {"A": "B", "B": "A"}})
    assert r_swap.status_code == 200, r_swap.text
    s1 = r_swap.json()
    assert [c["name"] for c in s1["chains"]] == ["A", "B", "C"]
    assert s1["counts"]["atoms"] == s0["counts"]["atoms"]
    ca1 = _first_ca_by_chain(s1["data"], s1["format"])
    assert ca1["A"] == ca0["B"] and ca1["B"] == ca0["A"] and ca1["C"] == ca0["C"]

    # 3-way cyclic permutation A -> B -> C -> A on swapped state
    r_cyc = client.post(
        f"/api/editor/{sid}/rename-chains",
        json={"mapping": {"A": "B", "B": "C", "C": "A"}},
    )
    assert r_cyc.status_code == 200, r_cyc.text
    s2 = r_cyc.json()
    assert [c["name"] for c in s2["chains"]] == ["A", "B", "C"]
    ca2 = _first_ca_by_chain(s2["data"], s2["format"])
    assert ca2["B"] == ca1["A"] and ca2["C"] == ca1["B"] and ca2["A"] == ca1["C"]

    # Undo cycle -> back to s1, undo swap -> back to original ca0
    u1 = client.post(f"/api/editor/{sid}/undo").json()
    assert _first_ca_by_chain(u1["data"], u1["format"]) == ca1
    u2 = client.post(f"/api/editor/{sid}/undo").json()
    assert _first_ca_by_chain(u2["data"], u2["format"]) == ca0


def test_rename_chains_12chain_pdb1_permutation_save_reload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Full 12-chain cyclic permutation on multi-MODEL .pdb1, save as PDB & CIF, reload and verify."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    client = TestClient(app)

    chains, _, _ = sg.oligomer(12, 10, seed=622, spacing=8.0)
    lines = ["HEADER    TWELVE MER ASSEMBLY"]
    for idx in range(0, len(chains), 2):
        mdl_num = idx // 2 + 1
        chunk = [
            sg.transform_chain(chains[idx], np.eye(3), np.zeros(3), name="A"),
            sg.transform_chain(chains[idx + 1], np.eye(3), np.zeros(3), name="B"),
        ]
        lines.append(f"MODEL     {mdl_num:4d}")
        lines.extend(_pdb_atom_lines(sg.build([chunk])))
        lines.append("ENDMDL")
    lines.append("END\n")

    asm_path = tmp_path / "7twv.pdb1"
    asm_path.write_text("\n".join(lines), encoding="utf-8")

    r_open = client.post("/api/editor/open", json={"path": str(asm_path)})
    assert r_open.status_code == 200, r_open.text
    s0 = r_open.json()
    sid = s0["session_id"]
    orig_names = [c["name"] for c in s0["chains"]]
    assert len(orig_names) == 12
    ca0 = _first_ca_by_chain(s0["data"], s0["format"])

    # Full cyclic permutation of all 12 chains
    perm_map = {orig_names[i]: orig_names[(i + 1) % 12] for i in range(12)}
    r_perm = client.post(f"/api/editor/{sid}/rename-chains", json={"mapping": perm_map})
    assert r_perm.status_code == 200, r_perm.text
    s1 = r_perm.json()
    assert [c["name"] for c in s1["chains"]] == orig_names
    assert s1["counts"]["atoms"] == s0["counts"]["atoms"]

    # Save to both PDB and CIF and reopen to verify zero corruption
    pdb_out = tmp_path / "renamed_12mer.pdb"
    cif_out = tmp_path / "renamed_12mer.cif"
    assert client.post(f"/api/editor/{sid}/save", json={"path": str(pdb_out), "format": "pdb"}).status_code == 200
    assert client.post(f"/api/editor/{sid}/save", json={"path": str(cif_out), "format": "cif"}).status_code == 200

    for saved_file in (pdb_out, cif_out):
        reopened = client.post("/api/editor/open", json={"path": str(saved_file)}).json()
        assert [c["name"] for c in reopened["chains"]] == orig_names
        assert reopened["counts"]["atoms"] == s0["counts"]["atoms"]
        ca_re = _first_ca_by_chain(reopened["data"], reopened["format"])
        for old_ch, new_ch in perm_map.items():
            assert ca_re[new_ch] == pytest.approx(ca0[old_ch], abs=0.02)


def test_rename_chains_hostile_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Reject duplicates, colliding non-swapped targets, empty/bad chars, unknown sources without corrupting session."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    client = TestClient(app)

    chains, _, _ = sg.oligomer(3, 8, seed=633)
    s0 = client.post(
        "/api/editor/from-text",
        json={"name": "tri_h", "data": sg.build([chains]).make_pdb_string(), "format": "pdb"},
    ).json()
    sid = s0["session_id"]

    bad_payloads = [
        {"A": "B", "B": "B"},   # duplicate target
        {"A": "B"},             # collision with untouched B
        {"A": ""},              # empty target
        {"": "Z"},              # empty source
        {"A": "@"},             # invalid char
        {"A": "ABCDE"},         # >4 chars
        {"Z": "Q"},             # unknown source
        {},                     # empty mapping
        {"A": "A"},             # no-op
    ]
    for bad_map in bad_payloads:
        resp = client.post(f"/api/editor/{sid}/rename-chains", json={"mapping": bad_map})
        assert resp.status_code == 400, f"Expected 400 for {bad_map}, got {resp.status_code}"

    # Unknown session -> 404
    assert client.post("/api/editor/missing999/rename-chains", json={"mapping": {"A": "B"}}).status_code == 404

    # Session remains pristine with zero undo polluted
    cur = client.get(f"/api/editor/{sid}").json()
    assert [c["name"] for c in cur["chains"]] == ["A", "B", "C"]
    assert cur["can_undo"] is False

    # Single-chain monomer rename succeeds cleanly
    mono_chains, _, _ = sg.oligomer(1, 8, seed=634)
    m0 = client.post(
        "/api/editor/from-text",
        json={"name": "mono", "data": sg.build([mono_chains]).make_pdb_string(), "format": "pdb"},
    ).json()
    r_mono = client.post(f"/api/editor/{m0['session_id']}/rename-chains", json={"mapping": {"A": "X"}})
    assert r_mono.status_code == 200
    assert [c["name"] for c in r_mono.json()["chains"]] == ["X"]


def test_rename_chains_concurrent_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """ThreadPoolExecutor firing 16 concurrent swap requests across 8 independent sessions."""
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    app = create_app()
    client = TestClient(app)

    chains, _, _ = sg.oligomer(2, 10, seed=644)
    pdb_txt = sg.build([chains]).make_pdb_string()
    sessions = []
    for i in range(8):
        s = client.post(
            "/api/editor/from-text",
            json={"name": f"c_{i}", "data": pdb_txt, "format": "pdb"},
        ).json()
        sessions.append((s["session_id"], _first_ca_by_chain(s["data"], s["format"])))

    # Run 2 swaps sequentially per session across 8 sessions concurrently -> ends identical to start
    def swap_twice(idx: int) -> None:
        sid, ca_init = sessions[idx]
        for _ in range(2):
            r = client.post(f"/api/editor/{sid}/rename-chains", json={"mapping": {"A": "B", "B": "A"}})
            assert r.status_code == 200, r.text
        cur = client.get(f"/api/editor/{sid}").json()
        assert [c["name"] for c in cur["chains"]] == ["A", "B"]
        assert _first_ca_by_chain(cur["data"], cur["format"]) == ca_init

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(swap_twice, i) for i in range(8)]
        for f in futs:
            f.result()

