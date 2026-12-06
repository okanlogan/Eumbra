"""End-to-end tests for RCSB biological assemblies (.pdb1-.pdb9, *-assembly1.cif),
compressed .gz formats, BinaryCIF (.bcif), PDBML (.xml), non-coordinate rejections,
and pywebview file dialog filter compatibility.
"""

from __future__ import annotations

import gzip
import re
from pathlib import Path

import gemmi
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import load_config
from backend.core import superpose as sp
from backend.core.analyzer import analyze_structure_pair
from backend.core.matcher import StructurePair, match_file_list, match_folder
from backend.core.rcsb_formats import (
    _decode_bcif_column,
    _pack_msgpack,
    encode_structure_to_bcif_bytes,
    parse_bcif_bytes,
    parse_pdbml_bytes,
)
from backend.core.structure_io import (
    StructureError,
    classify_viewer_file,
    ensure_pdb,
    is_analysis_structure_file,
    load_structure,
    structure_stem,
)
from backend.engines.usalign import USALIGN_ENGINE
from backend.tests import structgen as sg


def _build_dimer_pair_assembly_pdb() -> tuple[str, gemmi.Structure]:
    """Build a 2-MODEL biological assembly .pdb1 where MODEL 1 has chains A, B and MODEL 2
    reuses chain IDs A, B for symmetry mates at rotated/translated coordinates (total 4 chains).
    """
    chains, _, _ = sg.oligomer(4, 45, seed=202)
    st_full = sg.build([chains])

    st_m1 = sg.build([chains[:2]])
    # Symmetry mates placed with overlapping chain labels A, B inside MODEL 2 (common in RCSB .pdb1)
    m2_a = sg.transform_chain(chains[2], np.eye(3), np.zeros(3), name="A")
    m2_b = sg.transform_chain(chains[3], np.eye(3), np.zeros(3), name="B")
    st_m2 = sg.build([[m2_a, m2_b]])

    def _body(st: gemmi.Structure) -> list[str]:
        return [
            ln
            for ln in st.make_pdb_string().splitlines()
            if ln.startswith(("ATOM  ", "HETATM", "TER   "))
        ]

    lines = [
        "HEADER    BIOLOGICAL ASSEMBLY TEST",
        "MODEL        1",
        *_body(st_m1),
        "ENDMDL",
        "MODEL        2",
        *_body(st_m2),
        "ENDMDL",
        "END",
    ]
    return "\n".join(lines) + "\n", st_full


def _make_pdbml_bytes(block_name: str = "1TST", n_res: int = 8) -> bytes:
    """Construct a valid RCSB PDBML XML payload with namespaced <PDBx:atom_site> coordinates."""
    atoms_xml: list[str] = []
    serial = 0
    for r in range(1, n_res + 1):
        z = float(r) * 1.5
        for aname, el, x, y, zoff in (
            ("N", "N", 1.5, 0.0, z - 0.5),
            ("CA", "C", 2.0, 0.5, z),
            ("C", "C", 1.5, 1.5, z + 0.5),
            ("O", "O", 2.0, 2.2, z + 0.8),
        ):
            serial += 1
            atoms_xml.append(
                f"""    <PDBx:atom_site id="{serial}">
      <PDBx:B_iso_or_equiv>22.50</PDBx:B_iso_or_equiv>
      <PDBx:Cartn_x>{x:.3f}</PDBx:Cartn_x>
      <PDBx:Cartn_y>{y:.3f}</PDBx:Cartn_y>
      <PDBx:Cartn_z>{zoff:.3f}</PDBx:Cartn_z>
      <PDBx:auth_asym_id>A</PDBx:auth_asym_id>
      <PDBx:auth_atom_id>{aname}</PDBx:auth_atom_id>
      <PDBx:auth_comp_id>ALA</PDBx:auth_comp_id>
      <PDBx:auth_seq_id>{r}</PDBx:auth_seq_id>
      <PDBx:group_PDB>ATOM</PDBx:group_PDB>
      <PDBx:label_alt_id xsi:nil="true" />
      <PDBx:label_asym_id>A</PDBx:label_asym_id>
      <PDBx:label_atom_id>{aname}</PDBx:label_atom_id>
      <PDBx:label_comp_id>ALA</PDBx:label_comp_id>
      <PDBx:label_entity_id>1</PDBx:label_entity_id>
      <PDBx:label_seq_id>{r}</PDBx:label_seq_id>
      <PDBx:pdbx_PDB_model_num>1</PDBx:pdbx_PDB_model_num>
      <PDBx:type_symbol>{el}</PDBx:type_symbol>
    </PDBx:atom_site>"""
            )
    xml_text = (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        f'<PDBx:datablock datablockName="{block_name}" '
        'xmlns:PDBx="http://pdbml.pdb.org/schema/pdbx-v50.xsd" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
        "  <PDBx:atom_siteCategory>\n"
        + "\n".join(atoms_xml)
        + "\n  </PDBx:atom_siteCategory>\n</PDBx:datablock>\n"
    )
    return xml_text.encode("utf-8")


