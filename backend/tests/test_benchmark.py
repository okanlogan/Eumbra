"""Full 21-complex benchmark verification and clean Excel/CSV export checks."""

from __future__ import annotations

import math
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from backend.config import get_sample_zip_path
from backend.core.analyzer import analyze_structure_pair
from backend.core.export import ALL_DATA_COLUMNS, NUMERIC_METRIC_COLUMNS, export_csv, export_xlsx
from backend.core.jobs import JobManager
from backend.core.matcher import match_zip
from backend.engines.usalign import USALIGN_ENGINE

pytestmark = pytest.mark.skipif(
    not get_sample_zip_path().exists(),
    reason="sample_data/Part III.zip not present",
)

# Reference TM-scores need the USalign binary; without it pairs still succeed (TM = None).
requires_usalign = pytest.mark.skipif(
    USALIGN_ENGINE.find_executable()[0] is None,
    reason="USalign binary not available (TM-score reference values cannot be checked)",
)


@pytest.fixture(scope="module")
def completed_sample_job(tmp_path_factory: pytest.TempPathFactory):
    work_dir = tmp_path_factory.mktemp("bench_job")
    report = match_zip(get_sample_zip_path(), work_dir / "extracted")
    jm = JobManager()
    job = jm.submit_batch(
        job_id="bench21",
        work_dir=work_dir,
        source_label="Part III.zip",
        match_report=report,
        analyzer=analyze_structure_pair,
        run_async=False,
    )
    return job, work_dir


@requires_usalign
def test_all_21_pairs_complete_with_no_nan_or_err(completed_sample_job):
    job, _ = completed_sample_job
    assert job.status == "completed"
    assert len(job.results) == 21
    for res in job.results:
        assert res.status == "ok", f"{res.pdb_id} failed: {res.error}"
        assert res.chain_count >= 1
        assert res.complex_tm is not None and not math.isnan(res.complex_tm)
        assert res.per_chain_tm_mean is not None and not math.isnan(res.per_chain_tm_mean)
        assert res.complex_rmsd is not None and not math.isnan(res.complex_rmsd)
        assert res.per_chain_rmsd_mean is not None and not math.isnan(res.per_chain_rmsd_mean)
        assert res.native_complex_sasa is not None and res.native_complex_sasa > 0
        assert res.model_complex_sasa is not None and res.model_complex_sasa > 0
        assert res.native_interface_sasa is not None and res.native_interface_sasa >= 0
        assert "ERR" not in res.chain_mapping
        assert "ERR" not in res.per_chain_tm_list


@requires_usalign
def test_four_benchmark_complexes(completed_sample_job):
    job, _ = completed_sample_job
    by_id = {r.pdb_id: r for r in job.results}

    # 1. 4L0P (Hetero2Mers): Complex TM ~ 0.966 (0.951/0.984)
    r_4l0p = by_id["4L0P"]
    assert r_4l0p.category == "Hetero2Mers"
    assert abs(r_4l0p.complex_tm - 0.966) <= 0.005
    tms_4l0p = [float(x) for x in r_4l0p.per_chain_tm_list.split("/")]
    assert abs(tms_4l0p[0] - 0.951) <= 0.005
    assert abs(tms_4l0p[1] - 0.984) <= 0.005

    # 2. 1xqi (Homo2Mers-Alpha): Complex TM ~ 0.922 (0.896/0.902)
    r_1xqi = by_id["1xqi"]
    assert r_1xqi.category == "Homo2Mers-Alpha"
    assert abs(r_1xqi.complex_tm - 0.922) <= 0.005
    tms_1xqi = [float(x) for x in r_1xqi.per_chain_tm_list.split("/")]
    assert abs(tms_1xqi[0] - 0.896) <= 0.005
    assert abs(tms_1xqi[1] - 0.902) <= 0.005

    # 3. 2snw (Homo2Mers-Beta): Complex TM ~ 0.484 (0.957/0.955 in native order)
    r_2snw = by_id["2snw"]
    assert r_2snw.category == "Homo2Mers-Beta"
    assert abs(r_2snw.complex_tm - 0.484) <= 0.005
    tms_2snw = [float(x) for x in r_2snw.per_chain_tm_list.split("/")]
    assert abs(tms_2snw[0] - 0.957) <= 0.005
    assert abs(tms_2snw[1] - 0.955) <= 0.005

    # 4. 1waa (Homo6Mers): Complex TM ~ 0.301, 6 chains, zero ERR
    r_1waa = by_id["1waa"]
    assert r_1waa.category == "Homo6Mers"
    assert r_1waa.chain_count == 6
    assert len(r_1waa.chains) == 6
    assert abs(r_1waa.complex_tm - 0.301) <= 0.005


def test_clean_excel_and_csv_export(completed_sample_job):
    job, work_dir = completed_sample_job
    xlsx_path = work_dir / "eumbra_bench.xlsx"
    csv_path = work_dir / "eumbra_bench.csv"
    export_xlsx(job, xlsx_path)
    export_csv(job, csv_path)

    assert xlsx_path.exists()
    assert csv_path.exists()

    # Verify zero merged cells in any sheet
    wb = openpyxl.load_workbook(xlsx_path)
    for ws in wb.worksheets:
        assert len(ws.merged_cells.ranges) == 0

    sheets = pd.read_excel(xlsx_path, sheet_name=None)
    expected_sheets = {
        "All_Data",
        "Per_Chain",
        "Category_Summary",
        "Hetero2Mers",
        "Homo2Mers-Alpha",
        "Homo2Mers-Beta",
        "Homo3Mers",
        "Homo4Mers",
        "Homo5Mers",
        "Homo6Mers",
    }
    assert expected_sheets.issubset(set(sheets.keys()))

    all_df = sheets["All_Data"]
    assert list(all_df.columns) == ALL_DATA_COLUMNS
    assert len(all_df) == 21
    for col in NUMERIC_METRIC_COLUMNS:
        assert pd.api.types.is_numeric_dtype(all_df[col]), f"{col} is not numeric"

    per_chain_df = sheets["Per_Chain"]
    assert len(per_chain_df) == sum(r.chain_count for r in job.results)
    assert pd.api.types.is_numeric_dtype(per_chain_df["TM"])
    assert pd.api.types.is_numeric_dtype(per_chain_df["RMSD"])

    csv_df = pd.read_csv(csv_path)
    assert list(csv_df.columns) == ALL_DATA_COLUMNS
    assert len(csv_df) == 21
