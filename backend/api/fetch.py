"""Direct structure fetch routes for RCSB PDB IDs and AlphaFold DB UniProt IDs."""

from __future__ import annotations

import re

import gemmi
import httpx
from fastapi import APIRouter, HTTPException, Query

router = APIRouter(tags=["fetch"])

_RE_PDB_ID = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
_RE_AF_WRAPPER = re.compile(r"^AF-([A-Z0-9]+)-F\d+$", re.IGNORECASE)


@router.get("/fetch")
def fetch_remote_structure(query: str = Query(..., min_length=2, max_length=64)):
    cleaned = query.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Enter a 4-letter PDB ID or UniProt accession")

    if _RE_PDB_ID.match(cleaned):
        pdb_id = cleaned.upper()
        for fmt, ext in (("cif", "cif"), ("pdb", "pdb")):
            url = f"https://files.rcsb.org/download/{pdb_id}.{ext}"
            try:
                resp = httpx.get(url, follow_redirects=True, timeout=30)
                if resp.status_code == 200 and resp.text.strip():
                    return {
                        "source": "RCSB PDB",
                        "id": pdb_id,
                        "filename": f"{pdb_id}.{ext}",
                        "format": fmt,
                        "data": resp.text,
                        "url": url,
                    }
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"RCSB network error: {exc}") from exc
        raise HTTPException(status_code=404, detail=f"PDB ID '{pdb_id}' not found on RCSB PDB")

    m_af = _RE_AF_WRAPPER.match(cleaned)
    uniprot_id = (m_af.group(1) if m_af else cleaned).upper()
    api_url = f"https://alphafold.ebi.ac.uk/api/prediction/{uniprot_id}"
    try:
        meta_resp = httpx.get(api_url, follow_redirects=True, timeout=30)
        if meta_resp.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail=f"No AlphaFold DB entry found for UniProt ID '{uniprot_id}'",
            )
        meta_resp.raise_for_status()
        entries = meta_resp.json()
        if not isinstance(entries, list) or not entries:
            raise HTTPException(
                status_code=404,
                detail=f"No AlphaFold DB prediction found for '{uniprot_id}'",
            )
        entry = entries[0]
        dl_url = entry.get("cifUrl") or entry.get("pdbUrl")
        fmt = "cif" if entry.get("cifUrl") else "pdb"
        if not dl_url:
            raise HTTPException(status_code=404, detail="AlphaFold entry has no cifUrl/pdbUrl")

        struct_resp = httpx.get(dl_url, follow_redirects=True, timeout=45)
        struct_resp.raise_for_status()
        text = struct_resp.text
        # Validate mmCIF/PDB parses cleanly with gemmi
        if fmt == "cif":
            gemmi.cif.read_string(text)
        return {
            "source": "AlphaFold DB",
            "id": entry.get("entryId", uniprot_id),
            "uniprot": uniprot_id,
            "organism": entry.get("organismScientificName", ""),
            "gene": entry.get("gene", ""),
            "filename": f"{entry.get('entryId', uniprot_id)}.{fmt}",
            "format": fmt,
            "data": text,
            "url": dl_url,
        }
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"AlphaFold DB network error: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to parse fetched structure: {exc}") from exc
