"""Direct structure fetch routes for RCSB PDB IDs and AlphaFold DB UniProt IDs."""

from __future__ import annotations

import re
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query

from ..core.pae import PAEError, parse_pae_json
from ..core.structure_io import StructureError, load_structure_bytes

router = APIRouter(tags=["fetch"])

_RE_PDB_ID = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
_RE_AF_WRAPPER = re.compile(r"^AF-([A-Za-z0-9]+)-F\d+$", re.IGNORECASE)
_RE_VALID_QUERY = re.compile(r"^[A-Za-z0-9_-]{2,64}$")


def _rcsb_candidates(
    pdb_id: str,
    assembly: Literal["assembly1", "asymmetric"],
    fmt: Literal["cif", "pdb"],
) -> list[tuple[str, str]]:
    """Return ordered list of (filename, url) candidates for RCSB download."""
    if assembly == "assembly1":
        if fmt == "pdb":
            return [
                (f"{pdb_id}.pdb1.gz", f"https://files.rcsb.org/download/{pdb_id}.pdb1.gz"),
                (f"{pdb_id}.pdb1", f"https://files.rcsb.org/download/{pdb_id}.pdb1"),
                (f"{pdb_id}-assembly1.cif.gz", f"https://files.rcsb.org/download/{pdb_id}-assembly1.cif.gz"),
                (f"{pdb_id}.cif.gz", f"https://files.rcsb.org/download/{pdb_id}.cif.gz"),
            ]
        return [
            (f"{pdb_id}-assembly1.cif.gz", f"https://files.rcsb.org/download/{pdb_id}-assembly1.cif.gz"),
            (f"{pdb_id}-assembly1.cif", f"https://files.rcsb.org/download/{pdb_id}-assembly1.cif"),
            (f"{pdb_id}.pdb1.gz", f"https://files.rcsb.org/download/{pdb_id}.pdb1.gz"),
            (f"{pdb_id}.cif.gz", f"https://files.rcsb.org/download/{pdb_id}.cif.gz"),
        ]

    # Asymmetric unit
    if fmt == "pdb":
        return [
            (f"{pdb_id}.pdb.gz", f"https://files.rcsb.org/download/{pdb_id}.pdb.gz"),
            (f"{pdb_id}.pdb", f"https://files.rcsb.org/download/{pdb_id}.pdb"),
            (f"{pdb_id}.cif.gz", f"https://files.rcsb.org/download/{pdb_id}.cif.gz"),
            (f"{pdb_id}.cif", f"https://files.rcsb.org/download/{pdb_id}.cif"),
        ]
    return [
        (f"{pdb_id}.cif.gz", f"https://files.rcsb.org/download/{pdb_id}.cif.gz"),
        (f"{pdb_id}.cif", f"https://files.rcsb.org/download/{pdb_id}.cif"),
        (f"{pdb_id}.pdb.gz", f"https://files.rcsb.org/download/{pdb_id}.pdb.gz"),
        (f"{pdb_id}.pdb", f"https://files.rcsb.org/download/{pdb_id}.pdb"),
    ]


def _translate_httpx_error(service: str, exc: Exception) -> HTTPException:
    if isinstance(exc, httpx.TimeoutException):
        return HTTPException(
            status_code=504,
            detail=f"{service} request timed out. Check your internet connection and try again.",
        )
    return HTTPException(
        status_code=502,
        detail=f"{service} network error: {exc}",
    )


