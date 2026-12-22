"""Projects, versions, notes and saved components (per anonymous browser workspace)."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import ai, db, refusals
from ..spec import default_spec
from ..templates import TEMPLATES
from .common import (MAX_PROJECTS, _build, _head_spec, _project_or_404, _validate_spec, client_id)

log = logging.getLogger("forge.api")
router = APIRouter()


class CreateProject(BaseModel):
    name: str = Field(default="Untitled design", max_length=120)
    template: str | None = None
    preset: bool = False  # the Templates page: start from sizes the part's own checks pass, where its defaults don't
    spec: dict[str, Any] | None = None


class Rename(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class NewVersion(BaseModel):
    spec: dict[str, Any]
    message: str = Field(default="Edited parameters", max_length=500)
    source: str = Field(default="manual", pattern="^(manual|template|restore|import|solver)$")


class Head(BaseModel):
    version_id: str


class SaveComponent(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    spec: dict[str, Any]


@router.get("/api/projects")
def projects(owner: str = Depends(client_id)):
    return db.list_projects(owner)


@router.post("/api/projects")
async def create_project(req: CreateProject, owner: str = Depends(client_id)):
    if db.count_projects(owner) >= MAX_PROJECTS:
        raise HTTPException(429, f"Workspace limit of {MAX_PROJECTS} projects reached — delete some first.")
    db.require_room()
    spec, belt = None, ""
    if req.spec:
        spec = _validate_spec(req.spec)
    elif req.template:
        if req.template not in TEMPLATES:
            raise HTTPException(400, "Unknown template")
        spec = default_spec(req.template)
        if req.preset and req.template in refusals.BELT_PARTS:
            spec = ai.RuleInterpreter().interpret(dict(refusals.catalogue())[req.template], None).spec
            belt = " " + refusals.belt_note(spec)
    b = await _build(spec) if spec else None
    name = req.name if (req.name and req.name != "Untitled design") or not spec else spec["name"]
    p = db.create_project(name, owner)
    if spec:
        v = db.add_version(p["id"], b["spec"], db.summary_from_build(b),
                           f"Started from {TEMPLATES[spec['template']].name} template"
                           if req.template else "Imported specification",
                           "template" if req.template else "import", None)
        db.add_message(p["id"], "system", f"Started from the {TEMPLATES[spec['template']].name} template.{belt}",
                       v["id"])
    return {"project": db.get_project(p["id"]), "build": b}


@router.get("/api/projects/{pid}")
def get_project(pid: str, owner: str = Depends(client_id)):
    return _project_or_404(pid, owner)


@router.patch("/api/projects/{pid}")
def rename(pid: str, req: Rename, owner: str = Depends(client_id)):
    _project_or_404(pid, owner)
    db.rename_project(pid, req.name)
    return db.get_project(pid)


@router.delete("/api/projects/{pid}")
def delete(pid: str, owner: str = Depends(client_id)):
    _project_or_404(pid, owner)
    db.delete_project(pid)
    return {"ok": True}


@router.get("/api/projects/{pid}/build")
async def project_build(pid: str, version_id: str | None = None, owner: str = Depends(client_id)):
    p = _project_or_404(pid, owner)
    vid = version_id or p["head_version_id"]
    if not vid:
        return {"build": None}
    v = db.get_version(vid)
    if not v or v["project_id"] != pid:
        raise HTTPException(404, "Version not found")
    return {"build": await _build(v["spec"]), "version": v}


@router.post("/api/projects/{pid}/versions")
async def new_version(pid: str, req: NewVersion, owner: str = Depends(client_id)):
    p = _project_or_404(pid, owner)
    db.require_room(pid)
    spec = _validate_spec(req.spec)
    b = await _build(spec)
    v = db.add_version(pid, b["spec"], db.summary_from_build(b), req.message, req.source,
                       p["head_version_id"])
    if req.source in ("manual", "solver"):
        db.add_message(pid, "system", req.message, v["id"],
                       {"changes": ai.diff_specs(_head_spec(p), b["spec"]), "engine": req.source})
    return {"project": db.get_project(pid), "version": v, "build": b}


@router.post("/api/projects/{pid}/head")
async def set_head(pid: str, req: Head, owner: str = Depends(client_id)):
    _project_or_404(pid, owner)
    v = db.get_version(req.version_id)
    if not v or v["project_id"] != pid:
        raise HTTPException(404, "Version not found")
    db.set_head(pid, v["id"])
    return {"project": db.get_project(pid), "version": v, "build": await _build(v["spec"])}


@router.post("/api/projects/{pid}/restore/{vid}")
async def restore(pid: str, vid: str, owner: str = Depends(client_id)):
    p = _project_or_404(pid, owner)
    v = db.get_version(vid)
    if not v or v["project_id"] != pid:
        raise HTTPException(404, "Version not found")
    db.require_room(pid)
    b = await _build(v["spec"])
    nv = db.add_version(pid, b["spec"], db.summary_from_build(b), f"Restored v{v['number']}",
                        "restore", p["head_version_id"])
    db.add_message(pid, "system", f"Restored version {v['number']}.", nv["id"])
    return {"project": db.get_project(pid), "version": nv, "build": b}


class Note(BaseModel):
    content: str = Field(max_length=2000)
    kind: str = Field(default="fea", pattern="^(fea|import)$")


@router.post("/api/projects/{pid}/notes")
async def add_note(pid: str, req: Note, owner: str = Depends(client_id)):
    """Assistant-side note computed in the browser (e.g. an FEA verdict) so it survives reloads."""
    _project_or_404(pid, owner)
    db.require_room(pid)
    m = db.add_message(pid, "assistant", req.content, None, {"engine": req.kind, "action": "note"})
    return {"project": db.get_project(pid), "reply": m}


@router.get("/api/components")
def components(owner: str = Depends(client_id)):
    return db.list_components(owner)


@router.post("/api/components")
async def save_component(req: SaveComponent, owner: str = Depends(client_id)):
    if len(db.list_components(owner)) >= MAX_PROJECTS:
        raise HTTPException(429, f"Workspace limit of {MAX_PROJECTS} saved components reached — delete some first.")
    db.require_room()
    spec = _validate_spec(req.spec)
    b = await _build(spec)
    return db.save_component(req.name, spec, db.summary_from_build(b), owner)


@router.delete("/api/components/{cid}")
def delete_component(cid: str, owner: str = Depends(client_id)):
    db.delete_component(cid, owner)
    return {"ok": True}
