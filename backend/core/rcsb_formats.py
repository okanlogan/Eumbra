"""Parsers and validators for BinaryCIF (.bcif), PDBML (.xml), and non-coordinate RCSB files."""

from __future__ import annotations

import gzip
import io
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import gemmi
import numpy as np


class StructureError(Exception):
    """Raised when a structure file is empty, corrupted, non-coordinate, or unparseable."""


NON_COORDINATE_EXTENSIONS = {
    ".fasta",
    ".fa",
    ".faa",
    ".fas",
    ".fna",
    ".seq",
    ".pir",
    ".aln",
    ".pdf",
    ".mtz",
    ".sf",
    ".hkl",
    ".map",
    ".mrc",
    ".ccp4",
    ".json",
    ".csv",
    ".tsv",
    ".txt",
    ".html",
    ".htm",
}

_RE_ENTITY_DECL = re.compile(rb"<!ENTITY\b", re.IGNORECASE)
_RE_ATOM_SITE_CIF = re.compile(r"(?:^|\n)\s*_atom_site\.", re.IGNORECASE)
_RE_REFLN_CIF = re.compile(r"(?:^|\n)\s*(?:_refln\.|_diffrn_refln\.)", re.IGNORECASE)
_RE_DATA_CIF = re.compile(r"(?:^|\n)\s*data_\S*", re.IGNORECASE)
_RE_PDB_ATOM = re.compile(r"(?:^|\n)(?:ATOM  |HETATM)")

_BYTE_ARRAY_DTYPES: dict[int, str] = {
    1: "<i1",
    2: "<i2",
    3: "<i4",
    4: "<u1",
    5: "<u2",
    6: "<u4",
    32: "<f4",
    33: "<f8",
}

_BCIF_KEEP_CATEGORIES = {
    "entry",
    "cell",
    "symmetry",
    "entity",
    "entity_poly",
    "entity_poly_seq",
    "chem_comp",
    "struct_asym",
    "struct_conf",
    "struct_sheet_range",
    "atom_site",
}

_PDBML_OPTIONAL_FIELDS = (
    "group_PDB",
    "type_symbol",
    "label_atom_id",
    "auth_atom_id",
    "label_alt_id",
    "label_comp_id",
    "auth_comp_id",
    "label_asym_id",
    "auth_asym_id",
    "label_entity_id",
    "label_seq_id",
    "auth_seq_id",
    "pdbx_PDB_ins_code",
    "Cartn_x",
    "Cartn_y",
    "Cartn_z",
    "occupancy",
    "B_iso_or_equiv",
    "pdbx_formal_charge",
    "pdbx_PDB_model_num",
)

_XSI_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"


def _strip_gz(filename: str) -> tuple[str, bool]:
    if filename.lower().endswith(".gz"):
        return filename[:-3], True
    return filename, False


def is_bcif_bytes(raw_bytes: bytes) -> bool:
    """Heuristically detect a MessagePack-encoded BinaryCIF payload."""
    if len(raw_bytes) < 12:
        return False
    b0 = raw_bytes[0]
    if not (0x80 <= b0 <= 0x8F or b0 in (0xDE, 0xDF)):
        return False
    head = raw_bytes[:512]
    return b"dataBlocks" in head or b"encoder" in head


# ---------------------------------------------------------------------------
# Minimal bounds-checked MessagePack unpacker & packer (pure stdlib)
# ---------------------------------------------------------------------------