@pytest.mark.parametrize("ext", [".pdb1", ".PDB2", ".pdb9", ".pdb12", ".ent", ".ENT.GZ", ".pdb1.gz"])
def test_classification_and_stem_for_rcsb_extensions(ext: str, tmp_path: Path):
    p = tmp_path / f"4hhb{ext}"
    assert classify_viewer_file(p) == "analysis"
    assert is_analysis_structure_file(p) is True
    assert structure_stem(p.name) == "4hhb"


def test_biological_assembly_multimodel_pdb1_and_gz(tmp_path: Path):
    asm_pdb, ref_st = _build_dimer_pair_assembly_pdb()
    expected_atoms = sum(len(r) for ch in ref_st[0] for r in ch)

    pdb1_path = tmp_path / "2XYZ.pdb1"
    pdb1_path.write_text(asm_pdb, encoding="utf-8")
    pdb1_gz_path = tmp_path / "2XYZ_copy.PDB1.GZ"
    pdb1_gz_path.write_bytes(gzip.compress(asm_pdb.encode("utf-8")))

    # NMR multi-model regular .pdb MUST still keep only MODEL 1 (design invariant)
    nmr_path = tmp_path / "2XYZ_nmr.pdb"
    nmr_path.write_text(asm_pdb, encoding="utf-8")
    loaded_nmr = load_structure(nmr_path)
    assert len(loaded_nmr.gemmi_structure[0]) == 2
    assert any("kept first MODEL" in w for w in loaded_nmr.warnings)

    # Biological assembly .pdb1 and .PDB1.GZ preserve ALL 4 symmetry-mate subunits!
    for path in (pdb1_path, pdb1_gz_path):
        loaded = load_structure(path)
        assert loaded.detected_format in {"pdb", "cif"}
        assert len(loaded.gemmi_structure[0]) == 4
        got_atoms = sum(len(r) for ch in loaded.gemmi_structure[0] for r in ch)
        assert got_atoms == expected_atoms
        rep = sp.compute_optimal_rmsd(loaded.gemmi_structure, ref_st, fit=True)
        assert rep.complex_rmsd < 1e-3

        # External binary bridge normalizes extension to .pdb
        bridge = ensure_pdb(loaded, tmp_path / "bridge")
        assert bridge.pdb_path.suffix == ".pdb" and bridge.pdb_path.exists()

    # Upload via Editor & Viewer endpoints: response format must be 'pdb' and data decompressed
    client = TestClient(create_app())
    for fname, raw_bytes in (("2XYZ.pdb1", asm_pdb.encode("utf-8")), ("2XYZ.pdb1.gz", gzip.compress(asm_pdb.encode("utf-8")))):
        r_ed = client.post("/api/editor/upload", files={"file": (fname, raw_bytes, "application/octet-stream")})
        assert r_ed.status_code == 200, r_ed.text
        ed = r_ed.json()
        try:
            assert ed["format"] == "pdb"
            assert len(ed["chains"]) == 4
            assert ed["counts"]["atoms"] == expected_atoms
            assert "ATOM  " in ed["data"]
        finally:
            client.delete(f"/api/editor/{ed['session_id']}")

        r_vw = client.post("/api/viewer/upload-local", files={"file": (fname, raw_bytes, "application/octet-stream")})
        assert r_vw.status_code == 200, r_vw.text
        vw = r_vw.json()
        assert vw["format"] == "pdb"
        assert "ATOM  " in vw["data"]

    # Real USalign integration if binary is installed
    cfg = load_config()
    exe, _ = USALIGN_ENGINE.find_executable(cfg)
    if exe is not None:
        model_cif = tmp_path / "fold_2xyz_model_0.cif"
        model_cif.write_text(ref_st.make_mmcif_document().as_string(), encoding="utf-8")
        res = analyze_structure_pair(
            StructurePair("p_asm", "Homo4Mers", "2XYZ", pdb1_gz_path, model_cif),
            tmp_path / "work",
            cfg,
        )
        assert res.status == "ok"
        assert res.complex_tm > 0.99
        assert res.complex_rmsd < 0.01


