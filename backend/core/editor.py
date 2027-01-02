"""Non-destructive single-structure editing session store with undo/redo backed by gemmi."""

from __future__ import annotations

import gzip
import hashlib
import re
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import gemmi
import numpy as np
from Bio.PDB.SASA import ShrakeRupley

from ..config import get_jobs_dir
from .chain_relabel import (
    CHAIN_ID_RE,
    ChainRelabelError,
    describe_mapping,
    relabel_chains_atomic,
    reorder_chains,
)
from .correction import annotate_mmcif, annotate_pdb
from .superpose import (
    apply_transform,
    compute_optimal_rmsd,
    iterative_pruned_fit,
    kabsch,
    ChainMapping,
    optimal_chain_mapping,
    rmsd,
)
from .plots import (
    _detect_bfactor_mode,
    _has_experimental_data,
    pdb_drops_plddt_metadata,
)
from .entities import EntityRecord, refresh_entities, residue_id, set_residues, update_annotations
from .secondary_structure import annotate_secondary_structure
from .rcsb_formats import check_non_coordinate_payload, parse_pdbml_bytes
from .structure_io import (
    coords_fit_pdb,
    decode_structure_bytes,
    is_pdb_like_ext,
    pdb_text_is_lossless,
    StructureError,
    _normalize_chains_for_pdb,
    classify_viewer_file,
    load_structure,
    prepare_mmcif,
    read_decompressed_bytes,
    read_raw_text,
    safe_block_name,
    strip_gz_suffix,
    to_biopython,
)

MAX_UNDO = 30
MAX_RECORDED_RESIDUES = 250_000  # of all undo steps together
_LIGAND_TYPES = (gemmi.EntityType.NonPolymer, gemmi.EntityType.Branched)
_RE_CHAIN_NAME = re.compile(r"^[A-Za-z0-9]{1,4}$")
SUPPORTED_EXPORT_FORMATS_TEXT = ".pdb, .ent, .cif, .mmcif, .pdb.gz, .cif.gz, .mmcif.gz"


def _infer_export_format(
    fmt: Literal["pdb", "cif"] | None,
    filename_hint: str = "",
) -> tuple[Literal["pdb", "cif"], bool]:
    """Infer ('pdb' | 'cif', is_gzip) from an explicit format or output filename extension."""
    inner_name, is_gz = strip_gz_suffix(filename_hint) if filename_hint else ("", False)
    ext = Path(inner_name).suffix.lower() if inner_name else ""
    raw_ext_label = f"{ext}.gz" if (ext and is_gz) else (".gz" if is_gz else ext)

    if ext:
        if ext in {".cif", ".mmcif"}:
            inferred: Literal["pdb", "cif"] = "cif"
        elif is_pdb_like_ext(ext):
            inferred = "pdb"
        else:
            raise EditorError(
                f"Unsupported export format '{raw_ext_label}'. "
                f"Supported export formats: {SUPPORTED_EXPORT_FORMATS_TEXT}."
            )
    elif is_gz:
        raise EditorError(
            f"Unsupported export format '{raw_ext_label}'. "
            f"Supported export formats: {SUPPORTED_EXPORT_FORMATS_TEXT}."
        )
    else:
        inferred = "pdb"

    return (fmt if fmt is not None else inferred), is_gz


def _ca_xyz(atoms: list[Any]) -> np.ndarray:
    return np.asarray([a.get_coord() for a in atoms], dtype=np.float64)


def _pruned_info(pr: Any) -> dict[str, Any]:
    """PyMOL `align`-equivalent outlier-rejected RMSD (5 cycles, reject d > 2 x RMSD) for reference."""
    return {
        "pruned_rmsd": round(float(pr.rmsd), 4),
        "pruned_ca": int(pr.retained),
        "pruned_cycles": int(pr.cycles),
    }


class EditorError(Exception):
    """Raised on invalid editing operations, view-only edits, or bad arguments."""


class SessionNotFoundError(Exception):
    """Raised when an editor session ID does not exist."""


def _one_letter_code(resname: str) -> str:
    clean = resname.strip().upper()
    if clean == "MSE":
        return "M"
    tr = gemmi.find_tabulated_residue(clean)
    if tr and tr.one_letter_code and tr.one_letter_code.strip():
        c = tr.one_letter_code.strip().upper()
        if c.isalpha():
            return c
    return "X"


def _res_icode(res: gemmi.Residue) -> str:
    ic = res.seqid.icode
    return "" if not ic or ic == " " else ic.strip()


def _residue_key_tuple(item: dict[str, Any]) -> tuple[str, int, str]:
    if not isinstance(item, dict):
        raise EditorError(f"Invalid residue key (expected an object with 'chain' and 'seq'): {item!r}")
    if "chain" not in item or item.get("chain") is None or str(item.get("chain")).strip() == "":
        raise EditorError(f"Residue key is missing 'chain': {item!r}")
    if "seq" not in item or item.get("seq") is None:
        raise EditorError(f"Residue key is missing 'seq': {item!r}")
    try:
        seq = int(item["seq"])
    except (TypeError, ValueError) as exc:
        raise EditorError(f"Residue key has a non-integer 'seq': {item.get('seq')!r}") from exc
    chain = str(item["chain"])
    icode = str(item.get("icode") or "").strip()
    return (chain, seq, icode)


@dataclass
class EditorSession:
    session_id: str
    name: str
    editable: bool
    source_path: str
    raw_format: str = "pdb"
    raw_text: str = ""
    structure: gemmi.Structure | None = None
    undo_stack: list[tuple[str, gemmi.Structure]] = field(default_factory=list)
    redo_stack: list[tuple[str, gemmi.Structure]] = field(default_factory=list)
    history: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    edited: bool = False


def _text_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _add_residues(chain: gemmi.Chain, residues: list[gemmi.Residue]) -> None:
    """Add residues to a chain: polymer residues into its polymer, in the order of their numbers, others at the end."""
    def number(residue: gemmi.Residue) -> tuple[int, str]:
        return residue.seqid.num, residue.seqid.icode

    groups: tuple[list, list] = ([], [])
    for residue in [r.clone() for r in chain] + residues:
        groups[residue.entity_type != gemmi.EntityType.Polymer].append(residue)
    own = sum(r.entity_type == gemmi.EntityType.Polymer for r in chain)
    if all(number(a) <= number(b) for part in (groups[0][:own], groups[0][own:]) for a, b in zip(part, part[1:])):
        groups[0].sort(key=number)
    set_residues(chain, groups[0] + groups[1])