def _unpack_msgpack_at(mv: memoryview, pos: int) -> tuple[Any, int]:
    if pos >= len(mv):
        raise ValueError("Unexpected end of MessagePack stream")
    tag = mv[pos]
    pos += 1

    if tag <= 0x7F:
        return tag, pos
    if tag >= 0xE0:
        return tag - 256, pos
    if 0x80 <= tag <= 0x8F:
        return _read_mp_map(mv, pos, tag & 0x0F)
    if 0x90 <= tag <= 0x9F:
        return _read_mp_array(mv, pos, tag & 0x0F)
    if 0xA0 <= tag <= 0xBF:
        n = tag & 0x1F
        return _read_mp_str(mv, pos, n)

    if tag == 0xC0:
        return None, pos
    if tag == 0xC2:
        return False, pos
    if tag == 0xC3:
        return True, pos
    if tag == 0xC4:
        n = mv[pos]
        return _read_mp_bin(mv, pos + 1, n)
    if tag == 0xC5:
        (n,) = struct.unpack_from(">H", mv, pos)
        return _read_mp_bin(mv, pos + 2, n)
    if tag == 0xC6:
        (n,) = struct.unpack_from(">I", mv, pos)
        return _read_mp_bin(mv, pos + 4, n)
    if tag in (0xC7, 0xC8, 0xC9):
        if tag == 0xC7:
            n = mv[pos]
            off = 1
        elif tag == 0xC8:
            (n,) = struct.unpack_from(">H", mv, pos)
            off = 2
        else:
            (n,) = struct.unpack_from(">I", mv, pos)
            off = 4
        etype = struct.unpack_from(">b", mv, pos + off)[0]
        start = pos + off + 1
        end = start + n
        if end > len(mv):
            raise ValueError("Truncated MessagePack ext payload")
        return (etype, bytes(mv[start:end])), end
    if tag == 0xCA:
        (v,) = struct.unpack_from(">f", mv, pos)
        return v, pos + 4
    if tag == 0xCB:
        (v,) = struct.unpack_from(">d", mv, pos)
        return v, pos + 8
    if tag == 0xCC:
        return mv[pos], pos + 1
    if tag == 0xCD:
        (v,) = struct.unpack_from(">H", mv, pos)
        return v, pos + 2
    if tag == 0xCE:
        (v,) = struct.unpack_from(">I", mv, pos)
        return v, pos + 4
    if tag == 0xCF:
        (v,) = struct.unpack_from(">Q", mv, pos)
        return v, pos + 8
    if tag == 0xD0:
        (v,) = struct.unpack_from(">b", mv, pos)
        return v, pos + 1
    if tag == 0xD1:
        (v,) = struct.unpack_from(">h", mv, pos)
        return v, pos + 2
    if tag == 0xD2:
        (v,) = struct.unpack_from(">i", mv, pos)
        return v, pos + 4
    if tag == 0xD3:
        (v,) = struct.unpack_from(">q", mv, pos)
        return v, pos + 8
    if tag in (0xD4, 0xD5, 0xD6, 0xD7, 0xD8):
        size = 1 << (tag - 0xD4)
        etype = struct.unpack_from(">b", mv, pos)[0]
        start = pos + 1
        end = start + size
        if end > len(mv):
            raise ValueError("Truncated MessagePack fixext payload")
        return (etype, bytes(mv[start:end])), end
    if tag == 0xD9:
        n = mv[pos]
        return _read_mp_str(mv, pos + 1, n)
    if tag == 0xDA:
        (n,) = struct.unpack_from(">H", mv, pos)
        return _read_mp_str(mv, pos + 2, n)
    if tag == 0xDB:
        (n,) = struct.unpack_from(">I", mv, pos)
        return _read_mp_str(mv, pos + 4, n)
    if tag == 0xDC:
        (n,) = struct.unpack_from(">H", mv, pos)
        return _read_mp_array(mv, pos + 2, n)
    if tag == 0xDD:
        (n,) = struct.unpack_from(">I", mv, pos)
        return _read_mp_array(mv, pos + 4, n)
    if tag == 0xDE:
        (n,) = struct.unpack_from(">H", mv, pos)
        return _read_mp_map(mv, pos + 2, n)
    if tag == 0xDF:
        (n,) = struct.unpack_from(">I", mv, pos)
        return _read_mp_map(mv, pos + 4, n)
    raise ValueError(f"Unsupported MessagePack tag 0x{tag:02x}")


def _read_mp_bin(mv: memoryview, pos: int, n: int) -> tuple[bytes, int]:
    end = pos + n
    if end > len(mv):
        raise ValueError("Truncated MessagePack bin payload")
    return bytes(mv[pos:end]), end


def _read_mp_str(mv: memoryview, pos: int, n: int) -> tuple[str, int]:
    end = pos + n
    if end > len(mv):
        raise ValueError("Truncated MessagePack string payload")
    return bytes(mv[pos:end]).decode("utf-8", errors="replace"), end


def _read_mp_array(mv: memoryview, pos: int, n: int) -> tuple[list[Any], int]:
    out: list[Any] = []
    cur = pos
    for _ in range(n):
        val, cur = _unpack_msgpack_at(mv, cur)
        out.append(val)
    return out, cur


def _read_mp_map(mv: memoryview, pos: int, n: int) -> tuple[dict[Any, Any], int]:
    out: dict[Any, Any] = {}
    cur = pos
    for _ in range(n):
        k, cur = _unpack_msgpack_at(mv, cur)
        v, cur = _unpack_msgpack_at(mv, cur)
        out[k] = v
    return out, cur


def _unpack_msgpack(raw_bytes: bytes) -> Any:
    obj, _ = _unpack_msgpack_at(memoryview(raw_bytes), 0)
    return obj


