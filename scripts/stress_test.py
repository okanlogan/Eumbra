"""Comprehensive local E2E stress test suite for Eumbra (0-token execution).

Auto-detects Google Drive ``<DriveRoot>/Eumbra/02_Test_Data/stress_fixtures`` (or falls back
to a temporary directory), generates and caches realistic multi-chain / archive / malformed
fixtures, exercises all core backend endpoints + high-quality exports, measures latency and
memory usage, prints a `[STRESS_SUMMARY_START]..[STRESS_SUMMARY_END]` table, and exits 0/1.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
import io
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402
import gemmi  # noqa: E402
import numpy as np  # noqa: E402
import openpyxl  # noqa: E402

from backend.app import create_app  # noqa: E402
from backend.config import APP_VERSION, get_bin_dir, load_config  # noqa: E402
from backend.core.editor import SESSIONS  # noqa: E402
from backend.core.jobs import JOB_MANAGER  # noqa: E402
from backend.core.pdf_manual import generate_command_reference_pdf  # noqa: E402
from backend.core.plots import clear_residue_profile_cache  # noqa: E402
from backend.core.structure_io import load_structure  # noqa: E402
from backend.core.superpose import compute_optimal_rmsd  # noqa: E402
from backend.engines.usalign import USALIGN_ENGINE  # noqa: E402
from backend.tests import structgen as sg  # noqa: E402


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def _get_rss_mb() -> float | None:
    """Best-effort cross-platform process RSS in MiB (without ctypes.windll)."""
    try:
        import psutil  # type: ignore[import-not-found]

        return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    except Exception:
        pass

    if sys.platform != "win32":
        try:
            import resource

            ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return (ru / (1024 * 1024)) if sys.platform == "darwin" else (ru / 1024)
        except Exception:
            return None

    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", f"PID eq {os.getpid()}", "/FO", "CSV", "/NH"],
            text=True,
            timeout=5,
        ).strip()
        if out and '"' in out:
            mem_col = out.split('","')[-1].strip().strip('"')
            digits = "".join(ch for ch in mem_col if ch.isdigit())
            if digits:
                return int(digits) / 1024.0
    except Exception:
        pass
    return None


def _detect_drive_test_data_dir() -> Path | None:
    """Locate `<DriveRoot>/Eumbra/02_Test_Data` safely across Turkish/English Drive mounts."""
    env_override = (os.environ.get("EUMBRA_STRESS_DATA_DIR") or "").strip()
    if env_override:
        p = Path(env_override)
        try:
            p.mkdir(parents=True, exist_ok=True)
            return p
        except OSError:
            return None

    drive_names = ("Drive'\u0131m", "Drive\u2019\u0131m", "My Drive")
    candidates: list[Path] = [Path(f"G:\\{name}") for name in drive_names]
    if sys.platform == "win32":
        for code in range(ord("D"), ord("Z") + 1):
            letter = chr(code)
            if letter == "G":
                continue
            for name in drive_names:
                candidates.append(Path(f"{letter}:\\{name}"))

    for root in candidates:
        try:
            if root.is_dir():
                target = root / "Eumbra" / "02_Test_Data"
                target.mkdir(parents=True, exist_ok=True)
                probe = target / ".write_probe.tmp"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink(missing_ok=True)
                return target
        except OSError:
            continue
    return None


def _pdb_atom_lines(st: gemmi.Structure) -> list[str]:
    return [
        ln
        for ln in st.make_pdb_string().splitlines()
        if ln.startswith(("ATOM  ", "HETATM", "TER   "))
    ]


def _ensure_stress_fixtures(fixtures_dir: Path) -> dict[str, Path]:
    """Generate and cache realistic stress fixtures (reused if already present & non-empty)."""
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    malformed_dir = fixtures_dir / "malformed"
    malformed_dir.mkdir(parents=True, exist_ok=True)

    paths: dict[str, Path] = {
        "large_nat_pdb": fixtures_dir / "large_8mer_native.pdb",
        "large_nat_cif": fixtures_dir / "large_8mer_native.cif",
        "large_mod_cif": fixtures_dir / "large_8mer_model_permuted.cif",
        "batch_zip": fixtures_dir / "stress_benchmark.zip",
        "bad_empty": malformed_dir / "empty.pdb",
        "bad_header": malformed_dir / "header_only.pdb",
        "bad_trunc": malformed_dir / "truncated_atom.pdb",
        "bad_gz": malformed_dir / "corrupt.pdb.gz",
        "bad_fasta": malformed_dir / "disguised_fasta.pdb",
        "bad_zip": malformed_dir / "corrupt.zip",
        "bad_pae": malformed_dir / "malformed_pae.json",
        "bad_trav_zip": malformed_dir / "traversal.zip",
    }

    required_large = (paths["large_nat_pdb"], paths["large_nat_cif"], paths["large_mod_cif"])
    if not all(p.is_file() and p.stat().st_size > 1000 for p in required_large):
        chains, _, _ = sg.oligomer(8, 260, seed=901)
        st_nat = sg.build([chains])
        paths["large_nat_pdb"].write_text(st_nat.make_pdb_string(), encoding="utf-8")
        paths["large_nat_cif"].write_text(st_nat.make_mmcif_document().as_string(), encoding="utf-8")

        # Model: cyclic swap A<->B, C<->D plus rigid transform
        R = sg.rot([0.4, -0.7, 0.55], 68.0)
        t = np.array([28.0, -16.0, 35.0])
        swap = {"A": "B", "B": "A", "C": "D", "D": "C"}
        mod_chains = [sg.transform_chain(c, R, t, name=swap.get(c.name, c.name)) for c in chains]
        mod_chains.sort(key=lambda c: c.name)
        st_mod = sg.build([mod_chains])
        paths["large_mod_cif"].write_text(st_mod.make_mmcif_document().as_string(), encoding="utf-8")

    if not (paths["batch_zip"].is_file() and paths["batch_zip"].stat().st_size > 500):
        # 1) Homotetramer
        c4, _, _ = sg.oligomer(4, 36, seed=21)
        st4_nat = sg.build([c4])
        R4 = sg.rot([1.0, 0.4, -0.3], 42.0)
        t4 = np.array([12.0, -9.0, 18.0])
        c4_mod = [
            sg.transform_chain(c4[1], R4, t4, name="A"),
            sg.transform_chain(c4[0], R4, t4, name="B"),
            sg.transform_chain(c4[3], R4, t4, name="C"),
            sg.transform_chain(c4[2], R4, t4, name="D"),
        ]
        st4_mod = sg.build([c4_mod])

        # 2) Heterodimer (distinct chain lengths)
        c_hi, _, _ = sg.oligomer(1, 48, seed=42)
        c_lo_raw, _, _ = sg.oligomer(1, 30, seed=43)
        c_lo = sg.transform_chain(c_lo_raw[0], np.eye(3), np.array([22.0, 0.0, 0.0]), name="B")
        st2_nat = sg.build([[c_hi[0], c_lo]])
        R2 = sg.rot([-0.2, 0.9, 0.3], 33.0)
        t2 = np.array([-14.0, 7.0, 11.0])
        st2_mod = sg.build(
            [[sg.transform_chain(c_hi[0], R2, t2, name="A"), sg.transform_chain(c_lo, R2, t2, name="B")]]
        )

        # 3) Biological assembly .pdb1 (2 MODELs) + .cif.gz
        c_asm, _, _ = sg.oligomer(4, 32, seed=77)
        st_asm_full = sg.build([c_asm])
        st_m1 = sg.build([c_asm[:2]])
        st_m2 = sg.build(
            [
                [
                    sg.transform_chain(c_asm[2], np.eye(3), np.zeros(3), name="A"),
                    sg.transform_chain(c_asm[3], np.eye(3), np.zeros(3), name="B"),
                ]
            ]
        )
        pdb1_text = "\n".join(
            [
                "HEADER    STRESS BIOLOGICAL ASSEMBLY",
                "MODEL        1",
                *_pdb_atom_lines(st_m1),
                "ENDMDL",
                "MODEL        2",
                *_pdb_atom_lines(st_m2),
                "ENDMDL",
                "END",
                "",
            ]
        )
        R3 = sg.rot([0.6, 0.2, -0.7], 55.0)
        st_asm_mod = sg.build(
            [[sg.transform_chain(ch, R3, np.array([10.0, 15.0, -5.0]), name=ch.name) for ch in c_asm]]
        )

        with zipfile.ZipFile(paths["batch_zip"], "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("StressSet/README.txt", b"Stress fixture archive\n")
            zf.writestr("StressSet/Homo4Mers/1str.pdb", st4_nat.make_pdb_string().encode("utf-8"))
            zf.writestr(
                "StressSet/Homo4Mers/fold_1str_af_model_0.cif",
                st4_mod.make_mmcif_document().as_string().encode("utf-8"),
            )
            zf.writestr(
                "StressSet/HeteroDimers/2str.cif",
                st2_nat.make_mmcif_document().as_string().encode("utf-8"),
            )
            zf.writestr(
                "StressSet/HeteroDimers/fold_2str_af_model_0.pdb",
                st2_mod.make_pdb_string().encode("utf-8"),
            )
            zf.writestr("StressSet/Assemblies/3asm.pdb1", pdb1_text.encode("utf-8"))
            zf.writestr(
                "StressSet/Assemblies/fold_3asm_af_model_0.cif.gz",
                gzip.compress(st_asm_mod.make_mmcif_document().as_string().encode("utf-8")),
            )

    if not paths["bad_empty"].is_file():
        paths["bad_empty"].write_text("", encoding="utf-8")
    if not paths["bad_header"].is_file():
        paths["bad_header"].write_text("HEADER    NO ATOM RECORDS PRESENT\nEND\n", encoding="utf-8")
    if not paths["bad_trunc"].is_file():
        paths["bad_trunc"].write_text("ATOM      1  CA  ALA A   1      10.000\n", encoding="utf-8")
    if not paths["bad_gz"].is_file():
        paths["bad_gz"].write_bytes(b"\x1f\x8b\x08\x00corrupt-gzip-bytes")
    if not paths["bad_fasta"].is_file():
        paths["bad_fasta"].write_text(">1STR_A\nMKWVTFISLLLLFSSAYSRGVFRRDTHKSE\n", encoding="utf-8")
    if not paths["bad_zip"].is_file():
        paths["bad_zip"].write_bytes(b"PK\x03\x04corrupted-zip-data")
    if not paths["bad_pae"].is_file():
        paths["bad_pae"].write_text('{"pae": [[0.0, NaN], [1.0, 0.0]]}', encoding="utf-8")
    if not paths["bad_trav_zip"].is_file():
        with zipfile.ZipFile(paths["bad_trav_zip"], "w") as zf:
            zf.writestr("../../escaped.pdb", b"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 50.00           C\n")

    return paths


def main() -> int:
    tracemalloc.start()
    overall_t0 = time.perf_counter()

    drive_data_dir = _detect_drive_test_data_dir()
    temp_fixtures_root: Path | None = None
    if drive_data_dir is not None:
        fixtures_dir = drive_data_dir / "stress_fixtures"
        fixture_origin = f"Google Drive ({fixtures_dir})"
    else:
        temp_fixtures_root = Path(tempfile.mkdtemp(prefix="eumbra_stress_fixtures_"))
        fixtures_dir = temp_fixtures_root
        fixture_origin = f"Temp fallback ({fixtures_dir})"

    # Preserve outer USalign binary before isolating EUMBRA_DATA_DIR to a temporary runtime folder
    outer_cfg = load_config()
    usalign_exe, _ = USALIGN_ENGINE.find_executable(outer_cfg)
    has_usalign = usalign_exe is not None

    runtime_root = Path(tempfile.mkdtemp(prefix="eumbra_stress_runtime_"))
    prev_data_dir = os.environ.get("EUMBRA_DATA_DIR")
    os.environ["EUMBRA_DATA_DIR"] = str(runtime_root)
    if usalign_exe is not None and USALIGN_ENGINE.find_executable()[0] is None:
        shutil.copy2(usalign_exe, get_bin_dir() / usalign_exe.name)

    phase_results: list[dict[str, object]] = []
    extra_metrics: dict[str, str] = {}
    heap_peak: dict[str, int] = {"bytes": 0}
    created_sids: list[str] = []
    created_jobs: list[str] = []

    def run_phase(name: str, fn) -> object:
        print(f"Running phase [{name}]...", flush=True)
        t0 = time.perf_counter()
        try:
            detail = fn()
            dt_ms = (time.perf_counter() - t0) * 1000.0
            print(f"  [PASS] {name} ({dt_ms:.0f}ms): {detail}", flush=True)
            phase_results.append({"name": name, "passed": True, "ms": dt_ms, "detail": str(detail or "ok")})
            return True
        except Exception as exc:
            dt_ms = (time.perf_counter() - t0) * 1000.0
            print(f"  [FAIL] {name} ({dt_ms:.0f}ms): {type(exc).__name__}: {exc}", flush=True)
            phase_results.append({"name": name, "passed": False, "ms": dt_ms, "detail": f"{type(exc).__name__}: {exc}"})
            return False

    try:
        fixtures = _ensure_stress_fixtures(fixtures_dir)
        app = create_app()
        client = TestClient(app)

        state: dict[str, object] = {}

        # Phase 1: Large structure load (10,400+ atoms, 8 chains, SS5, pLDDT, CA deviation)
        def phase_large_load() -> str:
            r_open = client.post("/api/editor/open", json={"path": str(fixtures["large_nat_pdb"])})
            assert r_open.status_code == 200, r_open.text
            nat_sess = r_open.json()
            created_sids.append(nat_sess["session_id"])

            mod_bytes = fixtures["large_mod_cif"].read_bytes()
            r_up = client.post(
                "/api/editor/upload",
                files={"file": (fixtures["large_mod_cif"].name, mod_bytes, "text/plain")},
            )
            assert r_up.status_code == 200, r_up.text
            mod_sess = r_up.json()
            created_sids.append(mod_sess["session_id"])

            assert nat_sess["counts"]["atoms"] >= 10000, f"Unexpected atom count: {nat_sess['counts']['atoms']}"
            assert len(nat_sess["chains"]) == 8, f"Expected 8 native chains, got {len(nat_sess['chains'])}"
            assert len(mod_sess["chains"]) == 8, f"Expected 8 model chains, got {len(mod_sess['chains'])}"
            assert any(
                r.get("ss") in {"H", "G", "E", "T", "C"}
                for ch in nat_sess["chains"]
                for r in ch.get("residues", [])
            ), "5-state secondary structure assignment missing from serialized chain residues"

            # A B-factor column alone is no pLDDT: only a file that says it is a prediction gets one.
            r_plddt = client.get(f"/api/analysis/{nat_sess['session_id']}/plddt")
            assert r_plddt.status_code == 200, r_plddt.text
            assert r_plddt.json()["available"] is False and r_plddt.json()["residue_count"] == 0, r_plddt.text
            r_af = client.post(
                "/api/editor/from-text",
                json={
                    "name": "labelled_prediction",
                    "data": "TITLE     ALPHAFOLD MONOMER V2.0 PREDICTION FOR STRESS FIXTURE\n"
                    + fixtures["large_nat_pdb"].read_text(encoding="utf-8"),
                    "format": "pdb",
                },
            )
            assert r_af.status_code == 200, r_af.text
            created_sids.append(r_af.json()["session_id"])
            r_plddt = client.get(f"/api/analysis/{r_af.json()['session_id']}/plddt")
            assert r_plddt.status_code == 200, r_plddt.text
            assert r_plddt.json()["available"] is True and r_plddt.json()["residue_count"] == 8 * 260, r_plddt.text

            r_dev = client.post(
                "/api/analysis/ca-deviation",
                json={"native_sid": nat_sess["session_id"], "model_sid": mod_sess["session_id"], "fit": True},
            )
            assert r_dev.status_code == 200, r_dev.text
            dev = r_dev.json()
            assert dev["rmsd"] < 0.05 and dev["total_residues"] >= 2000

            state["nat_sess"] = nat_sess
            state["mod_sess"] = mod_sess
            return f"{nat_sess['counts']['atoms']} atoms, 8 chains, CA-dev={dev['rmsd']:.4f}A"

        run_phase("large_structure_load", phase_large_load)

        # Phase 2: Format conversion (PDB <-> mmCIF & integrity check)
        def phase_convert() -> str:
            conv_dir = runtime_root / "convert_out"
            r_c1 = client.post(
                "/api/convert",
                json={
                    "paths": [str(fixtures["large_nat_pdb"])],
                    "target_format": "cif",
                    "decompress_only": False,
                    "output_dir": str(conv_dir / "to_cif"),
                },
            )
            assert r_c1.status_code == 200 and r_c1.json()["succeeded"] == 1, r_c1.text
            cif_out = Path(r_c1.json()["results"][0]["output"])
            assert cif_out.is_file() and cif_out.stat().st_size > 10000

            r_c2 = client.post(
                "/api/convert",
                json={
                    "paths": [str(cif_out)],
                    "target_format": "pdb",
                    "decompress_only": False,
                    "output_dir": str(conv_dir / "to_pdb"),
                },
            )
            assert r_c2.status_code == 200 and r_c2.json()["succeeded"] == 1, r_c2.text
            pdb_out = Path(r_c2.json()["results"][0]["output"])
            assert pdb_out.is_file() and pdb_out.stat().st_size > 10000

            st_orig = load_structure(fixtures["large_nat_pdb"]).gemmi_structure
            st_roundtrip = load_structure(pdb_out).gemmi_structure
            rep = compute_optimal_rmsd(st_roundtrip, st_orig, fit=True)
            assert rep.complex_rmsd < 1e-3, f"Roundtrip RMSD too high: {rep.complex_rmsd}"
            return f"PDB->CIF->PDB lossless (RMSD={rep.complex_rmsd:.6f}A)"

        run_phase("format_conversion", phase_convert)

        # Phase 3: Batch archive upload + analysis (lDDT, dSASA, RMSD, USalign TM)
        def phase_batch_archive() -> str:
            r_up = client.post(
                "/api/upload",
                files=[
                    (
                        "files",
                        (fixtures["batch_zip"].name, fixtures["batch_zip"].read_bytes(), "application/zip"),
                    )
                ],
            )
            assert r_up.status_code == 200, r_up.text
            up = r_up.json()
            assert up["is_archive"] is True

            r_batch = client.post(
                "/api/batch",
                json={"source_type": "upload", "upload_id": up["upload_id"], "run_async": False},
            )
            assert r_batch.status_code == 200, r_batch.text
            b = r_batch.json()
            created_jobs.append(b["job_id"])
            assert b["total"] == 3 and b["unpaired"] == [] and b["ignored"] == ["README.txt"]

            job = client.get(f"/api/jobs/{b['job_id']}").json()
            assert job["status"] == "completed" and len(job["results"]) == 3
            state["job"] = job
            if has_usalign:
                for r in job["results"]:
                    assert r["status"] == "ok", r
                    assert r["complex_tm"] > 0.98
                    assert r["complex_rmsd"] < 0.05
                    assert r["complex_lddt"] is not None and r["complex_lddt"] > 0.95
                return f"3 pairs ok (min USalign TM={min(r['complex_tm'] for r in job['results']):.3f})"
            else:
                for r in job["results"]:
                    assert r["status"] == "error" and "USalign" in (r["error"] or "")
                return "3 pairs extracted & matched (USalign absent, graceful fallback)"

        run_phase("batch_archive_analysis", phase_batch_archive)

        # Phase 4: Alignment, RMSD chains, atomic chain swap + Undo/Redo, viewer superpose/corrected export
        def phase_alignment_ops() -> str:
            nat_sid = state["nat_sess"]["session_id"]  # type: ignore[index]
            mod_sid = state["mod_sess"]["session_id"]  # type: ignore[index]

            r_rc = client.post("/api/editor/rmsd-chains", json={"sid_a": mod_sid, "sid_b": nat_sid, "objective": "rmsd"})
            assert r_rc.status_code == 200 and r_rc.json()["complex_rmsd"] < 0.05, r_rc.text

            r_swap = client.post(f"/api/editor/{mod_sid}/rename-chains", json={"mapping": {"A": "B", "B": "A"}})
            assert r_swap.status_code == 200, r_swap.text
            r_undo = client.post(f"/api/editor/{mod_sid}/undo")
            assert r_undo.status_code == 200, r_undo.text
            r_redo = client.post(f"/api/editor/{mod_sid}/redo")
            assert r_redo.status_code == 200, r_redo.text

            r_map = client.post(
                "/api/editor/apply-chain-mapping",
                json={"mobile_sid": mod_sid, "target_sid": nat_sid, "objective": "rmsd"},
            )
            assert r_map.status_code == 200, r_map.text

            job = state.get("job")
            if isinstance(job, dict) and has_usalign:
                pair0 = job["results"][0]
                for frm in ("tm", "rmsd"):
                    r_sup = client.post(
                        "/api/viewer/superpose",
                        json={
                            "job_id": job["job_id"],
                            "pair_id": pair0["pair_id"],
                            "mode": "complex",
                            "frame": frm,
                            "open_sessions": False,
                        },
                    )
                    assert r_sup.status_code == 200, r_sup.text
                r_corr = client.post(
                    "/api/viewer/corrected-model",
                    json={"job_id": job["job_id"], "pair_id": pair0["pair_id"], "objective": "rmsd"},
                )
                assert r_corr.status_code == 200 and "ATOM  " in r_corr.json()["data"], r_corr.text
            return "RMSD chains + A<->B swap/undo/redo + viewer superpose/corrected ok"

        run_phase("alignment_and_chain_ops", phase_alignment_ops)

        # Phase 5: High-quality exports (.xlsx, .csv, .md, .tex, .pdb/.cif, .eumbra, PDF, plots)
        def phase_exports() -> str:
            exp_dir = runtime_root / "exports"
            exp_dir.mkdir(parents=True, exist_ok=True)
            job = state["job"]  # type: ignore[assignment]
            nat_sess = state["nat_sess"]  # type: ignore[index]
            nat_sid = nat_sess["session_id"]

            xlsx_p = exp_dir / "stress.xlsx"
            r_x = client.post("/api/export/xlsx", json={"job_id": job["job_id"], "output_path": str(xlsx_p)})
            assert r_x.status_code == 200 and xlsx_p.is_file() and xlsx_p.stat().st_size > 2000
            wb = openpyxl.load_workbook(xlsx_p)
            assert {"All_Data", "Per_Chain", "Category_Summary"}.issubset(set(wb.sheetnames))
            headers = [c.value for c in wb["All_Data"][1]]
            assert "Complex_lDDT" in headers and wb["All_Data"].max_row == 4

            csv_p = exp_dir / "stress.csv"
            r_csv = client.post("/api/export/csv", json={"job_id": job["job_id"], "output_path": str(csv_p)})
            assert r_csv.status_code == 200 and csv_p.stat().st_size > 100
            assert "Complex_lDDT" in csv_p.read_text(encoding="utf-8")

            r_md = client.post("/api/export/markdown", json={"job_id": job["job_id"]})
            assert r_md.status_code == 200 and "1str" in r_md.json()["content"]

            r_tex = client.post("/api/export/latex", json={"job_id": job["job_id"]})
            assert r_tex.status_code == 200 and r"\toprule" in r_tex.json()["content"] and r"\bottomrule" in r_tex.json()["content"]

            pdb_save = exp_dir / "saved.pdb"
            cif_save = exp_dir / "saved.cif"
            assert client.post(f"/api/editor/{nat_sid}/save", json={"path": str(pdb_save), "format": "pdb"}).status_code == 200
            assert client.post(f"/api/editor/{nat_sid}/save", json={"path": str(cif_save), "format": "cif"}).status_code == 200
            assert pdb_save.stat().st_size > 50000 and cif_save.stat().st_size > 50000

            r_dl = client.get(f"/api/editor/{nat_sid}/download", params={"format": "cif"})
            assert r_dl.status_code == 200 and len(r_dl.content) > 50000

            mod_sid = state["mod_sess"]["session_id"]  # type: ignore[index]
            mod_sess = client.get(f"/api/editor/{mod_sid}").json()
            sess_p = exp_dir / "workspace.eumbra"
            sess_payload = {
                "magic": "EUMBRA_SESSION",
                "schema_version": 1,
                "app_version": APP_VERSION,
                "objects": [
                    {
                        "session_id": nat_sid,
                        "name": nat_sess["name"],
                        "format": nat_sess["format"],
                        "editable": True,
                        "data": nat_sess["data"],
                        "layers": [{"id": "l1", "selection": "protein", "method": "cartoon", "colorMethod": "chain", "solidColor": "#26e626", "opacity": 1.0, "visible": True}],
                    },
                    {
                        "session_id": mod_sid,
                        "name": mod_sess["name"],
                        "format": mod_sess["format"],
                        "editable": True,
                        "data": mod_sess["data"],
                        "layers": [{"id": "l2", "selection": "protein", "method": "cartoon", "colorMethod": "chain", "solidColor": "#ff6633", "opacity": 1.0, "visible": True}],
                    },
                ],
                "selections": {},
                "logs": [],
            }
            r_ss = client.post("/api/sessions/save", json={"path": str(sess_p), "session": sess_payload, "compress": True})
            assert r_ss.status_code == 200 and sess_p.stat().st_size > 1000, r_ss.text
            r_so = client.post("/api/sessions/open", json={"path": str(sess_p)})
            assert r_so.status_code == 200, r_so.text
            restored_objs = r_so.json().get("session", {}).get("objects", [])
            assert len(restored_objs) == 2, f"Expected 2 restored objects, got {len(restored_objs)}"
            state["nat_sess"] = restored_objs[0]["session"]
            state["mod_sess"] = restored_objs[1]["session"]
            nat_sid = state["nat_sess"]["session_id"]  # type: ignore[index]
            for obj in restored_objs:
                created_sids.append(obj["session"]["session_id"])

            pdf_p = generate_command_reference_pdf(exp_dir / "cmd_ref.pdf")
            pdf_bytes = pdf_p.read_bytes()
            assert pdf_bytes.startswith(b"%PDF-1.4") and b"%%EOF" in pdf_bytes and len(pdf_bytes) > 4000

            assert len(client.get(f"/api/analysis/{nat_sid}/ramachandran").json()["points"]) > 100

            fast_chains, _, _ = sg.oligomer(2, 32, seed=555)
            st_fast_nat = sg.build([fast_chains])
            R_f = sg.rot([0.3, 0.8, -0.5], 38.0)
            t_f = np.array([6.0, -4.0, 9.0])
            st_fast_mod = sg.build([[sg.transform_chain(c, R_f, t_f, name=c.name) for c in fast_chains]])

            r_fn = client.post("/api/editor/from-text", json={"name": "fast_nat", "data": st_fast_nat.make_pdb_string(), "format": "pdb"})
            r_fm = client.post("/api/editor/from-text", json={"name": "fast_mod", "data": st_fast_mod.make_pdb_string(), "format": "pdb"})
            assert r_fn.status_code == 200 and r_fm.status_code == 200
            fast_nat_sid = r_fn.json()["session_id"]
            fast_mod_sid = r_fm.json()["session_id"]
            created_sids.extend([fast_nat_sid, fast_mod_sid])
            state["fast_nat_sid"] = fast_nat_sid
            state["fast_mod_sid"] = fast_mod_sid

            assert len(client.get(f"/api/analysis/{fast_nat_sid}/profiles").json()["residues"]) == 64
            return f"xlsx/csv/md/tex/pdb/cif/.eumbra/pdf/plots verified ({sess_p.stat().st_size}B session)"

        run_phase("high_quality_exports", phase_exports)

        # Phase 6: Malformed & hostile input resilience (0 HTTP 500s)
        def phase_malformed() -> str:
            pre_count = len(client.get("/api/editor/sessions").json()["sessions"])
            for key in ("bad_empty", "bad_header", "bad_trunc", "bad_gz", "bad_fasta"):
                r_ed = client.post("/api/editor/open", json={"path": str(fixtures[key])})
                assert r_ed.status_code == 400, f"{key} editor returned {r_ed.status_code}"
                r_vw = client.post("/api/viewer/load-local", json={"path": str(fixtures[key])})
                assert r_vw.status_code == 400, f"{key} viewer returned {r_vw.status_code}"

            r_conv_bad = client.post(
                "/api/convert",
                json={"paths": [str(fixtures["bad_trunc"]), str(fixtures["bad_gz"])], "target_format": "cif", "output_dir": str(runtime_root / "bad_conv")},
            )
            assert r_conv_bad.status_code == 200 and r_conv_bad.json()["failed"] == 2

            for bkey in ("bad_zip", "bad_trav_zip"):
                r_b = client.post("/api/batch", json={"source_type": "archive", "path": str(fixtures[bkey]), "run_async": False})
                assert r_b.status_code == 400, f"{bkey} batch returned {r_b.status_code}"

            r_pae = client.post(
                "/api/analysis/pae",
                files={"file": ("bad_pae.json", fixtures["bad_pae"].read_bytes(), "application/json")},
            )
            assert r_pae.status_code == 400

            bad_eumbra = runtime_root / "corrupt.eumbra"
            bad_eumbra.write_bytes(b"{not valid eumbra")
            r_so = client.post("/api/sessions/open", json={"path": str(bad_eumbra)})
            assert r_so.status_code == 400

            post_count = len(client.get("/api/editor/sessions").json()["sessions"])
            assert post_count == pre_count
            return "All 8 malformed/traversal cases returned HTTP 400 cleanly; live scene intact"

        run_phase("malformed_input_resilience", phase_malformed)

        # tracemalloc hooks every allocation behind a global lock (~7x slower allocations, and
        # it serializes threads), which would make the latency phases below measure the tracer
        # instead of the app. Capture the peak heap of the memory-heavy phases 1-6 and stop it.
        if tracemalloc.is_tracing():
            heap_peak["bytes"] = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()

        # Phase 7: Rapid sequential latency storm (40 ops)
        def phase_sequential_storm() -> str:
            fast_nat_sid = state["fast_nat_sid"]  # type: ignore[index]
            fast_mod_sid = state["fast_mod_sid"]  # type: ignore[index]
            job = state["job"]  # type: ignore[index]
            latencies: list[float] = []
            for idx in range(40):
                t_req = time.perf_counter()
                mode = idx % 4
                if mode == 0:
                    r = client.get(f"/api/editor/{fast_nat_sid}")
                elif mode == 1:
                    r = client.get(f"/api/analysis/{fast_nat_sid}/plddt")
                elif mode == 2:
                    r = client.post(f"/api/editor/{fast_mod_sid}/rename-chains", json={"mapping": {"A": "B", "B": "A"}})
                else:
                    r = client.post("/api/export/markdown", json={"job_id": job["job_id"]})
                assert r.status_code == 200, f"Sequential op {idx} failed: {r.status_code}"
                latencies.append((time.perf_counter() - t_req) * 1000.0)

            mean_ms = statistics.mean(latencies)
            p95_ms = _percentile(latencies, 95)
            extra_metrics["seq_mean_ms"] = f"{mean_ms:.1f}"
            extra_metrics["seq_p95_ms"] = f"{p95_ms:.1f}"
            return f"40 ops ok (mean={mean_ms:.1f}ms, p95={p95_ms:.1f}ms)"

        run_phase("rapid_sequential_storm", phase_sequential_storm)

        # Phase 8: Concurrent API storm (8 workers x 32 mixed requests)
        def phase_concurrent_load() -> str:
            fast_nat_sid = state["fast_nat_sid"]  # type: ignore[index]
            fast_mod_sid = state["fast_mod_sid"]  # type: ignore[index]
            job = state["job"]  # type: ignore[index]
            pae_payload = json.dumps({"pae": np.zeros((32, 32)).tolist()}).encode("utf-8")

            def worker(i: int) -> float:
                t_req = time.perf_counter()
                kind = i % 4
                if kind == 0:
                    r = client.post("/api/export/csv", json={"job_id": job["job_id"]})
                elif kind == 1:
                    r = client.post("/api/analysis/ca-deviation", json={"native_sid": fast_nat_sid, "model_sid": fast_mod_sid, "fit": True})
                elif kind == 2:
                    r = client.post("/api/analysis/pae", files={"file": (f"p{i}.json", pae_payload, "application/json")})
                else:
                    r = client.get(f"/api/analysis/{fast_nat_sid}/profiles")
                assert r.status_code == 200, f"Concurrent req {i} failed: {r.status_code}"
                return (time.perf_counter() - t_req) * 1000.0

            t_wall = time.perf_counter()
            latencies: list[float] = []
            with ThreadPoolExecutor(max_workers=8) as pool:
                futs = [pool.submit(worker, i) for i in range(32)]
                for f in as_completed(futs):
                    latencies.append(f.result())
            wall_s = max(1e-6, time.perf_counter() - t_wall)
            rps = len(latencies) / wall_s
            p95_ms = _percentile(latencies, 95)
            extra_metrics["conc_rps"] = f"{rps:.1f}"
            extra_metrics["conc_p95_ms"] = f"{p95_ms:.1f}"
            return f"32 reqs across 8 workers ok ({rps:.1f} req/s, p95={p95_ms:.1f}ms)"

        run_phase("concurrent_api_load", phase_concurrent_load)

        # Phase 9: Residue-profile LRU cache (cold miss vs. warm hit, exact invalidation on edit/undo)
        def phase_profile_cache() -> str:
            r_open = client.post("/api/editor/open", json={"path": str(fixtures["large_nat_pdb"])})
            assert r_open.status_code == 200, r_open.text
            sid = r_open.json()["session_id"]
            created_sids.append(sid)
            url = f"/api/analysis/{sid}/profiles"

            def timed_get() -> tuple[float, dict]:
                t0 = time.perf_counter()
                r = client.get(url)
                dt = (time.perf_counter() - t0) * 1000.0
                assert r.status_code == 200, r.text
                body = r.json()
                assert body.get("session_id") == sid, "cached profile must carry the requesting session_id"
                return dt, body

            def strip(body: dict) -> dict:
                return {k: v for k, v in body.items() if k != "session_id"}

            clear_residue_profile_cache()
            cold_ms, cold = timed_get()
            warm_times: list[float] = []
            for _ in range(5):
                dt, warm = timed_get()
                warm_times.append(dt)
                assert strip(warm) == strip(cold), "warm (cached) profile differs from cold result"
            warm_ms = statistics.median(warm_times)
            assert warm_ms < cold_ms, f"cache hit ({warm_ms:.1f}ms) not faster than miss ({cold_ms:.1f}ms)"

            # Any edit changes the structure fingerprint -> recomputed, never a stale hit.
            r_swap = client.post(f"/api/editor/{sid}/rename-chains", json={"mapping": {"A": "B", "B": "A"}})
            assert r_swap.status_code == 200, r_swap.text
            edit_ms, edited = timed_get()
            assert strip(edited) != strip(cold), "profile not invalidated after chain swap (stale cache hit)"

            # Undo restores the exact original content -> identical result again (served from cache).
            r_undo = client.post(f"/api/editor/{sid}/undo")
            assert r_undo.status_code == 200, r_undo.text
            undo_ms, undone = timed_get()
            assert strip(undone) == strip(cold), "profile after undo differs from the original"

            speedup = cold_ms / warm_ms if warm_ms > 0 else float("inf")
            extra_metrics["profile_cold_ms"] = f"{cold_ms:.0f}"
            extra_metrics["profile_warm_ms"] = f"{warm_ms:.1f}"
            return (
                f"miss={cold_ms:.0f}ms, hit(median of 5)={warm_ms:.1f}ms ({speedup:.0f}x), "
                f"after-edit={edit_ms:.0f}ms (recomputed), after-undo={undo_ms:.1f}ms (identical)"
            )

        run_phase("profile_cache", phase_profile_cache)
    finally:
        for sid in created_sids:
            try:
                SESSIONS.delete_session(sid)
            except Exception:
                pass
        for jid in created_jobs:
            JOB_MANAGER._jobs.pop(jid, None)  # noqa: SLF001
        if prev_data_dir is None:
            os.environ.pop("EUMBRA_DATA_DIR", None)
        else:
            os.environ["EUMBRA_DATA_DIR"] = prev_data_dir
        shutil.rmtree(runtime_root, ignore_errors=True)
        if temp_fixtures_root is not None:
            shutil.rmtree(temp_fixtures_root, ignore_errors=True)

    if tracemalloc.is_tracing():
        heap_peak["bytes"] = max(heap_peak["bytes"], tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    peak_heap_mb = heap_peak["bytes"] / (1024 * 1024)
    rss_mb = _get_rss_mb()
    total_s = time.perf_counter() - overall_t0
    passed_count = sum(1 for r in phase_results if r["passed"])
    total_count = len(phase_results)

    print("[STRESS_SUMMARY_START]")
    print(f"Fixtures: {fixture_origin}")
    print(f"USalign: {'detected (' + str(usalign_exe) + ')' if has_usalign else 'not installed (fallback mode)'}")
    mem_str = f"Peak Python heap (phases 1-6): {peak_heap_mb:.1f} MiB"
    if rss_mb is not None:
        mem_str += f" | Process RSS: {rss_mb:.1f} MiB"
    print(f"{mem_str} | Total duration: {total_s:.2f}s")
    if extra_metrics:
        print(
            "Latency: seq mean="
            f"{extra_metrics.get('seq_mean_ms', '?')}ms (p95={extra_metrics.get('seq_p95_ms', '?')}ms), "
            "concurrent="
            f"{extra_metrics.get('conc_rps', '?')} req/s (p95={extra_metrics.get('conc_p95_ms', '?')}ms)"
        )
        if "profile_cold_ms" in extra_metrics:
            print(
                f"Profile cache: miss={extra_metrics['profile_cold_ms']}ms, "
                f"hit={extra_metrics['profile_warm_ms']}ms"
            )
    print(f"Phases ({passed_count}/{total_count} passed):")
    for r in phase_results:
        badge = "PASS" if r["passed"] else "FAIL"
        print(f"  - [{badge}] {r['name']} ({r['ms']:.0f}ms): {r['detail']}")
    print("[STRESS_SUMMARY_END]")

    return 0 if passed_count == total_count else 1


def _force_utf8_stdio() -> None:
    """Print non-ASCII paths (e.g. `G:\\Drive'ım`) correctly on cp125x Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


if __name__ == "__main__":
    _force_utf8_stdio()
    raise SystemExit(main())
