"""Tests for Smart Dataset Matcher on Part III.zip and custom inputs."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.config import get_sample_zip_path
from backend.core.matcher import extract_pdb_id, match_file_list, match_folder, match_zip


@pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)
def test_sample_zip_matches_21_pairs_7_categories(tmp_path: Path):
    report = match_zip(get_sample_zip_path(), tmp_path / "extracted")
    assert len(report.pairs) == 21
    assert len(report.unpaired) == 0
    categories = sorted({p.category for p in report.pairs})
    assert categories == [
        "Hetero2Mers",
        "Homo2Mers-Alpha",
        "Homo2Mers-Beta",
        "Homo3Mers",
        "Homo4Mers",
        "Homo5Mers",
        "Homo6Mers",
    ]
    ids = {p.pdb_id for p in report.pairs}
    assert {"4L0P", "1xqi", "2snw", "1waa"}.issubset(ids)


def test_case_insensitive_pair_matching(tmp_path: Path):
    nat = tmp_path / "1ABC.pdb"
    mod = tmp_path / "fold_1abc_af_model_0.cif"
    nat.write_text("ATOM\n", encoding="utf-8")
    mod.write_text("data_test\n", encoding="utf-8")
    report = match_file_list([mod, nat])
    assert len(report.pairs) == 1
    assert report.pairs[0].native_path == nat
    assert report.pairs[0].model_path == mod
    assert report.pairs[0].pdb_id == "1ABC"


def test_rcsb_compound_extensions_and_pdb1_matching(tmp_path: Path):
    cases = [
        ("8wwe.pdb1", "fold_8wwe_af_model_0.cif", "8wwe"),
        ("8wwe.pdb1.gz", "fold_8wwe_af_model_0.cif.gz", "8wwe"),
        ("8wwe-assembly1.cif.gz", "fold_8wwe_model_0.pdb.gz", "8wwe"),
        ("pdb8wwe.ent.gz", "af_8wwe_model_0.cif", "8wwe"),
        ("1tst.bcif.gz", "fold_1tst_model_0.cif", "1tst"),
    ]
    for idx, (nat_name, mod_name, expected_id) in enumerate(cases):
        sub = tmp_path / f"case_{idx}"
        sub.mkdir()
        nat = sub / nat_name
        mod = sub / mod_name
        nat.write_bytes(b"placeholder")
        mod.write_bytes(b"placeholder")
        assert extract_pdb_id(nat).lower() == expected_id
        assert extract_pdb_id(mod).lower() == expected_id
        rep_list = match_file_list([nat, mod])
        assert len(rep_list.pairs) == 1, f"{nat_name} + {mod_name}: {rep_list}"
        assert rep_list.unpaired == [] and rep_list.ignored == []
        assert rep_list.pairs[0].pdb_id.lower() == expected_id
        rep_dir = match_folder(sub)
        assert len(rep_dir.pairs) == 1
        assert rep_dir.unpaired == [] and rep_dir.ignored == []