def test_gzip_variants_editor_viewer_convert_and_batch(tmp_path: Path):
    chains, _, _ = sg.oligomer(2, 40, seed=55)
    st = sg.build([chains])
    pdb_bytes = st.make_pdb_string().encode("utf-8")
    cif_bytes = st.make_mmcif_document().as_string().encode("utf-8")

    # Verify Case-insensitive assembly cif name preserves symmetry chains too
    asm_cif = tmp_path / "1TST-assembly1.CIF.gz"
    asm_cif.write_bytes(gzip.compress(cif_bytes))
    pdb_gz = tmp_path / "fold_1tst_model_0.pdb.gz"
    pdb_gz.write_bytes(gzip.compress(pdb_bytes))
    ent_gz = tmp_path / "1tst.ent.gz"
    ent_gz.write_bytes(gzip.compress(pdb_bytes))
    mmcif_gz = tmp_path / "fold_1tst_model_1.mmcif.gz"
    mmcif_gz.write_bytes(gzip.compress(cif_bytes))

    for p, expected_fmt in ((pdb_gz, "pdb"), (ent_gz, "pdb"), (asm_cif, "cif"), (mmcif_gz, "cif")):
        loaded = load_structure(p)
        assert loaded.detected_format == expected_fmt
        assert len(loaded.analysis_structure[0]) == 2

    # Batch matcher pairs native assembly & model .gz seamlessly
    rep = match_file_list([asm_cif, pdb_gz])
    assert len(rep.pairs) == 1
    assert rep.pairs[0].pdb_id.lower() == "1tst"

    # Format converter handles .pdb1, .cif.gz, decompress_only=True
    client = TestClient(create_app())
    out_dir = tmp_path / "converted"
    r_dec = client.post(
        "/api/convert",
        json={"paths": [str(pdb_gz), str(asm_cif)], "decompress_only": True, "output_dir": str(out_dir)},
    )
    assert r_dec.status_code == 200 and r_dec.json()["succeeded"] == 2
    assert (out_dir / "fold_1tst_model_0.pdb").read_bytes() == pdb_bytes
    assert (out_dir / "1TST-assembly1.CIF").exists()


