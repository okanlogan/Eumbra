"""Clean, machine-readable Excel (.xlsx) and CSV export for Eumbra batch results."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from .jobs import BatchJob

ALL_DATA_COLUMNS = [
    "Category",
    "PDB_ID",
    "Chain_Count",
    "Per_Chain_TM",
    "Complex_TM",
    "Per_Chain_RMSD",
    "Complex_RMSD",
    "Native_Per_Chain_SASA",
    "Model_Per_Chain_SASA",
    "Native_Complex_SASA",
    "Model_Complex_SASA",
    "Native_Interface_SASA",
    "Model_Interface_SASA",
    "Native_Norm_Interface_SASA",
    "Chain_Mapping",
    "Per_Chain_TM_List",
    "Per_Chain_RMSD_List",
    "RMSD_Chain_Mapping",
    "Complex_Pruned_RMSD",
]

NUMERIC_METRIC_COLUMNS = [
    "Chain_Count",
    "Per_Chain_TM",
    "Complex_TM",
    "Per_Chain_RMSD",
    "Complex_RMSD",
    "Native_Per_Chain_SASA",
    "Model_Per_Chain_SASA",
    "Native_Complex_SASA",
    "Model_Complex_SASA",
    "Native_Interface_SASA",
    "Model_Interface_SASA",
    "Native_Norm_Interface_SASA",
    "Complex_Pruned_RMSD",
]

PER_CHAIN_COLUMNS = [
    "Category",
    "PDB_ID",
    "Model_Chain",
    "Native_Chain",
    "TM",
    "RMSD",
    "Native_SASA",
    "Model_SASA",
]

_RESERVED_SHEETS = {"All_Data", "Per_Chain", "Category_Summary"}


def _sanitize_sheet_name(name: str, used: set[str]) -> str:
    clean = re.sub(r"[\[\]:*?/\\]", "_", name).strip() or "Category"
    base = clean[:31]
    cand = base
    suffix = 1
    while cand in used or cand in _RESERVED_SHEETS:
        tag = f"_{suffix}"
        cand = f"{base[: 31 - len(tag)]}{tag}"
        suffix += 1
    used.add(cand)
    return cand


def build_export_dataframes(job: BatchJob) -> dict[str, pd.DataFrame]:
    """Build strictly machine-readable DataFrames for All_Data, Per_Chain, Category_Summary, and categories."""
    all_rows: list[dict[str, Any]] = []
    chain_rows: list[dict[str, Any]] = []

    for r in job.results:
        all_rows.append(
            {
                "Category": r.category,
                "PDB_ID": r.pdb_id,
                "Chain_Count": int(r.chain_count),
                "Per_Chain_TM": r.per_chain_tm_mean,
                "Complex_TM": r.complex_tm,
                "Per_Chain_RMSD": r.per_chain_rmsd_mean,
                "Complex_RMSD": r.complex_rmsd,
                "Native_Per_Chain_SASA": r.native_per_chain_sasa_mean,
                "Model_Per_Chain_SASA": r.model_per_chain_sasa_mean,
                "Native_Complex_SASA": r.native_complex_sasa,
                "Model_Complex_SASA": r.model_complex_sasa,
                "Native_Interface_SASA": r.native_interface_sasa,
                "Model_Interface_SASA": r.model_interface_sasa,
                "Native_Norm_Interface_SASA": r.native_norm_interface_sasa,
                "Chain_Mapping": r.chain_mapping if r.status == "ok" else f"ERROR: {r.error or 'failed'}",
                "Per_Chain_TM_List": r.per_chain_tm_list,
                "Per_Chain_RMSD_List": r.per_chain_rmsd_list,
                "RMSD_Chain_Mapping": (r.rmsd_chain_mapping or r.chain_mapping)
                if r.status == "ok"
                else f"ERROR: {r.error or 'failed'}",
                "Complex_Pruned_RMSD": r.complex_pruned_rmsd,
            }
        )
        for ch in r.chains:
            chain_rows.append(
                {
                    "Category": r.category,
                    "PDB_ID": r.pdb_id,
                    "Model_Chain": ch.model_chain,
                    "Native_Chain": ch.native_chain,
                    "TM": ch.tm_score,
                    "RMSD": ch.rmsd,
                    "Native_SASA": ch.native_sasa,
                    "Model_SASA": ch.model_sasa,
                }
            )

    all_df = pd.DataFrame(all_rows, columns=ALL_DATA_COLUMNS)
    for col in NUMERIC_METRIC_COLUMNS:
        if col == "Chain_Count":
            all_df[col] = pd.to_numeric(all_df[col], errors="coerce").fillna(0).astype("int64")
        else:
            all_df[col] = pd.to_numeric(all_df[col], errors="coerce").astype("float64")

    per_chain_df = pd.DataFrame(chain_rows, columns=PER_CHAIN_COLUMNS)
    for col in ("TM", "RMSD", "Native_SASA", "Model_SASA"):
        per_chain_df[col] = pd.to_numeric(per_chain_df[col], errors="coerce").astype("float64")

    # Category_Summary sheet (Category, N, Mean & SD for every numeric metric)
    summary_rows: list[dict[str, Any]] = []
    if not all_df.empty:
        for cat, grp in all_df.groupby("Category", sort=False):
            row: dict[str, Any] = {"Category": cat, "N": int(len(grp))}
            for col in NUMERIC_METRIC_COLUMNS:
                series = grp[col].dropna()
                row[f"{col}_Mean"] = float(series.mean()) if len(series) > 0 else float("nan")
                row[f"{col}_SD"] = float(series.std(ddof=1)) if len(series) > 1 else 0.0
            summary_rows.append(row)

    summary_cols = ["Category", "N"]
    for col in NUMERIC_METRIC_COLUMNS:
        summary_cols.extend([f"{col}_Mean", f"{col}_SD"])
    summary_df = pd.DataFrame(summary_rows, columns=summary_cols)

    sheets: dict[str, pd.DataFrame] = {
        "All_Data": all_df,
        "Per_Chain": per_chain_df,
        "Category_Summary": summary_df,
    }

    used_names: set[str] = set()
    if not all_df.empty:
        for cat, grp in all_df.groupby("Category", sort=False):
            sname = _sanitize_sheet_name(str(cat), used_names)
            sheets[sname] = grp.reset_index(drop=True)

    return sheets


def export_xlsx(job: BatchJob, output_path: Path) -> Path:
    """Export clean multi-sheet Excel workbook with zero merged cells or decorative banners."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sheets = build_export_dataframes(job)

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            ws = writer.sheets[sheet_name]
            ws.freeze_panes = "A2"
            for col_idx, col_name in enumerate(df.columns, start=1):
                max_len = max(
                    [len(str(col_name))]
                    + [len(str(v)) for v in df[col_name].tolist()[:200] if pd.notna(v)]
                )
                letter = ws.cell(row=1, column=col_idx).column_letter
                ws.column_dimensions[letter].width = min(max(max_len + 3, 12), 42)

    return output_path


def export_csv(job: BatchJob, output_path: Path) -> Path:
    """Export All_Data as clean CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    all_df = build_export_dataframes(job)["All_Data"]
    all_df.to_csv(output_path, index=False)
    return output_path
