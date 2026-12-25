"""compute_residue_profiles LRU cache: identical results, exact invalidation on any edit."""

from __future__ import annotations

import time

import gemmi
import numpy as np

from backend.core import plots
from backend.core.plots import (
    _compute_residue_profiles_uncached,
    clear_residue_profile_cache,
    compute_residue_profiles,
    structure_content_fingerprint,
)
from backend.tests import structgen as sg


def _small() -> gemmi.Structure:
    chains, _, _ = sg.oligomer(2, 24, seed=7)
    return sg.build([chains])


def test_cache_hit_matches_uncached_and_rebinds_session_id():
    clear_residue_profile_cache()
    st = _small()
    first = compute_residue_profiles(st, "sid-1", "obj")
    ref = _compute_residue_profiles_uncached(st.clone(), "sid-1", "obj")
    assert first == ref
    second = compute_residue_profiles(st.clone(), "sid-2", "obj")
    assert second["session_id"] == "sid-2"
    second["session_id"] = "sid-1"
    assert second == ref


def test_cached_result_is_isolated_from_caller_mutation():
    clear_residue_profile_cache()
    st = _small()
    a = compute_residue_profiles(st, "s", "obj")
    a["residues"][0]["sasa"] = -999.0
    a["chains"].append("ZZ")
    b = compute_residue_profiles(st, "s", "obj")
    assert b["residues"][0]["sasa"] != -999.0
    assert "ZZ" not in b["chains"]


def test_model_number_rebinds_profile_metadata_without_changing_coordinates():
    clear_residue_profile_cache()
    structure = _small()
    structure[0].num = 1
    structure.add_model(structure[0].clone())
    structure[1].num = 2
    original = compute_residue_profiles(structure, "first", "ensemble")
    assert original["ss_method"]["model_id"] == "1"

    structure[0].num = 7
    updated = compute_residue_profiles(structure, "second", "ensemble")
    assert updated["ss_method"]["model_id"] == "7"
    assert updated["residues"] == original["residues"]
    assert original["ss_method"]["model_id"] == "1"

    structure[0].num = 1
    restored = compute_residue_profiles(structure, "restored", "ensemble")
    assert restored["ss_method"]["model_id"] == "1"
    assert restored["session_id"] == "restored"


def test_fingerprint_includes_later_models_and_their_coordinates():
    structure = _small()
    structure.add_model(structure[0].clone())
    structure[1].num = 2
    initial = structure_content_fingerprint(structure)
    structure[1].num = 8
    assert structure_content_fingerprint(structure) != initial
    structure[1].num = 2
    assert structure_content_fingerprint(structure) == initial
    structure[1][0][0][0].pos.x += 0.01
    assert structure_content_fingerprint(structure) != initial


def test_fingerprint_changes_on_every_relevant_edit():
    base = _small()
    fp0 = structure_content_fingerprint(base)
    assert structure_content_fingerprint(base.clone()) == fp0

    moved = base.clone()
    moved[0][0][0][0].pos = gemmi.Position(
        moved[0][0][0][0].pos.x + 1e-6, moved[0][0][0][0].pos.y, moved[0][0][0][0].pos.z
    )
    renamed = base.clone()
    renamed[0][0].name = "Q"
    bfac = base.clone()
    bfac[0][0][0][0].b_iso += 0.01
    resn = base.clone()
    resn[0][0][0].name = "GLY" if resn[0][0][0].name != "GLY" else "ALA"
    remark = base.clone()
    remark.raw_remarks = list(remark.raw_remarks) + ["REMARK   1 ALPHAFOLD"]
    cropped = base.clone()
    del cropped[0][0][0]

    fps = {structure_content_fingerprint(s) for s in (moved, renamed, bfac, resn, remark, cropped)}
    assert fp0 not in fps
    assert len(fps) == 6


def test_cache_is_bounded_and_keyed_on_name_and_source(monkeypatch):
    clear_residue_profile_cache()
    st = _small()
    a = compute_residue_profiles(st, "s", "plain_model")
    b = compute_residue_profiles(st, "s", "alphafold_model")
    assert a["bfactor_mode"] == "bfactor"
    assert b["bfactor_mode"] == "bfactor"
    assert len(plots._profile_cache) == 2

    monkeypatch.setattr(plots, "_PROFILE_CACHE_MAX", 3)
    clear_residue_profile_cache()
    for i in range(6):
        s = st.clone()
        s[0][0][0][0].b_iso = float(i)
        compute_residue_profiles(s, "s", "obj")
    assert len(plots._profile_cache) == 3


def test_cache_hit_is_much_faster_than_sasa():
    clear_residue_profile_cache()
    chains, _, _ = sg.oligomer(4, 120, seed=11)
    st = sg.build([chains])
    t0 = time.perf_counter()
    compute_residue_profiles(st, "s", "obj")
    miss = time.perf_counter() - t0
    t1 = time.perf_counter()
    compute_residue_profiles(st.clone(), "s", "obj")
    hit = time.perf_counter() - t1
    assert hit < miss / 3, (hit, miss)
    assert np.isfinite(hit)
