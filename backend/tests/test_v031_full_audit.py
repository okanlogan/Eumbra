"""v0.3.1 full-application audit: every backend route family with normal and hostile inputs.

Covers file loading (PDB / mmCIF / SDF / multi-model / 10k+ atoms / malformed / empty), structure
editing, exports that must re-parse with exact atom counts, analysis & Fovea Plots endpoints on fresh
and session-restored proteins, `.eumbra` sessions holding parent + `<parent>_chain_<X>` copies,
config/recent list, scripts, convert, export, help PDF, static assets and the sidebar logo.
"""

from __future__ import annotations

import base64
import gzip
import importlib.util
import io
import json
import math
from pathlib import Path

import gemmi
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app

ROOT = Path(__file__).resolve().parent.parent.parent


# ---------------------------------------------------------------------------
# Synthetic structures
# ---------------------------------------------------------------------------

AA = ("ALA", "GLY", "SER", "LEU", "VAL", "THR", "ASP", "LYS")


def _helix_pdb(chains: str = "ABCDE", n_res: int = 12, model_count: int = 1, hetatm: bool = True) -> str:
    """Ideal-ish alpha helices (N, CA, C, O, CB per residue), one per chain, plus a water per chain."""
    lines = ["HEADER    SYNTHETIC HELIX BUNDLE"]
    for model in range(1, model_count + 1):
        if model_count > 1:
            lines.append(f"MODEL     {model:4d}")
        serial = 1
        for ci, ch in enumerate(chains):
            ox = 14.0 * math.cos(ci * 2 * math.pi / max(1, len(chains)))
            oy = 14.0 * math.sin(ci * 2 * math.pi / max(1, len(chains)))
            for r in range(1, n_res + 1):
                t = math.radians(100.0 * r)
                z = 1.5 * r + 0.1 * (model - 1)
                resn = AA[(r + ci) % len(AA)]
                atoms = (
                    ("N", "N", 1.55 * math.cos(t - 0.45), 1.55 * math.sin(t - 0.45), z - 0.55),
                    ("CA", "C", 2.3 * math.cos(t), 2.3 * math.sin(t), z),
                    ("C", "C", 1.6 * math.cos(t + 0.5), 1.6 * math.sin(t + 0.5), z + 0.6),
                    ("O", "O", 1.9 * math.cos(t + 0.75), 1.9 * math.sin(t + 0.75), z + 1.7),
                    ("CB", "C", 3.4 * math.cos(t + 0.15), 3.4 * math.sin(t + 0.15), z - 0.3),
                )
                for name, el, x, y, zz in atoms:
                    lines.append(
                        f"ATOM  {serial:5d} {name:<4s} {resn} {ch}{r:4d}    "
                        f"{ox + x:8.3f}{oy + y:8.3f}{zz:8.3f}  1.00{20.0 + r:6.2f}          {el:>2s}"
                    )
                    serial += 1
            if hetatm:
                lines.append(
                    f"HETATM{serial:5d}  O   HOH {ch}{900:4d}    "
                    f"{ox + 6.0:8.3f}{oy:8.3f}{0.0:8.3f}  1.00 30.00           O"
                )
                serial += 1
            lines.append(f"TER   {serial:5d}      {AA[(n_res + ci) % len(AA)]} {ch}{n_res:4d}")
            serial += 1
        if model_count > 1:
            lines.append("ENDMDL")
    lines.append("END")
    return "\n".join(lines) + "\n"


SDF_BENZENE = """benzene
  synthetic

  6  6  0  0  0  0  0  0  0  0999 V2000
    1.3900    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
    0.6950    1.2038    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
   -0.6950    1.2038    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
   -1.3900    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
   -0.6950   -1.2038    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
    0.6950   -1.2038    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0
  1  2  2  0
  2  3  1  0
  3  4  2  0
  4  5  1  0
  5  6  2  0
  6  1  1  0
M  END
$$$$
"""


def _count_atoms_text(text: str, fmt: str) -> int:
    st = gemmi.read_pdb_string(text) if fmt == "pdb" else gemmi.make_structure_from_block(gemmi.cif.read_string(text).sole_block())
    return sum(len(r) for ch in st[0] for r in ch)


@pytest.fixture()
def client(tmp_path: Path, monkeypatch) -> TestClient:
    monkeypatch.setenv("EUMBRA_DATA_DIR", str(tmp_path / "app_data"))
    c = TestClient(create_app())
    c.delete("/api/editor/sessions")
    yield c
    c.delete("/api/editor/sessions")


def _open(client: TestClient, tmp_path: Path, name: str, text: str) -> dict:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    r = client.post("/api/editor/open", json={"path": str(p)})
    assert r.status_code == 200, r.text
    return r.json()