def _pack_mp_into(buf: bytearray, val: Any) -> None:
    if val is None:
        buf.append(0xC0)
    elif isinstance(val, bool):
        buf.append(0xC3 if val else 0xC2)
    elif isinstance(val, (int, np.integer)):
        iv = int(val)
        if 0 <= iv <= 0x7F:
            buf.append(iv)
        elif -32 <= iv < 0:
            buf.append(iv & 0xFF)
        elif 0 <= iv <= 0xFF:
            buf.extend((0xCC, iv))
        elif 0 <= iv <= 0xFFFF:
            buf.append(0xCD)
            buf.extend(struct.pack(">H", iv))
        elif 0 <= iv <= 0xFFFFFFFF:
            buf.append(0xCE)
            buf.extend(struct.pack(">I", iv))
        elif -128 <= iv <= 127:
            buf.append(0xD0)
            buf.extend(struct.pack(">b", iv))
        elif -32768 <= iv <= 32767:
            buf.append(0xD1)
            buf.extend(struct.pack(">h", iv))
        elif -2147483648 <= iv <= 2147483647:
            buf.append(0xD2)
            buf.extend(struct.pack(">i", iv))
        else:
            buf.append(0xD3)
            buf.extend(struct.pack(">q", iv))
    elif isinstance(val, (float, np.floating)):
        buf.append(0xCB)
        buf.extend(struct.pack(">d", float(val)))
    elif isinstance(val, (bytes, bytearray, memoryview)):
        b = bytes(val)
        n = len(b)
        if n <= 0xFF:
            buf.extend((0xC4, n))
        elif n <= 0xFFFF:
            buf.append(0xC5)
            buf.extend(struct.pack(">H", n))
        else:
            buf.append(0xC6)
            buf.extend(struct.pack(">I", n))
        buf.extend(b)
    elif isinstance(val, str):
        b = val.encode("utf-8")
        n = len(b)
        if n <= 31:
            buf.append(0xA0 | n)
        elif n <= 0xFF:
            buf.extend((0xD9, n))
        elif n <= 0xFFFF:
            buf.append(0xDA)
            buf.extend(struct.pack(">H", n))
        else:
            buf.append(0xDB)
            buf.extend(struct.pack(">I", n))
        buf.extend(b)
    elif isinstance(val, (list, tuple)):
        n = len(val)
        if n <= 15:
            buf.append(0x90 | n)
        elif n <= 0xFFFF:
            buf.append(0xDC)
            buf.extend(struct.pack(">H", n))
        else:
            buf.append(0xDD)
            buf.extend(struct.pack(">I", n))
        for item in val:
            _pack_mp_into(buf, item)
    elif isinstance(val, dict):
        n = len(val)
        if n <= 15:
            buf.append(0x80 | n)
        elif n <= 0xFFFF:
            buf.append(0xDE)
            buf.extend(struct.pack(">H", n))
        else:
            buf.append(0xDF)
            buf.extend(struct.pack(">I", n))
        for k, v in val.items():
            _pack_mp_into(buf, k)
            _pack_mp_into(buf, v)
    else:
        raise TypeError(f"Unsupported type for MessagePack encoding: {type(val).__name__}")


def _pack_msgpack(obj: Any) -> bytes:
    buf = bytearray()
    _pack_mp_into(buf, obj)
    return bytes(buf)


# ---------------------------------------------------------------------------
# BinaryCIF (.bcif) codec
# ---------------------------------------------------------------------------


def _decode_integer_packing(arr: np.ndarray, enc: dict[str, Any]) -> np.ndarray:
    byte_count = int(enc.get("byteCount", 4))
    is_unsigned = bool(enc.get("isUnsigned", False))
    src_size = int(enc.get("srcSize", len(arr)))
    if len(arr) == 0:
        return np.empty(0, dtype=np.int64)

    upper = (1 << (8 * byte_count)) - 1 if is_unsigned else (1 << (8 * byte_count - 1)) - 1
    lower = 0 if is_unsigned else -(1 << (8 * byte_count - 1))

    # Fast path when no saturation markers exist
    if int(arr.max()) < upper and (is_unsigned or int(arr.min()) > lower):
        return arr.astype(np.int64, copy=False)

    out = np.empty(src_size, dtype=np.int64)
    out_idx = 0
    i = 0
    n = len(arr)
    while i < n and out_idx < src_size:
        total = 0
        while i < n:
            v = int(arr[i])
            i += 1
            total += v
            if v != upper and (is_unsigned or v != lower):
                break
        out[out_idx] = total
        out_idx += 1
    return out[:out_idx]


