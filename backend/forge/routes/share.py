"""Read-only share links: the owner of a project makes a link to its current version; anyone
with the link can view that version, and nothing else."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException

from .. import db
from .common import _project_or_404, client_id
from .export import _export_response
from .requirements import check_version

router = APIRouter()
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _numbered(p: dict, shares: list[dict]) -> list[dict]:
    num = {v["id"]: v["number"] for v in p["versions"]}
    return [{"token": s["token"], "version": num.get(s["version_id"]), "created_at": s["created_at"]} for s in shares]


@router.post("/api/projects/{pid}/share")
def share_project(pid: str, owner: str = Depends(client_id)):
    """Share the project's current version. Later edits are not visible through the link:
    it shows the version that was current when it was made, and the requirements as they were then."""
    p = _project_or_404(pid, owner)
    if not p["head_version_id"]:
        raise HTTPException(400, "There is nothing to share yet: the project has no design.")
    s = db.create_share(pid, p["head_version_id"], p["requirements"])
    return _numbered(p, [s])[0]


@router.get("/api/projects/{pid}/share")
def project_shares(pid: str, owner: str = Depends(client_id)):
    p = _project_or_404(pid, owner)
    return {"shares": _numbered(p, db.list_shares(pid))}


@router.delete("/api/projects/{pid}/share")
def stop_sharing(pid: str, owner: str = Depends(client_id)):
    _project_or_404(pid, owner)
    return {"revoked": db.delete_shares(pid)}


@router.get("/api/share/{token}")
def shared(token: str):
    """Public: the shared version's name, number and spec. No workspace id is needed or checked."""
    s = db.get_share(token) if _TOKEN.match(token) else None
    if not s:
        raise HTTPException(404, "This link is not shared any more, or never existed.")
    return s


@router.get("/api/share/{token}/requirements")
async def shared_requirements(token: str):
    """Public: the requirements the link carries, checked on the shared version (no AI). The load's rows
    are the stored fine-mesh result of exactly this design, or unchecked: a visitor can't start one.
    Results of the owner's other versions are left out."""
    got = db.share_requirements(token) if _TOKEN.match(token) else None
    if not got:
        raise HTTPException(404, "This link carries no requirements.")
    v, req = got
    c = await check_version(v["project_id"], req, v)
    return {**{k: c[k] for k in ("results", "met", "total", "unchecked", "passed", "error", "errors")}, "version": v["number"]}


@router.api_route("/api/share/{token}/{filename}.usdz", methods=["GET", "HEAD"])
async def shared_usdz(token: str, filename: str):
    """Public: the shared version as a USDZ file at true size, verified like every other export.
    A plain address ending in .usdz, served as model/vnd.usdz+zip without Content-Disposition, is
    what Safari on an iPhone or iPad needs to open it in AR Quick Look from an `<a rel="ar">` link.
    `filename` only names the file for whoever opens it; the token decides what is served, and
    nothing but that version's geometry and the design's name is in the file."""
    s = db.get_share(token) if _TOKEN.match(token) else None
    if not s:
        raise HTTPException(404, "This link is not shared any more, or never existed.")
    return await _export_response(s["spec"], "usdz", None, s["name"], s["version"], attachment=False)


@router.api_route("/api/share/{token}/{filename}.{fmt}", methods=["GET", "HEAD"])
async def shared_file(token: str, filename: str, fmt: str):
    """Public: the shared version as a STEP, STL or 3MF download, verified like every other export
    (the same code as the app's Export menu). Plain addresses, so an assistant can hand the user a
    link (the MCP tool `save_design` lists them). `filename` only names the file."""
    fmt = fmt.lower()
    if fmt not in ("step", "stl", "3mf"):
        raise HTTPException(404, "Shared designs download as .step, .stl, .3mf or .usdz.")
    s = db.get_share(token) if _TOKEN.match(token) else None
    if not s:
        raise HTTPException(404, "This link is not shared any more, or never existed.")
    return await _export_response(s["spec"], fmt, None, s["name"], s["version"])