def _keys(sess: dict, chain: str) -> list[dict]:
    ch = next(c for c in sess["chains"] if c["name"] == chain)
    return [{"chain": chain, "seq": r["seq"], "icode": r["icode"]} for r in ch["residues"]]


# ---------------------------------------------------------------------------
# 1. File loading & formats
# ---------------------------------------------------------------------------


def test_open_pdb_mmcif_gz_and_upload_roundtrip(client, tmp_path):
    pdb = _helix_pdb("AB", 10)
    s_pdb = _open(client, tmp_path, "two.pdb", pdb)
    assert [c["name"] for c in s_pdb["chains"]] == ["A", "B"]
    assert s_pdb["counts"]["atoms"] == 2 * 10 * 5 + 2
    assert s_pdb["counts"]["waters"] == 2
    assert s_pdb["editable"] is True

    st = gemmi.read_pdb_string(pdb)
    st.setup_entities()
    cif_text = st.make_mmcif_document().as_string()
    s_cif = _open(client, tmp_path, "two.cif", cif_text)
    assert s_cif["counts"]["atoms"] == s_pdb["counts"]["atoms"]

    gz = tmp_path / "two_gz.pdb.gz"
    gz.write_bytes(gzip.compress(pdb.encode()))
    r_gz = client.post("/api/editor/open", json={"path": str(gz)})
    assert r_gz.status_code == 200, r_gz.text
    assert r_gz.json()["counts"]["atoms"] == s_pdb["counts"]["atoms"]

    r_up = client.post("/api/editor/upload", files={"file": ("up.pdb", pdb.encode(), "chemical/x-pdb")})
    assert r_up.status_code == 200, r_up.text
    assert r_up.json()["counts"]["atoms"] == s_pdb["counts"]["atoms"]

    r_txt = client.post("/api/editor/from-text", json={"name": "txt", "data": pdb, "format": "pdb"})
    assert r_txt.status_code == 200
    assert len(client.get("/api/editor/sessions").json()["sessions"]) == 5


