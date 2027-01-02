"""3D structure viewer superposition and local file loading routes."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from ..config import get_jobs_dir, load_config
from ..core.chain_relabel import ChainRelabelError, describe_mapping, relabel_chains_atomic
from ..core.correction import annotate_mmcif, annotate_pdb, build_correction_report
from ..core.editor import SESSIONS
from ..core.entities import update_annotations
from ..core.jobs import JOB_MANAGER, ViewerPairCache
from ..core.rcsb_formats import check_non_coordinate_payload
from ..core.structure_io import (
    prepare_mmcif,
    pdb_text_is_lossless,
    StructureError,
    classify_viewer_file,
    decode_structure_bytes,
    load_structure,
    read_decompressed_bytes,
    read_raw_text,
    strip_gz_suffix,
    structure_stem,
)
from ..core.superpose import compute_optimal_rmsd
from ..engines.usalign import USALIGN_ENGINE, apply_transform_to_structure, serialize_for_viewer

router = APIRouter(prefix="/viewer", tags=["viewer"])


class SuperposeRequest(BaseModel):
    job_id: str
    pair_id: str
    mode: Literal["complex", "chain"] = "complex"
    frame: Literal["tm", "rmsd"] = "tm"
    model_chain: str | None = None
    native_chain: str | None = None
    open_sessions: bool = False


class LocalPathRequest(BaseModel):
    path: str


def _serialize_loaded_for_viewer(path: Path) -> dict:
    kind = classify_viewer_file(path)
    if kind == "md_placeholder":
        return {
            "kind": "md_placeholder",
            "filename": path.name,
            "message": (
                f"{path.name} is an MD topology/trajectory file. "
                "Interactive trajectory playback will arrive in Phase 2/3 (MD / VMD Tools)."
            ),
        }
    if kind == "unsupported":
        from ..core.archives import is_archive_file

        if is_archive_file(path):
            raise HTTPException(
                status_code=400,
                detail=f"'{path.name}' is a compressed archive. Open archives via Batch Analysis instead of the 3D Viewer.",
            )
        try:
            raw_bytes, _ = read_decompressed_bytes(path)
            if raw_bytes[:5] == b"%PDF-":
                raise HTTPException(
                    status_code=400,
                    detail=f"'{path.name}' is a PDF validation/report document and does not contain 3D atomic coordinates.",
                )
            text, _ = decode_structure_bytes(raw_bytes, path.name)
            msg = check_non_coordinate_payload(raw_bytes, text, path.name)
            if msg:
                raise HTTPException(status_code=400, detail=msg)
        except HTTPException:
            raise
        except StructureError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception:
            pass
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file '{path.name}': file format does not contain 3D atomic coordinates.",
        )

    if kind == "viewer_extra":
        text, warnings = read_raw_text(path)
        inner, _ = strip_gz_suffix(path.name)
        fmt = Path(inner).suffix.lstrip(".").lower()
        return {
            "kind": "structure",
            "filename": path.name,
            "format": fmt,
            "data": text,
            "warnings": warnings,
        }

    loaded = load_structure(path)
    st = loaded.gemmi_structure
    if pdb_text_is_lossless(st):
        data = st.make_pdb_string()
        fmt = "pdb"
    else:
        data = prepare_mmcif(st, structure_stem(path.name)).as_string()
        fmt = "cif"
    return {
        "kind": "structure",
        "filename": path.name,
        "format": fmt,
        "data": data,
        "warnings": loaded.warnings,
    }


def _builtin_chain_transform(mod_st, nat_st, m_ch: str, n_ch: str):
    """(t, U) mapping model chain ``m_ch`` onto native chain ``n_ch`` by Kabsch on aligned Cα pairs."""
    import numpy as np

    from ..core.structure_io import to_biopython
    from ..core.superpose import kabsch
    from ..engines.rmsd import _aligned_ca_pairs

    try:
        bm = to_biopython(mod_st, "m")[0]
        bn = to_biopython(nat_st, "n")[0]
        if m_ch not in bm or n_ch not in bn:
            return None
        cm, cn = _aligned_ca_pairs(bm[m_ch], bn[n_ch])
        if len(cm) < 3:
            return None
        P = np.asarray([a.get_coord() for a in cm], dtype=np.float64)
        Q = np.asarray([b.get_coord() for b in cn], dtype=np.float64)
        R, t = kabsch(P, Q)
        return (t, R)
    except Exception:
        return None


@router.post("/superpose")
def superpose_pair(req: SuperposeRequest):
    job = JOB_MANAGER.get_job(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    pair_res = JOB_MANAGER.get_pair(req.job_id, req.pair_id)
    if not pair_res:
        raise HTTPException(status_code=404, detail="Pair not found")

    try:
        m_ch = req.model_chain
        n_ch = req.native_chain
        if req.mode == "chain" and (not m_ch or not n_ch) and pair_res.chains:
            m_ch = pair_res.chains[0].model_chain
            n_ch = pair_res.chains[0].native_chain

        cache = JOB_MANAGER.get_viewer_cache(req.job_id, req.pair_id)
        if cache is None:
            cache = ViewerPairCache()
            JOB_MANAGER.set_viewer_cache(req.job_id, req.pair_id, cache)

        tm_frame_available = pair_res.complex_tm is not None and cache.complex_tm_transform is not None
        effective_frame = req.frame
        if pair_res.complex_tm is None or (req.mode == "complex" and not tm_frame_available):
            effective_frame = "rmsd"
        cache_key = (req.mode, effective_frame, m_ch if req.mode == "chain" else None, n_ch if req.mode == "chain" else None)

        # Ensure structures are available (in-memory cache hit avoids disk read & re-parse)
        nat_loaded = None
        mod_loaded = None
        nat_st = cache.native_structure
        mod_st = cache.model_structure
        if nat_st is None or mod_st is None:
            nat_loaded = load_structure(Path(pair_res.native_path))
            mod_loaded = load_structure(Path(pair_res.model_path))
            nat_st = nat_loaded.gemmi_structure
            mod_st = mod_loaded.gemmi_structure
            cache.native_structure = nat_st
            cache.model_structure = mod_st
            cache.native_warnings = list(nat_loaded.warnings)
            cache.model_warnings = list(mod_loaded.warnings)
            JOB_MANAGER.set_viewer_cache(req.job_id, req.pair_id, cache)

        # Resolve cached transform for the requested mode/frame
        transform: tuple | None = None
        alignment_info = ""
        if req.mode == "complex" and effective_frame == "rmsd":
            if cache.complex_rmsd_transform is None:
                rep = compute_optimal_rmsd(mod_st, nat_st, fit=True, objective="rmsd")
                cache.complex_rmsd_transform = (rep.t, rep.R)
            transform = cache.complex_rmsd_transform
            alignment_info = (
                f"Complex RMSD-optimal (RMSD={pair_res.complex_rmsd:.2f} Å)"
                if pair_res.complex_rmsd is not None
                else "Complex RMSD-optimal"
            )
            if not tm_frame_available:
                alignment_info += " (TM frame unavailable)"
        elif req.mode == "complex":
            transform = cache.complex_tm_transform
            alignment_info = (
                f"Complex TM (TM={pair_res.complex_tm:.3f})"
                if pair_res.complex_tm is not None
                else "Complex TM"
            )
        elif m_ch and n_ch:
            transform = cache.chain_transforms.get((m_ch, n_ch))
            if transform is None and pair_res.complex_tm is None:
                # No USalign result for this pair: built-in sequence-aligned Cα Kabsch fit.
                transform = _builtin_chain_transform(mod_st, nat_st, m_ch, n_ch)
                if transform is not None:
                    cache.chain_transforms[(m_ch, n_ch)] = transform
            tm_info = next(
                (c for c in pair_res.chains if c.model_chain == m_ch and c.native_chain == n_ch),
                None,
            )
            alignment_info = (
                f"Chain {m_ch} -> {n_ch} (monomer TM={tm_info.tm_score:.3f})"
                if tm_info and tm_info.tm_score is not None
                else f"Chain {m_ch} -> {n_ch}"
            )

        if req.mode == "chain" and pair_res.complex_tm is None and transform is None:
            raise StructureError("Cannot fit the selected chains with Kabsch. Select two chains with at least three aligned Cα atoms.")

        payload: dict
        if req.open_sessions:
            if transform is not None:
                t, U = transform
                sup_model = apply_transform_to_structure(mod_st, t, U)
                nat_sess = SESSIONS.open_structure(
                    f"{pair_res.pdb_id}_native",
                    nat_st,
                    source_path=pair_res.native_path,
                    warnings=cache.native_warnings,
                )
                mod_sess = SESSIONS.open_structure(
                    f"{pair_res.pdb_id}_model",
                    sup_model,
                    source_path=pair_res.model_path,
                    warnings=cache.model_warnings,
                )
                payload = {
                    "native_data": "",
                    "native_format": nat_sess["format"],
                    "model_data": "",
                    "model_format": mod_sess["format"],
                    "mode": req.mode,
                    "alignment_info": alignment_info,
                    "native_session": nat_sess,
                    "model_session": mod_sess,
                    # Only the model moves; the Workbench may keep its existing native object on a
                    # frame/mode switch instead of re-parsing identical coordinates.
                    "native_untransformed": True,
                }
            else:
                if nat_loaded is None:
                    nat_loaded = load_structure(Path(pair_res.native_path))
                if mod_loaded is None:
                    mod_loaded = load_structure(Path(pair_res.model_path))
                sup_dir = job.work_dir / "viewer" / req.pair_id / req.mode
                raw_payload = USALIGN_ENGINE.superpose_structures(
                    mod_loaded,
                    nat_loaded,
                    sup_dir,
                    mode=req.mode,
                    model_chain=m_ch,
                    native_chain=n_ch,
                    cfg=load_config(),
                )
                nat_sess = SESSIONS.open_text(
                    f"{pair_res.pdb_id}_native",
                    raw_payload["native_data"],
                    raw_payload["native_format"],
                )
                mod_sess = SESSIONS.open_text(
                    f"{pair_res.pdb_id}_model",
                    raw_payload["model_data"],
                    raw_payload["model_format"],
                )
                payload = {
                    "native_data": "",
                    "native_format": nat_sess["format"],
                    "model_data": "",
                    "model_format": mod_sess["format"],
                    "mode": req.mode,
                    "alignment_info": raw_payload["alignment_info"],
                    "native_session": nat_sess,
                    "model_session": mod_sess,
                }
        else:
            cached_payload = cache.superposed_payloads.get(cache_key)
            if cached_payload is not None:
                payload = dict(cached_payload)
            elif transform is not None:
                t, U = transform
                sup_model = apply_transform_to_structure(mod_st, t, U)
                nat_text, nat_fmt = serialize_for_viewer(nat_st)
                mod_text, mod_fmt = serialize_for_viewer(sup_model)
                payload = {
                    "native_data": nat_text,
                    "native_format": nat_fmt,
                    "model_data": mod_text,
                    "model_format": mod_fmt,
                    "mode": req.mode,
                    "alignment_info": alignment_info,
                }
                cache.superposed_payloads[cache_key] = dict(payload)
            else:
                if nat_loaded is None:
                    nat_loaded = load_structure(Path(pair_res.native_path))
                if mod_loaded is None:
                    mod_loaded = load_structure(Path(pair_res.model_path))
                sup_dir = job.work_dir / "viewer" / req.pair_id / req.mode
                payload = USALIGN_ENGINE.superpose_structures(
                    mod_loaded,
                    nat_loaded,
                    sup_dir,
                    mode=req.mode,
                    model_chain=m_ch,
                    native_chain=n_ch,
                    cfg=load_config(),
                )
                cache.superposed_payloads[cache_key] = dict(payload)

        payload.update(
            {
                "pdb_id": pair_res.pdb_id,
                "category": pair_res.category,
                "frame": effective_frame,
                "tm_frame_available": tm_frame_available,
                "complex_tm": pair_res.complex_tm,
                "complex_rmsd": pair_res.complex_rmsd,
                "complex_pruned_rmsd": pair_res.complex_pruned_rmsd,
                "chain_mapping": pair_res.chain_mapping,
                "tm_chain_mapping": (pair_res.tm_chain_mapping or pair_res.chain_mapping) if pair_res.complex_tm is not None else "",
                "rmsd_chain_mapping": pair_res.rmsd_chain_mapping or pair_res.chain_mapping,
                "mappings_diverge": pair_res.mappings_diverge,
                "mapping_detail": pair_res.mapping_detail,
                "topology_status": (pair_res.topology or {}).get("status"),
                "chains": [
                    {
                        "model_chain": c.model_chain,
                        "native_chain": c.native_chain,
                        "tm_score": c.tm_score,
                        "rmsd": c.rmsd,
                    }
                    for c in pair_res.chains
                ],
                "rmsd_chains": [
                    {
                        "model_chain": c.model_chain,
                        "native_chain": c.native_chain,
                        "rmsd": c.rmsd,
                        "pruned_rmsd": c.pruned_rmsd,
                        "pruned_ca": c.pruned_ca,
                        "aligned_ca": c.aligned_ca,
                    }
                    for c in pair_res.rmsd_chains
                ],
            }
        )
        return payload
    except StructureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/load-local")
def load_local_structure(req: LocalPathRequest):
    p = Path(req.path)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {p}")
    try:
        return _serialize_loaded_for_viewer(p)
    except StructureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/upload-local")
async def upload_local_structure(file: UploadFile = File(...)):
    tmp_dir = get_jobs_dir() / "_viewer_uploads"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "structure.pdb").name
    tmp_path = tmp_dir / safe_name
    tmp_path.write_bytes(await file.read())
    try:
        return _serialize_loaded_for_viewer(tmp_path)
    except StructureError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class CorrectedModelRequest(BaseModel):
    job_id: str
    pair_id: str
    output_path: str | None = None
    format: Literal["pdb", "cif"] | None = None
    objective: Literal["rmsd", "tm"] = "rmsd"


@router.post("/corrected-model")
def corrected_model(req: CorrectedModelRequest):
    """Relabel the model's chain IDs to the optimal native mapping in one atomic step.

    Coordinates, HETATMs and residue order are unchanged (not even superposed); swaps/cycles
    (A<->B, A->B->C->A) of chain IDs are handled simultaneously. A quaternary mismatch is therefore
    not repaired; ``correction`` and the note written into the file say so. Returns the corrected
    text and, with ``output_path``, writes it to disk.
    """
    job = JOB_MANAGER.get_job(req.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    pair_res = JOB_MANAGER.get_pair(req.job_id, req.pair_id)
    if not pair_res:
        raise HTTPException(status_code=404, detail="Pair not found")
    if not pair_res.chains and not pair_res.rmsd_chains:
        raise HTTPException(status_code=400, detail="Pair has no chain mapping (analysis failed?)")
    if req.objective == "rmsd" and pair_res.rmsd_chains:
        mapping = {c.model_chain: c.native_chain for c in pair_res.rmsd_chains}
        used_objective = "rmsd"
    else:
        mapping = {c.model_chain: c.native_chain for c in pair_res.chains}
        # Without USalign ``chains`` holds the RMSD mapping.
        used_objective = "tm" if pair_res.complex_tm is not None else "rmsd"
    try:
        loaded = load_structure(Path(pair_res.model_path))
        st = loaded.gemmi_structure.clone()
        displaced = relabel_chains_atomic(st, mapping)
        renamed = {**mapping, **displaced}
        if any(old != new for old, new in renamed.items()):
            update_annotations(st, renamed=renamed)
    except (StructureError, ChainRelabelError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stem = structure_stem(Path(pair_res.model_path).name)
    out_path = Path(req.output_path) if req.output_path else None
    fmt = req.format
    if fmt is None and out_path is not None:
        fmt = "cif" if out_path.suffix.lower() in (".cif", ".mmcif") else "pdb"
    if fmt is None:
        fmt = "pdb" if pdb_text_is_lossless(st) else "cif"
    if fmt == "pdb" and not pdb_text_is_lossless(st):
        fmt = "cif"  # chain IDs / atom count / coordinates do not fit PDB columns
    st.setup_entities()
    report = build_correction_report(
        pair_res, coordinate_frame="input_model", mapping={**mapping, **displaced}, objective=used_objective
    )
    if fmt == "pdb":
        annotate_pdb(st, report)
        text = st.make_pdb_string()
    else:
        doc = prepare_mmcif(st, f"{stem}_corrected")
        annotate_mmcif(doc, report)
        text = doc.as_string()
    filename = f"{stem}_corrected.{fmt}"
    written = None
    if out_path is not None:
        if out_path.exists() and out_path.is_dir():
            out_path = out_path / filename
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"Cannot write {out_path}: {exc}") from exc
        written = str(out_path)
    return {
        "name": f"{stem}_corrected",
        "filename": filename,
        "format": fmt,
        "data": text,
        "mapping": mapping,
        "objective": req.objective,
        "description": describe_mapping(mapping) or "already matches native IDs",
        "displaced": displaced,
        "correction": report,
        "path": written,
    }
