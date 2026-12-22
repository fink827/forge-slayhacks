"""Sketch to CAD over HTTP: read a picture (AI, the visitor's own key), then build what the user confirmed
(no AI). The two are separate requests; reading never builds anything. Pictures are not stored or logged."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .. import ai, db, llm_compat, picture, sketch, sketch_example
from ..worker import POOL
from .common import MAX_PROJECTS, _build, _user_cred, client_id

router = APIRouter()


class BuildSketch(BaseModel):
    kind: str = Field(max_length=40)
    values: dict[str, float | None] = Field(max_length=40)
    confirmed: list[str] = Field(max_length=40)
    # for the project's history only: how many values the user changed, and what read the picture
    corrected: int = Field(default=0, ge=0, le=40)
    read_by: str = Field(default="", max_length=120)


@router.get("/api/sketch")
def about() -> dict[str, Any]:
    """The part types with their fields, and which AI providers can be sent a picture here."""
    cfg = ai.llm_config()
    ids = ["anthropic", *llm_compat.allowed()] if cfg["byok"] else []
    return {"kinds": [k.public() for k in sketch.KINDS.values()], "providers": [i for i in ids if sketch.vision_ok(i)],
            "server": cfg["configured"] and sketch.vision_ok(cfg["server_provider"])}


@router.get("/api/sketch/example")
def example() -> dict[str, Any]:
    """A recorded model answer for the example picture, as /read would return it. No model runs."""
    return {**sketch.interpret(sketch.Reading.model_validate(sketch_example.READING)), "read_by": sketch_example.READ_BY,
            "recorded": sketch_example.RECORDED}


async def _body(request: Request) -> bytes:
    """The raw body, given up on as soon as it passes the limit (a Content-Length can be left out)."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > picture.MAX_BYTES:
            raise HTTPException(413, f"The picture is larger than {picture.MAX_BYTES // 1_000_000} MB.")
    return bytes(data)


@router.post("/api/sketch/read")
async def read(request: Request, x_anthropic_key: str | None = Header(default=None),
               x_llm_provider: str | None = Header(default=None), x_llm_key: str | None = Header(default=None),
               owner: str = Depends(client_id)):
    """Body: the picture's bytes (JPEG or PNG). Returns a proposal for the form; builds nothing."""
    provider, key = _user_cred(x_anthropic_key, x_llm_provider, x_llm_key)
    cfg = ai.llm_config()
    if not key:  # before the picture is touched: without a key there is nothing to do with it
        if not cfg["configured"]:
            raise HTTPException(400, "Reading a picture needs your own AI key: add one in Settings.")
        provider = cfg["server_provider"]
    if not sketch.vision_ok(provider):
        raise HTTPException(400, f"Pictures are not supported with {ai.provider_label(provider)} here. "
                                 "Google Gemini has a free tier that takes them.")
    data = await _body(request)
    if not picture.looks_like_picture(data):
        raise HTTPException(415, "Send a JPEG or PNG picture.")
    jpeg = await POOL.run("picture", data)
    try:
        reading, by = await asyncio.to_thread(sketch.read_picture, jpeg, provider, key)
    except ai.LLMError as e:
        raise HTTPException(502, str(e)) from e
    return {**sketch.interpret(reading), "read_by": {k: by[k] for k in ("provider", "label", "model")}}


@router.post("/api/sketch/build")
async def build(body: BuildSketch, owner: str = Depends(client_id)):
    spec = sketch.to_spec(body.kind, body.values, body.confirmed)
    if db.count_projects(owner) >= MAX_PROJECTS:
        raise HTTPException(429, f"Workspace limit of {MAX_PROJECTS} projects reached — delete some first.")
    db.require_room()
    b = await _build(spec)
    kind = sketch.KINDS[body.kind]
    n = len(sketch.asked(kind, body.values))
    p = db.create_project(b["spec"]["name"], owner)
    v = db.add_version(p["id"], b["spec"], db.summary_from_build(b), "Built from a sketch", "import", None)
    by = sketch._clean(body.read_by, 120)
    said = (f"{kind.label} built from a sketch" + (f" read by {by}" if by else "") + f". You confirmed all {n} values" +
            (f" and corrected {body.corrected} of them" if body.corrected else "") + f". {kind.plain} The picture was not saved.")
    db.add_message(p["id"], "system", said, v["id"], {"engine": "sketch"})
    return {"project": db.get_project(p["id"]), "build": b}