class EditorSessionStore:
    """Thread-safe in-memory manager for interactive structure editing sessions."""

    def __init__(self) -> None:
        self._sessions: dict[str, EditorSession] = {}
        # What the PDB text shown by the Workbench cannot hold, by that text; its undo sends the text back
        self._records: OrderedDict[str, EntityRecord] = OrderedDict()
        self._lock = threading.RLock()

    def _get(self, session_id: str) -> EditorSession:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                raise SessionNotFoundError(f"Editor session not found: {session_id}")
            return sess

    def get_summary(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            return self._serialize(self._get(session_id))

    def get_editable_clone(self, session_id: str) -> tuple[EditorSession, gemmi.Structure]:
        """Return a shallow session metadata handle and a cloned gemmi.Structure."""
        with self._lock:
            sess = self._get(session_id)
            st = self._require_editable(sess)
            return sess, st.clone()

    def list_editable_sessions(self) -> list[tuple[str, str, gemmi.Structure]]:
        """Return [(session_id, name, cloned_structure)] for all open editable sessions."""
        with self._lock:
            out: list[tuple[str, str, gemmi.Structure]] = []
            for sess in self._sessions.values():
                if sess.editable and sess.structure is not None:
                    out.append((sess.session_id, sess.name, sess.structure.clone()))
            return out

    def list_summaries(self) -> list[dict[str, Any]]:
        """Return lightweight metadata for all open workbench sessions."""
        with self._lock:
            out: list[dict[str, Any]] = []
            for sess in self._sessions.values():
                has_model = bool(sess.editable and sess.structure is not None and len(sess.structure) > 0)
                chain_count = (
                    len(dict.fromkeys(ch.name for ch in sess.structure[0]))
                    if has_model and sess.structure is not None
                    else 0
                )
                res_count = (
                    sum(len(ch) for ch in sess.structure[0])
                    if has_model and sess.structure is not None
                    else 0
                )
                out.append(
                    {
                        "session_id": sess.session_id,
                        "name": sess.name,
                        "editable": sess.editable,
                        "edited": sess.edited,
                        "chain_count": chain_count,
                        "residue_count": res_count,
                    }
                )
            return out

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            if session_id not in self._sessions:
                raise SessionNotFoundError(f"Editor session not found: {session_id}")
            del self._sessions[session_id]

    def clear_all(self) -> int:
        """Remove all open editor sessions and return the count cleared."""
        with self._lock:
            count = len(self._sessions)
            self._sessions.clear()
            return count

    def sync_sessions(self, snapshots: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Synchronize backend session store to match a Workbench undo/redo snapshot."""
        with self._lock:
            new_map: dict[str, EditorSession] = {}
            for item in snapshots:
                sid = str(item.get("session_id") or "").strip()
                if not sid:
                    continue
                name = safe_block_name(str(item.get("name") or "structure"))
                editable = bool(item.get("editable", True))
                raw_data = item.get("data")
                existing = self._sessions.get(sid)

                if existing is not None and raw_data is None:
                    existing.name = name
                    if existing.structure is not None:
                        existing.structure.name = name
                    new_map[sid] = existing
                    continue

                data_str = str(raw_data or "")
                fmt = str(item.get("format") or "pdb").strip().lstrip(".").lower()
                source_path = str(item.get("source_path") or "")
                warnings = [str(w) for w in (item.get("warnings") or [])]
                history = [str(h) for h in (item.get("history") or [])]
                edited = bool(item.get("edited", False))

                if not editable:
                    new_map[sid] = EditorSession(
                        session_id=sid,
                        name=name,
                        editable=False,
                        source_path=source_path,
                        raw_format=fmt or "sdf",
                        raw_text=data_str,
                        warnings=warnings,
                    )
                    continue

                try:
                    if fmt in {"cif", "mmcif"} or data_str.lstrip().startswith("data_"):
                        doc = gemmi.cif.read_string(data_str)
                        block = next(
                            (
                                blk
                                for blk in doc
                                if blk.find_loop("_atom_site.id") or blk.find_loop("_atom_site.Cartn_x")
                            ),
                            doc[0] if len(doc) > 0 else None,
                        )
                        if block is None:
                            raise EditorError(f"Empty mmCIF payload for '{name}'")
                        st = gemmi.make_structure_from_block(block)
                    else:
                        st = gemmi.read_pdb_string(data_str)
                except EditorError:
                    raise
                except Exception as exc:
                    raise EditorError(f"Failed to restore structure '{name}': {exc}") from exc

                if len(st) > 1:
                    del st[1:]
                if len(st) == 0 or sum(len(res) for ch in st[0] for res in ch) == 0:
                    # Never swap a corrupt/empty snapshot into the live store.
                    raise EditorError(f"Structure '{name}' has 0 atoms (corrupted or invalid data)")
                st.name = name
                refresh_entities(st, just_parsed=True)
                record = self._records.get(_text_digest(data_str))
                if record is not None and record.restore(st):
                    refresh_entities(st)

                new_map[sid] = EditorSession(
                    session_id=sid,
                    name=name,
                    editable=True,
                    source_path=source_path,
                    structure=st,
                    history=history,
                    warnings=warnings,
                    edited=edited,
                )

            self._sessions = new_map
            return self.list_summaries()

    def open_path(self, path: Path, display_name: str | None = None) -> dict[str, Any]:
        if not path.exists() or not path.is_file():
            raise EditorError(f"File not found: {path}")

        kind = classify_viewer_file(path)
        if kind == "md_placeholder":
            raise EditorError(
                f"{path.name} is an MD topology/trajectory file. "
                "Interactive trajectory playback will arrive in Phase 2/3 (MD / VMD Tools)."
            )
        if kind == "unsupported":
            from .archives import is_archive_file

            if is_archive_file(path):
                raise EditorError(
                    f"'{path.name}' is a compressed archive. Open archives via Batch Analysis instead of the single-structure 3D Workbench."
                )
            try:
                raw_bytes, _ = read_decompressed_bytes(path)
                if raw_bytes[:5] == b"%PDF-":
                    raise EditorError(
                        f"'{path.name}' is a PDF validation/report document and does not contain 3D atomic coordinates."
                    )
                text, _ = decode_structure_bytes(raw_bytes, path.name)
                msg = check_non_coordinate_payload(raw_bytes, text, path.name)
                if msg:
                    raise EditorError(msg)
            except EditorError:
                raise
            except StructureError as exc:
                raise EditorError(str(exc)) from exc
            except Exception:
                pass
            raise EditorError(
                f"Unsupported file '{path.name}': file format does not contain 3D atomic coordinates."
            )

        inner, _ = strip_gz_suffix(path.name)
        stem = safe_block_name(display_name or Path(inner).stem)
        sid = uuid.uuid4().hex[:12]

        if kind == "viewer_extra":
            text, warnings = read_raw_text(path)
            ext = Path(inner).suffix.lstrip(".").lower()
            sess = EditorSession(
                session_id=sid,
                name=stem,
                editable=False,
                source_path=str(path),
                raw_format=ext,
                raw_text=text,
                warnings=warnings,
            )
            with self._lock:
                self._sessions[sid] = sess
                return self._serialize(sess)

        loaded = load_structure(path)
        st = loaded.gemmi_structure.clone()
        if len(st) > 1:
            del st[1:]
        st.name = stem
        refresh_entities(st, just_parsed=True)

        sess = EditorSession(
            session_id=sid,
            name=stem,
            editable=True,
            source_path=str(path),
            structure=st,
            warnings=list(loaded.warnings),
        )
        with self._lock:
            self._sessions[sid] = sess
            return self._serialize(sess)

    def open_upload(self, filename: str, raw_bytes: bytes) -> dict[str, Any]:
        up_dir = get_jobs_dir() / "_editor_uploads" / uuid.uuid4().hex[:12]
        up_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename or "structure.pdb").name
        target = up_dir / safe_name
        target.write_bytes(raw_bytes)
        return self.open_path(target)

    def open_structure(
        self,
        name: str,
        st_src: gemmi.Structure,
        *,
        source_path: str = "",
        warnings: list[str] | None = None,
    ) -> dict[str, Any]:
        """Register an already-parsed gemmi.Structure in memory without disk I/O."""
        stem = safe_block_name(name)
        sid = uuid.uuid4().hex[:12]
        st = st_src.clone()
        if len(st) > 1:
            del st[1:]
        st.name = stem
        refresh_entities(st, just_parsed=True)
        sess = EditorSession(
            session_id=sid,
            name=stem,
            editable=True,
            source_path=source_path,
            structure=st,
            warnings=list(warnings or []),
        )
        with self._lock:
            self._sessions[sid] = sess
            return self._serialize(sess)

    def open_text(self, name: str, data: str, fmt: str = "pdb") -> dict[str, Any]:
        clean_fmt = fmt.strip().lstrip(".").lower() or "pdb"
        safe_name = safe_block_name(name)
        if clean_fmt == "xml":
            st = parse_pdbml_bytes(data.encode("utf-8"), f"{safe_name}.xml")
            return self.open_structure(safe_name, st)
        if is_pdb_like_ext(f".{clean_fmt}") or clean_fmt in {"cif", "mmcif"}:
            try:
                if clean_fmt in {"cif", "mmcif"} or data.lstrip().startswith("data_"):
                    doc = gemmi.cif.read_string(data)
                    block = next(
                        (
                            blk
                            for blk in doc
                            if blk.find_loop("_atom_site.id") or blk.find_loop("_atom_site.Cartn_x")
                        ),
                        doc[0] if len(doc) > 0 else None,
                    )
                    if block is None:
                        raise StructureError(f"Empty mmCIF payload for '{safe_name}'")
                    st = gemmi.make_structure_from_block(block)
                else:
                    st = gemmi.read_pdb_string(data)
            except StructureError:
                raise
            except Exception as exc:
                raise StructureError(f"Failed to parse structure '{safe_name}': {exc}") from exc
            if len(st) == 0 or sum(len(r) for ch in st[0] for r in ch) == 0:
                raise StructureError(f"Structure '{safe_name}' contains no atoms")
            return self.open_structure(safe_name, st)

        up_dir = get_jobs_dir() / "_editor_uploads" / uuid.uuid4().hex[:12]
        up_dir.mkdir(parents=True, exist_ok=True)
        target = up_dir / f"{safe_name}.{clean_fmt}"
        target.write_text(data, encoding="utf-8")
        return self.open_path(target, display_name=safe_name)

    def _require_editable(self, sess: EditorSession) -> gemmi.Structure:
        if not sess.editable or sess.structure is None:
            raise EditorError(
                f"'{sess.name}' is loaded in view-only mode ({sess.raw_format}); "
                "editing requires PDB or mmCIF format."
            )
        return sess.structure

    def _push_undo(self, sess: EditorSession, label: str) -> None:
        assert sess.structure is not None
        sess.undo_stack.append((label, sess.structure.clone()))
        if len(sess.undo_stack) > MAX_UNDO:
            sess.undo_stack.pop(0)
        sess.redo_stack.clear()

    @staticmethod
    def _finish_edit(
        st: gemmi.Structure,
        *,
        moved: dict[tuple[str, int, str], str] | None = None,
        renamed: dict[str, str] | None = None,
    ) -> None:
        """Bring entities, label numbers and annotations in line with the edited atoms."""
        st.remove_empty_chains()
        update_annotations(st, moved=moved, renamed=renamed)
        refresh_entities(st)

    def apply_op(
        self,
        session_id: str,
        op: str,
        *,
        chains: list[str] | None = None,
        old_chain: str | None = None,
        new_chain: str | None = None,
        residues: list[dict[str, Any]] | None = None,
        mapping: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            sess = self._get(session_id)
            st = self._require_editable(sess)
            if len(st) == 0:
                raise EditorError("Structure contains no models")
            model = st[0]
            op_info: dict[str, Any] = {}

            if op == "remove_solvent":
                self._push_undo(sess, "Remove Solvent")
                st.remove_waters()
                self._finish_edit(st)
                label = "Remove Solvent"

            elif op == "remove_hydrogens":
                self._push_undo(sess, "Remove Hydrogens")
                st.remove_hydrogens()
                self._finish_edit(st)
                label = "Remove Hydrogens"

            elif op == "remove_ligands":
                self._push_undo(sess, "Remove Ligands")
                for ch in model:
                    poly = ch.get_polymer()
                    poly_subchain = poly.subchain_id() if poly else None
                    for idx in range(len(ch) - 1, -1, -1):
                        res = ch[idx]
                        if res.is_water():
                            continue
                        is_nonpoly = res.entity_type in _LIGAND_TYPES
                        if res.entity_type == gemmi.EntityType.Unknown:
                            is_nonpoly = (res.het_flag == "H") and (
                                poly_subchain is None or res.subchain != poly_subchain
                            )
                        if is_nonpoly:
                            del ch[idx]
                self._finish_edit(st)
                label = "Remove Ligands"

            elif op == "keep_standard_aa":
                self._push_undo(sess, "Keep Standard AA")
                for ch in model:
                    for idx in range(len(ch) - 1, -1, -1):
                        res = ch[idx]
                        tr = gemmi.find_tabulated_residue(res.name.strip().upper())
                        if not (tr and tr.is_amino_acid() and tr.is_standard()):
                            del ch[idx]
                self._finish_edit(st)
                label = "Keep Standard AA"

            elif op == "delete_chains":
                targets = [c for c in (chains or []) if c]
                if not targets:
                    raise EditorError("No chain names provided for deletion")
                existing = {ch.name for ch in model}
                missing = [c for c in targets if c not in existing]
                if missing:
                    raise EditorError(f"Chain(s) not found: {', '.join(missing)}")
                if len(existing - set(targets)) == 0:
                    raise EditorError("Cannot delete all chains from the structure")

                self._push_undo(sess, f"Delete chain(s) {', '.join(targets)}")
                for c_name in targets:
                    del model[c_name]
                self._finish_edit(st)
                label = f"Delete chain(s) {', '.join(targets)}"

            elif op == "rename_chain":
                old_id = (old_chain or "").strip()
                new_id = (new_chain or "").strip()
                if not old_id or not new_id:
                    raise EditorError("Both old and new chain IDs are required")
                if not _RE_CHAIN_NAME.match(new_id):
                    raise EditorError(
                        f"Invalid chain ID '{new_id}'. Must be 1-4 alphanumeric characters."
                    )
                existing = {ch.name for ch in model}
                if old_id not in existing:
                    raise EditorError(f"Source chain '{old_id}' does not exist")
                if new_id == old_id:
                    raise EditorError(f"New chain ID '{new_id}' is identical to current ID")
                if new_id in existing:
                    raise EditorError(f"Chain ID '{new_id}' already exists in structure")

                self._push_undo(sess, f"Rename chain {old_id} -> {new_id}")
                st.rename_chain(old_id, new_id)
                self._finish_edit(st, renamed={old_id: new_id})
                label = f"Rename chain {old_id} -> {new_id}"

            elif op == "delete_residues":
                if not residues:
                    raise EditorError("No residues selected for deletion")
                target_keys = {_residue_key_tuple(item) for item in residues}
                matched = 0
                for ch in model:
                    for res in ch:
                        if (ch.name, res.seqid.num, _res_icode(res)) in target_keys:
                            matched += 1
                if matched == 0:
                    raise EditorError("None of the specified residues matched the structure")

                # Verify structure wouldn't become completely empty
                total_res = sum(len(ch) for ch in model)
                if matched >= total_res:
                    raise EditorError("Cannot delete every residue in the structure")

                self._push_undo(sess, f"Delete {matched} residue(s)")
                for ch in model:
                    for idx in range(len(ch) - 1, -1, -1):
                        res = ch[idx]
                        if (ch.name, res.seqid.num, _res_icode(res)) in target_keys:
                            del ch[idx]
                self._finish_edit(st)
                label = f"Delete {matched} residue(s)"

            elif op == "relabel_chains":
                # Simultaneous chain-ID relabel (swaps / cycles in one atomic, undoable step)
                if not mapping:
                    raise EditorError("No chain mapping provided")
                probe = st.clone()
                try:
                    displaced = relabel_chains_atomic(probe, mapping)
                except ChainRelabelError as exc:
                    raise EditorError(str(exc)) from exc
                desc = describe_mapping(mapping) or "no change"
                self._push_undo(sess, f"Relabel chains {desc}")
                relabel_chains_atomic(st, mapping)
                self._finish_edit(st, renamed={**mapping, **displaced})
                label = f"Relabel chains {desc}"
                op_info = {"mapping": dict(mapping), "displaced": displaced, "description": desc}

            elif op == "alter_chain":
                new_id = (new_chain or "").strip()
                if not CHAIN_ID_RE.match(new_id):
                    raise EditorError(f"Invalid chain ID '{new_id}'. Must be 1-4 alphanumeric characters.")
                if not residues:
                    raise EditorError("alter: selection matched no residues")
                keys = {_residue_key_tuple(item) for item in residues}
                selected: dict[str, list[int]] = {}
                for ch in model:
                    for idx, res in enumerate(ch):
                        if (ch.name, res.seqid.num, _res_icode(res)) in keys:
                            selected.setdefault(ch.name, []).append(idx)
                if not selected:
                    raise EditorError("alter: selection matched no residues")
                movers = {c: idxs for c, idxs in selected.items() if c != new_id}
                if not movers:
                    raise EditorError(f"alter: selected residues are already in chain '{new_id}'")
                n_atoms = sum(len(model[c][i]) for c, idxs in movers.items() for i in idxs)
                existing = {ch.name for ch in model}
                whole = [c for c, idxs in movers.items() if len(idxs) == len(model[c])]
                label = f"Alter chain -> '{new_id}' ({n_atoms} atoms)"
                if len(movers) == 1 and whole and new_id not in existing:
                    # Whole chain renamed: keep its position/order (PyMOL alter chain='X').
                    self._push_undo(sess, label)
                    st.rename_chain(whole[0], new_id)
                    self._finish_edit(st, renamed={whole[0]: new_id})
                else:
                    target_ids: set[tuple[int, str]] = set()
                    if new_id in existing:
                        target_ids = {(r.seqid.num, _res_icode(r)) for r in model[new_id]}
                    for c, idxs in movers.items():
                        for i in idxs:
                            r = model[c][i]
                            k = (r.seqid.num, _res_icode(r))
                            if k in target_ids:
                                raise EditorError(
                                    f"alter: residue {k[0]}{k[1]} already exists in chain '{new_id}' "
                                    "(renumber first or choose another chain ID)"
                                )
                            target_ids.add(k)
                    self._push_undo(sess, label)
                    if new_id not in existing:
                        model.add_chain(gemmi.Chain(new_id))
                    moving = [model[c][i].clone() for c, idxs in movers.items() for i in idxs]
                    moved = {residue_id(c, model[c][i].seqid): new_id for c, idxs in movers.items() for i in idxs}
                    for c, idxs in movers.items():
                        src = model[c]
                        for i in sorted(idxs, reverse=True):
                            del src[i]
                    _add_residues(model[new_id], moving)
                    self._finish_edit(st, moved=moved)
                op_info = {"atoms": n_atoms, "chain": new_id}

            else:
                raise EditorError(f"Unknown edit operation: {op}")

            sess.history.append(label)
            sess.edited = True
            return {**self._serialize(sess), "op_info": op_info}

    def crop(
        self,
        session_id: str,
        residues: list[dict[str, Any]],
        new_name: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            src = self._get(session_id)
            st = self._require_editable(src)
            if not residues:
                raise EditorError("No residues selected to crop")

            target_keys = {_residue_key_tuple(item) for item in residues}
            cropped = st.clone()
            model = cropped[0]
            kept_res = 0
            for ch in model:
                for idx in range(len(ch) - 1, -1, -1):
                    res = ch[idx]
                    if (ch.name, res.seqid.num, _res_icode(res)) not in target_keys:
                        del ch[idx]
                    else:
                        kept_res += 1

            if kept_res == 0:
                raise EditorError("Crop selection matched 0 residues")
            self._finish_edit(cropped)
            if len(cropped) == 0 or sum(len(r) for c in cropped[0] for r in c) == 0:
                raise EditorError("Cropped structure has 0 atoms")

            crop_name = safe_block_name(new_name or f"{src.name}_crop")
            cropped.name = crop_name
            history_entry = f"Cropped {kept_res} residue(s) from {src.name}"

            if new_name:
                existing = next(
                    (
                        s
                        for s in self._sessions.values()
                        if s.session_id != session_id and s.name.lower() == crop_name.lower()
                    ),
                    None,
                )
                if existing is not None:
                    existing.name = crop_name
                    existing.editable = True
                    existing.source_path = src.source_path
                    existing.structure = cropped
                    existing.undo_stack.clear()
                    existing.redo_stack.clear()
                    existing.history.append(history_entry)
                    existing.edited = True
                    return self._serialize(existing)

            new_sid = uuid.uuid4().hex[:12]
            new_sess = EditorSession(
                session_id=new_sid,
                name=crop_name,
                editable=True,
                source_path=src.source_path,
                structure=cropped,
                history=[history_entry],
                edited=True,
            )
            self._sessions[new_sid] = new_sess
            return self._serialize(new_sess)

    def extract(
        self,
        session_id: str,
        residues: list[dict[str, Any]],
        new_name: str | None = None,
    ) -> dict[str, Any]:
        """Copy matching residues into a new session and remove them from the source structure."""
        with self._lock:
            src = self._get(session_id)
            st = self._require_editable(src)
            if not residues:
                raise EditorError("No residues selected to extract")
            if len(st) == 0:
                raise EditorError("Source structure contains no models")

            target_keys = {_residue_key_tuple(item) for item in residues}
            src_model = st[0]
            total_res = sum(len(ch) for ch in src_model)
            matched = sum(
                1
                for ch in src_model
                for res in ch
                if (ch.name, res.seqid.num, _res_icode(res)) in target_keys
            )
            if matched == 0:
                raise EditorError("Extract selection matched 0 residues")
            if matched >= total_res:
                raise EditorError(
                    "Selection matches the entire structure; use 'create' to copy instead of 'extract'"
                )

            extracted_st = st.clone()
            ext_model = extracted_st[0]
            for ch in ext_model:
                for idx in range(len(ch) - 1, -1, -1):
                    res = ch[idx]
                    if (ch.name, res.seqid.num, _res_icode(res)) not in target_keys:
                        del ch[idx]
            self._finish_edit(extracted_st)
            if len(extracted_st) == 0 or sum(len(r) for c in extracted_st[0] for r in c) == 0:
                raise EditorError("Extracted structure has 0 atoms")

            ext_name = safe_block_name(new_name or f"{src.name}_extract")
            extracted_st.name = ext_name
            history_entry = f"Extracted {matched} residue(s) from {src.name}"

            self._push_undo(src, f"Extract {matched} residue(s) -> {ext_name}")
            for ch in src_model:
                for idx in range(len(ch) - 1, -1, -1):
                    res = ch[idx]
                    if (ch.name, res.seqid.num, _res_icode(res)) in target_keys:
                        del ch[idx]
            self._finish_edit(st)
            src.history.append(f"Extracted {matched} residue(s) to {ext_name}")
            src.edited = True

            existing = (
                next(
                    (
                        s
                        for s in self._sessions.values()
                        if s.session_id != session_id and s.name.lower() == ext_name.lower()
                    ),
                    None,
                )
                if new_name
                else None
            )
            if existing is not None:
                existing.name = ext_name
                existing.editable = True
                existing.source_path = src.source_path
                existing.structure = extracted_st
                existing.undo_stack.clear()
                existing.redo_stack.clear()
                existing.history.append(history_entry)
                existing.edited = True
                child_payload = self._serialize(existing)
            else:
                new_sid = uuid.uuid4().hex[:12]
                child_sess = EditorSession(
                    session_id=new_sid,
                    name=ext_name,
                    editable=True,
                    source_path=src.source_path,
                    structure=extracted_st,
                    history=[history_entry],
                    edited=True,
                )
                self._sessions[new_sid] = child_sess
                child_payload = self._serialize(child_sess)

            return {
                "extracted": child_payload,
                "source": self._serialize(src),
            }

    def split_chains(self, session_id: str) -> list[dict[str, Any]]:
        """Split each chain of an editable structure into its own named session."""
        with self._lock:
            src = self._get(session_id)
            st = self._require_editable(src)
            if len(st) == 0 or len(st[0]) == 0:
                raise EditorError("Structure has no chains to split")

            created: list[dict[str, Any]] = []
            chain_count = len(st[0])
            for chain_idx in range(chain_count):
                ch_name = st[0][chain_idx].name
                child_st = st.clone()
                model = child_st[0]
                for idx in range(len(model) - 1, -1, -1):
                    if idx != chain_idx:
                        del model[idx]
                self._finish_edit(child_st)
                if len(child_st) == 0 or sum(len(r) for c in child_st[0] for r in c) == 0:
                    continue

                child_name = safe_block_name(f"{src.name}_chain_{ch_name}")
                child_st.name = child_name
                hist_note = f"Split chain {ch_name} from {src.name}"

                existing = next(
                    (
                        s
                        for s in self._sessions.values()
                        if s.session_id != session_id and s.name.lower() == child_name.lower()
                    ),
                    None,
                )
                if existing is not None:
                    existing.name = child_name
                    existing.editable = True
                    existing.source_path = src.source_path
                    existing.structure = child_st
                    existing.undo_stack.clear()
                    existing.redo_stack.clear()
                    existing.history.append(hist_note)
                    existing.edited = True
                    created.append(self._serialize(existing))
                else:
                    new_sid = uuid.uuid4().hex[:12]
                    child_sess = EditorSession(
                        session_id=new_sid,
                        name=child_name,
                        editable=True,
                        source_path=src.source_path,
                        structure=child_st,
                        history=[hist_note],
                        edited=True,
                    )
                    self._sessions[new_sid] = child_sess
                    created.append(self._serialize(child_sess))

            if not created:
                raise EditorError("No non-empty chains remained to split")
            return created

    def undo(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._get(session_id)
            self._require_editable(sess)
            if not sess.undo_stack:
                raise EditorError("Nothing to undo")
            label, prev_st = sess.undo_stack.pop()
            assert sess.structure is not None
            sess.redo_stack.append((label, sess.structure.clone()))
            sess.structure = prev_st
            sess.history.append(f"Undo: {label}")
            sess.edited = len(sess.undo_stack) > 0
            return self._serialize(sess)

    def redo(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._get(session_id)
            self._require_editable(sess)
            if not sess.redo_stack:
                raise EditorError("Nothing to redo")
            label, next_st = sess.redo_stack.pop()
            assert sess.structure is not None
            sess.undo_stack.append((label, sess.structure.clone()))
            sess.structure = next_st
            sess.history.append(f"Redo: {label}")
            sess.edited = True
            return self._serialize(sess)

    def _filter_structure_to_selection(
        self,
        st_src: gemmi.Structure,
        residues: list[dict[str, Any]],
    ) -> gemmi.Structure:
        """Return a non-destructive clone containing only the selected residues (and optional atom subsets)."""
        if len(residues) == 0:
            raise EditorError("Selection matched 0 residues; nothing to save.")

        # Map (chain, seq, icode) -> (allowed_resns_or_None, allowed_atoms_or_None).
        # None means all residue names / all atoms at that residue key are included.
        resn_filters: dict[tuple[str, int, str], set[str] | None] = {}
        atom_filters: dict[tuple[str, int, str], set[str] | None] = {}
        for item in residues:
            key = _residue_key_tuple(item)
            raw_resn = str(item.get("resn") or "").strip().upper()
            if key not in resn_filters:
                resn_filters[key] = {raw_resn} if raw_resn else None
            elif resn_filters[key] is not None:
                if raw_resn:
                    resn_filters[key].add(raw_resn)
                else:
                    resn_filters[key] = None

            raw_atoms = item.get("atoms")
            atom_set = (
                {str(a).strip().upper() for a in raw_atoms if str(a).strip()}
                if isinstance(raw_atoms, list) and len(raw_atoms) > 0
                else None
            )
            if key not in atom_filters:
                atom_filters[key] = atom_set
            elif atom_filters[key] is not None:
                if atom_set is not None:
                    atom_filters[key].update(atom_set)
                else:
                    atom_filters[key] = None

        work = st_src.clone()
        if len(work) == 0:
            raise EditorError("Structure contains no models")
        model = work[0]
        for ch in model:
            for r_idx in range(len(ch) - 1, -1, -1):
                res = ch[r_idx]
                key = (ch.name, res.seqid.num, _res_icode(res))
                if key not in atom_filters:
                    del ch[r_idx]
                    continue
                allowed_resns = resn_filters.get(key)
                if allowed_resns is not None and res.name.strip().upper() not in allowed_resns:
                    del ch[r_idx]
                    continue
                allowed_atoms = atom_filters.get(key)
                if allowed_atoms is not None:
                    for a_idx in range(len(res) - 1, -1, -1):
                        if res[a_idx].name.strip().upper() not in allowed_atoms:
                            del res[a_idx]
                    if len(res) == 0:
                        del ch[r_idx]

        self._finish_edit(work)
        if len(work) == 0 or sum(len(r) for c in work[0] for r in c) == 0:
            raise EditorError("Selection matched 0 atoms in structure; nothing to save.")
        return work

    def export_bytes(
        self,
        session_id: str,
        fmt: Literal["pdb", "cif"] | None = None,
        filename_hint: str = "",
        residues: list[dict[str, Any]] | None = None,
        correction: dict[str, Any] | None = None,
    ) -> tuple[bytes, str, list[str]]:
        with self._lock:
            sess = self._get(session_id)
            if not sess.editable or sess.structure is None:
                if residues is not None:
                    raise EditorError(
                        f"'{sess.name}' is loaded in view-only mode ({sess.raw_format}); "
                        "selection-scoped export requires PDB or mmCIF format."
                    )
                if filename_hint:
                    ext = Path(filename_hint).suffix.lstrip(".").lower()
                    if ext and ext != sess.raw_format.lower():
                        raise EditorError(
                            f"'{sess.name}' is view-only ({sess.raw_format}) and cannot be exported as '.{ext}'."
                        )
                return sess.raw_text.encode("utf-8"), sess.raw_format, []

            resolved_fmt, is_gz = _infer_export_format(fmt, filename_hint)
            target_st = (
                self._filter_structure_to_selection(sess.structure, residues)
                if residues is not None
                else sess.structure
            )

            if resolved_fmt == "cif":
                doc = prepare_mmcif(target_st, sess.name)
                if correction:
                    annotate_mmcif(doc, correction)
                raw = doc.as_string().encode("utf-8")
                return (gzip.compress(raw) if is_gz else raw), "cif", list(correction["warnings"]) if correction else []

            pdb_st, _, _, warnings = _normalize_chains_for_pdb(target_st)
            if not coords_fit_pdb(pdb_st):
                warnings = list(warnings) + [
                    "Coordinates fall outside the PDB format range (-999.999..9999.999 Å) and were written "
                    "with reduced precision; save as mmCIF (.cif) to keep full precision."
                ]
            if correction:
                annotate_pdb(pdb_st, correction)
                warnings = list(warnings) + correction["warnings"]
            raw = pdb_st.make_pdb_string().encode("utf-8")
            return (gzip.compress(raw) if is_gz else raw), "pdb", warnings

    def save_to_path(
        self,
        session_id: str,
        output_path: Path,
        fmt: Literal["pdb", "cif"] | None = None,
        residues: list[dict[str, Any]] | None = None,
        correction: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if output_path.exists() and output_path.is_dir():
            raise EditorError(f"Output path is a directory, not a file: {output_path}")
        raw_bytes, used_fmt, warnings = self.export_bytes(
            session_id, fmt=fmt, filename_hint=output_path.name, residues=residues, correction=correction
        )
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(raw_bytes)
        except OSError as exc:
            raise EditorError(f"Cannot write '{output_path}': {exc}") from exc
        return {
            "status": "ok",
            "path": str(output_path),
            "format": used_fmt,
            "warnings": warnings,
        }

    def interface_residues(self, session_id: str, cutoff: float = 4.5) -> list[dict[str, Any]]:
        with self._lock:
            sess = self._get(session_id)
            st = self._require_editable(sess)
            if len(st) == 0 or len(st[0]) < 2:
                return []

            model = st[0]
            ns = gemmi.NeighborSearch(model, gemmi.UnitCell(), max(cutoff + 0.5, 5.0)).populate()
            hits: list[dict[str, Any]] = []

            for c_idx, ch in enumerate(model):
                for res in ch:
                    if res.is_water():
                        continue
                    found = False
                    for atom in res:
                        for mark in ns.find_atoms(atom.pos, "\0", radius=cutoff):
                            if mark.chain_idx != c_idx:
                                other_res = model[mark.chain_idx][mark.residue_idx]
                                if not other_res.is_water():
                                    other_atom = other_res[mark.atom_idx]
                                    if atom.pos.dist(other_atom.pos) <= cutoff:
                                        found = True
                                        break
                        if found:
                            break
                    if found:
                        hits.append(
                            {
                                "chain": ch.name,
                                "seq": res.seqid.num,
                                "icode": _res_icode(res),
                                "resn": res.name.strip(),
                            }
                        )
            return hits

    def compute_sasa(
        self,
        session_id: str,
        residues: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            sess = self._get(session_id)
            st = self._require_editable(sess)
            work = st.clone()
            if len(work) > 1:
                del work[1:]

            if residues:
                target_keys = {_residue_key_tuple(item) for item in residues}
                for ch in work[0]:
                    for idx in range(len(ch) - 1, -1, -1):
                        res = ch[idx]
                        if (ch.name, res.seqid.num, _res_icode(res)) not in target_keys:
                            del ch[idx]
                work.remove_empty_chains()
                work.remove_hydrogens()
            else:
                work.setup_entities()
                work.remove_hydrogens()
                work.remove_ligands_and_waters()
                work.remove_empty_chains()

            if len(work) == 0 or sum(len(r) for c in work[0] for r in c) == 0:
                raise EditorError("No atoms remain for SASA calculation")

            bio = to_biopython(work, safe_block_name(sess.name))
            model = bio[0]
            sr = ShrakeRupley()
            sr.compute(model, level="C")
            complex_sasa = float(sum(float(ch.sasa) for ch in model))

            per_chain: dict[str, float] = {}
            for ch in model:
                sr.compute(ch, level="C")
                per_chain[ch.id] = round(float(ch.sasa), 2)

            interface_sasa = max(0.0, (sum(per_chain.values()) - complex_sasa) / 2.0)
            return {
                "complex": round(complex_sasa, 2),
                "per_chain": per_chain,
                "interface": round(interface_sasa, 2),
            }

    @staticmethod
    def _filter_to_single_chain(st: gemmi.Structure, wanted: str, label: str) -> str:
        if len(st) == 0:
            raise EditorError(f"Structure '{label}' contains no models")
        model = st[0]
        names = [ch.name for ch in model]
        actual = next((c for c in names if c == wanted), None)
        if actual is None:
            actual = next((c for c in names if c.lower() == wanted.lower()), None)
        if actual is None:
            raise EditorError(
                f"Chain '{wanted}' not found in '{label}' (available: {', '.join(names) or 'none'})"
            )
        for idx in range(len(model) - 1, -1, -1):
            if model[idx].name != actual:
                del model[idx]
        return actual

    def _pair_aligned_cas(
        self,
        st_a_src: gemmi.Structure,
        st_b_src: gemmi.Structure,
        error_verb: str,
        *,
        fit: bool = True,
        chain_a: str | None = None,
        chain_b: str | None = None,
        objective: Literal["rmsd", "tm"] = "rmsd",
        label_a: str = "A",
        label_b: str = "B",
    ) -> tuple[list[Any], list[Any], ChainMapping, tuple[np.ndarray, np.ndarray]]:
        """Prepare protein-only copies, find the optimal chain mapping, and return paired CA atoms.

        Returns ``(atoms_a, atoms_b, mapping, (shift_a, shift_b))``: atom coordinates of A are translated
        by ``-shift_a`` and of B by ``-shift_b`` (identical shifts when ``fit=False``).

        Chains are paired by sequence and geometry (``core.superpose.optimal_chain_mapping``),
        not by chain ID, so relabelled/permuted subunits of homo- and hetero-oligomers superpose onto
        their true partners. ``fit=False`` maps chains in place (for ``rms_cur``).
        """
        st_a = st_a_src.clone()
        st_b = st_b_src.clone()
        for s in (st_a, st_b):
            if len(s) > 1:
                del s[1:]
        if chain_a:
            self._filter_to_single_chain(st_a, chain_a, label_a)
        if chain_b:
            self._filter_to_single_chain(st_b, chain_b, label_b)
        for s in (st_a, st_b):
            s.setup_entities()
            s.remove_hydrogens()
            s.remove_ligands_and_waters()
            s.remove_empty_chains()

        if len(st_a) == 0 or len(st_b) == 0 or len(st_a[0]) == 0 or len(st_b[0]) == 0:
            raise EditorError(f"Structures have no polymer chains for {error_verb}")

        # Biopython stores coordinates as float32 (~0.004 A steps at 50,000 A), so do all math near the
        # origin. Fitted comparisons are invariant to translating each structure independently, so each
        # copy is centred on its own whole-angstrom centroid; in-place comparisons (fit=False, rms_cur)
        # use ONE common shift to keep relative positions. Callers moving real atoms undo the shifts.
        def _centroid(s_: gemmi.Structure) -> np.ndarray:
            xyz = np.array([a.pos.tolist() for ch in s_[0] for r in ch for a in r], dtype=np.float64)
            return np.round(xyz.mean(axis=0)) if len(xyz) else np.zeros(3)

        shift_a = _centroid(st_a)
        shift_b = _centroid(st_b) if fit else shift_a
        for s_, sh in ((st_a, shift_a), (st_b, shift_b)):
            if np.any(sh != 0):
                for ch in s_[0]:
                    for r in ch:
                        for a in r:
                            a.pos = gemmi.Position(a.pos.x - sh[0], a.pos.y - sh[1], a.pos.z - sh[2])

        bio_a = to_biopython(st_a, "A")[0]
        bio_b = to_biopython(st_b, "B")[0]
        try:
            mapping = optimal_chain_mapping(
                {c.id: c for c in bio_a}, {c.id: c for c in bio_b}, fit=fit, objective=objective
            )
        except ValueError as exc:
            raise EditorError(f"No chain pairs available for {error_verb}: {exc}") from exc

        all_ca_a = mapping.mobile_atoms()
        all_ca_b = mapping.target_atoms()
        if len(all_ca_a) < 3:
            raise EditorError(f"Insufficient aligned C-alpha atoms ({len(all_ca_a)}) for {error_verb}")
        return all_ca_a, all_ca_b, mapping, (shift_a, shift_b)

    def compute_rmsd(
        self,
        sid_a: str,
        sid_b: str,
        *,
        chain_a: str | None = None,
        chain_b: str | None = None,
        objective: Literal["rmsd", "tm"] = "rmsd",
    ) -> dict[str, Any]:
        with self._lock:
            sa = self._get(sid_a)
            sb = self._get(sid_b)
            st_a_full = self._require_editable(sa)
            st_b_full = self._require_editable(sb)
            all_ca_a, all_ca_b, found, _shift = self._pair_aligned_cas(
                st_a_full,
                st_b_full,
                "RMSD",
                chain_a=chain_a,
                chain_b=chain_b,
                objective=objective,
                label_a=sa.name,
                label_b=sb.name,
            )
            P = _ca_xyz(all_ca_a)
            Q = _ca_xyz(all_ca_b)
            R, t = kabsch(P, Q)
            pruned = iterative_pruned_fit(P, Q)
            return {
                # Full-length: every sequence-equivalent CA pair, one optimal rigid fit (PyMOL cycles=0)
                "rmsd": round(rmsd(apply_transform(P, R, t), Q), 4),
                "aligned_ca": len(all_ca_a),
                "chain_pairs": [f"{a}->{b}" for a, b in found.pairs],
                "objective": objective,
                "mapping_detail": found.detail,
                **_pruned_info(pruned),
            }

    def compute_rms_cur(
        self,
        sid_a: str,
        sid_b: str,
        *,
        chain_a: str | None = None,
        chain_b: str | None = None,
        objective: Literal["rmsd", "tm"] = "rmsd",
    ) -> dict[str, Any]:
        """Compute current (unaligned / in-place) C-alpha RMSD without superposition."""
        with self._lock:
            sa = self._get(sid_a)
            sb = self._get(sid_b)
            st_a_full = self._require_editable(sa)
            st_b_full = self._require_editable(sb)
            all_ca_a, all_ca_b, found, _shift = self._pair_aligned_cas(
                st_a_full,
                st_b_full,
                "current RMSD",
                fit=False,
                chain_a=chain_a,
                chain_b=chain_b,
                objective=objective,
                label_a=sa.name,
                label_b=sb.name,
            )
            coords_a = np.asarray([a.get_coord() for a in all_ca_a], dtype=np.float64)
            coords_b = np.asarray([b.get_coord() for b in all_ca_b], dtype=np.float64)
            sq = np.sum((coords_a - coords_b) ** 2, axis=1)
            rmsd_val = float(np.sqrt(np.mean(sq)))
            return {
                "rmsd": round(rmsd_val, 4),
                "aligned_ca": len(all_ca_a),
                "chain_pairs": [f"{a}->{b}" for a, b in found.pairs],
                "objective": objective,
                "mapping_detail": found.detail,
            }

    def compute_rmsd_chains(
        self,
        sid_a: str,
        sid_b: str,
        *,
        objective: Literal["rmsd", "tm"] = "rmsd",
    ) -> dict[str, Any]:
        """Compute Complex + independent per-chain Full & PyMOL-pruned RMSD in one call."""
        with self._lock:
            sa = self._get(sid_a)
            sb = self._get(sid_b)
            st_a_full = self._require_editable(sa)
            st_b_full = self._require_editable(sb)
            try:
                rep = compute_optimal_rmsd(st_a_full, st_b_full, fit=True, objective=objective)
            except ValueError as exc:
                raise EditorError(str(exc)) from exc
            mean_full = float(np.mean([c.rmsd for c in rep.per_chain])) if rep.per_chain else 0.0
            mean_pruned = float(np.mean([c.pruned_rmsd for c in rep.per_chain])) if rep.per_chain else 0.0
            return {
                "objective": objective,
                "mapping_detail": rep.mapping,
                "complex_rmsd": round(rep.complex_rmsd, 4),
                "complex_aligned_ca": rep.aligned_ca,
                "complex_pruned_rmsd": round(rep.pruned_rmsd, 4),
                "complex_pruned_ca": rep.pruned_ca,
                "complex_pruned_cycles": rep.pruned_cycles,
                "mean_rmsd": round(mean_full, 4),
                "mean_pruned_rmsd": round(mean_pruned, 4),
                "chain_pairs": [f"{c.model_chain}->{c.native_chain}" for c in rep.per_chain],
                "chains": [
                    {
                        "model_chain": c.model_chain,
                        "native_chain": c.native_chain,
                        "rmsd": round(c.rmsd, 4),
                        "aligned_ca": c.aligned_ca,
                        "pruned_rmsd": round(c.pruned_rmsd, 4),
                        "pruned_ca": c.pruned_ca,
                        "pruned_cycles": c.pruned_cycles,
                    }
                    for c in rep.per_chain
                ],
            }

    def align_session(
        self,
        mobile_sid: str,
        target_sid: str,
        *,
        objective: Literal["rmsd", "tm"] = "rmsd",
    ) -> dict[str, Any]:
        """Align mobile structure onto target via BLOSUM62+Kabsch CA superposition with undo."""
        with self._lock:
            if mobile_sid == target_sid:
                raise EditorError("Cannot align an object onto itself")
            mob = self._get(mobile_sid)
            tgt = self._get(target_sid)
            st_mob_full = self._require_editable(mob)
            st_tgt_full = self._require_editable(tgt)

            all_ca_mob, all_ca_tgt, found, (s_mob, s_tgt) = self._pair_aligned_cas(
                st_mob_full, st_tgt_full, "alignment", objective=objective
            )
            P = _ca_xyz(all_ca_mob)
            Q = _ca_xyz(all_ca_tgt)
            R, t_local = kabsch(P, Q)  # proper rotation, float64, in the shifted frame
            pruned = iterative_pruned_fit(P, Q)
            # Back to real coordinates: R (x - s_mob) + t_local + s_tgt  =  R x + (t_local - R s_mob + s_tgt)
            t = t_local - R @ s_mob + s_tgt

            label = f"Align onto {tgt.name}"
            self._push_undo(mob, label)
            # Same rigid transform for EVERY atom (ATOM + HETATM, all models): no distortion.
            for model in st_mob_full:
                for chain in model:
                    for residue in chain:
                        for atom in residue:
                            vec = R @ np.array([atom.pos.x, atom.pos.y, atom.pos.z], dtype=np.float64) + t
                            atom.pos = gemmi.Position(float(vec[0]), float(vec[1]), float(vec[2]))

            rmsd_val = round(rmsd(apply_transform(P, R, t_local), Q), 4)
            mob.history.append(f"{label} (RMSD={rmsd_val:.3f} Å)")
            mob.edited = True
            return {
                "mobile": self._serialize(mob),
                "rmsd": rmsd_val,
                **_pruned_info(pruned),
                "aligned_ca_count": len(all_ca_mob),
                "chain_pairs": [f"{m}->{n}" for m, n in found.pairs],
                "objective": objective,
                "mapping_detail": found.detail,
            }

    def apply_chain_mapping(
        self,
        mobile_sid: str,
        target_sid: str,
        *,
        objective: Literal["rmsd", "tm"] = "rmsd",
        mapping: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Relabel the mobile's chain IDs to its partners in the target (undoable, atomic).

        ``mapping`` applies a known map, such as the one of a batch result; otherwise the map is computed here.
        Coordinates are unchanged; only chain IDs move, so a naive chain-ID-by-chain-ID comparison
        afterwards pairs the right subunits.
        """
        with self._lock:
            if mobile_sid == target_sid:
                raise EditorError("Choose two different objects")
            mob = self._get(mobile_sid)
            tgt = self._get(target_sid)
            st_mob = self._require_editable(mob)
            st_tgt = self._require_editable(tgt)
            detail: dict[str, Any] | None = None
            if mapping is None:
                _a, _b, found, _shift = self._pair_aligned_cas(
                    st_mob, st_tgt, "chain mapping", objective=objective
                )
                mapping, detail = dict(found.pairs), found.detail
            else:
                for st, ids, name in ((st_mob, list(mapping), mob.name), (st_tgt, list(mapping.values()), tgt.name)):
                    missing = sorted(set(ids) - {ch.name for ch in st[0]})
                    if missing or len(set(ids)) != len(ids):
                        raise EditorError(
                            f"Chain map does not fit '{name}': " + (f"no chain {', '.join(missing)}" if missing else "a chain is used twice")
                        )
        source = {"mapping": mapping, "objective": objective, "mapping_detail": detail}
        if all(m == n for m, n in mapping.items()):
            return {
                "mobile": self.get_summary(mobile_sid),
                "changed": False,
                "description": "already matches",
                "displaced": {},
                **source,
            }
        res = self.apply_op(mobile_sid, "relabel_chains", mapping=mapping)
        info = res.pop("op_info", {})
        return {
            "mobile": res,
            "changed": True,
            "description": info.get("description", ""),
            "displaced": info.get("displaced", {}),
            **source,
        }

    def rename_chains(self, session_id: str, mapping: dict[str, str]) -> dict[str, Any]:
        """Atomically rename/swap chains in model 0 (strict dialog variant: no auto-displacement)."""
        with self._lock:
            sess = self._get(session_id)
            st = self._require_editable(sess)
            if len(st) == 0:
                raise EditorError("Structure contains no models")
            if not isinstance(mapping, dict) or not mapping:
                raise EditorError("No chain mapping provided")

            existing = [ch.name for ch in st[0]]
            existing_set = set(existing)
            cleaned: dict[str, str] = {}
            for raw_k, raw_v in mapping.items():
                src = str(raw_k).strip()
                tgt = str(raw_v).strip()
                if not src or not tgt:
                    raise EditorError("Chain IDs cannot be empty")
                cleaned[src] = tgt

            missing = [k for k in cleaned if k not in existing_set]
            if missing:
                raise EditorError(f"Chain(s) not found: {', '.join(missing)}")

            bad = [v for k, v in cleaned.items() if v != k and not CHAIN_ID_RE.match(v)]
            if bad:
                raise EditorError(
                    f"Invalid chain ID(s) {', '.join(bad)}: use 1-4 letters/digits"
                )

            final = {c: cleaned.get(c, c) for c in existing}
            seen_targets: set[str] = set()
            dups: list[str] = []
            for v in final.values():
                if v in seen_targets and v not in dups:
                    dups.append(v)
                seen_targets.add(v)
            if dups:
                raise EditorError(
                    f"Duplicate target chain ID(s): {', '.join(dups)} "
                    "(include the other chain in the mapping to swap)"
                )

            eff = {k: v for k, v in cleaned.items() if k != v}
            if not eff:
                raise EditorError("No chain IDs changed")

            desc = describe_mapping(eff) or "no change"
            label = f"Rename chains {desc}"
            self._push_undo(sess, label)
            try:
                displaced = relabel_chains_atomic(st, eff)
                if set(final.values()) == existing_set:
                    reorder_chains(st, existing)
                self._finish_edit(st, renamed={**eff, **displaced})
            except ChainRelabelError as exc:
                if sess.undo_stack:
                    _, prev = sess.undo_stack.pop()
                    sess.structure = prev
                raise EditorError(str(exc)) from exc
            sess.history.append(label)
            sess.edited = True
            return {
                **self._serialize(sess),
                "op_info": {"mapping": eff, "description": desc},
            }

    def _serialize(self, sess: EditorSession) -> dict[str, Any]:
        if not sess.editable or sess.structure is None:
            return {
                "session_id": sess.session_id,
                "name": sess.name,
                "editable": False,
                "edited": False,
                "source_path": sess.source_path,
                "data": sess.raw_text,
                "format": sess.raw_format,
                "chains": [],
                "counts": {"atoms": 0, "residues": 0, "waters": 0, "ligands": 0, "hydrogens": 0},
                "can_undo": False,
                "can_redo": False,
                "history": list(sess.history),
                "warnings": list(sess.warnings),
            }

        st = sess.structure
        model = st[0] if len(st) > 0 else None

        total_atoms = 0
        total_residues = 0
        water_count = 0
        ligand_count = 0
        hydrogen_count = 0
        chains_summary: list[dict[str, Any]] = []
        ca_b_vals: list[float] = []
        ss = annotate_secondary_structure(st, defer_native=True)

        if model is not None:
            chains_by_name: dict[str, list[dict[str, Any]]] = {}
            for ch in model:
                poly = ch.get_polymer()
                poly_subchain = poly.subchain_id() if poly else None
                res_list = chains_by_name.setdefault(ch.name, [])
                for res in ch:
                    total_residues += 1
                    is_wat = res.is_water()
                    is_het = res.het_flag == "H"
                    if is_wat:
                        water_count += 1
                    elif res.entity_type in _LIGAND_TYPES or (
                        res.entity_type == gemmi.EntityType.Unknown
                        and is_het
                        and (poly_subchain is None or res.subchain != poly_subchain)
                    ):
                        ligand_count += 1

                    for atom in res:
                        total_atoms += 1
                        if atom.is_hydrogen():
                            hydrogen_count += 1
                        elif atom.name == "CA" and not is_het:
                            ca_b_vals.append(atom.b_iso)

                    ic = _res_icode(res)
                    res_list.append(
                        {
                            "seq": res.seqid.num,
                            "icode": ic,
                            "resn": res.name.strip(),
                            "code": "O" if is_wat else _one_letter_code(res.name),
                            "het": is_het,
                            "water": is_wat,
                                "ss": ss.assignments.get((ch.name, res.seqid.num, ic), "?"),
                        }
                    )
            chains_summary = [
                {"name": ch_name, "residues": res_items}
                for ch_name, res_items in chains_by_name.items()
            ]

        atom_icodes = {}
        if model is not None and pdb_text_is_lossless(st) and not pdb_drops_plddt_metadata(st):
            data = st.make_pdb_string()
            fmt = "pdb"
            digest = _text_digest(data)
            self._records[digest] = EntityRecord.of(st)
            self._records.move_to_end(digest)
            while len(self._records) > 1 and sum(len(r.residues) for r in self._records.values()) > MAX_RECORDED_RESIDUES:
                self._records.popitem(last=False)
        else:
            doc = prepare_mmcif(st, sess.name)
            data = doc.as_string()
            fmt = "cif"
            # 3Dmol preserves CIF row serials but omits pdbx_PDB_ins_code.
            if model is not None and any(res.seqid.icode.strip() for ch in model for res in ch):
                column = doc.sole_block().find_values("_atom_site.pdbx_PDB_ins_code")
                atom_icodes = {
                    i: gemmi.cif.as_string(token) for i, token in enumerate(column) if token not in (".", "?")
                }

        bfactor = _bfactor_info(st, sess.name, sess.source_path, ca_b_vals)

        return {
            "session_id": sess.session_id,
            "name": sess.name,
            "editable": True,
            "edited": sess.edited,
            "source_path": sess.source_path,
            "data": data,
            "format": fmt,
            **({"atom_icodes": atom_icodes} if atom_icodes else {}),
            "chains": chains_summary,
            "ss_method": ss.method,
            "counts": {
                "atoms": total_atoms,
                "residues": total_residues,
                "waters": water_count,
                "ligands": ligand_count,
                "hydrogens": hydrogen_count,
            },
            "can_undo": len(sess.undo_stack) > 0,
            "can_redo": len(sess.redo_stack) > 0,
            "history": list(sess.history),
            "warnings": list(sess.warnings),
            "bfactor": bfactor,
        }


def _experimental_method(st: gemmi.Structure) -> str:
    """Experimental method recorded in the header (EXPDTA / _exptl.method), or ''."""
    try:
        methods = [e.method for e in st.meta.experiments if e.method]
        if methods:
            return "; ".join(dict.fromkeys(m.strip().upper() for m in methods))
    except Exception:
        pass
    try:
        for key in ("_exptl.method", "_exptl.method.0"):
            val = st.info.get(key) if hasattr(st.info, "get") else None
            if val:
                return str(val).strip("'\" ").upper()
    except Exception:
        pass
    return ""


def _bfactor_info(st: gemmi.Structure, name: str, source_path: str, ca_b: list[float]) -> dict[str, Any]:
    """Classify the B-factor column as AlphaFold-style pLDDT (0-100 confidence) or experimental
    thermal displacement, so the UI can warn before mapping B-factors onto the pLDDT palette."""
    method = _experimental_method(st)
    if not ca_b or not np.isfinite(ca_b).all():
        return {"kind": "none", "min": None, "max": None, "mean": None, "method": method}
    kind = _detect_bfactor_mode(st, name, source_path or "", ca_b)
    experimental = _has_experimental_data(st) or bool(
        method and any(m in method for m in ("X-RAY", "ELECTRON", "NMR", "NEUTRON", "FIBER"))
    )
    arr = np.asarray(ca_b, dtype=np.float64)
    return {
        "kind": "experimental" if experimental else "plddt" if kind == "plddt" else "unknown",
        "min": round(float(arr.min()), 2),
        "max": round(float(arr.max()), 2),
        "mean": round(float(arr.mean()), 2),
        # Robust colour range for thermal B-factors (outliers would otherwise flatten the gradient).
        "p05": round(float(np.percentile(arr, 5)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
        "method": method,
    }


SESSIONS = EditorSessionStore()
