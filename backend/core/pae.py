"""Parser and validator for AlphaFold2 / ColabFold / AlphaFold3 PAE (.json) files."""

from __future__ import annotations

import json
import math
import sys
from typing import Any

import numpy as np

DEFAULT_MAX_PAE_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_PAE_DIM = 6000
DEFAULT_MAX_DISPLAY_DIM = 450


class PAEError(ValueError):
    """Raised when a PAE JSON payload is malformed, corrupt, non-square, or oversized."""


def _validate_matrix_rows(raw_rows: Any, *, max_dim: int) -> np.ndarray:
    if not isinstance(raw_rows, list) or len(raw_rows) == 0:
        raise PAEError("PAE matrix must be a non-empty 2D list of numbers.")
    n = len(raw_rows)
    if n > max_dim:
        raise PAEError(
            f"PAE matrix dimension ({n}x{n}) exceeds supported limit ({max_dim}x{max_dim})."
        )
    for idx, row in enumerate(raw_rows):
        if not isinstance(row, list) or len(row) != n:
            row_len = len(row) if isinstance(row, list) else type(row).__name__
            raise PAEError(
                f"PAE matrix must be square (expected row {idx} length {n}, got {row_len})."
            )
        if any(type(value) not in (float, int) for value in row):
            raise PAEError("PAE values must be numbers.")
    try:
        arr = np.asarray(raw_rows, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PAEError(f"PAE matrix contains non-numeric values: {exc}") from exc
    if arr.ndim != 2 or arr.shape != (n, n):
        raise PAEError(f"PAE matrix must be 2D square, got shape {arr.shape}.")
    if not np.all(np.isfinite(arr)):
        raise PAEError("PAE matrix contains NaN or infinite values.")
    if np.any(arr < 0):
        raise PAEError("PAE values cannot be negative.")
    return arr


def _extract_from_sparse_triplets(obj: dict[str, Any], *, max_dim: int) -> np.ndarray:
    r1 = obj.get("residue1")
    r2 = obj.get("residue2")
    dist = obj.get("distance")
    if not (isinstance(r1, list) and isinstance(r2, list) and isinstance(dist, list)):
        raise PAEError("Invalid sparse PAE arrays: residue1/residue2/distance must be lists.")
    m = len(dist)
    if m == 0 or len(r1) != m or len(r2) != m:
        raise PAEError("Sparse PAE arrays residue1, residue2, distance must have equal non-zero lengths.")

    if any(type(v) not in (int, float) or not 0 <= v <= max_dim or int(v) != v
           for indices in (r1, r2) for v in indices):
        raise PAEError("Sparse PAE indices must be non-negative integers within the dimension limit.")
    if any(type(v) not in (int, float) or v < 0 for v in dist):
        raise PAEError("Sparse PAE distances must be non-negative numbers.")
    try:
        i_arr = np.asarray(r1, dtype=np.int64)
        j_arr = np.asarray(r2, dtype=np.int64)
        v_arr = np.asarray(dist, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PAEError(f"Sparse PAE arrays contain invalid values: {exc}") from exc

    if not np.all(np.isfinite(v_arr)):
        raise PAEError("Sparse PAE distance array contains NaN or infinite values.")
    min_idx = int(min(i_arr.min(), j_arr.min()))
    max_idx = int(max(i_arr.max(), j_arr.max()))
    offset = 1 if min_idx == 1 else 0
    if min_idx < 0 or (offset == 0 and min_idx != 0 and min_idx > 1):
        raise PAEError("Sparse PAE residue indices cannot be negative.")
    n = max_idx - offset + 1
    if n <= 0 or n > max_dim:
        raise PAEError(f"Sparse PAE dimension {n} out of range (1..{max_dim}).")
    if len(v_arr) != n * n:
        raise PAEError(
            f"Incomplete sparse PAE matrix: expected {n * n} entries for length {n}, got {len(v_arr)}."
        )
    mat = np.full((n, n), np.nan, dtype=np.float64)
    mat[i_arr - offset, j_arr - offset] = v_arr
    # Exactly n^2 assignments and finite inputs: a hole proves a repeated pair.
    if np.isnan(mat).any():
        raise PAEError("Duplicate sparse PAE index pair leaves an entry missing.")
    return mat


def _downsample_matrix(arr: np.ndarray, max_display_dim: int) -> tuple[list[list[float]], list[int], int]:
    """Block-average / stride an (N, N) PAE matrix to <= max_display_dim for snappy interactive rendering."""
    n = arr.shape[0]
    if n <= max_display_dim:
        return arr.tolist(), list(range(1, n + 1)), 1

    step = max(2, math.ceil(n / max_display_dim))
    trimmed = n // step * step
    if trimmed >= step:
        blk = arr[:trimmed, :trimmed].reshape(trimmed // step, step, trimmed // step, step).mean(axis=(1, 3))
        if trimmed < n:
            # Append remainder edge row/col averaged cleanly via simple strided fallback if asymmetric,
            # or fall back to strided sampling across full length so edges match exact extent.
            idx = np.linspace(0, n - 1, max_display_dim, dtype=int)
            sub = np.round(arr[np.ix_(idx, idx)], 2)
            return sub.tolist(), (idx + 1).tolist(), step
        axes = [i * step + 1 for i in range(blk.shape[0])]
        return np.round(blk, 2).tolist(), axes, step

    idx = np.linspace(0, n - 1, max_display_dim, dtype=int)
    sub = np.round(arr[np.ix_(idx, idx)], 2)
    return sub.tolist(), (idx + 1).tolist(), step


def _extract_chain_boundaries(obj: dict[str, Any], length: int) -> list[dict[str, Any]]:
    tok_chains = obj.get("token_chain_ids")
    if not isinstance(tok_chains, list) or len(tok_chains) != length:
        return []
    bounds: list[dict[str, Any]] = []
    cur = str(tok_chains[0])
    start = 1
    for i, cid in enumerate(tok_chains[1:], start=2):
        scid = str(cid)
        if scid != cur:
            bounds.append({"chain": cur, "start": start, "end": i - 1})
            cur = scid
            start = i
    bounds.append({"chain": cur, "start": start, "end": length})
    return bounds if len(bounds) > 1 else []


def parse_pae_json(
    raw: bytes | str,
    *,
    max_bytes: int = DEFAULT_MAX_PAE_BYTES,
    max_dim: int = DEFAULT_MAX_PAE_DIM,
    max_display_dim: int = DEFAULT_MAX_DISPLAY_DIM,
    expected_residues: int | None = None,
) -> dict[str, Any]:
    """Parse AlphaFold2/ColabFold or AlphaFold3 PAE JSON and return normalized UI payload."""
    if isinstance(raw, bytes):
        if len(raw) == 0:
            raise PAEError("PAE JSON file is empty.")
        if len(raw) > max_bytes:
            raise PAEError(
                f"PAE JSON file exceeds size limit ({len(raw) // (1024 * 1024)} MB > {max_bytes // (1024 * 1024)} MB)."
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PAEError(f"PAE file must be valid UTF-8 JSON: {exc}") from exc
    else:
        text = raw
        if len(text.encode("utf-8", errors="ignore")) > max_bytes:
            raise PAEError("PAE JSON payload exceeds size limit.")
        if not text.strip():
            raise PAEError("PAE JSON file is empty.")

    try:
        parsed = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise PAEError(f"Invalid PAE JSON: {exc}") from exc

    obj: Any = parsed
    if isinstance(parsed, list):
        if len(parsed) != 1:
            raise PAEError("PAE JSON array must contain exactly one object.")
        obj = parsed[0]

    if not isinstance(obj, dict):
        raise PAEError("PAE JSON must be an object or a single-element list containing a PAE object.")

    schema: str
    chain_boundaries: list[dict[str, Any]] = []
    if "predicted_aligned_error" in obj:
        schema = "af2"
        mat = _validate_matrix_rows(obj["predicted_aligned_error"], max_dim=max_dim)
    elif "pae" in obj:
        schema = "af3"
        mat = _validate_matrix_rows(obj["pae"], max_dim=max_dim)
        chain_boundaries = _extract_chain_boundaries(obj, mat.shape[0])
    elif all(k in obj for k in ("residue1", "residue2", "distance")):
        schema = "af2_sparse"
        mat = _extract_from_sparse_triplets(obj, max_dim=max_dim)
    else:
        raise PAEError(
            "Unrecognized PAE JSON schema: expected 'predicted_aligned_error' (AlphaFold2/ColabFold), "
            "'pae' (AlphaFold3), or 'residue1'/'residue2'/'distance' arrays."
        )

    length = int(mat.shape[0])
    max_pae_field = obj.get("max_predicted_aligned_error")
    reported_max = None
    if "max_predicted_aligned_error" in obj:
        if type(max_pae_field) not in (int, float) or not 0 <= max_pae_field <= sys.float_info.max:
            raise PAEError("Reported maximum PAE must be a finite non-negative number.")
        reported_max = float(max_pae_field)

    with np.errstate(over="ignore"):
        mean = float(np.mean(mat))
    if not math.isfinite(mean):
        raise PAEError("PAE values exceed the supported numeric range.")
    disp_matrix, axis_indices, step = _downsample_matrix(mat, max_display_dim)
    mismatch_warning: str | None = None
    if expected_residues is not None and expected_residues > 0 and expected_residues != length:
        mismatch_warning = (
            f"PAE dimension ({length}×{length}) differs from active structure polymer residue count "
            f"({expected_residues})."
        )

    return {
        "schema": schema,
        "length": length,
        "display_dim": len(disp_matrix),
        "downsample_step": step,
        "axis_indices": axis_indices,
        "matrix": disp_matrix,
        "mean_pae": mean,
        "max_pae": float(np.max(mat)),
        "reported_max_pae": reported_max,
        "chain_boundaries": chain_boundaries,
        "length_mismatch_warning": mismatch_warning,
    }
