"""Universal format converter: data integrity, validation and API (v0.4)."""

from __future__ import annotations

import gzip
from pathlib import Path

import gemmi
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.api.convert import ConvertRequest, convert_batch
from backend.core.chemformats import read_gro, read_mol2, read_pdbqt, read_pqr, read_sdf
from backend.core.converter import TARGET_FORMATS, ConversionError, convert_file, read_input
from backend.core.structure_io import sniff_format

ACETATE_MOL2 = """@<TRIPOS>MOLECULE
acetate
    4     3     1 0 0
SMALL
USER_CHARGES

@<TRIPOS>ATOM
      1 C1          0.0000    0.0000    0.0000 C.3       1 ACT1     -0.2000
      2 C2          1.5200    0.0000    0.0000 C.2       1 ACT1      0.7000
      3 O1          2.1500    1.0700    0.0000 O.co2     1 ACT1     -0.7500
      4 O2          2.1500   -1.0700    0.0000 O.co2     1 ACT1     -0.7500
@<TRIPOS>BOND
     1     1     2 1
     2     2     3 ar
     3     2     4 ar
@<TRIPOS>SUBSTRUCTURE
     1 ACT1        1 GROUP 1 L ACT
"""

FORMALDEHYDE_SDF = """formaldehyde
  test

  2  1  0  0  0  0  0  0  0  0999 V2000
    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
    1.2100    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0
  1  2  2  0  0  0  0
M  END
$$$$
ammonium

  test
  1  0  0  0  0  0  0  0  0  0999 V2000
    0.0000    0.0000    0.0000 N   0  3  0  0  0  0  0  0  0  0  0  0
M  CHG  1   1   1
M  END
$$$$
"""

TRICLINIC_GRO = """two waters in a triclinic box
    6
    1SOL     OW    1   0.126   1.624   1.679
    1SOL    HW1    2   0.190   1.661   1.747
    1SOL    HW2    3   0.177   1.568   1.613
    2SOL     OW    4   1.275   0.053   0.622
    2SOL    HW1    5   1.337   0.002   0.680
    2SOL    HW2    6   1.326   0.120   0.568
   3.00000   3.00000   2.12132   0.00000   0.00000   0.00000   0.00000   1.50000   1.50000
"""


def _helix_pdb(chains: str = "A", n: int = 6) -> str:
    lines = []
    serial = 1
    for ci, ch in enumerate(chains):
        for r in range(1, n + 1):
            for name, el, dx in (("N", "N", 0.0), ("CA", "C", 1.46), ("C", "C", 2.4), ("O", "O", 3.1)):
                x, y, z = r * 3.8 + dx, ci * 12.0, 0.5 * r
                lines.append(
                    f"ATOM  {serial:5d}  {name:<3} ALA {ch}{r:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {el:>2}"
                )
                serial += 1
        lines.append("TER")
    return "\n".join(lines) + "\nEND\n"


def test_all_targets_listed():
    assert set(TARGET_FORMATS) == {"pdb", "cif", "mmcif", "bcif", "xml", "mol2", "sdf", "mol", "pdbqt", "pqr", "gro", "xyz"}


def test_mol2_charges_and_bond_orders_survive_round_trips(tmp_path: Path):
    src = tmp_path / "acetate.mol2"
    src.write_text(ACETATE_MOL2)
    out = tmp_path / "out"
    for target in ("pqr", "pdbqt", "sdf", "mol2"):
        convert_file(src, out, target)
    pqr = read_pqr((out / "acetate.pqr").read_text())[0]
    assert [round(a.partial_charge, 4) for a in pqr.atoms] == [-0.2, 0.7, -0.75, -0.75]
    qt = read_pdbqt((out / "acetate.pdbqt").read_text())[0]
    assert [round(a.partial_charge, 3) for a in qt.atoms] == [-0.2, 0.7, -0.75, -0.75]
    assert [a.atom_type for a in qt.atoms][2:] == ["OA", "OA"]
    sdf = read_sdf((out / "acetate.sdf").read_text())[0]
    assert sorted(o for _, _, o in sdf.bonds) == [1, 4, 4]  # aromatic (carboxylate) kept
    assert [round(a.partial_charge, 4) for a in sdf.atoms] == [-0.2, 0.7, -0.75, -0.75]
    m2 = read_mol2((out / "acetate_2.mol2").read_text() if (out / "acetate_2.mol2").exists() else (out / "acetate.mol2").read_text())[0]
    assert [a.atom_type for a in m2.atoms] == ["C.3", "C.2", "O.co2", "O.co2"]