def _decode_bcif_data(raw_data: Any, encoding_steps: list[dict[str, Any]]) -> np.ndarray | list[str]:
    if not encoding_steps:
        if isinstance(raw_data, (bytes, bytearray)):
            return np.frombuffer(bytes(raw_data), dtype=np.uint8).copy()
        if isinstance(raw_data, np.ndarray):
            return raw_data
        if isinstance(raw_data, list):
            return raw_data
        raise ValueError("Missing encoding steps for BinaryCIF buffer")

    val: Any = raw_data
    for enc in reversed(encoding_steps):
        kind = enc.get("kind")
        if kind == "ByteArray":
            tcode = int(enc.get("type", 0))
            dt = _BYTE_ARRAY_DTYPES.get(tcode)
            if dt is None:
                raise ValueError(f"Unsupported BinaryCIF ByteArray type {tcode}")
            b = bytes(val) if isinstance(val, (bytes, bytearray, memoryview)) else bytes(val)
            val = np.frombuffer(b, dtype=np.dtype(dt)).copy()
        elif kind == "IntegerPacking":
            byte_count = int(enc.get("byteCount", 4))
            is_unsigned = bool(enc.get("isUnsigned", False))
            if isinstance(val, (bytes, bytearray, memoryview)):
                if byte_count == 1:
                    dt = "<u1" if is_unsigned else "<i1"
                elif byte_count == 2:
                    dt = "<u2" if is_unsigned else "<i2"
                else:
                    dt = "<u4" if is_unsigned else "<i4"
                arr = np.frombuffer(bytes(val), dtype=dt).copy()
            else:
                arr = np.asarray(val)
            val = _decode_integer_packing(arr, enc)
        elif kind == "RunLength":
            arr = np.asarray(val, dtype=np.int64)
            if len(arr) % 2 != 0:
                raise ValueError("Invalid BinaryCIF RunLength buffer length")
            vals = arr[0::2]
            counts = np.maximum(0, arr[1::2])
            val = np.repeat(vals, counts)
        elif kind == "Delta":
            arr = np.asarray(val, dtype=np.int64).copy()
            origin = int(enc.get("origin", 0))
            if len(arr) > 0:
                arr[0] += origin
                val = np.cumsum(arr, dtype=np.int64)
            else:
                val = arr
        elif kind == "FixedPoint":
            factor = float(enc["factor"])
            val = np.asarray(val, dtype=np.float64) / factor
        elif kind == "IntervalQuantization":
            min_v = float(enc["min"])
            max_v = float(enc["max"])
            steps = max(2, int(enc["numSteps"]))
            delta = (max_v - min_v) / float(steps - 1)
            val = min_v + np.asarray(val, dtype=np.float64) * delta
        elif kind == "StringArray":
            string_data = str(enc.get("stringData", ""))
            offsets_raw = _decode_bcif_data(enc["offsets"], enc["offsetEncoding"])
            offsets = np.asarray(offsets_raw, dtype=np.int64)
            idx_raw = _decode_bcif_data(val, enc["dataEncoding"])
            idxs = np.asarray(idx_raw, dtype=np.int64)
            substrings = [
                string_data[int(offsets[k]) : int(offsets[k + 1])]
                for k in range(max(0, len(offsets) - 1))
            ]
            out_strs: list[str] = []
            nsub = len(substrings)
            for idx in idxs.tolist():
                if 0 <= idx < nsub:
                    out_strs.append(substrings[idx])
                else:
                    out_strs.append("")
            val = out_strs
        else:
            raise ValueError(f"Unsupported BinaryCIF encoding kind '{kind}'")
    return val


def _decode_bcif_column(col: dict[str, Any], row_count: int) -> tuple[np.ndarray | list[str], np.ndarray | None]:
    data_desc = col.get("data") or {}
    decoded = _decode_bcif_data(data_desc.get("data", b""), data_desc.get("encoding") or [])
    mask_desc = col.get("mask")
    mask_arr: np.ndarray | None = None
    if isinstance(mask_desc, dict) and mask_desc.get("encoding"):
        mask_arr = np.asarray(
            _decode_bcif_data(mask_desc.get("data", b""), mask_desc.get("encoding") or []),
            dtype=np.int64,
        )
    if len(decoded) > row_count > 0:
        decoded = decoded[:row_count]
    if mask_arr is not None and len(mask_arr) > row_count > 0:
        mask_arr = mask_arr[:row_count]
    return decoded, mask_arr


def _format_cif_cell(val: Any, mask_val: int) -> str:
    if mask_val == 1:
        return "."
    if mask_val == 2:
        return "?"
    if val is None:
        return "."
    if isinstance(val, (float, np.floating)):
        fv = float(val)
        if not np.isfinite(fv):
            return "."
        return f"{fv:.4f}".rstrip("0").rstrip(".") if abs(fv - round(fv, 4)) < 1e-6 else f"{fv:.4f}"
    if isinstance(val, (int, np.integer)):
        return str(int(val))
    s = str(val)
    if not s:
        return "."
    if s in {".", "?"}:
        return s
    return gemmi.cif.quote(s)


