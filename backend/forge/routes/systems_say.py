"""Changing the machine on screen by saying it: one sentence in, the changed machine and what changed out.
Ordinary code reads a simple sentence (systems/plain_edit.py) and needs no model; FORGE's own small model gets the rest, when it is there."""
from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db
from ..engine import DesignError
from ..systems import build_cache, store
from ..systems.spec import SystemSpec
from ..worker import POOL
from .common import check_spec_size, client_id, ndjson
from .systems import OWN_START_S, _stored

log = logging.getLogger("forge.api")
router = APIRouter()


class SayRequest(BaseModel):
    spec: dict[str, Any]
    text: str = Field(min_length=1, max_length=300)
    # as in POST /api/systems/change: a saved system gets an accepted change as its next version
    system_id: str | None = Field(default=None, max_length=32)
    base_version: int | None = None
    op: str | None = Field(default=None, max_length=64)
    previous: dict[Annotated[str, Field(max_length=64)], Annotated[str, Field(max_length=200)]] | None = Field(default=None, max_length=400)


class IdeasRequest(BaseModel):
    spec: dict[str, Any]


@router.post("/api/systems/say/ideas")
async def ideas(body: IdeasRequest):
    """Two or three changes that fit this machine, made by code from its parts, and whether the model is there for freer ones."""
    from ..systems import own, plain_edit

    check_spec_size(body.spec)
    up = await own.available()
    return {"ideas": await asyncio.to_thread(plain_edit.suggest, body.spec, up), "model": own.label() if up else None}


@router.post("/api/systems/say")
async def say(body: SayRequest, request: Request, owner: str = Depends(client_id)):
    """NDJSON. First `read` (by "code" or "model"), then as POST /api/systems/own: `queued`, `working`, `attempt`, and one `result` or
    `error`. `result.data.kind`: "changed" (with the whole new build, `rows` of what changed and what followed), "refused" (nothing
    changed, `errors` say why), "declined" (the model says it can't be done), "unread" (nobody could read it), "same" (it is so
    already) or "undo" (the page keeps the machines that came before). Closing the connection stops it."""
    from ..api import client_ip, over_limit
    from ..systems import own, own_change, own_edit, plain_edit

    check_spec_size(body.spec)
    try:
        SystemSpec.model_validate(body.spec)
    except (ValueError, RecursionError) as e:
        raise DesignError("This machine could not be read, so nothing was changed.") from e
    text = own.clean(body.text)
    if not text:
        raise HTTPException(422, "Say what to change.")
    if body.system_id:
        _stored(store.check_base, body.system_id, owner, body.base_version)
        db.require_room()

    def answer(kind: str, why: str = "", detail: str = ""):
        async def one():
            yield {"type": "read", "by": "code"}
            yield own_change.said(kind, why, detail)
        return ndjson(one())

    if own_edit.undo_asked(text):
        return answer("undo")
    reading = await asyncio.to_thread(plain_edit.read, body.spec, text)
    if reading.status in ("same", "refused"):
        return answer(reading.status, reading.why, reading.detail)
    place = None
    if reading.status == "unsure":
        if reading.question or not await own.available():      # a question changes nothing, whoever would read it
            return answer("unread", reading.why)
        if why := over_limit("own", request):
            raise HTTPException(429, why)
        try:
            place = own.LINE.join(owner, client_ip(request))
        except own.Refused as e:
            raise HTTPException(e.status, str(e), headers={"Retry-After": "60"}) from None
    begun = False

    async def build(spec: dict, seconds: float):
        if out := await build_cache.repainted(spec):      # only colours are new, or it is back as it was: nothing to build
            return out
        # for the model as in POST /api/systems/own: every visitor's own build that waits for a worker goes first
        out = await (POOL.run("system_build", spec, timeout=own.build_seconds(), wait=seconds) if place else POOL.run("system_build", spec))
        build_cache.hold(out)
        return out

    async def events():
        nonlocal begun
        begun = True
        run = None
        try:
            yield {"type": "read", "by": "model" if place else "code"}
            if place:
                async for ahead in own.LINE.turn(place):
                    yield {"type": "queued", "ahead": ahead}
                run = own_change.by_model(body.spec, text, build, body.previous)
            else:
                run = own_change.by_code(body.spec, reading, build, body.previous)
            async for ev in run:
                if ev["type"] == "result" and ev["data"]["kind"] == "changed" and body.system_id:
                    try:
                        ev["data"]["system"] = _stored(store.add_version, body.system_id, owner, ev["data"]["build"], text, body.base_version, body.op)
                        build_cache.just_saved(ev["data"]["build"])
                    except HTTPException as e:
                        ev = {"type": "error", "message": str(e.detail), "errors": [], "status": e.status_code}
                yield ev
        finally:
            if place:
                own.LINE.leave(place)
            if run is not None:
                await run.aclose()

    if place:
        asyncio.get_running_loop().call_later(OWN_START_S, lambda: begun or own.LINE.leave(place))
    return ndjson(events(), wait_for_reader=False)      # as POST /api/systems/own: the model's one place is given back whoever reads