def test_binary_cif_bcif_and_gz_roundtrip(tmp_path: Path):
    chains, _, _ = sg.oligomer(3, 35, seed=91)
    st = sg.build([chains])
    bcif_bytes = encode_structure_to_bcif_bytes(st, block_name="3BCI")
    assert bcif_bytes[:1] in (bytes([0x83]), bytes([0x84]), bytes([0x85]), bytes([0xDE]))

    p_bcif = tmp_path / "3BCI.bcif"
    p_bcif.write_bytes(bcif_bytes)
    p_bcif_gz = tmp_path / "fold_3bci_model_0.BCIF.gz"
    p_bcif_gz.write_bytes(gzip.compress(bcif_bytes))

    # Also test IntegerPacking + IntervalQuantization column decoding (with ByteArray)
    ip_col = {
        "name": "id",
        "data": {
            "data": np.array([127, 5, -128, -2], dtype="<i1").tobytes(),
            "encoding": [
                {"kind": "IntegerPacking", "byteCount": 1, "isUnsigned": False, "srcSize": 2},
                {"kind": "ByteArray", "type": 1},
            ],
        },
    }
    vals, _ = _decode_bcif_column(ip_col, 2)
    assert vals.tolist() == [132, -130]

    iq_col = {
        "name": "x",
        "data": {
            "data": np.array([0, 50, 100], dtype="<u1").tobytes(),
            "encoding": [
                {"kind": "IntervalQuantization", "min": 10.0, "max": 20.0, "numSteps": 101},
                {"kind": "ByteArray", "type": 4},
            ],
        },
    }
    qvals, _ = _decode_bcif_column(iq_col, 3)
    assert np.allclose(qvals, [10.0, 15.0, 20.0])

    # Load directly via structure_io and APIs
    for p in (p_bcif, p_bcif_gz):
        loaded = load_structure(p)
        assert loaded.detected_format == "cif"
        assert "data_" in loaded.raw_clean_text
        rep = sp.compute_optimal_rmsd(loaded.gemmi_structure, st, fit=True)
        assert rep.complex_rmsd < 0.002

    client = TestClient(create_app())
    r_vw = client.post(
        "/api/viewer/upload-local",
        files={"file": ("3BCI.bcif.gz", gzip.compress(bcif_bytes), "application/octet-stream")},
    )
    assert r_vw.status_code == 200, r_vw.text
    vw = r_vw.json()
    assert vw["format"] in {"pdb", "cif"}
    assert ("ATOM  " in vw["data"]) or ("_atom_site." in vw["data"])

    r_ed = client.post(
        "/api/editor/upload",
        files={"file": ("3BCI.bcif.gz", gzip.compress(bcif_bytes), "application/octet-stream")},
    )
    assert r_ed.status_code == 200, r_ed.text
    ed = r_ed.json()
    try:
        assert ed["format"] in {"pdb", "cif"}
        assert len(ed["chains"]) == 3
    finally:
        client.delete(f"/api/editor/{ed['session_id']}")

    # decompress_only keeps raw binary .bcif intact (not corrupted by text decoding)
    conv_dir = tmp_path / "conv_bcif"
    r_dec = client.post(
        "/api/convert",
        json={"paths": [str(p_bcif_gz)], "decompress_only": True, "output_dir": str(conv_dir)},
    )
    assert r_dec.status_code == 200 and r_dec.json()["succeeded"] == 1
    assert (conv_dir / "fold_3bci_model_0.BCIF").read_bytes() == bcif_bytes

    # Empty BinaryCIF without _atom_site rejects with non-coordinate error
    bad_bcif = _pack_msgpack({"encoder": "test", "version": "1.0", "dataBlocks": [{"header": "X", "categories": []}]})
    with pytest.raises(StructureError, match="does not contain 3D atomic coordinates"):
        parse_bcif_bytes(bad_bcif, "empty.bcif")


