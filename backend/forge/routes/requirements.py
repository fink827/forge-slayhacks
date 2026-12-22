"""What a project's part must do, and whether its current version does it.

Nothing here is AI: sentences are read by rules (forge/req_text.py) and every verdict is the
deterministic checker's (forge/requirements.py)."""
from __future__ import annotations

import json
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import db, req_text
from .. import requirements as reqs
from ..engine import DesignError
from ..spec import default_spec, spec_hash
from ..worker import FEA_TIMEOUT_S, POOL, CadBusy
from .common import _head_spec, _project_or_404, client_id, ndjson

router = APIRouter()
MAX_JSON = 8000
MAX_TEXT = 2000


class PutRequirements(BaseModel):
    requirements: dict[str, Any] | None = None  # null or {}: none


class SayRequirements(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class CheckRequest(BaseModel):
    run_load: bool = False


def _valid(requirements: dict, spec: dict | None) -> dict:
    """The requirements as stored, or DesignError with every reason they can't be checked."""
    if len(json.dumps(requirements)) > MAX_JSON:
        raise DesignError("That is more requirements than one project can hold.")
    if spec is None:
        pt = requirements.get("part_type")
        if pt is None and (requirements.get("params") or requirements.get("derived")):
            raise DesignError("The requirements can't be checked as written.",
                              ["params and derived need a part: make a design first, or give part_type."])
        spec = default_spec(pt if isinstance(pt, str) and pt in reqs.TEMPLATES else "custom")
    return reqs.check_static(spec, requirements)[1]


def _state(p: dict) -> dict:
    r = p.get("requirements")
    return {"requirements": r, "text": p.get("requirements_text"), "words": req_text.describe(r) if r else []}


@router.get("/api/projects/{pid}/requirements")
def get_requirements(pid: str, owner: str = Depends(client_id)):
    return _state(_project_or_404(pid, owner))


@router.put("/api/projects/{pid}/requirements")
def put_requirements(pid: str, body: PutRequirements, owner: str = Depends(client_id)):
    p = _project_or_404(pid, owner)
    new = {k: v for k, v in (body.requirements or {}).items() if v is not None}
    db.set_requirements(pid, _valid(new, _head_spec(p)) if new else None, None)
    return _state(db.get_project(pid))


def _say(pid: str, p: dict, text: str) -> req_text.Parsed:
    """Add what a sentence says to the project's requirements."""
    got = req_text.parse(text, p.get("requirements"))
    if got.requirements:
        new = _valid(req_text.merge(p.get("requirements"), got.requirements), _head_spec(p))
        db.set_requirements(pid, new, "\n".join(x for x in (p.get("requirements_text"), text.strip()) if x)[-MAX_TEXT:])
    return got


@router.post("/api/projects/{pid}/requirements/text")
def say_requirements(pid: str, body: SayRequirements, owner: str = Depends(client_id)):
    """Read a sentence by rules and add it. `unread` lists what was not understood as a requirement."""
    got = _say(pid, _project_or_404(pid, owner), body.text)
    return {**_state(db.get_project(pid)), "added": got.requirements, "unread": got.unread, "notes": got.notes}


async def check_project(pid: str, p: dict, run_load: bool = False) -> dict:
    """The current version against the project's requirements, with the requirements themselves."""
    v = next((v for v in p["versions"] if v["id"] == p["head_version_id"]), None)
    return {**_state(p), **await check_version(pid, p.get("requirements"), v, run_load)}


async def check_version(pid: str, req: dict | None, v: dict | None, run_load: bool = False) -> dict:
    """One version against requirements. The rows that need no FEA are always measured now. The load's rows are the stored fine-mesh result of exactly this design and load,
    or unchecked (`passed` null) until `run_load`; a result of another version is only given as
    `earlier`, with its version, never as this one's."""
    out: dict[str, Any] = {"version": None, "results": [], "met": 0, "total": 0, "unchecked": 0,
                           "passed": False, "strength": None, "earlier": None, "error": None, "errors": []}
    if not req or v is None:
        return out
    spec = v["spec"]
    out["version"] = {"id": v["id"], "number": v["number"]}
    try:
        canon, req = reqs.check_static(spec, req)
        ld = req.get("load")
        res = await POOL.run("requirements", canon, req, False, False)
        rows = res["results"]
        if ld:
            h = spec_hash(canon)
            got = db.load_check(pid, ld, h)
            if got is None and run_load:
                got = await POOL.run("requirement_load", canon, ld, timeout=FEA_TIMEOUT_S)
                got = json.loads(json.dumps(got, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
                db.add_load_check(pid, v["id"], h, ld, got)
            if got:
                rows += got["rows"]
                out["strength"] = got["strength"]
            else:
                how = "fine-mesh finite-element analysis: not run on this version yet"
                amount = req_text._amount(ld)
                for k, w in (("min_safety_factor", "≥ {:g}"), ("max_deflection_mm", "≤ {:g} mm")):
                    if ld.get(k) is not None:
                        rows.append({"requirement": f"load.{k}", "wanted": w.format(ld[k]) + f" under {amount}",
                                     "measured": None, "passed": None, "how": how})
                old = db.load_check(pid, ld)
                if old:
                    out["earlier"] = {"version": old["version"], "rows": old["rows"]}
    except CadBusy:
        raise
    except DesignError as e:  # e.g. a parameter the part made since then doesn't have
        out.update(error=str(e), errors=e.errors)
        return out
    out.update(results=rows, total=len(rows), met=sum(r["passed"] is True for r in rows),
               unchecked=sum(r["passed"] is None for r in rows))
    out["passed"] = bool(rows) and out["met"] == out["total"]
    return out


@router.post("/api/projects/{pid}/requirements/check")
async def check(pid: str, body: CheckRequest, owner: str = Depends(client_id)):
    return await check_project(pid, _project_or_404(pid, owner), body.run_load)


# ----------------------------------------------------------------------------- meet them
# A solve runs finite elements for minutes on one CAD worker, so few run at once (one leaves a
# 2-worker server a worker for everybody else) and one project has at most one.
MAX_SOLVES = max(1, int(os.environ.get("FORGE_MAX_SOLVES", "1")))
SOLVE_BUDGET_S = float(os.environ.get("FORGE_SOLVE_BUDGET", "420"))  # no new search starts after this
_solving: set[str] = set()


@router.post("/api/projects/{pid}/requirements/solve")
async def solve(pid: str, owner: str = Depends(client_id)):
    """“Meet the requirements” (forge/solve.py; deterministic, no AI), streamed as NDJSON: `working` and
    `step` events, then `result` or `error`. Nothing is saved as a version: the app offers the result
    to keep. Closing the connection stops it."""
    p = _project_or_404(pid, owner)
    spec, req = _head_spec(p), p.get("requirements")
    if spec is None or not req:
        raise HTTPException(400, "There is no design, or no requirement to meet, yet.")
    canon, req = reqs.check_static(spec, req)
    if pid in _solving:
        raise HTTPException(409, "FORGE is already working on this project's requirements.")
    if len(_solving) >= MAX_SOLVES:
        raise HTTPException(503, "Another design is being solved right now. Each takes a few minutes: try again shortly.")

    async def events():
        if pid in _solving or len(_solving) >= MAX_SOLVES:  # taken between the answer and its first line
            yield {"type": "error", "message": "Another design is being solved right now. Try again shortly.", "errors": []}
            return
        _solving.add(pid)
        try:
            async for ev in POOL.stream("solve", canon, req, SOLVE_BUDGET_S, timeout=2 * SOLVE_BUDGET_S, cancellable=True):
                if ev["type"] == "result" and req.get("load"):
                    v = ev["data"]["verdict"]
                    got = {"rows": [r for r in v["results"] if r["requirement"].startswith("load.")], "strength": v.get("strength")}
                    db.add_load_check(pid, "", spec_hash(ev["data"]["spec"]), req["load"], got)
                yield ev
        finally:
            _solving.discard(pid)

    return ndjson(events())


# ----------------------------------------------------------------------------- in the chat
NAMES = {"max_mass_g": "mass", "min_mass_g": "mass", "max_size_mm": "size", "min_size_mm": "size",
         "load.min_safety_factor": "safety factor", "load.max_deflection_mm": "deflection",
         "no_failed_checks": "failed checks", "no_warnings": "warnings", "checks_pass.orientation": "print orientation"}


def _verdict(c: dict) -> str:
    if c["error"]:
        return "They can't be checked on this part: " + "; ".join(c["errors"] or [c["error"]])
    if c["version"] is None:
        return "They will be checked as soon as there is a design."
    said = [f"Checked on v{c['version']['number']}: {c['met']} of {c['total']} met" +
            (f", {c['unchecked']} not checked yet" if c["unchecked"] else "") + "."]
    for r in c["results"]:
        if r["passed"] is False:
            said.append(f"Not met: {NAMES.get(r['requirement'], r['requirement'])} is {r['measured']}, wanted {r['wanted']}.")
    if c["unchecked"]:
        said.append("The load needs a finite-element run: press Check strength in the Goals tab.")
    return " ".join(said)


async def said_in_chat(pid: str, p: dict, message: str) -> dict | None:
    """Answer a message that states or removes requirements; None when it is something else."""
    have = p.get("requirements")
    gone = req_text.removal(message)
    if gone is None and not req_text.is_requirement(message, have):
        return None
    db.add_message(pid, "user", message)
    unread: list[str] = []
    notes: list[str] = []
    if gone is not None:
        left = {k: v for k, v in (have or {}).items() if gone and k not in gone}
        db.set_requirements(pid, left or None, p.get("requirements_text"))
        head = ("There were no such requirements." if left == (have or {}) else
                "Requirement removed." if left else "Requirements cleared.")
    else:
        try:
            got = _say(pid, p, message)
        except DesignError as e:
            m = db.add_message(pid, "assistant", "I couldn't save that as a requirement: " + "; ".join(e.errors or [str(e)]),
                               None, {"engine": "requirements", "action": "requirements", "errors": e.errors})
            return {"project": db.get_project(pid), "reply": m, "build": None, "version": None}
        unread, notes = got.unread, got.notes
        head = "Requirements saved." if got.requirements else "I couldn't read a requirement in that."
    p = db.get_project(pid)
    c = await check_project(pid, p)
    parts = [head]
    if c["requirements"]:
        parts.append("The part must " + "; ".join(c["words"]) + ".")
        parts += notes
        parts.append(_verdict(c))
    if unread:
        parts.append("Not understood as a requirement: " + "; ".join(f"“{u}”" for u in unread) + ".")
    if gone is None and not c["requirements"]:
        parts.append("Try “it must hold 8 kg with a safety factor of 2 and weigh under 20 g”.")
    m = db.add_message(pid, "assistant", " ".join(parts), None, {"engine": "requirements", "action": "requirements"})
    return {"project": db.get_project(pid), "reply": m, "build": None, "version": None}