def test_open_sdf_ligand_is_view_only_but_loads(client, tmp_path):
    p = tmp_path / "benzene.sdf"
    p.write_text(SDF_BENZENE, encoding="utf-8")
    r = client.post("/api/editor/open", json={"path": str(p)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["format"].lower() == "sdf"
    assert body["editable"] is False
    assert "benzene" in body["data"]


def test_multi_model_pdb_keeps_first_model_and_reports(client, tmp_path):
    s = _open(client, tmp_path, "nmr.pdb", _helix_pdb("A", 8, model_count=3, hetatm=False))
    assert s["counts"]["atoms"] == 8 * 5
    assert [c["name"] for c in s["chains"]] == ["A"]


def test_large_structure_over_10k_atoms(client, tmp_path):
    s = _open(client, tmp_path, "big.pdb", _helix_pdb("ABCDEFGH", 270, hetatm=False))
    assert s["counts"]["atoms"] == 8 * 270 * 5  # 10,800 atoms
    sid = s["session_id"]
    r = client.get(f"/api/analysis/{sid}/ramachandran")
    assert r.status_code == 200
    r_split = client.post(f"/api/editor/{sid}/split-chains")
    assert r_split.status_code == 200
    assert len(r_split.json()["objects"]) == 8
    assert client.get(f"/api/editor/{sid}").json()["counts"]["atoms"] == 10800


@pytest.mark.parametrize(
    "name, payload",
    [
        ("empty.pdb", b""),
        ("blank.pdb", b"   \n\n"),
        ("garbage.pdb", b"this is not a structure at all\n" * 5),
        ("binary.cif", bytes(range(256)) * 4),
        ("bad.cif", b"data_x\nloop_\n_atom_site.id\n1 2 3\n"),
        ("bad.pdb.gz", b"\x1f\x8b\x08\x00broken"),
        ("notes.txt", b"ATOM      1  N   ALA A   1"),
    ],
)
def test_malformed_files_rejected_cleanly(client, tmp_path, name, payload):
    good = _open(client, tmp_path, "keep.pdb", _helix_pdb("A", 4))
    p = tmp_path / name
    p.write_bytes(payload)
    r = client.post("/api/editor/open", json={"path": str(p)})
    assert r.status_code == 400, f"{name}: {r.status_code} {r.text}"
    r_up = client.post("/api/editor/upload", files={"file": (name, payload, "application/octet-stream")})
    assert r_up.status_code == 400, f"upload {name}: {r_up.status_code} {r_up.text}"
    sessions = client.get("/api/editor/sessions").json()["sessions"]
    assert [s["session_id"] for s in sessions] == [good["session_id"]]


def test_missing_paths_and_unknown_sessions(client, tmp_path):
    assert client.post("/api/editor/open", json={"path": str(tmp_path / "nope.pdb")}).status_code in (400, 404)
    assert client.post("/api/editor/open", json={"path": str(tmp_path)}).status_code in (400, 404)
    assert client.post("/api/editor/open", json={"path": ""}).status_code in (400, 404, 422)
    for method, url in (
        ("get", "/api/editor/zzz"),
        ("delete", "/api/editor/zzz"),
        ("post", "/api/editor/zzz/split-chains"),
        ("post", "/api/editor/zzz/undo"),
        ("get", "/api/analysis/zzz/ramachandran"),
        ("get", "/api/analysis/zzz/profiles"),
        ("get", "/api/analysis/zzz/contact-map"),
    ):
        r = getattr(client, method)(url)
        assert r.status_code == 404, f"{method} {url} -> {r.status_code}"
    assert client.post("/api/editor/zzz/crop", json={"residues": [{"chain": "A", "seq": 1}]}).status_code == 404


# ---------------------------------------------------------------------------
# 2. Structure editing
# ---------------------------------------------------------------------------


def test_create_extract_delete_split_and_exports_reparse(client, tmp_path):
    src = _open(client, tmp_path, "5FJV.pdb", _helix_pdb("ABCDE", 6))
    sid = src["session_id"]
    total = src["counts"]["atoms"]
    per_chain = 6 * 5 + 1

    crop = client.post(f"/api/editor/{sid}/crop", json={"residues": _keys(src, "A"), "name": "5FJV_chain_A"})
    assert crop.status_code == 200
    assert crop.json()["name"] == "5FJV_chain_A"
    assert crop.json()["counts"]["atoms"] == per_chain
    assert client.get(f"/api/editor/{sid}").json()["counts"]["atoms"] == total  # parent intact

    ext = client.post(f"/api/editor/{sid}/extract", json={"residues": _keys(src, "B"), "name": "exB"})
    assert ext.status_code == 200
    assert ext.json()["source"]["counts"]["atoms"] == total - per_chain
    assert [c["name"] for c in ext.json()["extracted"]["chains"]] == ["B"]

    # Extracting everything that is left must be refused (would leave an empty parent)
    left = ext.json()["source"]
    all_keys = [k for ch in "ACDE" for k in _keys(left, ch)]
    r_all = client.post(f"/api/editor/{sid}/extract", json={"residues": all_keys, "name": "everything"})
    assert r_all.status_code == 400
    assert client.get(f"/api/editor/{sid}").json()["counts"]["atoms"] == total - per_chain

    # Hostile crop / extract inputs
    assert client.post(f"/api/editor/{sid}/crop", json={"residues": []}).status_code == 400
    assert client.post(f"/api/editor/{sid}/crop", json={"residues": [{"chain": "Z", "seq": 99}]}).status_code == 400
    assert client.post(f"/api/editor/{sid}/extract", json={"residues": [{"chain": "Z", "seq": 1}]}).status_code == 400
    assert client.post(f"/api/editor/{sid}/crop", json={"residues": "chain A"}).status_code == 422

    # delete_residues / delete_chains / rename_chain / remove ops, with undo / redo
    r_del = client.post(f"/api/editor/{sid}/op", json={"op": "delete_residues", "residues": [{"chain": "A", "seq": 1, "icode": ""}]})
    assert r_del.status_code == 200
    assert r_del.json()["counts"]["atoms"] == total - per_chain - 5
    assert client.post(f"/api/editor/{sid}/undo").json()["counts"]["atoms"] == total - per_chain
    assert client.post(f"/api/editor/{sid}/redo").json()["counts"]["atoms"] == total - per_chain - 5
    client.post(f"/api/editor/{sid}/undo")

    assert client.post(f"/api/editor/{sid}/op", json={"op": "rename_chain", "old": "A", "new": "Q"}).status_code == 200
    assert client.post(f"/api/editor/{sid}/op", json={"op": "rename_chain", "old": "Q", "new": "C"}).status_code == 400
    assert client.post(f"/api/editor/{sid}/op", json={"op": "rename_chain", "old": "Z", "new": "Y"}).status_code == 400
    assert client.post(f"/api/editor/{sid}/op", json={"op": "delete_chains", "chains": ["Q"]}).status_code == 200
    assert client.post(f"/api/editor/{sid}/op", json={"op": "delete_chains", "chains": ["C", "D", "E"]}).status_code == 400
    r_sol = client.post(f"/api/editor/{sid}/op", json={"op": "remove_solvent"})
    assert r_sol.status_code == 200 and r_sol.json()["counts"]["waters"] == 0
    assert client.post(f"/api/editor/{sid}/op", json={"op": "remove_hydrogens"}).status_code == 200
    assert client.post(f"/api/editor/{sid}/op", json={"op": "remove_ligands"}).status_code == 200
    assert client.post(f"/api/editor/{sid}/op", json={"op": "keep_standard_aa"}).status_code == 200
    assert client.post(f"/api/editor/{sid}/op", json={"op": "explode"}).status_code in (400, 422)

    final = client.get(f"/api/editor/{sid}").json()
    for fmt in ("pdb", "cif"):
        out = tmp_path / f"export.{fmt}"
        r_save = client.post(f"/api/editor/{sid}/save", json={"path": str(out), "format": fmt})
        assert r_save.status_code == 200, r_save.text
        assert _count_atoms_text(out.read_text(encoding="utf-8"), fmt) == final["counts"]["atoms"]
        r_dl = client.get(f"/api/editor/{sid}/download", params={"format": fmt})
        assert r_dl.status_code == 200
        assert _count_atoms_text(r_dl.content.decode("utf-8"), fmt) == final["counts"]["atoms"]
        reopened = client.post("/api/editor/open", json={"path": str(out)}).json()
        assert reopened["counts"]["atoms"] == final["counts"]["atoms"]

    # Saving into a missing directory or an invalid format is a clean client error, never a 500
    bad_dir = client.post(f"/api/editor/{sid}/save", json={"path": str(tmp_path / "no" / "such" / "x.pdb")})
    assert bad_dir.status_code in (200, 400), bad_dir.text
    assert client.post(f"/api/editor/{sid}/save", json={"path": str(tmp_path / "x.pdb"), "format": "xyz"}).status_code == 422
    assert client.get(f"/api/editor/{sid}/download", params={"format": "exe"}).status_code == 422


def test_split_chains_and_view_only_guards(client, tmp_path):
    src = _open(client, tmp_path, "P.pdb", _helix_pdb("ABC", 5))
    res = client.post(f"/api/editor/{src['session_id']}/split-chains").json()
    assert [o["name"] for o in res["objects"]] == ["P_chain_A", "P_chain_B", "P_chain_C"]
    assert sum(o["counts"]["atoms"] for o in res["objects"]) == src["counts"]["atoms"]
    assert client.get(f"/api/editor/{src['session_id']}").json()["counts"]["atoms"] == src["counts"]["atoms"]

    p = tmp_path / "lig.sdf"
    p.write_text(SDF_BENZENE, encoding="utf-8")
    lig = client.post("/api/editor/open", json={"path": str(p)}).json()
    assert client.post(f"/api/editor/{lig['session_id']}/split-chains").status_code == 400
    assert client.post(f"/api/editor/{lig['session_id']}/op", json={"op": "remove_solvent"}).status_code == 400


def test_rmsd_align_interface_sasa(client, tmp_path):
    a = _open(client, tmp_path, "a.pdb", _helix_pdb("AB", 10, hetatm=False))
    b = _open(client, tmp_path, "b.pdb", _helix_pdb("AB", 10, hetatm=False))
    sa, sb = a["session_id"], b["session_id"]
    r = client.post("/api/editor/rmsd", json={"sid_a": sa, "sid_b": sb})
    assert r.status_code == 200 and r.json()["rmsd"] < 1e-3
    assert client.post("/api/editor/rms-cur", json={"sid_a": sa, "sid_b": sb}).json()["rmsd"] < 1e-3
    al = client.post("/api/editor/align", json={"mobile_sid": sa, "target_sid": sb})
    assert al.status_code == 200
    assert client.post("/api/editor/align", json={"mobile_sid": sa, "target_sid": sa}).status_code == 400
    assert client.post("/api/editor/rmsd", json={"sid_a": sa, "sid_b": "nope"}).status_code == 404
    iface = client.post(f"/api/editor/{sa}/interface", json={"cutoff": 30.0})
    assert iface.status_code == 200 and isinstance(iface.json()["residues"], list)
    sasa = client.post(f"/api/editor/{sa}/sasa", json={})
    assert sasa.status_code == 200 and sasa.json()["complex"] > 0
    assert client.post(f"/api/editor/{sa}/interface", json={"cutoff": -1}).status_code in (200, 400, 422)


# ---------------------------------------------------------------------------
# 3. Analysis & Fovea Plots
# ---------------------------------------------------------------------------


def _check_plots(client, sid):
    rama = client.get(f"/api/analysis/{sid}/ramachandran")
    assert rama.status_code == 200, rama.text
    pts = rama.json().get("points") or rama.json().get("residues") or []
    assert isinstance(pts, list) and len(pts) > 0
    for pt in pts:
        for k in ("phi", "psi"):
            v = pt.get(k)
            assert v is None or -180.0 <= float(v) <= 180.0
    for cutoff in (2, 8, 30):
        cm = client.get(f"/api/analysis/{sid}/contact-map", params={"cutoff": cutoff})
        assert cm.status_code == 200, cm.text
    for bad in (1, 31, "abc"):
        assert client.get(f"/api/analysis/{sid}/contact-map", params={"cutoff": bad}).status_code == 422
    prof = client.get(f"/api/analysis/{sid}/profiles")
    assert prof.status_code == 200, prof.text
    return rama.json(), prof.json()


def test_analysis_on_fresh_and_session_restored_structures(client, tmp_path):
    s = _open(client, tmp_path, "rama.pdb", _helix_pdb("AB", 15))
    rama_a, prof_a = _check_plots(client, s["session_id"])

    payload = {
        "schema_version": 1,
        "active_session_id": s["session_id"],
        "objects": [{"session": s, "baseColor": "#26e626", "paletteIndex": 0, "visible": True, "layers": []}],
    }
    out = tmp_path / "rama.eumbra"
    assert client.post("/api/sessions/save", json={"path": str(out), "session": payload}).status_code == 200
    client.delete("/api/editor/sessions")
    restored = client.post("/api/sessions/open", json={"path": str(out)})
    assert restored.status_code == 200
    rsid = restored.json()["session"]["objects"][0]["session"]["session_id"]
    rama_b, prof_b = _check_plots(client, rsid)
    assert json.dumps(rama_a, sort_keys=True) == json.dumps(rama_b, sort_keys=True)
    assert json.dumps(prof_a, sort_keys=True) == json.dumps(prof_b, sort_keys=True)


def test_analysis_on_ligand_only_structure_is_clean_error(client, tmp_path):
    p = tmp_path / "lig.sdf"
    p.write_text(SDF_BENZENE, encoding="utf-8")
    sid = client.post("/api/editor/open", json={"path": str(p)}).json()["session_id"]
    for url in (f"/api/analysis/{sid}/ramachandran", f"/api/analysis/{sid}/profiles", f"/api/analysis/{sid}/contact-map"):
        assert client.get(url).status_code in (200, 400), url


# ---------------------------------------------------------------------------
# 4. Sessions & config
# ---------------------------------------------------------------------------


def _wb_object(sess: dict, color: str, derived: dict | None = None, visible: bool = True) -> dict:
    obj = {
        "session": sess,
        "baseColor": color,
        "paletteIndex": 0,
        "visible": visible,
        "labelMode": "residue",
        "customLabels": [{"id": "l1", "selection": "chain A and resi 1", "prop": "resn"}],
        "layers": [
            {"id": "c1", "selection": "all", "method": "cartoon", "colorMethod": "solid", "solidColor": color, "opacity": 1.0, "visible": True}
        ],
    }
    if derived:
        obj["derivedFrom"] = derived
    return obj


def test_session_with_chain_copy_roundtrip_and_repeated_cycles(client, tmp_path):
    parent = _open(client, tmp_path, "5FJV.pdb", _helix_pdb("ABCDE", 6))
    psid = parent["session_id"]
    copy = client.post(f"/api/editor/{psid}/crop", json={"residues": _keys(parent, "A"), "name": "5FJV_chain_A"}).json()
    link = {"parentSid": psid, "parentName": "5FJV", "chain": "A"}

    def payload(objs, history):
        return {
            "schema_version": 1,
            "active_session_id": psid,
            "active_preset": "publication",
            "bg_color": "#ffffff",
            "camera_view": [1, 2, 3, -60, 0, 0, 0, 1],
            "custom_colors": {"espresso": "#4b2e20"},
            "aliases": {"g": "colour green, 5FJV chain A"},
            "console_history": history,
            "selections": {"pocket": {"name": "pocket", "expr": "chain B", "residues": [{"chain": "B", "seq": 1, "icode": ""}], "visible": True}},
            "measurements": [
                {"name": "d1", "a": {"x": 0, "y": 0, "z": 0, "label": "A:1"}, "b": {"x": 3, "y": 4, "z": 0, "label": "B:1"}, "distance": 5.0}
            ],
            "objects": objs,
        }

    objs = [_wb_object(parent, "#26e626"), _wb_object(copy, "#00ff00", link)]
    path = tmp_path / "ws.eumbra"
    history = ["colour green, 5FJV chain A"]
    for cycle in range(4):
        r_save = client.post("/api/sessions/save", json={"path": str(path), "session": payload(objs, history)})
        assert r_save.status_code == 200, r_save.text
        client.delete("/api/editor/sessions")
        r_open = client.post("/api/sessions/open", json={"path": str(path)})
        assert r_open.status_code == 200, r_open.text
        s = r_open.json()["session"]
        names = [o["session"]["name"] for o in s["objects"]]
        assert names == ["5FJV", "5FJV_chain_A"], names
        assert s["objects"][0]["session"]["counts"]["atoms"] == parent["counts"]["atoms"]
        assert [c["name"] for c in s["objects"][0]["session"]["chains"]] == list("ABCDE")
        assert s["objects"][1].get("derivedFrom") == link, s["objects"][1]
        assert "derivedFrom" not in s["objects"][0] or not s["objects"][0]["derivedFrom"]
        assert s["custom_colors"] == {"espresso": "#4b2e20"}
        assert s["measurements"][0]["distance"] == 5.0
        assert s["camera_view"] == [1, 2, 3, -60, 0, 0, 0, 1]
        assert s["console_history"] == history
        assert s["objects"][0]["customLabels"][0]["prop"] == "resn"
        # live backend store matches the restored scene
        live = client.get("/api/editor/sessions").json()["sessions"]
        assert sorted(x["name"] for x in live) == ["5FJV", "5FJV_chain_A"]
        # edit between cycles: recolor the copy and append history
        objs = [
            {**o, "session": o["session"]} if i == 0 else {**_wb_object(o["session"], f"#00ff{cycle:02d}", link)}
            for i, o in enumerate(s["objects"])
        ]
        history = history + [f"color #00ff{cycle:02d}, 5FJV_chain_A"]

    # export-bytes (gzip + plain) re-uploads cleanly
    for compress in (True, False):
        r_b = client.post("/api/sessions/export-bytes", json={"session": payload(objs, history), "compress": compress})
        assert r_b.status_code == 200, r_b.text
        raw = r_b.content
        if r_b.headers.get("content-type", "").startswith("application/json") and not compress:
            body = r_b.json()
            raw = base64.b64decode(body["data"]) if isinstance(body, dict) and "data" in body else raw
        r_up = client.post("/api/sessions/upload", files={"file": ("x.eumbra", raw, "application/octet-stream")})
        assert r_up.status_code == 200, r_up.text
        assert r_up.json()["session"]["objects"][1]["derivedFrom"] == link


def test_hostile_derived_from_values_are_dropped(client, tmp_path):
    s = _open(client, tmp_path, "h.pdb", _helix_pdb("A", 4))
    for bad in ("string", 42, {"parentSid": "", "chain": "A"}, {"parentSid": "x"}, None):
        obj = _wb_object(s, "#123456")
        obj["derivedFrom"] = bad
        p = tmp_path / "h.eumbra"
        assert client.post("/api/sessions/save", json={"path": str(p), "session": {"schema_version": 1, "objects": [obj]}}).status_code == 200
        r = client.post("/api/sessions/open", json={"path": str(p)})
        assert r.status_code == 200, r.text
        assert not r.json()["session"]["objects"][0].get("derivedFrom")


def test_recent_sessions_cap_and_dedup(client, tmp_path):
    s = _open(client, tmp_path, "r.pdb", _helix_pdb("A", 3))
    payload = {"schema_version": 1, "objects": [_wb_object(s, "#26e626")]}
    for i in range(8):
        client.post("/api/sessions/save", json={"path": str(tmp_path / f"r{i}.eumbra"), "session": payload})
    client.post("/api/sessions/save", json={"path": str(tmp_path / "r7.eumbra"), "session": payload})
    recent = client.get("/api/sessions/recent").json()["recent_sessions"]
    assert len(recent) == 5
    assert [Path(r["path"]).name for r in recent] == ["r7.eumbra", "r6.eumbra", "r5.eumbra", "r4.eumbra", "r3.eumbra"]
    (tmp_path / "r6.eumbra").unlink()
    recent = client.get("/api/sessions/recent").json()["recent_sessions"]
    assert [r["exists"] for r in recent] == [True, False, True, True, True]


def test_session_save_edge_cases(client, tmp_path):
    assert client.post("/api/sessions/save", json={"path": str(tmp_path / "a.eumbra"), "session": {"schema_version": 1, "objects": []}}).status_code == 200
    assert client.post("/api/sessions/save", json={"path": "", "session": {"schema_version": 1}}).status_code in (400, 422)
    assert client.post("/api/sessions/open", json={"path": str(tmp_path / "missing.eumbra")}).status_code == 404
    junk = tmp_path / "junk.eumbra"
    junk.write_text("{not json", encoding="utf-8")
    assert client.post("/api/sessions/open", json={"path": str(junk)}).status_code == 400
    assert client.post("/api/sessions/upload", files={"file": ("e.eumbra", b"", "application/octet-stream")}).status_code == 400
    assert client.post("/api/sessions/upload", files={"file": ("e.eumbra", b"[1,2,3]", "application/octet-stream")}).status_code == 400


# ---------------------------------------------------------------------------
# 5. Tools, scripts, convert, export, fetch, help, static assets & icons
# ---------------------------------------------------------------------------


def test_health_tools_and_help_pdf(client, tmp_path):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["version"]
    tools = client.get("/api/tools")
    assert tools.status_code == 200
    pdf = client.get("/api/help/commands-pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    out = tmp_path / "manual.pdf"
    assert client.post("/api/help/save-commands-pdf", json={"output_path": str(out)}).status_code == 200
    assert out.read_bytes().startswith(b"%PDF")


def test_pdf_manual_module_and_help_text_mentions_chain_copy(tmp_path):
    from backend.core.pdf_manual import generate_command_reference_pdf

    out = generate_command_reference_pdf(tmp_path / "ref.pdf")
    import re
    import zlib

    raw = Path(out).read_bytes()
    assert raw.startswith(b"%PDF")
    chunks = [raw]
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        try:
            chunks.append(zlib.decompress(m.group(1)))
        except zlib.error:
            chunks.append(m.group(1))
    text = b"".join(chunks).decode("latin-1")
    assert "_chain_X" in text and "ONLY extract removes atoms" in text


def test_scripts_read_and_errors(client, tmp_path):
    pml = tmp_path / "setup.pml"
    pml.write_text("color green, chain A\n# comment\nzoom\n", encoding="utf-8")
    r = client.post("/api/scripts/read", json={"path": str(pml)})
    assert r.status_code == 200, r.text
    assert "color green, chain A" in json.dumps(r.json())
    assert client.post("/api/scripts/read", json={"path": str(tmp_path / "nope.pml")}).status_code in (400, 404)
    assert client.post("/api/scripts/run-python", json={"path": str(tmp_path / "nope.py")}).status_code in (400, 404)


def test_convert_pdb_to_cif_and_bad_input(client, tmp_path):
    src = tmp_path / "conv.pdb"
    src.write_text(_helix_pdb("AB", 4), encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    r = client.post("/api/convert", json={"paths": [str(src)], "target_format": "cif", "output_dir": str(out_dir)})
    assert r.status_code == 200, r.text
    cifs = list(out_dir.glob("*.cif"))
    assert len(cifs) == 1
    assert _count_atoms_text(cifs[0].read_text(encoding="utf-8"), "cif") == 2 * 4 * 5 + 2
    bad = client.post("/api/convert", json={"paths": [str(tmp_path / "missing.pdb")], "target_format": "cif"})
    assert bad.status_code in (200, 400, 422)
    if bad.status_code == 200:
        assert json.dumps(bad.json()).lower().count("error") or json.dumps(bad.json()).lower().count("fail")


def test_export_chart_validates_data_url(client, tmp_path):
    png_1x1 = base64.b64encode(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
            "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
        )
    ).decode()
    out = tmp_path / "chart.png"
    ok = client.post("/api/export/chart", json={"data_url": f"data:image/png;base64,{png_1x1}", "output_path": str(out)})
    assert ok.status_code == 200, ok.text
    assert out.read_bytes().startswith(b"\x89PNG")
    bad = client.post("/api/export/chart", json={"data_url": "not-a-data-url", "output_path": str(tmp_path / "x.png")})
    assert bad.status_code in (400, 422)


def test_fetch_rejects_invalid_queries_without_network(client):
    assert client.get("/api/fetch", params={"query": "x"}).status_code == 422
    assert client.get("/api/fetch", params={"query": "a" * 80}).status_code == 422
    assert client.get("/api/fetch").status_code == 422


@pytest.mark.skipif(not (ROOT / "frontend" / "dist" / "index.html").is_file(), reason="frontend not built")
def test_static_assets_logo_favicon_and_404s(client):
    root = client.get("/")
    assert root.status_code == 200 and "<html" in root.text.lower()
    for asset in ("/favicon.png", "/eumbra-logo.png"):
        r = client.get(asset)
        assert r.status_code == 200, asset
        assert r.content.startswith(b"\x89PNG"), asset
    assert client.get("/missing-file.png").status_code == 404
    assert client.get("/assets/does-not-exist.js").status_code == 404
    assert client.get("/plots").status_code == 200  # SPA route
    assert client.get("/api/not-a-route").status_code == 404
    for traversal in ("/..%2f..%2fbackend%2fconfig.py", "/../backend/config.py", "/%2e%2e/%2e%2e/eumbra.py"):
        r = client.get(traversal)
        assert r.status_code in (200, 404)
        assert b"APP_VERSION" not in r.content and b"def main" not in r.content


def _load_build_module():
    spec = importlib.util.spec_from_file_location("eumbra_build_audit", ROOT / "packaging" / "build.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_transparent_sidebar_logo_has_alpha_and_transparent_corners():
    from PIL import Image

    out = _load_build_module().ensure_icons(ROOT)
    logo = Image.open(out["logo"])
    assert logo.mode == "RGBA"
    assert logo.size == (256, 256)
    w, h = logo.size
    for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (2, h // 2), (w // 2, 2)):
        assert logo.getpixel(xy)[3] == 0, xy
    assert logo.getpixel((w // 2, h // 2))[3] == 255  # centre dot is opaque
    alpha = logo.getchannel("A")
    hist = alpha.histogram()
    assert hist[0] > 0.2 * w * h and hist[255] > 0.15 * w * h
    # no dark fringe: opaque pixels are the warm logo colours, not the backdrop
    px = logo.load()
    dark_opaque = sum(
        1 for y in range(0, h, 2) for x in range(0, w, 2) if px[x, y][3] > 200 and sum(px[x, y][:3]) < 60
    )
    assert dark_opaque == 0
    # frontend/dist (dev + frozen bundles serve this copy)
    dist_logo = ROOT / "frontend" / "dist" / "eumbra-logo.png"
    if dist_logo.is_file():
        assert Image.open(dist_logo).mode == "RGBA"


def test_make_transparent_logo_on_synthetic_image():
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (200, 200), (25, 17, 14))
    d = ImageDraw.Draw(img)
    d.ellipse((40, 40, 160, 160), outline=(213, 147, 72), width=12)
    d.ellipse((90, 90, 110, 110), fill=(213, 147, 72))
    logo = _load_build_module().make_transparent_logo(img.convert("RGBA"), size=128)
    assert logo.mode == "RGBA" and logo.size == (128, 128)
    assert logo.getpixel((0, 0))[3] == 0
    assert logo.getpixel((64, 64))[3] == 255
    assert logo.getpixel((64, 40))[3] == 0  # backdrop enclosed by the ring is transparent too
    buf = io.BytesIO()
    logo.save(buf, format="PNG")
    assert buf.getvalue().startswith(b"\x89PNG")


# ---------------------------------------------------------------------------
# 6. Regression tests for bugs found by this audit
# ---------------------------------------------------------------------------


def test_sync_sessions_rejects_empty_or_garbage_without_touching_live_store(client, tmp_path):
    good = _open(client, tmp_path, "live.pdb", _helix_pdb("AB", 4))
    for bad_data in ("garbage", "", "END\n", "data_x\n"):
        r = client.post(
            "/api/editor/sync-sessions",
            json={"sessions": [{"session_id": "q", "name": "q", "editable": True, "format": "pdb", "data": bad_data}]},
        )
        assert r.status_code == 400, f"{bad_data!r}: {r.status_code}"
        live = client.get("/api/editor/sessions").json()["sessions"]
        assert [s["session_id"] for s in live] == [good["session_id"]]
        full = client.get(f"/api/editor/{good['session_id']}").json()
        assert full["counts"]["atoms"] == good["counts"]["atoms"]
    # A valid sync (the undo path) still works, including an empty scene
    ok = client.post("/api/editor/sync-sessions", json={"sessions": [{"session_id": good["session_id"], "name": "live", "data": None}]})
    assert ok.status_code == 200
    assert client.post("/api/editor/sync-sessions", json={"sessions": []}).status_code == 200


def test_save_to_directory_path_is_client_error(client, tmp_path):
    s = _open(client, tmp_path, "d.pdb", _helix_pdb("A", 3))
    r = client.post(f"/api/editor/{s['session_id']}/save", json={"path": str(tmp_path)})
    assert r.status_code == 400, r.text
    nested = tmp_path / "new" / "dir" / "d.cif"
    r2 = client.post(f"/api/editor/{s['session_id']}/save", json={"path": str(nested), "format": "cif"})
    assert r2.status_code == 200 and nested.is_file()


@pytest.mark.parametrize("cutoff", [0, -1, 1e9])
def test_interface_cutoff_validated(client, tmp_path, cutoff):
    s = _open(client, tmp_path, "i.pdb", _helix_pdb("AB", 3))
    assert client.post(f"/api/editor/{s['session_id']}/interface", json={"cutoff": cutoff}).status_code == 422


def test_run_python_only_accepts_py_files(client, tmp_path):
    p = tmp_path / "not_a_script.pdb"
    p.write_text(_helix_pdb("A", 2), encoding="utf-8")
    r = client.post("/api/scripts/run-python", json={"path": str(p)})
    assert r.status_code == 400
    assert ".py" in r.json()["detail"]
