"""Clean, machine-readable Excel (.xlsx) and CSV export for Eumbra batch results."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from .jobs import BatchJob

# Column -> key of PairResult.lddt_detail. Complex_lDDT counts missing distances as not conserved, lDDT_Comparable
# leaves them out.
LDDT_COLUMNS = {
    "lDDT_Comparable": "comparable_lddt",
    "lDDT_Residue_Coverage": "residue_coverage",
    "lDDT_Pair_Coverage": "pair_coverage",
    "lDDT_Reference_Residues": "reference_residues",
    "lDDT_Model_Residues": "model_residues",
    "lDDT_Matched_Residues": "matched_residues",
    "lDDT_Missing_Residues": "missing_residues",
    "lDDT_Unmapped_Model_Residues": "unmapped_model_residues",
    "lDDT_Reference_Pairs": "reference_pairs",
    "lDDT_Comparable_Pairs": "comparable_pairs",
    "lDDT_Missing_Pairs": "missing_pairs",
    "lDDT_Conserved_Pairs": "conserved",
    "lDDT_Status": "status",
}

# Provenance of the chain maps (PairResult.mapping_detail): column -> (map, key)
MAP_COLUMNS = {
    "RMSD_Map_Method": ("rmsd", "method"),
    "RMSD_Map_Proven_Optimal": ("rmsd", "optimal"),
    "RMSD_Map_Equivalents": ("rmsd", "equivalent_count"),
    "Unmapped_Model_Chains": ("rmsd", "unmapped_model_chains"),
    "Unmapped_Native_Chains": ("rmsd", "unmapped_native_chains"),
    "TM_Map_Completed_Pairs": ("tm", "completed_pairs"),
    "TM_Map_Completed_By": ("tm", "completed_by"),
    "TM_Map_Sequence_Mismatch": ("tm", "sequence_mismatch"),
    "RMSD_With_TM_Map": ("tm", "rmsd_with_this_map"),
    "Maps_Equivalent": ("tm", "equivalent_to_rmsd_map"),
}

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
    "Complex_lDDT",
    "Per_Chain_lDDT",
    *LDDT_COLUMNS,
    *MAP_COLUMNS,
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
    "Complex_lDDT",
    "Per_Chain_lDDT",
    "lDDT_Comparable",
    "lDDT_Residue_Coverage",
    "lDDT_Pair_Coverage",
]

PER_CHAIN_COLUMNS = [
    "Category",
    "PDB_ID",
    "Model_Chain",
    "Native_Chain",
    "TM",
    "RMSD",
    "lDDT",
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


def _lddt_cells(detail: dict[str, Any] | None) -> dict[str, Any]:
    cells = {col: (detail or {}).get(key) for col, key in LDDT_COLUMNS.items()}
    if cells["lDDT_Conserved_Pairs"] is not None:  # at 0.5 / 1 / 2 / 4 A
        cells["lDDT_Conserved_Pairs"] = "/".join(map(str, cells["lDDT_Conserved_Pairs"]))
    return cells


def _map_cells(detail: dict[str, Any] | None) -> dict[str, Any]:
    cells = {col: ((detail or {}).get(kind) or {}).get(key) for col, (kind, key) in MAP_COLUMNS.items()}
    return {k: ";".join(v) if isinstance(v, list) else v for k, v in cells.items()}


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
                "Complex_lDDT": r.complex_lddt,
                "Per_Chain_lDDT": r.per_chain_lddt_mean,
                **_lddt_cells(r.lddt_detail),
                **_map_cells(r.mapping_detail),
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
                    "lDDT": ch.lddt,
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
    for col in ("TM", "RMSD", "lDDT", "Native_SASA", "Model_SASA"):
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


def _fmt_num(val: float | int | None, digits: int = 3) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{float(val):.{digits}f}"


def _escape_md(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def _escape_tex(text: str) -> str:
    s = str(text)
    for ch, rep in (
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    ):
        s = s.replace(ch, rep)
    return s


def export_markdown(job: BatchJob, output_path: Path | None = None) -> str:
    """Render clean GitHub-Flavored Markdown benchmark and category summary tables."""
    lines: list[str] = [
        f"# Eumbra Benchmark Report — {_escape_md(job.source_label)}",
        "",
        "## Per-Complex Results",
        "",
        "| Category | PDB ID | Chains | Complex TM | Complex lDDT | Complex RMSD (Å) | Per-Chain RMSD (Å) | Native ΔSASA (Å²) | Model ΔSASA (Å²) | Chain Mapping |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in job.results:
        mapping = r.rmsd_chain_mapping or r.chain_mapping or "—"
        if r.status != "ok":
            mapping = f"ERROR: {r.error or 'failed'}"
        lines.append(
            "| "
            + " | ".join(
                [
                    _escape_md(r.category),
                    _escape_md(r.pdb_id),
                    str(int(r.chain_count)),
                    _fmt_num(r.complex_tm, 3),
                    _fmt_num(r.complex_lddt, 3),
                    _fmt_num(r.complex_rmsd, 2),
                    _fmt_num(r.per_chain_rmsd_mean, 2),
                    _fmt_num(r.native_interface_sasa, 1),
                    _fmt_num(r.model_interface_sasa, 1),
                    _escape_md(mapping),
                ]
            )
            + " |"
        )

    sheets = build_export_dataframes(job)
    summary_df = sheets.get("Category_Summary")
    if summary_df is not None and not summary_df.empty:
        lines.extend(
            [
                "",
                "## Category Averages",
                "",
                "| Category | N | Mean Complex TM | Mean Complex lDDT | Mean Complex RMSD (Å) | Mean Native ΔSASA (Å²) | Mean Model ΔSASA (Å²) |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for _, row in summary_df.iterrows():
            lines.append(
                "| "
                + " | ".join(
                    [
                        _escape_md(str(row["Category"])),
                        str(int(row["N"])),
                        _fmt_num(row.get("Complex_TM_Mean"), 3),
                        _fmt_num(row.get("Complex_lDDT_Mean"), 3),
                        _fmt_num(row.get("Complex_RMSD_Mean"), 2),
                        _fmt_num(row.get("Native_Interface_SASA_Mean"), 1),
                        _fmt_num(row.get("Model_Interface_SASA_Mean"), 1),
                    ]
                )
                + " |"
            )

    md_text = "\n".join(lines) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(md_text, encoding="utf-8")
    return md_text


def export_latex(job: BatchJob, output_path: Path | None = None) -> str:
    """Render publication-ready LaTeX (booktabs) benchmark and category summary tables."""
    caption = _escape_tex(f"Structural benchmark results ({job.source_label})")
    lines: list[str] = [
        r"% Requires: \usepackage{booktabs}",
        r"\begin{table}[htbp]",
        r"\centering",
        f"\\caption{{{caption}}}",
        r"\begin{tabular}{llrrrrrrrr}",
        r"\toprule",
        r"Category & PDB ID & Chains & Complex TM & Complex lDDT & Complex RMSD (\AA) & Per-Chain RMSD (\AA) & Native $\Delta$SASA (\AA$^2$) & Model $\Delta$SASA (\AA$^2$) \\",
        r"\midrule",
    ]
    for r in job.results:
        lines.append(
            " & ".join(
                [
                    _escape_tex(r.category),
                    _escape_tex(r.pdb_id),
                    str(int(r.chain_count)),
                    _fmt_num(r.complex_tm, 3) if r.complex_tm is not None else "--",
                    _fmt_num(r.complex_lddt, 3) if r.complex_lddt is not None else "--",
                    _fmt_num(r.complex_rmsd, 2) if r.complex_rmsd is not None else "--",
                    _fmt_num(r.per_chain_rmsd_mean, 2) if r.per_chain_rmsd_mean is not None else "--",
                    _fmt_num(r.native_interface_sasa, 1) if r.native_interface_sasa is not None else "--",
                    _fmt_num(r.model_interface_sasa, 1) if r.model_interface_sasa is not None else "--",
                ]
            )
            + r" \\"
        )

    sheets = build_export_dataframes(job)
    summary_df = sheets.get("Category_Summary")
    if summary_df is not None and not summary_df.empty:
        lines.append(r"\midrule")
        lines.append(
            r"\multicolumn{9}{l}{\textit{Category Averages}} \\"
        )
        for _, row in summary_df.iterrows():
            lines.append(
                " & ".join(
                    [
                        _escape_tex(str(row["Category"])),
                        f"N={int(row['N'])}",
                        "--",
                        _fmt_num(row.get("Complex_TM_Mean"), 3).replace("—", "--"),
                        _fmt_num(row.get("Complex_lDDT_Mean"), 3).replace("—", "--"),
                        _fmt_num(row.get("Complex_RMSD_Mean"), 2).replace("—", "--"),
                        _fmt_num(row.get("Per_Chain_RMSD_Mean"), 2).replace("—", "--"),
                        _fmt_num(row.get("Native_Interface_SASA_Mean"), 1).replace("—", "--"),
                        _fmt_num(row.get("Model_Interface_SASA_Mean"), 1).replace("—", "--"),
                    ]
                )
                + r" \\"
            )

    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}",
            r"\end{table}",
        ]
    )
    tex_text = "\n".join(lines) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(tex_text, encoding="utf-8")
    return tex_text
