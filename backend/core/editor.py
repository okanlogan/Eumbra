"""Non-destructive single-structure editing session store with undo/redo backed by gemmi."""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import gemmi
import numpy as np
from Bio.PDB import Superimposer
from Bio.PDB.SASA import ShrakeRupley

from ..config import get_jobs_dir
from ..engines.rmsd import _aligned_ca_pairs
from .plots import compute_secondary_structure_5state
from .structure_io import (
    StructureError,
    _normalize_chains_for_pdb,
    classify_viewer_file,
    load_structure,
    prepare_mmcif,
    read_raw_text,
    safe_block_name,
    strip_gz_suffix,
    to_biopython,
)

MAX_UNDO = 30
_RE_CHAIN_NAME = re.compile(r"^[A-Za-z0-9]{1,4}$")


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
    chain = str(item["chain"])
    seq = int(item["seq"])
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


class EditorSessionStore:
    """Thread-safe in-memory manager for interactive structure editing sessions."""

    def __init__(self) -> None:
        self._sessions: dict[str, EditorSession] = {}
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
                chain_count = len(sess.structure[0]) if has_model and sess.structure is not None else 0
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
                st.name = name
                self._refresh_entities(st)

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
            raise EditorError(f"Unsupported structure format: {path.name}")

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
        st.setup_entities()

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

    def open_text(self, name: str, data: str, fmt: str = "pdb") -> dict[str, Any]:
        clean_fmt = fmt.strip().lstrip(".").lower() or "pdb"
        safe_name = safe_block_name(name)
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

    def _refresh_entities(self, st: gemmi.Structure) -> None:
        st.remove_empty_chains()
        st.entities.clear()
        st.assign_subchains(force=True)
        st.setup_entities()

    def apply_op(
        self,
        session_id: str,
        op: str,
        *,
        chains: list[str] | None = None,
        old_chain: str | None = None,
        new_chain: str | None = None,
        residues: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            sess = self._get(session_id)
            st = self._require_editable(sess)
            if len(st) == 0:
                raise EditorError("Structure contains no models")
            model = st[0]

            if op == "remove_solvent":
                self._push_undo(sess, "Remove Solvent")
                st.remove_waters()
                st.remove_empty_chains()
                label = "Remove Solvent"

            elif op == "remove_hydrogens":
                self._push_undo(sess, "Remove Hydrogens")
                st.remove_hydrogens()
                st.remove_empty_chains()
                label = "Remove Hydrogens"

            elif op == "remove_ligands":
                st.setup_entities()
                self._push_undo(sess, "Remove Ligands")
                for ch in model:
                    poly = ch.get_polymer()
                    poly_subchain = poly.subchain_id() if poly else None
                    for idx in range(len(ch) - 1, -1, -1):
                        res = ch[idx]
                        if res.is_water():
                            continue
                        is_nonpoly = res.entity_type == gemmi.EntityType.NonPolymer
                        if res.entity_type == gemmi.EntityType.Unknown:
                            is_nonpoly = (res.het_flag == "H") and (
                                poly_subchain is None or res.subchain != poly_subchain
                            )
                        if is_nonpoly:
                            del ch[idx]
                self._refresh_entities(st)
                label = "Remove Ligands"

            elif op == "keep_standard_aa":
                self._push_undo(sess, "Keep Standard AA")
                for ch in model:
                    for idx in range(len(ch) - 1, -1, -1):
                        res = ch[idx]
                        tr = gemmi.find_tabulated_residue(res.name.strip().upper())
                        if not (tr and tr.is_amino_acid() and tr.is_standard()):
                            del ch[idx]
                self._refresh_entities(st)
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
                self._refresh_entities(st)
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
                self._refresh_entities(st)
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
                self._refresh_entities(st)
                label = f"Delete {matched} residue(s)"

            else:
                raise EditorError(f"Unknown edit operation: {op}")

            sess.history.append(label)
            sess.edited = True
            return self._serialize(sess)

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
            self._refresh_entities(cropped)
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
                self._refresh_entities(child_st)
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

    def export_bytes(
        self,
        session_id: str,
        fmt: Literal["pdb", "cif"] | None = None,
        filename_hint: str = "",
    ) -> tuple[bytes, str, list[str]]:
        with self._lock:
            sess = self._get(session_id)
            if not sess.editable or sess.structure is None:
                return sess.raw_text.encode("utf-8"), sess.raw_format, []

            resolved_fmt = fmt
            if resolved_fmt is None:
                ext = Path(filename_hint).suffix.lower() if filename_hint else ""
                if ext in {".cif", ".mmcif"}:
                    resolved_fmt = "cif"
                else:
                    resolved_fmt = "pdb"

            if resolved_fmt == "cif":
                doc = prepare_mmcif(sess.structure, sess.name)
                return doc.as_string().encode("utf-8"), "cif", []

            pdb_st, _, _, warnings = _normalize_chains_for_pdb(sess.structure)
            return pdb_st.make_pdb_string().encode("utf-8"), "pdb", warnings

    def save_to_path(
        self,
        session_id: str,
        output_path: Path,
        fmt: Literal["pdb", "cif"] | None = None,
    ) -> dict[str, Any]:
        raw_bytes, used_fmt, warnings = self.export_bytes(
            session_id, fmt=fmt, filename_hint=output_path.name
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(raw_bytes)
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

    def _pair_aligned_cas(
        self, st_a_src: gemmi.Structure, st_b_src: gemmi.Structure, error_verb: str
    ) -> tuple[list[Any], list[Any], list[tuple[str, str]]]:
        """Prepare protein-only copies, pair chains by ID then order, and return aligned CA atoms."""
        st_a = st_a_src.clone()
        st_b = st_b_src.clone()
        for s in (st_a, st_b):
            if len(s) > 1:
                del s[1:]
            s.setup_entities()
            s.remove_hydrogens()
            s.remove_ligands_and_waters()
            s.remove_empty_chains()

        if len(st_a) == 0 or len(st_b) == 0:
            raise EditorError(f"Structures have no polymer chains for {error_verb}")

        bio_a = to_biopython(st_a, "A")[0]
        bio_b = to_biopython(st_b, "B")[0]
        chains_a = [c.id for c in bio_a]
        chains_b = [c.id for c in bio_b]

        pairs: list[tuple[str, str]] = []
        used_a: set[str] = set()
        used_b: set[str] = set()
        for ch in chains_a:
            if ch in chains_b and ch not in used_b:
                pairs.append((ch, ch))
                used_a.add(ch)
                used_b.add(ch)
        rem_a = [c for c in chains_a if c not in used_a]
        rem_b = [c for c in chains_b if c not in used_b]
        for ca, cb in zip(rem_a, rem_b):
            pairs.append((ca, cb))

        if not pairs:
            raise EditorError(f"No chain pairs available for {error_verb}")

        all_ca_a = []
        all_ca_b = []
        for ca_id, cb_id in pairs:
            cas_a, cas_b = _aligned_ca_pairs(bio_a[ca_id], bio_b[cb_id])
            all_ca_a.extend(cas_a)
            all_ca_b.extend(cas_b)

        if len(all_ca_a) < 3:
            raise EditorError(f"Insufficient aligned C-alpha atoms ({len(all_ca_a)}) for {error_verb}")
        return all_ca_a, all_ca_b, pairs

    def compute_rmsd(self, sid_a: str, sid_b: str) -> dict[str, Any]:
        with self._lock:
            sa = self._get(sid_a)
            sb = self._get(sid_b)
            st_a_full = self._require_editable(sa)
            st_b_full = self._require_editable(sb)
            all_ca_a, all_ca_b, pairs = self._pair_aligned_cas(st_a_full, st_b_full, "RMSD")

            sup = Superimposer()
            sup.set_atoms(all_ca_b, all_ca_a)
            return {
                "rmsd": round(float(sup.rms), 4),
                "aligned_ca": len(all_ca_a),
                "chain_pairs": [f"{a}->{b}" for a, b in pairs],
            }

    def compute_rms_cur(self, sid_a: str, sid_b: str) -> dict[str, Any]:
        """Compute current (unaligned / in-place) C-alpha RMSD without superposition."""
        with self._lock:
            sa = self._get(sid_a)
            sb = self._get(sid_b)
            st_a_full = self._require_editable(sa)
            st_b_full = self._require_editable(sb)
            all_ca_a, all_ca_b, pairs = self._pair_aligned_cas(
                st_a_full, st_b_full, "current RMSD"
            )
            coords_a = np.asarray([a.get_coord() for a in all_ca_a], dtype=np.float64)
            coords_b = np.asarray([b.get_coord() for b in all_ca_b], dtype=np.float64)
            sq = np.sum((coords_a - coords_b) ** 2, axis=1)
            rmsd_val = float(np.sqrt(np.mean(sq)))
            return {
                "rmsd": round(rmsd_val, 4),
                "aligned_ca": len(all_ca_a),
                "chain_pairs": [f"{a}->{b}" for a, b in pairs],
            }

    def align_session(self, mobile_sid: str, target_sid: str) -> dict[str, Any]:
        """Align mobile structure onto target via BLOSUM62+Kabsch CA superposition with undo."""
        with self._lock:
            if mobile_sid == target_sid:
                raise EditorError("Cannot align an object onto itself")
            mob = self._get(mobile_sid)
            tgt = self._get(target_sid)
            st_mob_full = self._require_editable(mob)
            st_tgt_full = self._require_editable(tgt)

            all_ca_mob, all_ca_tgt, pairs = self._pair_aligned_cas(
                st_mob_full, st_tgt_full, "alignment"
            )
            sup = Superimposer()
            sup.set_atoms(all_ca_tgt, all_ca_mob)
            rot, tran = sup.rotran

            label = f"Align onto {tgt.name}"
            self._push_undo(mob, label)
            for model in st_mob_full:
                for chain in model:
                    for residue in chain:
                        for atom in residue:
                            vec = (
                                np.array([atom.pos.x, atom.pos.y, atom.pos.z], dtype=float) @ rot
                                + tran
                            )
                            atom.pos = gemmi.Position(float(vec[0]), float(vec[1]), float(vec[2]))

            rmsd_val = round(float(sup.rms), 4)
            mob.history.append(f"{label} (RMSD={rmsd_val:.3f} Å)")
            mob.edited = True
            return {
                "mobile": self._serialize(mob),
                "rmsd": rmsd_val,
                "aligned_ca_count": len(all_ca_mob),
                "chain_pairs": [f"{m}->{t}" for m, t in pairs],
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
        ss_map = compute_secondary_structure_5state(st) if model is not None else {}

        if model is not None:
            for ch in model:
                poly = ch.get_polymer()
                poly_subchain = poly.subchain_id() if poly else None
                res_list: list[dict[str, Any]] = []
                for res in ch:
                    total_residues += 1
                    is_wat = res.is_water()
                    is_het = res.het_flag == "H"
                    if is_wat:
                        water_count += 1
                    elif res.entity_type == gemmi.EntityType.NonPolymer or (
                        res.entity_type == gemmi.EntityType.Unknown
                        and is_het
                        and (poly_subchain is None or res.subchain != poly_subchain)
                    ):
                        ligand_count += 1

                    for atom in res:
                        total_atoms += 1
                        if atom.is_hydrogen():
                            hydrogen_count += 1

                    ic = _res_icode(res)
                    res_list.append(
                        {
                            "seq": res.seqid.num,
                            "icode": ic,
                            "resn": res.name.strip(),
                            "code": "O" if is_wat else _one_letter_code(res.name),
                            "het": is_het,
                            "water": is_wat,
                            "ss": ss_map.get((ch.name, res.seqid.num, ic), "C"),
                        }
                    )
                chains_summary.append({"name": ch.name, "residues": res_list})

        multi_char = bool(model and any(len(c.name.strip()) != 1 for c in model))
        if model is not None and not multi_char and total_atoms <= 99999:
            data = st.make_pdb_string()
            fmt = "pdb"
        else:
            data = prepare_mmcif(st, sess.name).as_string()
            fmt = "cif"

        return {
            "session_id": sess.session_id,
            "name": sess.name,
            "editable": True,
            "edited": sess.edited,
            "source_path": sess.source_path,
            "data": data,
            "format": fmt,
            "chains": chains_summary,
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
        }


SESSIONS = EditorSessionStore()