def parse_bcif_bytes(raw_bytes: bytes, filename: str = "structure.bcif") -> gemmi.Structure:
    """Decode a BinaryCIF (.bcif) payload into a gemmi.Structure."""
    try:
        root = _unpack_msgpack(raw_bytes)
    except Exception as exc:
        raise StructureError(f"Failed to decode BinaryCIF '{filename}': {exc}") from exc

    if not isinstance(root, dict) or not isinstance(root.get("dataBlocks"), list) or not root["dataBlocks"]:
        raise StructureError(
            f"'{filename}' does not contain 3D atomic coordinates (invalid or empty BinaryCIF dataBlocks)."
        )

    chosen_block: dict[str, Any] | None = None
    for blk in root["dataBlocks"]:
        if not isinstance(blk, dict):
            continue
        for cat in blk.get("categories") or []:
            if isinstance(cat, dict) and str(cat.get("name", "")).lstrip("_").lower() == "atom_site":
                if int(cat.get("rowCount", 0) or 0) > 0:
                    chosen_block = blk
                    break
        if chosen_block is not None:
            break

    if chosen_block is None:
        raise StructureError(
            f"'{filename}' does not contain 3D atomic coordinates (BinaryCIF has no _atom_site coordinate records)."
        )

    header = str(chosen_block.get("header") or "structure").strip() or "structure"
    doc = gemmi.cif.Document()
    cif_blk = doc.add_new_block(re.sub(r"[^A-Za-z0-9_-]+", "_", header).strip("_") or "structure")

    atom_cols_present: set[str] = set()
    for cat in chosen_block.get("categories") or []:
        if not isinstance(cat, dict):
            continue
        raw_cat_name = str(cat.get("name", "")).lstrip("_")
        if raw_cat_name.lower() not in _BCIF_KEEP_CATEGORIES:
            continue
        row_count = int(cat.get("rowCount", 0) or 0)
        cols = [c for c in (cat.get("columns") or []) if isinstance(c, dict) and c.get("name")]
        if row_count <= 0 or not cols:
            continue

        decoded_cols: list[tuple[str, np.ndarray | list[str], np.ndarray | None]] = []
        for col in cols:
            cname = str(col["name"])
            if raw_cat_name.lower() == "atom_site":
                atom_cols_present.add(cname)
            try:
                vals, msk = _decode_bcif_column(col, row_count)
                decoded_cols.append((cname, vals, msk))
            except Exception as exc:
                raise StructureError(
                    f"Failed to decode BinaryCIF column '{raw_cat_name}.{cname}' in '{filename}': {exc}"
                ) from exc

        col_names = [f"_{raw_cat_name}.{c[0]}" for c in decoded_cols]
        is_float = [isinstance(c[1], np.ndarray) and np.issubdtype(c[1].dtype, np.floating) for c in decoded_cols]
        is_int = [isinstance(c[1], np.ndarray) and np.issubdtype(c[1].dtype, np.integer) for c in decoded_cols]

        if row_count == 1 and raw_cat_name.lower() != "atom_site":
            for (cname, vals, msk), flt, intt in zip(decoded_cols, is_float, is_int):
                mv0 = int(msk[0]) if msk is not None and len(msk) > 0 else 0
                raw_v = vals[0] if len(vals) > 0 else None
                cif_blk.set_pair(f"_{raw_cat_name}.{cname}", _format_cif_cell(raw_v, mv0))
            continue

        loop = cif_blk.init_loop(f"_{raw_cat_name}.", [c[0] for c in decoded_cols])
        formatted_cols: list[list[str]] = []
        for (_cname, vals, msk), flt, intt in zip(decoded_cols, is_float, is_int):
            m_list = msk.tolist() if msk is not None else None
            if flt:
                arr_list = vals.tolist()  # type: ignore[union-attr]
                if m_list is None:
                    formatted_cols.append([f"{v:.4f}" if np.isfinite(v) else "." for v in arr_list])
                else:
                    formatted_cols.append(
                        [
                            "." if m_list[i] == 1 else ("?" if m_list[i] == 2 else (f"{v:.4f}" if np.isfinite(v) else "."))
                            for i, v in enumerate(arr_list)
                        ]
                    )
            elif intt:
                arr_list = vals.tolist()  # type: ignore[union-attr]
                if m_list is None:
                    formatted_cols.append([str(v) for v in arr_list])
                else:
                    formatted_cols.append(
                        [
                            "." if m_list[i] == 1 else ("?" if m_list[i] == 2 else str(v))
                            for i, v in enumerate(arr_list)
                        ]
                    )
            else:
                str_list = list(vals)
                if m_list is None:
                    formatted_cols.append([gemmi.cif.quote(s) if s and s not in {".", "?"} else (s or ".") for s in str_list])
                else:
                    formatted_cols.append(
                        [
                            "."
                            if m_list[i] == 1
                            else ("?" if m_list[i] == 2 else (gemmi.cif.quote(s) if s and s not in {".", "?"} else (s or ".")))
                            for i, s in enumerate(str_list)
                        ]
                    )

        loop.set_all_values(formatted_cols)

    if not {"Cartn_x", "Cartn_y", "Cartn_z"}.issubset(atom_cols_present):
        raise StructureError(
            f"'{filename}' does not contain 3D atomic coordinates (BinaryCIF _atom_site lacks Cartn_x/y/z)."
        )

    return _structure_from_cif_block_checked(cif_blk, filename)