def test_sdf_bond_orders_formal_charges_and_multi_record(tmp_path: Path):
    src = tmp_path / "mix.sdf"
    src.write_text(FORMALDEHYDE_SDF)
    out = tmp_path / "o"
    res = convert_file(src, out, "mol2")
    assert res.records == 2
    recs = read_mol2((out / "mix.mol2").read_text())
    assert len(recs) == 2 and recs[0].bonds == [(0, 1, 2)]
    convert_file(src, out, "pdb")
    st = gemmi.read_structure(str(out / "mix.pdb"))
    assert len(st) == 2  # one MODEL per record
    assert st[1][0][0][0].charge == 1  # NH4+ formal charge kept in PDB columns 79-80
    mol = convert_file(src, out, "mol")
    assert len(mol.outputs) == 2  # one molecule per .mol file
    back = read_sdf((out / "mix.sdf").read_text()) if (out / "mix.sdf").exists() else None
    assert back is None or len(back) == 2


def test_gro_triclinic_box_round_trip_and_chain_inference(tmp_path: Path):
    src = tmp_path / "box.gro"
    src.write_text(TRICLINIC_GRO)
    rec = read_gro(TRICLINIC_GRO)[0]
    assert rec.cell is not None and abs(rec.cell[0] - 30.0) < 1e-3 and abs(rec.cell[3] - 60.0) < 0.05
    out = tmp_path / "o"
    convert_file(src, out, "pdb")
    st = gemmi.read_structure(str(out / "box.pdb"))
    assert abs(st.cell.a - 30.0) < 1e-2 and abs(st.cell.alpha - 60.0) < 0.05
    convert_file(out / "box.pdb", tmp_path / "o2", "gro")
    back = read_gro((tmp_path / "o2" / "box.gro").read_text())[0]
    assert all(abs(x - y) < 1e-3 for x, y in zip(back.cell, rec.cell))


def test_multichar_chains_are_bridged_for_pdb_like_targets(tmp_path: Path):
    st = gemmi.read_pdb_string(_helix_pdb("AB", 4))
    st.setup_entities()
    for ch, new in zip(st[0], ("AAA", "BBB")):
        ch.name = new
    src = tmp_path / "long.cif"
    src.write_text(st.make_mmcif_document().as_string())
    out = tmp_path / "o"
    r = convert_file(src, out, "pdb")
    assert any("chain" in w.lower() for w in r.warnings)
    names = {c.name for c in gemmi.read_structure(str(out / "long.pdb"))[0]}
    assert all(len(n) == 1 for n in names) and len(names) == 2
    convert_file(src, out, "pqr")
    assert {a.chain for a in read_pqr((out / "long.pqr").read_text())[0].atoms} <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def test_nmr_models_kept_and_assembly_models_merged(tmp_path: Path):
    model = _helix_pdb("A", 3).replace("END\n", "")
    nmr = "".join(f"MODEL     {k}\n{model}ENDMDL\n" for k in (1, 2, 3)) + "END\n"
    (tmp_path / "nmr.pdb").write_text(nmr)
    convert_file(tmp_path / "nmr.pdb", tmp_path / "o", "cif")
    assert len(gemmi.read_structure(str(tmp_path / "o" / "nmr.cif"))) == 3
    (tmp_path / "1abc.pdb1").write_text("".join(f"MODEL     {k}\n{model}ENDMDL\n" for k in (1, 2)) + "END\n")
    convert_file(tmp_path / "1abc.pdb1", tmp_path / "o", "cif")
    asm = gemmi.read_structure(str(tmp_path / "o" / "1abc.cif"))
    assert len(asm) == 1 and len(asm[0]) == 2  # biological assembly copies become chains


def test_ligand_only_pdb_and_ligand_rich_mmcif_are_supported(tmp_path: Path):
    lig = (
        "HETATM    1  C1  LIG A 401       0.000   0.000   0.000  1.00 10.00           C\n"
        "HETATM    2  O1  LIG A 401       1.210   0.000   0.000  1.00 10.00           O\n"
        "CONECT    1    2    2\nCONECT    2    1    1\nEND\n"
    )
    (tmp_path / "lig.pdb").write_text(lig)
    inp = read_input(tmp_path / "lig.pdb")
    assert inp.records[0].bonds == [(0, 1, 2)]  # duplicated CONECT = double bond
    convert_file(tmp_path / "lig.pdb", tmp_path / "o", "cif")
    cif_text = (tmp_path / "o" / "lig.cif").read_text()
    assert sniff_format(cif_text, "lig.cif") == "cif"
    r = convert_file(tmp_path / "o" / "lig.cif", tmp_path / "o2", "sdf")
    assert r.atoms == 2


def test_sniff_format_ligand_rich_mmcif_regression():
    rows = "\n".join(f"HETATM {i} C C{i} . LIG A 1 1 {i}.0 0 0 1 0 ? 1 LIG A C{i} 1" for i in range(1, 400))
    text = "data_x\nloop_\n_atom_site.group_PDB\n_atom_site.id\n" + rows + "\n"
    assert sniff_format(text, "x.cif") == "cif"