@router.get("/fetch")
def fetch_remote_structure(
    query: str = Query(..., min_length=2, max_length=64),
    source: Literal["auto", "rcsb", "alphafold"] = Query(default="auto"),
    assembly: Literal["assembly1", "asymmetric"] = Query(default="assembly1"),
    fmt: Literal["cif", "pdb"] = Query(default="cif"),
    include_pae: bool = Query(default=True),
):
    cleaned = query.strip()
    if not cleaned or not _RE_VALID_QUERY.match(cleaned):
        raise HTTPException(
            status_code=400,
            detail="Enter a valid 4-character PDB ID (e.g. 8WWE) or UniProt accession (e.g. P00533).",
        )

    use_rcsb = source == "rcsb" or (source == "auto" and bool(_RE_PDB_ID.match(cleaned)))
    if use_rcsb:
        if not _RE_PDB_ID.match(cleaned):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid RCSB PDB ID '{cleaned}': expected 4 alphanumeric characters starting with a digit (e.g. 8WWE).",
            )
        pdb_id = cleaned.upper()
        candidates = _rcsb_candidates(pdb_id, assembly, fmt)
        last_parse_err: str | None = None
        for cand_name, url in candidates:
            try:
                resp = httpx.get(url, follow_redirects=True, timeout=30)
            except httpx.HTTPError as exc:
                raise _translate_httpx_error("RCSB PDB", exc) from exc

            if resp.status_code == 404 or not resp.content:
                continue
            if resp.status_code >= 400:
                raise HTTPException(
                    status_code=502,
                    detail=f"RCSB PDB returned HTTP {resp.status_code} for {pdb_id}.",
                )
            try:
                loaded = load_structure_bytes(resp.content, cand_name)
                return {
                    "source": "RCSB PDB",
                    "id": pdb_id,
                    "filename": cand_name[:-3] if cand_name.lower().endswith(".gz") else cand_name,
                    "format": loaded.detected_format,
                    "assembly": "assembly1"
                    if ("-assembly1" in cand_name.lower() or ".pdb1" in cand_name.lower())
                    else "asymmetric",
                    "data": loaded.raw_clean_text,
                    "url": url,
                    "warnings": loaded.warnings,
                }
            except StructureError as exc:
                last_parse_err = str(exc)
                continue

        if last_parse_err:
            raise HTTPException(
                status_code=502,
                detail=f"Fetched data for PDB ID '{pdb_id}' could not be parsed: {last_parse_err}",
            )
        raise HTTPException(
            status_code=404,
            detail=f"PDB ID '{pdb_id}' ({assembly}) was not found on RCSB PDB.",
        )

    # AlphaFold DB
    m_af = _RE_AF_WRAPPER.match(cleaned)
    uniprot_id = (m_af.group(1) if m_af else cleaned).upper()
    api_url = f"https://alphafold.ebi.ac.uk/api/prediction/{uniprot_id}"
    try:
        meta_resp = httpx.get(api_url, follow_redirects=True, timeout=30)
    except httpx.HTTPError as exc:
        raise _translate_httpx_error("AlphaFold DB", exc) from exc

    if meta_resp.status_code == 404:
        raise HTTPException(
            status_code=404,
            detail=f"No AlphaFold DB entry found for UniProt ID '{uniprot_id}'.",
        )
    if meta_resp.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"AlphaFold DB API returned HTTP {meta_resp.status_code} for '{uniprot_id}'.",
        )

    try:
        entries = meta_resp.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Invalid JSON from AlphaFold DB API: {exc}") from exc

    if not isinstance(entries, list) or not entries:
        raise HTTPException(
            status_code=404,
            detail=f"No AlphaFold DB prediction found for '{uniprot_id}'.",
        )

    entry = entries[0]
    if fmt == "pdb":
        dl_url = entry.get("pdbUrl") or entry.get("cifUrl")
        cand_ext = "pdb" if entry.get("pdbUrl") else "cif"
    else:
        dl_url = entry.get("cifUrl") or entry.get("pdbUrl")
        cand_ext = "cif" if entry.get("cifUrl") else "pdb"

    if not dl_url:
        raise HTTPException(status_code=404, detail="AlphaFold entry has no cifUrl/pdbUrl")

    try:
        struct_resp = httpx.get(dl_url, follow_redirects=True, timeout=45)
        if struct_resp.status_code == 404:
            raise HTTPException(status_code=404, detail=f"AlphaFold structure file missing at {dl_url}")
        struct_resp.raise_for_status()
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise _translate_httpx_error("AlphaFold DB", exc) from exc

    entry_id = str(entry.get("entryId") or uniprot_id)
    cand_filename = f"{entry_id}.{cand_ext}"
    try:
        loaded = load_structure_bytes(struct_resp.content, cand_filename)
    except StructureError as exc:
        raise HTTPException(status_code=502, detail=f"Failed to parse AlphaFold structure: {exc}") from exc

    pae_payload: dict[str, Any] | None = None
    pae_warning: str | None = None
    pae_url = entry.get("paeDocUrl")
    if include_pae and isinstance(pae_url, str) and pae_url.strip():
        try:
            pae_resp = httpx.get(pae_url, follow_redirects=True, timeout=30)
            if pae_resp.status_code == 200 and pae_resp.content:
                res_count = sum(len(ch.get_polymer()) for ch in loaded.gemmi_structure[0]) if len(loaded.gemmi_structure) > 0 else None
                pae_payload = parse_pae_json(pae_resp.content, expected_residues=res_count)
            else:
                pae_warning = f"PAE download returned HTTP {pae_resp.status_code}."
        except (httpx.HTTPError, PAEError, Exception) as exc:
            pae_warning = f"Structure loaded, but PAE could not be loaded: {exc}"

    return {
        "source": "AlphaFold DB",
        "id": entry_id,
        "uniprot": uniprot_id,
        "organism": entry.get("organismScientificName", ""),
        "gene": entry.get("gene", ""),
        "filename": cand_filename,
        "format": loaded.detected_format,
        "data": loaded.raw_clean_text,
        "url": dl_url,
        "warnings": loaded.warnings,
        "pae": pae_payload,
        "pae_warning": pae_warning,
    }