def _structure_from_cif_block_checked(cif_blk: gemmi.cif.Block, filename: str) -> gemmi.Structure:
    st = gemmi.make_structure_from_block(cif_blk)
    if len(st) == 0 or sum(len(r) for c in st[0] for r in c) == 0:
        raise StructureError(f"'{filename}' does not contain 3D atomic coordinates (0 atoms parsed).")
    st.setup_entities()
    return st


def _encode_int_column(arr: np.ndarray, *, delta: bool = False, rle: bool = False) -> dict[str, Any]:
    data = np.asarray(arr, dtype=np.int64)
    encodings: list[dict[str, Any]] = []
    # Standard BinaryCIF lists steps in encoding order (last step is ByteArray; decoder runs reversed()).
    if delta and len(data) > 0:
        origin = int(data[0])
        diff = np.empty_like(data)
        diff[0] = 0
        diff[1:] = data[1:] - data[:-1]
        data = diff
        encodings.append({"kind": "Delta", "origin": origin, "srcType": 3})
    if rle:
        rle_src_len = len(data)
        if rle_src_len == 0:
            packed = np.empty(0, dtype=np.int32)
        else:
            changes = np.nonzero(data[1:] != data[:-1])[0] + 1
            starts = np.concatenate(([0], changes))
            ends = np.concatenate((changes, [rle_src_len]))
            vals = data[starts]
            counts = ends - starts
            packed = np.empty(len(vals) * 2, dtype=np.int32)
            packed[0::2] = vals
            packed[1::2] = counts
        data = packed.astype(np.int64)
        encodings.append({"kind": "RunLength", "srcType": 3, "srcSize": int(rle_src_len)})

    raw = data.astype("<i4")
    encodings.append({"kind": "ByteArray", "type": 3})
    return {"data": raw.tobytes(), "encoding": encodings}


def _encode_float_column(arr: np.ndarray, factor: float = 1000.0) -> dict[str, Any]:
    scaled = np.rint(np.asarray(arr, dtype=np.float64) * factor).astype("<i4")
    return {
        "data": scaled.tobytes(),
        "encoding": [
            {"kind": "FixedPoint", "factor": float(factor), "srcType": 3},
            {"kind": "ByteArray", "type": 3},
        ],
    }


