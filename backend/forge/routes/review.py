"""Design review over HTTP: fix the warnings and failures of a design, verified by a rebuild."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import db, review
from ..worker import POOL, TIMEOUT_S
from .common import _head_spec, _project_or_404, _validate_spec, client_id

log = logging.getLogger("forge.api")
router = APIRouter()


class FixRequest(BaseModel):
    """Nothing: every fix that needs no decision ("fix all"). `check_id` with `option`: that one
    option of that check, as listed in the build's `review`."""
    check_id: str | None = Field(default=None, max_length=60)
    option: int | None = Field(default=None, ge=0, le=20)
    # the option's text as it was shown: the fix is applied only if it still reads the same
    expect: str | None = Field(default=None, max_length=300)


class StatelessFix(FixRequest):
    spec: dict[str, Any]


def _args(req: FixRequest) -> tuple[list[str] | None, int | None]:
    if req.check_id is None:
        return None, None
    return [req.check_id], (req.option or 0)


async def _run(spec: dict, req: FixRequest) -> dict:
    ids, option = _args(req)
    # a build before, one per fix tried, and the searches for measured checks
    return await POOL.run("review_fix", spec, ids, option, None, req.expect if ids else None, timeout=max(TIMEOUT_S, 120))


def _outcome(out: dict) -> dict:
    """The part of a fix run that is stored with the message and shown in the UI."""
    return {k: out[k] for k in ("applied", "steps", "rejected", "table", "counts", "changes")}


@router.post("/api/review/fix")
async def fix(req: StatelessFix):
    """Stateless: fix a spec, return the rebuilt design and the before → after of every check."""
    out = await _run(_validate_spec(req.spec), req)
    return {"build": out["build"], "outcome": _outcome(out), "reply": review.describe(out)}


async def fix_project(pid: str, p: dict, req: FixRequest, said: str | None = None) -> dict:
    """Fix the project's current design. A new version is added only if something was applied;
    either way the assistant's reply says what was tried and what the rebuilt part measured."""
    spec = _head_spec(p)
    if spec is None:
        raise HTTPException(400, "There is no design to review yet.")
    db.require_room(pid)
    if said:
        db.add_message(pid, "user", said)
    out = await _run(spec, req)
    reply = review.describe(out)
    version = None
    if out["applied"]:
        b = out["build"]
        title = "Design review: " + "; ".join(s["text"] for s in out["steps"])
        version = db.add_version(pid, b["spec"], db.summary_from_build(b), title[:500], "fix", p["head_version_id"])
    meta = {"engine": "review", "action": "fix", "changes": out["changes"], "review": _outcome(out)}
    m = db.add_message(pid, "assistant", reply, version["id"] if version else None, meta)
    return {"project": db.get_project(pid), "reply": m, "build": out["build"] if out["applied"] else None,
            "version": version, "outcome": _outcome(out)}


@router.post("/api/projects/{pid}/fix")
async def project_fix(pid: str, req: FixRequest, owner: str = Depends(client_id)):
    return await fix_project(pid, _project_or_404(pid, owner), req)