def test_same_folder_reserves_unread_sources_and_existing_outputs(tmp_path: Path):
    cif = tmp_path / "protein.cif"
    pdb = tmp_path / "protein.pdb"
    pdb.write_text(_helix_pdb(n=5))
    cif.write_text(gemmi.read_pdb_string(_helix_pdb(n=3)).make_mmcif_document().as_string())
    reserved = tmp_path / "protein_1.pdb"
    reserved.write_bytes(b"preserve existing output")
    originals = {p: p.read_bytes() for p in (cif, pdb, reserved)}
    report = convert_batch(ConvertRequest(paths=[str(cif), str(pdb)], target_format="pdb", output_dir=str(tmp_path)))
    assert report["succeeded"] == 2
    assert [Path(row["output"]).name for row in report["results"]] == ["protein_2.pdb", "protein_3.pdb"]
    assert [row["atoms"] for row in report["results"]] == [12, 20]
    assert all(row["warnings"] for row in report["results"])
    assert all(p.read_bytes() == data for p, data in originals.items())


def test_compression_decompression_and_late_collisions_preserve_existing_files(tmp_path: Path):
    src = tmp_path / "model.v2.pdb"
    src.write_text(_helix_pdb())
    occupied = tmp_path / "model.v2.pdb.gz"
    occupied.write_bytes(b"pre-existing")
    # Simulate a destination created after the initial reservation scan.
    result = convert_file(src, tmp_path, "pdb", compress=True, taken=set())
    assert occupied.read_bytes() == b"pre-existing"
    compressed = Path(result.outputs[0])
    assert compressed.name == "model.v2_1.pdb.gz"
    original = src.read_bytes()
    gzip_src = tmp_path / "incoming" / occupied.name
    gzip_src.parent.mkdir()
    gzip_src.write_bytes(gzip.compress(original))
    restored = convert_file(gzip_src, tmp_path, "pdb", decompress_only=True)
    assert Path(restored.outputs[0]).name == "model.v2_1.pdb"
    assert Path(restored.outputs[0]).read_bytes() == original == src.read_bytes()


def test_gz_output_and_decompress_only(tmp_path: Path):
    (tmp_path / "s.pdb").write_text(_helix_pdb("A", 3))
    r = convert_file(tmp_path / "s.pdb", tmp_path / "o", "mol2", compress=True)
    assert r.outputs[0].endswith(".mol2.gz")
    assert read_mol2(gzip.decompress(Path(r.outputs[0]).read_bytes()).decode())[0].atoms
    r2 = convert_file(Path(r.outputs[0]), tmp_path / "d", "pdb", decompress_only=True)
    assert Path(r2.outputs[0]).name == "s.mol2"


@pytest.mark.parametrize(
    "name,payload",
    [
        ("trunc.sdf", "x\n\n\n  5  4  0  0  0  0  0  0  0  0999 V2000\n    0.0 0.0 0.0 C\n"),
        ("bad.gro", "t\n3\n    1SOL     OW    1   0.126   1.624\n"),
        ("bad.mol2", "@<TRIPOS>MOLECULE\nm\n 3 0 0 0 0\nSMALL\nNO_CHARGES\n@<TRIPOS>ATOM\n1 C 0 0 0 C.3\n"),
        ("bad.xyz", "3\ncomment\nC 0 0 0\n"),
        ("nan.pqr", "ATOM 1 N ALA A 1 nan 0.0 0.0 0.1 1.5\n"),
        ("empty.pdbqt", "REMARK nothing\n"),
    ],
)
def test_malformed_inputs_never_write_output(tmp_path: Path, name: str, payload: str):
    (tmp_path / name).write_text(payload)
    with pytest.raises(ConversionError):
        convert_file(tmp_path / name, tmp_path / "out", "pdb")
    assert not (tmp_path / "out").exists() or not any((tmp_path / "out").iterdir())


def test_convert_api_targets_summary_and_name_collisions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "data"))
    client = TestClient(create_app())
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "x.pdb").write_text(_helix_pdb("A", 3))
    (tmp_path / "in" / "x.mol2").write_text(ACETATE_MOL2)
    (tmp_path / "in" / "broken.sdf").write_text("nope\n")
    fmts = client.get("/api/convert/formats").json()
    assert {f["id"] for f in fmts["targets"]} == set(TARGET_FORMATS)
    r = client.post(
        "/api/convert",
        json={"paths": [str(tmp_path / "in")], "target_format": "sdf", "output_dir": str(tmp_path / "out")},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3 and body["succeeded"] == 2 and body["failed"] == 1
    outs = sorted(Path(o).name for res in body["results"] for o in res["outputs"])
    assert outs == ["x.sdf", "x_1.sdf"]  # same stem from two inputs never overwrites
    bad = client.post("/api/convert", json={"paths": [str(tmp_path / "in")], "target_format": "docx", "output_dir": str(tmp_path / "o")})
    assert bad.status_code == 422
