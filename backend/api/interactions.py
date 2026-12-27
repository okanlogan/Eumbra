"""Read-only analysis endpoints. Validate selection errors as HTTP 400 locally."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from ..core.editor import EditorError, SESSIONS, SessionNotFoundError
from ..core.interactions import (
    AtomScene,
    compute_mass_properties,
    detect_clashes,
    detect_interactions,
    summarize_interactions,
)
from ..core.saltbridges import options_needed


class _AnalysisRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validated(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # Do not echo non-finite values into a JSON error response.
                error = exc.errors()[0]
                field = ".".join(map(str, error["loc"]))
                raise HTTPException(400, f"{field}: {error['msg']}") from exc
            except SessionNotFoundError as exc:
                raise HTTPException(404, str(exc)) from exc
            except (ValueError, EditorError) as exc:
                raise HTTPException(400, str(exc)) from exc

        return validated


router = APIRouter(route_class=_AnalysisRoute)


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class AtomRef(_Request):
    sid: str | None = Field(default=None, min_length=1)
    chain: str
    seq: int
    icode: str | None = None
    name: str = Field(min_length=1)
    altloc: str | None = None
    xyz: list[float] | None = Field(default=None, min_length=3, max_length=3)


class GeometryRequest(_Request):
    atoms: list[AtomRef]


class Selection(_Request):
    sid: str | None = Field(default=None, min_length=1)
    atoms: list[AtomRef] | None = Field(default=None, min_length=1)


class ContactRequest(_Request):
    sel1: Selection | None = None
    sel2: Selection | None = None
    inter_chain: bool = False


class HBondRequest(ContactRequest):
    cutoff: Annotated[float, Field(gt=0)] = 3.5
    angle: Annotated[float, Field(ge=0, le=180)] = 120.0
    h_distance: Annotated[float, Field(gt=0)] = 2.5
    acceptor_angle: Annotated[float, Field(ge=0, le=180)] = 90.0
    exclude_14: bool = True
    include_unverified: bool = False


class ClashRequest(ContactRequest):
    overlap: Annotated[float, Field(ge=0)] = 0.4
    exclude_14: bool = True
    method: Literal["heavy", "all_atom"] = "heavy"
    hydrogens: Literal["rebuild", "keep"] = "rebuild"
    flips: bool = False
    nuclear: bool = False


class SaltBridgeRequest(ContactRequest):
    cutoff: Annotated[float, Field(gt=0)] = 4.0
    include_his: bool = False
    include_unverified: bool = False


class InertiaRequest(_Request):
    sel: Selection | None = None
    include_solvent: bool = False
    include_hetero: bool = False


def _scene(sids: list[str]) -> AtomScene:
    return AtomScene({sid: SESSIONS.get_editable_clone(sid)[1] for sid in dict.fromkeys(sids)})


def _geometry(sid: str, req: GeometryRequest, count: int):
    if len(req.atoms) != count:
        raise ValueError(f"Expected exactly {count} single-atom selections.")
    scene = _scene([ref.sid or sid for ref in req.atoms])
    return scene.measure(sid, [ref.model_dump(exclude_none=True) for ref in req.atoms])


def _contacts(sid: str, req: ContactRequest, mode: str):
    options = req.model_dump(exclude_none=True)
    sel1 = options.pop("sel1", {})
    sel2 = options.pop("sel2", None)
    sids = [sel1.get("sid", sid)]
    if sel2 is not None:
        sids.append(sel2.get("sid", sid))
    scene = _scene(sids)
    left = scene.selection(sid, sel1)
    right = left if sel2 is None else scene.selection(sid, sel2)
    if mode == "saltbridges":
        # Pairs with an uncertain charge are counted even when they are not listed.
        shown = {name for name in ("include_his", "include_unverified") if options.pop(name)}
        found = detect_interactions(scene, mode, left, right, include_his=True, include_unverified=True, **options)
        pairs = [p for p in found if options_needed(p) <= shown]
        missing = [options_needed(p) - shown for p in found]
        hidden = {"his_hidden": missing.count({"include_his"}),
                  "unverified_hidden": sum("include_unverified" in m for m in missing)}
        return {"pairs": pairs, "summary": {**summarize_interactions(mode, pairs), **hidden}}
    if mode == "clashes":
        pairs, info = detect_clashes(scene, left, right, **options)
        return {"pairs": pairs, "summary": {**summarize_interactions(mode, pairs), **info}}
    # Contacts of residues with unknown chemistry are counted even when they are not listed.
    show = options.pop("include_unverified")
    found = detect_interactions(scene, mode, left, right, include_unverified=True, **options)
    pairs = found if show else [p for p in found if p["method"] != "unverified"]
    return {"pairs": pairs, "summary": {**summarize_interactions(mode, pairs), "unverified_hidden": len(found) - len(pairs)}}


@router.post("/{sid}/angle")
def angle(sid: str, req: GeometryRequest):
    return _geometry(sid, req, 3)


@router.post("/{sid}/dihedral")
def dihedral(sid: str, req: GeometryRequest):
    return _geometry(sid, req, 4)


@router.post("/{sid}/hbonds")
def hbonds(sid: str, req: HBondRequest):
    return _contacts(sid, req, "hbonds")


@router.post("/{sid}/clashes")
def clashes(sid: str, req: ClashRequest):
    return _contacts(sid, req, "clashes")


@router.post("/{sid}/saltbridges")
def saltbridges(sid: str, req: SaltBridgeRequest):
    return _contacts(sid, req, "saltbridges")


@router.post("/{sid}/inertia")
def inertia(sid: str, req: InertiaRequest):
    sel = req.sel.model_dump(exclude_none=True) if req.sel is not None else {}
    target_sid = sel.get("sid", sid)
    scene = _scene([target_sid])
    mask = scene.selection(sid, sel)
    return compute_mass_properties(
        scene,
        mask,
        include_solvent=req.include_solvent,
        include_hetero=req.include_hetero,
    )
