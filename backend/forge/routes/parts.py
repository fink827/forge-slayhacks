"""Stateless CAD: build, validate and drawing views of a spec. New part-library and assembly endpoints here."""
from __future__ import annotations

import base64
import binascii
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import fits
from ..engine import DesignError
from ..worker import POOL
from .common import (BuildRequest, _build, _validate_spec)

log = logging.getLogger("forge.api")
router = APIRouter()


@router.post("/api/build")
async def build(req: BuildRequest):
    return await _build(_validate_spec(req.spec))


@router.post("/api/validate")
def validate(req: BuildRequest):
    try:
        return {"ok": True, "spec": _validate_spec(req.spec)}
    except DesignError as e:
        return {"ok": False, "errors": e.errors}


@router.post("/api/drawing")
async def drawing(req: BuildRequest):
    return await POOL.run("drawing", _validate_spec(req.spec))


class FitRequest(BaseModel):
    """Either a fit written out ("25 H7/g6"), or a size and what the fit is for."""
    fit: str | None = Field(default=None, max_length=60)
    size_mm: float | None = Field(default=None, ge=1, le=180)
    purpose: str | None = Field(default=None, max_length=120)


@router.post("/api/fits")
def iso_fit(req: FitRequest):
    """ISO 286 limits and clearances of a hole-basis fit (tables in forge/fits.py)."""
    try:
        if req.fit:
            return fits.fit(*fits.parse(req.fit))
        if req.size_mm is None:
            raise ValueError("Give a fit like '25 H7/g6', or a size and a purpose.")
        code = fits.recommend(req.purpose or "")
        return {**fits.fit(*fits.parse(f"{req.size_mm:g} {code}")), "recommended_for": req.purpose or ""}
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class StepImport(BaseModel):
    """A STEP file (base64) and how to build the plate that bolts to it."""
    filename: str = Field(default="part.step", max_length=200)
    data_b64: str = Field(max_length=17_000_000)   # 12 MB of file
    pattern: int | None = Field(default=None, ge=0, le=50)
    thickness: float | None = Field(default=None, ge=1, le=50)
    margin: float | None = Field(default=None, ge=0, le=200)
    screw: str | None = Field(default=None, pattern="^(?i:m(2|2\\.5|3|4|5|6|8|10|12))$")
    material: str | None = Field(default=None, max_length=20)


@router.post("/api/import/step")
async def import_step(req: StepImport):
    """Read a STEP part, recognise its holes and bolt patterns, and design an adapter plate
    that fits it (forge/importer.py). The plate comes back as an ordinary spec to build."""
    try:
        data = base64.b64decode(req.data_b64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, "The file isn't valid base64.") from e
    options = {k: v for k, v in (("pattern", req.pattern), ("thickness", req.thickness), ("margin", req.margin),
                                 ("screw", req.screw), ("material", req.material)) if v is not None}
    out = await POOL.run("import_step", data, options, timeout=120)
    out["file"]["name"] = req.filename
    return out