def _encode_string_column(values: list[str]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    string_parts: list[str] = []
    offsets: list[int] = [0]
    seen: dict[str, int] = {}
    indices = np.empty(len(values), dtype=np.int32)
    mask = np.zeros(len(values), dtype=np.uint8)
    has_mask = False

    for i, raw_s in enumerate(values):
        if raw_s == ".":
            indices[i] = -1
            mask[i] = 1
            has_mask = True
            continue
        if raw_s == "?" or raw_s == "":
            indices[i] = -1
            mask[i] = 2
            has_mask = True
            continue
        idx = seen.get(raw_s)
        if idx is None:
            idx = len(string_parts)
            seen[raw_s] = idx
            string_parts.append(raw_s)
            offsets.append(offsets[-1] + len(raw_s))
        indices[i] = idx

    off_arr = np.asarray(offsets, dtype="<i4")
    data_desc = {
        "data": indices.tobytes(),
        "encoding": [
            {
                "kind": "StringArray",
                "dataEncoding": [{"kind": "ByteArray", "type": 3}],
                "stringData": "".join(string_parts),
                "offsets": off_arr.tobytes(),
                "offsetEncoding": [{"kind": "ByteArray", "type": 3}],
            }
        ],
    }
    mask_desc = (
        {"data": mask.tobytes(), "encoding": [{"kind": "ByteArray", "type": 4}]}
        if has_mask
        else None
    )
    return data_desc, mask_desc


def encode_structure_to_bcif_bytes(st: gemmi.Structure, block_name: str = "EUMB") -> bytes:
    """Encode a gemmi.Structure to valid BinaryCIF (.bcif) bytes (for export and round-trip tests)."""
    group_pdb: list[str] = []
    atom_id: list[int] = []
    type_symbol: list[str] = []
    label_atom_id: list[str] = []
    label_alt_id: list[str] = []
    label_comp_id: list[str] = []
    label_asym_id: list[str] = []
    auth_asym_id: list[str] = []
    label_seq_id: list[int] = []
    auth_seq_id: list[int] = []
    ins_code: list[str] = []
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    occ: list[float] = []
    bfac: list[float] = []
    model_num: list[int] = []

    serial = 0
    for mi, model in enumerate(st, start=1):
        for ch in model:
            for res in ch:
                is_het = res.het_flag == "H" or res.is_water()
                grp = "HETATM" if is_het else "ATOM"
                ic = res.seqid.icode.strip() if res.seqid.icode and res.seqid.icode != " " else "?"
                seq = int(res.seqid.num)
                for atom in res:
                    serial += 1
                    group_pdb.append(grp)
                    atom_id.append(serial)
                    type_symbol.append(atom.element.name or "C")
                    label_atom_id.append(atom.name)
                    alt = atom.altloc.strip() if atom.altloc and atom.altloc != "\0" and atom.altloc != " " else "."
                    label_alt_id.append(alt)
                    label_comp_id.append(res.name.strip())
                    label_asym_id.append(ch.name)
                    auth_asym_id.append(ch.name)
                    label_seq_id.append(seq)
                    auth_seq_id.append(seq)
                    ins_code.append(ic)
                    xs.append(atom.pos.x)
                    ys.append(atom.pos.y)
                    zs.append(atom.pos.z)
                    occ.append(atom.occ)
                    bfac.append(atom.b_iso)
                    model_num.append(mi)

    if serial == 0:
        raise StructureError("Cannot encode empty structure as BinaryCIF")

    columns: list[dict[str, Any]] = []

    def add_str(name: str, vals: list[str]) -> None:
        dd, md = _encode_string_column(vals)
        entry: dict[str, Any] = {"name": name, "data": dd}
        if md is not None:
            entry["mask"] = md
        columns.append(entry)

    add_str("group_PDB", group_pdb)
    columns.append({"name": "id", "data": _encode_int_column(np.array(atom_id), delta=True)})
    add_str("type_symbol", type_symbol)
    add_str("label_atom_id", label_atom_id)
    add_str("label_alt_id", label_alt_id)
    add_str("label_comp_id", label_comp_id)
    add_str("label_asym_id", label_asym_id)
    columns.append({"name": "label_seq_id", "data": _encode_int_column(np.array(label_seq_id))})
    add_str("pdbx_PDB_ins_code", ins_code)
    columns.append({"name": "Cartn_x", "data": _encode_float_column(np.array(xs), 1000.0)})
    columns.append({"name": "Cartn_y", "data": _encode_float_column(np.array(ys), 1000.0)})
    columns.append({"name": "Cartn_z", "data": _encode_float_column(np.array(zs), 1000.0)})
    columns.append({"name": "occupancy", "data": _encode_float_column(np.array(occ), 100.0)})
    columns.append({"name": "B_iso_or_equiv", "data": _encode_float_column(np.array(bfac), 100.0)})
    columns.append({"name": "auth_seq_id", "data": _encode_int_column(np.array(auth_seq_id))})
    add_str("auth_asym_id", auth_asym_id)
    columns.append({"name": "pdbx_PDB_model_num", "data": _encode_int_column(np.array(model_num), rle=True)})

    payload = {
        "encoder": "Eumbra",
        "version": "1.0.0",
        "dataBlocks": [
            {
                "header": block_name,
                "categories": [
                    {
                        "name": "_atom_site",
                        "rowCount": serial,
                        "columns": columns,
                    }
                ],
            }
        ],
    }
    return _pack_msgpack(payload)


# ---------------------------------------------------------------------------
# PDBML (.xml / .xml.gz) streaming parser
# ---------------------------------------------------------------------------


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _elem_text(elem: ET.Element) -> str | None:
    if elem.attrib.get(_XSI_NIL, "").lower() == "true":
        return None
    if elem.text is None:
        return None
    s = elem.text.strip()
    return s if s else None


def has_pdbml_atom_site(path: Path) -> bool:
    """Fast streaming check: return True if an .xml / .xml.gz file contains PDBML atom_site coordinates."""
    try:
        raw = path.read_bytes()
        if path.name.lower().endswith(".gz") or raw[:2] == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
                head = gz.read(8 * 1024 * 1024)
        else:
            head = raw[: 8 * 1024 * 1024]
    except Exception:
        return False
    return b"atom_site" in head and b"Cartn_x" in head


def parse_pdbml_bytes(raw_bytes: bytes, filename: str = "structure.xml") -> gemmi.Structure:
    """Stream-parse a PDBML (.xml) payload containing atom_site coordinates into gemmi.Structure."""
    if _RE_ENTITY_DECL.search(raw_bytes[:65536]):
        raise StructureError(f"Rejected XML DTD entity declaration in '{filename}'.")

    block_name = Path(_strip_gz(filename)[0]).stem
    cols: dict[str, list[str]] = {
        "id": [],
        **{k: [] for k in _PDBML_OPTIONAL_FIELDS},
    }

    try:
        context = ET.iterparse(io.BytesIO(raw_bytes), events=("start", "end"))
        got_root = False
        for event, elem in context:
            tag = _local_tag(elem.tag)
            if event == "start" and not got_root:
                got_root = True
                db_name = elem.attrib.get("datablockName")
                if db_name:
                    block_name = db_name
                continue
            if event == "end" and tag == "atom_site":
                rec: dict[str, str] = {}
                aid = elem.attrib.get("id")
                if aid is None:
                    for k, v in elem.attrib.items():
                        if _local_tag(k) == "id":
                            aid = v
                            break
                rec["id"] = aid or str(len(cols["id"]) + 1)
                for child in elem:
                    ctag = _local_tag(child.tag)
                    if ctag in cols:
                        txt = _elem_text(child)
                        if txt is not None:
                            rec[ctag] = txt

                if {"Cartn_x", "Cartn_y", "Cartn_z"}.issubset(rec):
                    # Fill required fallbacks cleanly
                    label_atom = rec.get("label_atom_id") or rec.get("auth_atom_id") or "CA"
                    auth_atom = rec.get("auth_atom_id") or label_atom
                    label_comp = rec.get("label_comp_id") or rec.get("auth_comp_id") or "UNK"
                    auth_comp = rec.get("auth_comp_id") or label_comp
                    label_asym = rec.get("label_asym_id") or rec.get("auth_asym_id") or "A"
                    auth_asym = rec.get("auth_asym_id") or label_asym
                    seq_val = rec.get("auth_seq_id") or rec.get("label_seq_id") or "1"
                    label_seq = rec.get("label_seq_id") or (seq_val if seq_val.lstrip("-").isdigit() else ".")
                    tsym = rec.get("type_symbol") or re.sub(r"[^A-Za-z]", "", label_atom)[:1].upper() or "C"

                    rec.setdefault("group_PDB", "ATOM")
                    rec["type_symbol"] = tsym
                    rec["label_atom_id"] = label_atom
                    rec["auth_atom_id"] = auth_atom
                    rec.setdefault("label_alt_id", ".")
                    rec["label_comp_id"] = label_comp
                    rec["auth_comp_id"] = auth_comp
                    rec["label_asym_id"] = label_asym
                    rec["auth_asym_id"] = auth_asym
                    rec.setdefault("label_entity_id", "1")
                    rec["label_seq_id"] = label_seq
                    rec["auth_seq_id"] = seq_val
                    rec.setdefault("pdbx_PDB_ins_code", "?")
                    rec.setdefault("occupancy", "1.00")
                    rec.setdefault("B_iso_or_equiv", "0.00")
                    rec.setdefault("pdbx_formal_charge", "?")
                    rec.setdefault("pdbx_PDB_model_num", "1")

                    for k in cols:
                        cols[k].append(gemmi.cif.quote(rec[k]) if rec[k] not in {".", "?"} else rec[k])

                elem.clear()
    except StructureError:
        raise
    except ET.ParseError as exc:
        raise StructureError(f"Failed to parse XML structure '{filename}': {exc}") from exc

    if not cols["id"]:
        raise StructureError(
            f"'{filename}' does not contain 3D atomic coordinates (no PDBML atom_site coordinate records found)."
        )

    doc = gemmi.cif.Document()
    safe_blk = re.sub(r"[^A-Za-z0-9_-]+", "_", block_name).strip("_") or "structure"
    blk = doc.add_new_block(safe_blk)
    loop_tags = list(cols.keys())
    loop = blk.init_loop("_atom_site.", loop_tags)
    loop.set_all_values([cols[t] for t in loop_tags])
    return _structure_from_cif_block_checked(blk, filename)


# ---------------------------------------------------------------------------
# Non-coordinate RCSB file detection
# ---------------------------------------------------------------------------


def check_non_coordinate_payload(raw_bytes: bytes, text: str | None, filename: str) -> str | None:
    """Return a clear error message if a file is an RCSB/bioinformatics non-coordinate file."""
    inner, _ = _strip_gz(filename)
    ext = Path(inner).suffix.lower()

    if raw_bytes[:5] == b"%PDF-" or ext == ".pdf":
        return f"'{filename}' is a PDF validation/report document and does not contain 3D atomic coordinates."

    if text is None:
        return None

    has_atom_site = bool(_RE_ATOM_SITE_CIF.search(text))
    has_pdb_atom = bool(_RE_PDB_ATOM.search(text))
    has_pdbml_coords = "atom_site" in text and "Cartn_x" in text

    if has_atom_site or has_pdb_atom or has_pdbml_coords:
        return None

    stripped = text.lstrip()
    if stripped.startswith(">") or ext in {".fasta", ".fa", ".faa", ".fas", ".fna", ".seq", ".pir"}:
        return f"'{filename}' is a sequence file (FASTA/PIR) and does not contain 3D atomic coordinates."

    if _RE_REFLN_CIF.search(text) or ext in {".mtz", ".sf", ".hkl"}:
        return f"'{filename}' is a crystallographic structure-factors file and does not contain 3D atomic coordinates."

    if ext in {".map", ".mrc", ".ccp4"}:
        return f"'{filename}' is a cryo-EM / electron density map and does not contain 3D atomic coordinates."

    if "<wwPDB-validation-information" in text or "<validation" in text.lower():
        return f"'{filename}' is a wwPDB validation report and does not contain 3D atomic coordinates."

    if _RE_DATA_CIF.search(text):
        return f"'{filename}' is a metadata/validation CIF without _atom_site records and does not contain 3D atomic coordinates."

    if ext in NON_COORDINATE_EXTENSIONS:
        return f"'{filename}' ({ext}) does not contain 3D atomic coordinates."

    return None