def test_pdbml_xml_and_xml_gz_plus_validation_xml_filter(tmp_path: Path):
    xml_bytes = _make_pdbml_bytes("1TST", n_res=8)
    xml_path = tmp_path / "1tst.xml"
    xml_path.write_bytes(xml_bytes)
    xml_gz_path = tmp_path / "1tst_copy.XML.GZ"
    xml_gz_path.write_bytes(gzip.compress(xml_bytes))
    val_xml_path = tmp_path / "1tst_validation.xml"
    val_xml_path.write_text(
        '<?xml version="1.0" ?><wwPDB-validation-information><Entry pdbid="1TST"/></wwPDB-validation-information>',
        encoding="utf-8",
    )

    assert is_analysis_structure_file(xml_path) is True
    assert is_analysis_structure_file(xml_gz_path) is True
    assert is_analysis_structure_file(val_xml_path) is False

    st = parse_pdbml_bytes(xml_bytes, "1tst.xml")
    assert len(st[0]) == 1 and len(st[0][0]) == 8

    client = TestClient(create_app())
    r_vw = client.post(
        "/api/viewer/upload-local",
        files={"file": ("1tst.xml.gz", gzip.compress(xml_bytes), "application/xml")},
    )
    assert r_vw.status_code == 200, r_vw.text
    vw = r_vw.json()
    assert vw["format"] in {"pdb", "cif"}
    assert ("ATOM  " in vw["data"]) or ("_atom_site." in vw["data"])

    # DTD entity injection must be rejected cleanly
    with pytest.raises(StructureError, match="DTD"):
        parse_pdbml_bytes(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><root/>', "evil.xml")

    # match_folder accepts PDBML .xml pair while ignoring validation XML
    pair_dir = tmp_path / "batch_xml"
    cat_dir = pair_dir / "Monomers"
    cat_dir.mkdir(parents=True)
    (cat_dir / "1tst.xml").write_bytes(xml_bytes)
    (cat_dir / "fold_1tst_model_0.cif").write_text(st.make_mmcif_document().as_string(), encoding="utf-8")
    (cat_dir / "1tst_validation.xml").write_text(val_xml_path.read_text(encoding="utf-8"), encoding="utf-8")
    scan = match_folder(pair_dir)
    assert len(scan.pairs) == 1
    assert "Monomers\\1tst_validation.xml" in scan.ignored or "Monomers/1tst_validation.xml" in scan.ignored


@pytest.mark.parametrize(
    "filename, payload",
    [
        ("1abc.fasta", b">1ABC_1|Chain A|Protein\nMKTLLLTLVVVTIVCLDLGYT\n"),
        ("1abc.fasta.gz", gzip.compress(b">1ABC_1|Chain A\nMKTLLL\n")),
        (
            "1abc-sf.cif",
            b"data_r1abcsf\nloop_\n_refln.index_h\n_refln.index_k\n_refln.index_l\n1 0 0\n",
        ),
        (
            "1abc_validation.cif",
            b"data_1abc_val\n_pdbx_validate_close_contact.id 1\n",
        ),
        (
            "1abc_validation.xml",
            b'<?xml version="1.0"?><wwPDB-validation-information><Entry pdbid="1ABC"/></wwPDB-validation-information>',
        ),
        ("1abc_full_validation.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"),
    ],
)
def test_non_coordinate_rcsb_files_fail_gracefully(filename: str, payload: bytes):
    client = TestClient(create_app())
    for endpoint in ("/api/editor/upload", "/api/viewer/upload-local"):
        r = client.post(endpoint, files={"file": (filename, payload, "application/octet-stream")})
        assert r.status_code == 400, f"{endpoint} {filename}: {r.status_code} {r.text}"
        assert "3D atomic coordinates" in r.json()["detail"], r.text


def test_native_file_filters_match_pywebview_parser():
    from webview import util as wv_util

    src = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "structureFormats.ts"
    text = src.read_text(encoding="utf-8")
    # Reconstruct exact filter strings defined in structureFormats.ts
    base = [".pdb", ".ent", *(f".pdb{i}" for i in range(1, 10)), ".cif", ".mmcif", ".bcif", ".xml"]
    gz = [f"{e}.gz" for e in base] + [".gz"]
    extra = [".sdf", ".mol2", ".pdbqt", ".pqr", ".gro", ".xyz"]
    extra_gz = [f"{e}.gz" for e in extra]
    analysis_filter = f"Structure Files ({';'.join('*' + e for e in [*base, *gz])})"
    workbench_filter = f"Structures and Sessions ({';'.join('*' + e for e in [*base, *gz, *extra, *extra_gz, '.eumbra'])})"
    assert "NATIVE_ANALYSIS_FILTERS" in text and "NATIVE_WORKBENCH_FILTERS" in text
    for filt in (analysis_filter, workbench_filter, "All Files (*.*)", "Eumbra Session (*.eumbra)"):
        desc, exts = wv_util.parse_file_type(filt)
        assert desc and exts

    # Verify eumbra._sanitize_file_types rescues '&' as well
    from eumbra import _sanitize_file_types

    san = _sanitize_file_types(["Structures & Sessions (*.pdb;*.pdb1.gz)"])
    assert wv_util.parse_file_type(san[0]) == ("Structures and Sessions", "*.pdb;*.pdb1.gz")


def test_batch_api_end_to_end_8wwe_pdb1_and_compressed_zip(tmp_path: Path):
    """End-to-end Batch API regression for 8wwe.pdb1 + fold_8wwe_af_model_0.cif and .pdb1.gz/.cif.gz ZIP."""
    import zipfile

    from backend.core.editor import SESSIONS
    from backend.core.jobs import JOB_MANAGER

    asm_pdb, ref_st = _build_dimer_pair_assembly_pdb()
    # Apply a nontrivial rigid transform to the model CIF to ensure full alignment/superposition runs
    R = sg.rot([0.4, -0.5, 0.7], 85.0)
    t = np.array([25.0, -18.0, 42.0])
    moved_st = ref_st.clone()
    tr = gemmi.Transform(gemmi.Mat33(R.tolist()), gemmi.Vec3(*t.tolist()))
    for m in moved_st:
        m.transform_pos_and_adp(tr)
    model_cif = moved_st.make_mmcif_document().as_string()

    client = TestClient(create_app())
    created_jobs: list[str] = []
    created_sids: list[str] = []
    try:
        # Flow A: multipart upload (same path as dropzone / Choose 2 Files)
        r_up = client.post(
            "/api/upload",
            files=[
                ("files", ("8wwe.pdb1", asm_pdb.encode("utf-8"), "application/octet-stream")),
                ("files", ("fold_8wwe_af_model_0.cif", model_cif.encode("utf-8"), "text/plain")),
            ],
        )
        assert r_up.status_code == 200, r_up.text
        up_data = r_up.json()
        assert up_data["count"] == 2 and set(up_data["files"]) == {"8wwe.pdb1", "fold_8wwe_af_model_0.cif"}

        r_batch = client.post(
            "/api/batch",
            json={"source_type": "upload", "upload_id": up_data["upload_id"], "run_async": False},
        )
        assert r_batch.status_code == 200, r_batch.text
        b = r_batch.json()
        created_jobs.append(b["job_id"])
        assert b["total"] == 1
        assert b["unpaired"] == []
        assert b["ignored"] == []

        job = client.get(f"/api/jobs/{b['job_id']}").json()
        assert job["status"] == "completed"
        res0 = job["results"][0]
        assert res0["status"] == "ok", res0
        assert res0["pdb_id"] == "8wwe"
        assert res0["chain_count"] == 4
        assert res0["complex_rmsd"] is not None and res0["complex_rmsd"] < 0.01
        assert res0["native_complex_sasa"] is not None and res0["native_complex_sasa"] > 0

        # View -> Fovea 3D session load also sees all 4 biological assembly subunits
        r_view = client.post(
            "/api/viewer/superpose",
            json={
                "job_id": b["job_id"],
                "pair_id": res0["pair_id"],
                "mode": "complex",
                "frame": "tm",
                "open_sessions": True,
            },
        )
        assert r_view.status_code == 200, r_view.text
        vd = r_view.json()
        assert len(vd["native_session"]["chains"]) == 4
        assert len(vd["model_session"]["chains"]) == 4
        created_sids.extend([vd["native_session"]["session_id"], vd["model_session"]["session_id"]])

        # Flow B: Categorized ZIP containing wrapper folder + .pdb1.gz + .cif.gz
        zip_path = tmp_path / "rcsb_asm_batch.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("wrapper/README.txt", b"ignored note")
            zf.writestr("wrapper/Homo4Mers/8wwe.pdb1.gz", gzip.compress(asm_pdb.encode("utf-8")))
            zf.writestr("wrapper/Homo4Mers/fold_8wwe_af_model_0.cif.gz", gzip.compress(model_cif.encode("utf-8")))

        r_zip = client.post(
            "/api/batch",
            json={"source_type": "zip", "path": str(zip_path), "run_async": False},
        )
        assert r_zip.status_code == 200, r_zip.text
        bz = r_zip.json()
        created_jobs.append(bz["job_id"])
        assert bz["total"] == 1
        assert bz["unpaired"] == []
        assert bz["ignored"] == ["README.txt"]

        zjob = client.get(f"/api/jobs/{bz['job_id']}").json()
        assert zjob["status"] == "completed"
        zres = zjob["results"][0]
        assert zres["status"] == "ok", zres
        assert zres["category"] == "Homo4Mers"
        assert zres["pdb_id"] == "8wwe"
        assert zres["chain_count"] == 4
        assert zres["complex_rmsd"] is not None and zres["complex_rmsd"] < 0.01
    finally:
        for sid in created_sids:
            try:
                SESSIONS.delete_session(sid)
            except Exception:
                pass
        for jid in created_jobs:
            JOB_MANAGER._jobs.pop(jid, None)  # noqa: SLF001
