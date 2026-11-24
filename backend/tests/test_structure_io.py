"""Tests for unified structure I/O, sanitization, error resilience, and PDB bridge."""

from __future__ import annotations

import gzip
import zipfile
from pathlib import Path

import pytest

from backend.config import get_sample_zip_path
from backend.core.structure_io import (
    StructureError,
    convert_structure_file,
    ensure_pdb,
    load_structure,
)

SAMPLE_PDB = """\
HEADER    TEST PROTEIN
ATOM      1  N   ALA A   1      11.104  13.207   9.451  1.00 20.00           N
ATOM      2  CA  ALA A   1      12.560  13.207   9.451  1.00 20.00           C
ATOM      3  C   ALA A   1      13.060  14.640   9.451  1.00 20.00           C
ATOM      4  O   ALA A   1      12.300  15.610   9.451  1.00 20.00           O
END
"""


def test_zero_byte_raises_structure_error(tmp_path: Path):
    empty = tmp_path / "empty.pdb"
    empty.write_bytes(b"")
    with pytest.raises(StructureError):
        load_structure(empty)


def test_corrupt_gz_raises_structure_error(tmp_path: Path):
    bad_gz = tmp_path / "broken.pdb.gz"
    bad_gz.write_bytes(b"not-valid-gzip")
    with pytest.raises(StructureError):
        load_structure(bad_gz)


def test_bom_and_pdb_disguised_as_cif_and_gz(tmp_path: Path):
    bom_text = "\ufeff" + SAMPLE_PDB
    disguised = tmp_path / "fake.cif"
    disguised.write_text(bom_text, encoding="utf-8")
    loaded = load_structure(disguised)
    assert loaded.detected_format == "pdb"
    assert any("PDB content inside .cif" in w for w in loaded.warnings)
    assert len(loaded.analysis_structure[0]) == 1

    gz_path = tmp_path / "compressed.pdb.gz"
    gz_path.write_bytes(gzip.compress(bom_text.encode("utf-8")))
    loaded_gz = load_structure(gz_path)
    assert loaded_gz.detected_format == "pdb"
    assert len(loaded_gz.analysis_structure[0]) == 1


@pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)
def test_double_header_1xqi(tmp_path: Path):
    with zipfile.ZipFile(get_sample_zip_path()) as zf:
        data = zf.read("Homo2Mers-Alpha/1xqi.pdb")
    p = tmp_path / "1xqi.pdb"
    p.write_bytes(data)
    loaded = load_structure(p)
    chains = [c.name for c in loaded.analysis_structure[0]]
    assert chains == ["A", "B"]
    assert any("duplicate mid-file HEADER" in w for w in loaded.warnings)


def test_multichar_chain_pdb_bridge_warning(tmp_path: Path):
    cif_text = """\
data_test
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.type_symbol
_atom_site.label_atom_id
_atom_site.label_alt_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.label_entity_id
_atom_site.label_seq_id
_atom_site.pdbx_PDB_ins_code
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.occupancy
_atom_site.B_iso_or_equiv
_atom_site.auth_seq_id
_atom_site.auth_asym_id
_atom_site.pdbx_PDB_model_num
ATOM 1 N N . ALA CHAIN1 1 1 ? 1.0 2.0 3.0 1.0 20.0 1 CHAIN1 1
ATOM 2 C CA . ALA CHAIN1 1 1 ? 2.0 2.0 3.0 1.0 20.0 1 CHAIN1 1
ATOM 3 C C . ALA CHAIN1 1 1 ? 3.0 2.0 3.0 1.0 20.0 1 CHAIN1 1
ATOM 4 O O . ALA CHAIN1 1 1 ? 3.0 3.0 3.0 1.0 20.0 1 CHAIN1 1
"""
    cif_path = tmp_path / "multichain.cif"
    cif_path.write_text(cif_text, encoding="utf-8")
    bridge = ensure_pdb(cif_path, tmp_path / "pdb_out")
    assert bridge.pdb_path.exists()
    assert "CHAIN1" in bridge.orig_to_pdb_chain
    assert len(bridge.orig_to_pdb_chain["CHAIN1"]) == 1
    assert any("Multi-character chain IDs renamed" in w for w in bridge.warnings)


def test_format_converter_roundtrip(tmp_path: Path):
    import gemmi

    pdb_path = tmp_path / "sample.pdb"
    pdb_path.write_text(SAMPLE_PDB, encoding="utf-8")
    cif_out, _ = convert_structure_file(pdb_path, tmp_path / "out_cif", "cif")
    assert cif_out.suffix == ".cif" and cif_out.exists()
    cif_text = cif_out.read_text(encoding="utf-8")
    assert cif_text.startswith("data_sample")
    blk = gemmi.cif.read_string(cif_text).sole_block()
    label_seqs = list(blk.find_loop("_atom_site.label_seq_id"))
    assert all(val.isdigit() for val in label_seqs)
    pdb_back, _ = convert_structure_file(cif_out, tmp_path / "out_pdb", "pdb")
    assert pdb_back.suffix == ".pdb" and pdb_back.exists()
