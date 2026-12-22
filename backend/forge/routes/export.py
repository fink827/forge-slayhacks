"""Verified file exports (STEP/STL/3MF/USDZ/DXF/PDF/BOM/JSON) and kernel-drawn thumbnails."""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from .. import db
from ..engine import DesignError
from ..report import bom_csv, pdf_report
from ..spec import resolve, spec_hash
from ..worker import POOL
from .common import (BuildRequest, _build, _head_spec, _project_or_404, _slug, _validate_spec, client_id)
from .requirements import check_version

log = logging.getLogger("forge.api")
router = APIRouter()


async def _export_response(spec: dict, fmt: str, component: str | None, project: str = "",
                           version: int | None = None, fea: dict | None = None, attachment: bool = True,
                           requirements: dict | None = None) -> Response:
    """`attachment=False` leaves out Content-Disposition (CAD and mesh formats only): the address then
    opens in place, which is how an AR viewer is handed a USDZ file."""
    fmt = fmt.lower()
    base = _slug(spec.get("name", "part")) + (f"_v{version}" if version else "")
    if component:
        base += "_" + _slug(component)
    if fmt == "json":
        body = json.dumps({"forge_spec": spec}, indent=2).encode()
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{base}.forge.json"'})
    if fmt in ("pdf", "bom"):
        b = await _build(spec)
        if fmt == "bom":
            return Response(bom_csv(b), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{base}_bom.csv"'})
        views = await POOL.run("drawing", spec)
        pdf = await asyncio.to_thread(pdf_report, b, views, project, version, fea, requirements)
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{base}_summary.pdf"'})
    if fmt not in ("stl", "step", "3mf", "dxf", "usdz"):
        raise HTTPException(400, f"Unsupported export format '{fmt}'")
    data, report = await POOL.run("export", spec, fmt, component)
    if not report.get("ok"):
        raise DesignError("Export failed verification — refusing to deliver an invalid file.",
                          [json.dumps(report)])
    media = {"stl": "model/stl", "step": "model/step", "3mf": "model/3mf", "dxf": "image/vnd.dxf",
             "usdz": "model/vnd.usdz+zip"}[fmt]
    ext = {"stl": "stl", "step": "step", "3mf": "3mf", "dxf": "dxf", "usdz": "usdz"}[fmt]
    if fmt == "dxf":
        base += "_flat"
    headers = {"X-Forge-Verification": json.dumps({k: v for k, v in report.items() if k != "entries"}, default=float)}
    if attachment:
        headers["Content-Disposition"] = f'attachment; filename="{base}.{ext}"'
    return Response(data, media_type=media, headers=headers)


@router.post("/api/export/{fmt}")
async def export_spec(fmt: str, req: BuildRequest, component: str | None = None):
    return await _export_response(_validate_spec(req.spec), fmt, component)


@router.get("/api/projects/{pid}/versions/{vid}/export/{fmt}")
async def export_version(pid: str, vid: str, fmt: str, component: str | None = None, owner: str = Depends(client_id)):
    p = _project_or_404(pid, owner)
    v = db.get_version(vid)
    if not v or v["project_id"] != pid:
        raise HTTPException(404, "Version not found")
    req = await check_version(pid, p["requirements"], v) if fmt.lower() == "pdf" and p["requirements"] else None
    return await _export_response(v["spec"], fmt, component, p["name"], v["number"],
                                  fea=db.latest_fea_run(vid), requirements=req)


async def _thumbnail(spec: dict) -> Response:
    """Isometric hidden-line SVG from the kernel, cached by canonical spec hash (versions are
    immutable, so a hash always maps to the same picture)."""
    rd = resolve(spec)
    if not rd.ok:
        raise DesignError("The design specification is invalid.", rd.errors)
    key = spec_hash(rd.canonical())
    svg = db.get_thumbnail(key)
    if svg is None:
        svg = await POOL.run("thumbnail", spec)
        db.put_thumbnail(key, svg)
    return Response(svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "private, max-age=86400", "ETag": f'"{key}"'})


@router.get("/api/projects/{pid}/thumbnail")
async def project_thumbnail(pid: str, version_id: str | None = None, owner: str = Depends(client_id)):
    """Thumbnail of a version (default: head). Pass version_id so the URL changes with the head
    and browser caching stays correct."""
    p = _project_or_404(pid, owner)
    if version_id:
        v = next((v for v in p["versions"] if v["id"] == version_id), None)
        if not v:
            raise HTTPException(404, "Version not found")
        spec = v["spec"]
    else:
        spec = _head_spec(p)
    if not spec:
        raise HTTPException(404, "Project has no geometry yet")
    return await _thumbnail(spec)


@router.post("/api/thumbnail")
async def spec_thumbnail(req: BuildRequest):
    return await _thumbnail(_validate_spec(req.spec))


# ----------------------------------------------------------------------------- saved components
