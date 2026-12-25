"""Serialization, validation, and atomic restore for .eumbra Workbench session files."""

from __future__ import annotations

import gzip
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any

from .editor import EditorError, EditorSessionStore
from ..config import APP_VERSION

SESSION_MAGIC = "EUMBRA_SESSION"
SESSION_SCHEMA_VERSION = 1

_VALID_COLOR_METHODS = frozenset(
    {"chain", "element", "ss", "ss_vmd", "bfactor", "bfactor_thermal", "plddt", "coulomb", "rainbow", "solid"}
)
_VALID_REP_METHODS = frozenset(
    {"cartoon", "stick", "ball_stick", "line", "sphere", "surface"}
)
_VALID_PRESETS = frozenset(
    {"pymol", "vmd", "surface", "atoms_vdw", "licorice", "ligand", "publication"}
)


class SessionFileError(ValueError):
    """Raised when a .eumbra session file is invalid, corrupted, or unsupported."""


_FORBIDDEN_SCENE_KEYS = frozenset({"__proto__", "prototype"})


def _finite_number(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


# Largest integer the JavaScript frontend represents exactly.
_MAX_SAFE_INT = 2**53 - 1


def _safe_int(val: Any) -> int | None:
    """`int(val)`, or None for non-numeric, infinite, NaN or out-of-range values."""
    try:
        n = int(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if abs(n) <= _MAX_SAFE_INT else None


def _parse_json_int(text: str) -> int | float:
    # Python refuses int() beyond 4300 digits. Such a value is out of range everywhere anyway.
    return int(text) if len(text) <= 400 else float(text)


def _normalize_layers(raw_layers: Any, fallback_color: str) -> list[dict[str, Any]]:
    if not isinstance(raw_layers, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_layers:
        if not isinstance(item, dict):
            continue
        method = str(item.get("method") or "cartoon")
        if method not in _VALID_REP_METHODS:
            method = "cartoon"
        color_method = str(item.get("colorMethod") or "chain")
        if color_method not in _VALID_COLOR_METHODS:
            color_method = "chain"
        parsed_op = _finite_number(item.get("opacity", 1.0))
        opacity = max(0.0, min(1.0, parsed_op)) if parsed_op is not None else 1.0
        out.append(
            {
                "id": str(item.get("id") or f"layer_{uuid.uuid4().hex[:8]}"),
                "selection": str(item.get("selection") or "protein"),
                "method": method,
                "colorMethod": color_method,
                "solidColor": str(item.get("solidColor") or fallback_color or "#26e626"),
                "opacity": opacity,
                "visible": bool(item.get("visible", True)),
            }
        )
    return out


def _normalize_scenes(raw_scenes: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_scenes, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for raw_name, item in list(raw_scenes.items())[:100]:
        if not isinstance(raw_name, str) or not isinstance(item, dict):
            continue
        name = raw_name.strip()
        if not name or len(name) > 120 or name in _FORBIDDEN_SCENE_KEYS or any(ord(c) < 32 for c in name):
            continue
        raw_cam = item.get("camera_view")
        if not isinstance(raw_cam, list) or len(raw_cam) not in (8, 10):
            continue
        cam = [_finite_number(x) for x in raw_cam[:8]]
        if any(v is None for v in cam):
            continue
        scene: dict[str, Any] = {"name": name, "camera_view": [v for v in cam if v is not None]}
        bg = item.get("bg_color")
        if isinstance(bg, str) and 0 < len(bg.strip()) <= 32:
            scene["bg_color"] = bg.strip()
        if isinstance(item.get("bg_explicit"), bool):
            scene["bg_explicit"] = item["bg_explicit"]
        if isinstance(item.get("outline_mode"), bool):
            scene["outline_mode"] = item["outline_mode"]
        preset = str(item.get("active_preset") or "")
        if preset in _VALID_PRESETS:
            scene["active_preset"] = preset
        if isinstance(item.get("active_session_id"), str) and item["active_session_id"].strip():
            scene["active_session_id"] = item["active_session_id"].strip()
        raw_objs = item.get("objects")
        if isinstance(raw_objs, dict):
            norm_objs: dict[str, dict[str, Any]] = {}
            for sid, obj_state in raw_objs.items():
                if not isinstance(sid, str) or not sid.strip() or not isinstance(obj_state, dict):
                    continue
                entry: dict[str, Any] = {
                    "visible": bool(obj_state.get("visible", True)),
                    "layers": _normalize_layers(obj_state.get("layers"), "#26e626"),
                }
                obj_name = obj_state.get("name")
                if isinstance(obj_name, str) and obj_name.strip():
                    entry["name"] = obj_name.strip()
                norm_objs[sid.strip()] = entry
            if norm_objs:
                scene["objects"] = norm_objs
        out[name] = scene
    return out


def _normalize_measurement(item: dict[str, Any]) -> dict[str, Any]:
    # Schema v1 distances predate "kind", visibility and object ownership.
    kind = item.get("kind", "distance")
    point_keys = {"distance": "ab", "angle": "abc", "dihedral": "abcd"}[kind]
    result: dict[str, Any] = {}
    if "kind" in item:
        result["kind"] = kind
    if item.get("name"):
        result["name"] = str(item["name"])
    if "visible" in item:
        result["visible"] = bool(item["visible"])
    if isinstance(item.get("objectIds"), list):
        result["objectIds"] = [sid for sid in item["objectIds"] if isinstance(sid, str) and sid]
    for key in point_keys:
        point = item[key]
        xyz = {axis: float(point[axis]) for axis in "xyz"}
        if not all(math.isfinite(v) for v in xyz.values()):
            raise ValueError("Non-finite measurement coordinates")
        result[key] = {**xyz, "label": str(point.get("label") or key.upper())}
    value = float(item["distance" if kind == "distance" else "value"])
    if not math.isfinite(value) or value < (-180 if kind == "dihedral" else 0):
        raise ValueError("Invalid measurement value")
    if kind == "distance":
        result["distance"] = value
    elif value <= 180:
        result["value"] = value
        if "distance" in item:
            result["distance"] = 0
    else:
        raise ValueError("Invalid measurement angle")
    return result


def validate_session_payload(raw: Any) -> dict[str, Any]:
    """Validate and normalize a decoded Workbench .eumbra JSON payload."""
    if not isinstance(raw, dict):
        raise SessionFileError("Invalid .eumbra session payload: expected JSON object")

    schema_ver = raw.get("schema_version")
    if schema_ver != SESSION_SCHEMA_VERSION:
        raise SessionFileError(
            f"Unsupported .eumbra schema_version '{schema_ver}'; expected {SESSION_SCHEMA_VERSION}"
        )

    raw_objects = raw.get("objects")
    if not isinstance(raw_objects, list):
        raise SessionFileError("Invalid .eumbra session: 'objects' must be a list")

    norm_objects: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_objects):
        if not isinstance(item, dict):
            raise SessionFileError(f"Invalid object entry at index {idx}")
        sess = item.get("session") if isinstance(item.get("session"), dict) else item
        data_str = sess.get("data")
        if not isinstance(data_str, str) or not data_str.strip():
            raise SessionFileError(f"Object entry {idx} is missing molecular coordinate data")
        sid = str(sess.get("session_id") or "").strip() or uuid.uuid4().hex[:12]
        name = str(sess.get("name") or f"object_{idx + 1}").strip() or f"object_{idx + 1}"
        fmt = str(sess.get("format") or "pdb").strip().lstrip(".").lower() or "pdb"
        editable = bool(sess.get("editable", True))
        edited = bool(sess.get("edited", False))
        source_path = str(sess.get("source_path") or "")
        warnings = (
            [str(w) for w in sess.get("warnings", [])]
            if isinstance(sess.get("warnings"), list)
            else []
        )
        history = (
            [str(h) for h in sess.get("history", [])]
            if isinstance(sess.get("history"), list)
            else []
        )
        base_color = str(item.get("baseColor") or "#26e626")
        parsed_palette = _safe_int(item.get("paletteIndex", idx))
        palette_idx = max(0, parsed_palette) if parsed_palette is not None else idx
        label_mode = str(item.get("labelMode") or "none")
        if label_mode not in {"none", "residue", "atom"}:
            label_mode = "none"

        raw_custom_labels = item.get("customLabels")
        custom_labels: list[dict[str, Any]] = []
        if isinstance(raw_custom_labels, list):
            for lbl in raw_custom_labels:
                if isinstance(lbl, dict) and lbl.get("selection"):
                    prop = str(lbl.get("prop") or "resn_resi")
                    if prop not in {"resn", "resi", "chain", "name", "resn_resi"}:
                        prop = "resn_resi"
                    custom_labels.append(
                        {
                            "id": str(lbl.get("id") or f"lbl_{uuid.uuid4().hex[:8]}"),
                            "selection": str(lbl["selection"]),
                            "prop": prop,
                        }
                    )

        derived_from: dict[str, str] | None = None
        raw_derived = item.get("derivedFrom")
        if isinstance(raw_derived, dict):
            d_parent = str(raw_derived.get("parentSid") or "").strip()
            d_chain = str(raw_derived.get("chain") or "").strip()
            if d_parent and d_chain:
                derived_from = {
                    "parentSid": d_parent,
                    "parentName": str(raw_derived.get("parentName") or ""),
                    "chain": d_chain,
                }

        norm_objects.append(
            {
                "session_id": sid,
                "name": name,
                "format": fmt,
                "editable": editable,
                "edited": edited,
                "source_path": source_path,
                "data": data_str,
                "warnings": warnings,
                "history": history,
                "visible": bool(item.get("visible", True)),
                "baseColor": base_color,
                "paletteIndex": palette_idx,
                "labelMode": label_mode,
                "customLabels": custom_labels,
                "layers": _normalize_layers(item.get("layers"), base_color),
                "derivedFrom": derived_from,
            }
        )

    raw_selections = raw.get("selections")
    norm_selections: dict[str, Any] = {}
    if isinstance(raw_selections, dict):
        for k, sel in raw_selections.items():
            if not isinstance(sel, dict):
                continue
            raw_res = sel.get("residues") if isinstance(sel.get("residues"), list) else []
            res_list: list[dict[str, Any]] = []
            for r in raw_res:
                seq = _safe_int(r.get("seq")) if isinstance(r, dict) else None
                if seq is not None:
                    res_list.append(
                        {
                            "chain": str(r.get("chain") or "A"),
                            "seq": seq,
                            "icode": str(r.get("icode") or ""),
                        }
                    )
            norm_selections[str(k)] = {
                "name": str(sel.get("name") or k),
                "expr": str(sel.get("expr") or ""),
                "residues": res_list,
                "visible": bool(sel.get("visible", True)),
            }

    raw_measurements = raw.get("measurements")
    norm_measurements: list[dict[str, Any]] = []
    if isinstance(raw_measurements, list):
        for m in raw_measurements:
            if not isinstance(m, dict):
                continue
            try:
                norm_measurements.append(_normalize_measurement(m))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue

    raw_cam = raw.get("camera_view")
    camera_view: list[float] = []
    if isinstance(raw_cam, list) and len(raw_cam) in (8, 10):
        vals = [_finite_number(x) for x in raw_cam[:8]]
        if all(v is not None for v in vals):
            camera_view = [v for v in vals if v is not None]

    raw_custom_colors = raw.get("custom_colors")
    custom_colors: dict[str, str] = {}
    if isinstance(raw_custom_colors, dict):
        for k, v in raw_custom_colors.items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                custom_colors[k.strip().lower()] = v.strip()

    raw_aliases = raw.get("aliases")
    aliases: dict[str, str] = {}
    if isinstance(raw_aliases, dict):
        for k, v in raw_aliases.items():
            if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
                aliases[k.strip().lower()] = v.strip()

    raw_hist = raw.get("console_history")
    console_history: list[str] = []
    if isinstance(raw_hist, list):
        console_history = [str(item) for item in raw_hist if isinstance(item, str) and item.strip()][:50]

    active_preset = str(raw.get("active_preset") or "pymol")
    if active_preset not in _VALID_PRESETS:
        active_preset = "pymol"
    mouse_mode = str(raw.get("mouse_mode") or "rotate")
    if mouse_mode not in {"rotate", "pick", "measure"}:
        mouse_mode = "rotate"

    color_counter = max(len(norm_objects), _safe_int(raw.get("color_counter")) or 0)

    bg_color = str(raw.get("bg_color") or "#000000")
    raw_bg_explicit = raw.get("bg_explicit")
    bg_explicit = (
        raw_bg_explicit
        if isinstance(raw_bg_explicit, bool)
        else bg_color.strip().lower() != "#000000"
    )

    return {
        "magic": SESSION_MAGIC,
        "schema_version": SESSION_SCHEMA_VERSION,
        "app_version": str(raw.get("app_version") or APP_VERSION),
        "saved_at": str(raw.get("saved_at") or datetime.now(timezone.utc).isoformat()),
        "active_session_id": str(raw.get("active_session_id") or ""),
        "active_preset": active_preset,
        "bg_color": bg_color,
        "bg_explicit": bg_explicit,
        "outline_mode": bool(raw.get("outline_mode", False)),
        "show_seq": bool(raw.get("show_seq", True)),
        "sequence_mode": "chains" if str(raw.get("sequence_mode") or "").lower() == "chains" else "residues",
        "show_console": bool(raw.get("show_console", True)),
        "show_axes": bool(raw.get("show_axes", True)),
        "mouse_mode": mouse_mode,
        "color_counter": color_counter,
        "camera_view": camera_view,
        "custom_colors": custom_colors,
        "aliases": aliases,
        "console_history": console_history,
        "selections": norm_selections,
        "measurements": norm_measurements,
        "scenes": _normalize_scenes(raw.get("scenes")),
        "objects": norm_objects,
    }


def encode_session_bytes(payload: dict[str, Any], compress: bool = True) -> bytes:
    """Validate and encode a Workbench session dictionary into gzipped or plain JSON bytes."""
    normalized = validate_session_payload({**payload, "schema_version": payload.get("schema_version", SESSION_SCHEMA_VERSION)})
    normalized["magic"] = SESSION_MAGIC
    normalized["app_version"] = APP_VERSION
    normalized["saved_at"] = datetime.now(timezone.utc).isoformat()
    raw_json = json.dumps(normalized, indent=2).encode("utf-8")
    if compress:
        return gzip.compress(raw_json, compresslevel=6)
    return raw_json


def decode_session_bytes(raw_bytes: bytes) -> dict[str, Any]:
    """Decode and validate a `.eumbra` session archive (supports gzipped or raw JSON)."""
    if not raw_bytes:
        raise SessionFileError("Session file is empty")
    text_bytes = raw_bytes
    if raw_bytes[:2] == b"\x1f\x8b":
        try:
            text_bytes = gzip.decompress(raw_bytes)
        except Exception as exc:
            raise SessionFileError(f"Corrupted .eumbra gzip archive: {exc}") from exc
    try:
        decoded = json.loads(text_bytes.decode("utf-8"), parse_int=_parse_json_int)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SessionFileError(f"Invalid .eumbra session JSON: {exc}") from exc
    return validate_session_payload(decoded)


def stage_and_restore_session(raw_bytes: bytes, target_store: EditorSessionStore) -> dict[str, Any]:
    """
    Validate `.eumbra` bytes and stage all molecules into an isolated store first.
    `target_store` is replaced ONLY after every structure parses cleanly.
    """
    payload = decode_session_bytes(raw_bytes)
    sync_items = [
        {
            "session_id": obj["session_id"],
            "name": obj["name"],
            "editable": obj["editable"],
            "edited": obj["edited"],
            "source_path": obj["source_path"],
            "format": obj["format"],
            "data": obj["data"],
            "warnings": obj["warnings"],
            "history": obj["history"],
        }
        for obj in payload["objects"]
    ]

    staging = EditorSessionStore()
    try:
        staging.sync_sessions(sync_items)
        for obj in payload["objects"]:
            staged_summary = staging.get_summary(obj["session_id"])
            if obj["editable"]:
                atom_count = int(staged_summary.get("counts", {}).get("atoms", 0))
                if atom_count <= 0:
                    raise SessionFileError(
                        f"Structure '{obj['name']}' yielded 0 atoms (corrupted or invalid structure data)"
                    )
            elif not str(staged_summary.get("data") or "").strip():
                raise SessionFileError(f"Structure '{obj['name']}' has empty payload data")
        target_store.sync_sessions(sync_items)
    except EditorError as exc:
        raise SessionFileError(f"Failed to restore structure from session: {exc}") from exc

    restored_objects: list[dict[str, Any]] = []
    for obj in payload["objects"]:
        summary = target_store.get_summary(obj["session_id"])
        restored_objects.append(
            {
                "session": summary,
                "baseColor": obj["baseColor"],
                "paletteIndex": obj["paletteIndex"],
                "visible": obj["visible"],
                "labelMode": obj["labelMode"],
                "customLabels": obj["customLabels"],
                "layers": obj["layers"],
                "version": 1,
                **({"derivedFrom": obj["derivedFrom"]} if obj.get("derivedFrom") else {}),
            }
        )

    payload["objects"] = restored_objects
    if not any(o["session"]["session_id"] == payload["active_session_id"] for o in restored_objects):
        payload["active_session_id"] = (
            restored_objects[0]["session"]["session_id"] if restored_objects else ""
        )
    return payload
