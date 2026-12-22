"""“Design it for me”: the visitor's language model designs for the project's requirements
(forge/design_agent.py); FORGE's deterministic checker judges what it saved."""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from .. import db, design_agent, llm_compat
from .. import requirements as reqs
from ..engine import DesignError
from ..worker import CadBusy, CadTimeout
from .common import _head_spec, _project_or_404, _user_cred, client_id, ndjson
from .requirements import check_project

router = APIRouter()
MAX_DESIGNS = max(1, int(os.environ.get("FORGE_MAX_DESIGNS", "2")))
_running: set[str] = set()  # owners with a run in progress


class DesignRequest(BaseModel):
    request: str = Field(default="", max_length=2000)


def _busy(owner: str) -> str | None:
    if owner in _running:
        return "A model is already designing for you. Wait for it, or stop it."
    if len(_running) >= MAX_DESIGNS:
        return "Other designs are being made right now. Try again in a few minutes."
    return None


@router.post("/api/projects/{pid}/design")
async def design(pid: str, body: DesignRequest, x_anthropic_key: str | None = Header(default=None),
                 x_llm_provider: str | None = Header(default=None), x_llm_key: str | None = Header(default=None),
                 owner: str = Depends(client_id)):
    """Streamed as NDJSON: `working` and `step` events, then `result` or `error`. The design the model
    saved becomes a version (source "agent"). Closing the connection stops the run. The key is used
    for this run only."""
    provider, key = _user_cred(x_anthropic_key, x_llm_provider, x_llm_key)
    if not key:
        raise HTTPException(400, "This step uses a language model and needs your own key (Settings). Meet the requirements needs none.")
    p = llm_compat.get(provider)
    if p is None:
        raise HTTPException(400, "Design it for me does not work with a Claude key yet. Use a Gemini, Groq or OpenRouter key, "
                                 "or Meet the requirements, which needs none.")
    project = _project_or_404(pid, owner)
    db.require_room(pid)
    spec, req = _head_spec(project), project.get("requirements")
    if spec is None or not req:
        raise HTTPException(400, "Make a design and say what it must do first.")
    canon, req = reqs.check_static(spec, req)
    said = _busy(owner)
    if said:
        raise HTTPException(409 if owner in _running else 503, said)
    text = design_agent.brief_text(body.request, req, canon)

    async def events():
        busy = _busy(owner)
        if busy:  # taken between the answer and its first line
            yield {"type": "error", "message": busy, "errors": []}
            return
        _running.add(owner)
        run = design_agent.run(p, key, text, req)
        try:
            async for ev in run:
                if ev["type"] != "done":
                    yield ev
                    continue
                b = ev.pop("saved")
                if b is None:
                    why = ev["error"] or (f"The model reached {ev['stopped_by']} before it saved a design."
                                          if ev["stopped_by"] else "The model answered without saving a design.")
                    yield {"type": "error", "message": why, "errors": [], "answer": ev["answer"]}
                    return
                now = db.get_project(pid)
                if now is None:
                    yield {"type": "error", "message": "The project was deleted meanwhile.", "errors": []}
                    return
                v = db.add_version(pid, b["spec"], db.summary_from_build(b), f"Designed by {p.label} · {p.model} for the requirements",
                                   "agent", project["head_version_id"])
                moved = now["head_version_id"] != project["head_version_id"]
                if moved:  # the user went on working: their version stays the current one
                    db.set_head(pid, now["head_version_id"])
                out = {**{k: ev[k] for k in ("answer", "unknown_numbers", "stopped_by", "counts", "tokens", "error")},
                       "provider": p.label, "model": p.model, "version": {"id": v["id"], "number": v["number"]}, "kept_current": moved}
                check, problem = None, None
                if not moved and now.get("requirements") == project.get("requirements"):
                    yield {"type": "working", "text": "FORGE is checking the saved design"}
                    try:
                        check = await check_project(pid, db.get_project(pid), True)
                    except (CadBusy, CadTimeout, DesignError) as e:
                        problem = str(e)
                yield {"type": "result", "data": {**out, "check": check, "check_error": problem,
                                                  "project": db.get_project(pid), "build": None if moved else b}}
        finally:
            await run.aclose()
            _running.discard(owner)

    return ndjson(events())
