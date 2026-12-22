"""The link preview of a shared machine: what a chat or a feed shows when its link is pasted (forge/systems/share_card.py).

Nothing is uploaded and nothing is kept on disk: the picture is drawn from the meshes of the machine's own build and held in
memory, one at a time, so a two-processor server is never drawing two. Public like the share link itself, and it says nothing
that link does not: the machine's name, its parts, its size and what its checks say. A link that was withdrawn gives nothing."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import OrderedDict

from fastapi import APIRouter, Response
from fastapi.responses import RedirectResponse

from ..systems import build_cache, share_card
from .systems import _shared

router = APIRouter()
log = logging.getLogger("forge.api")

KEEP = 48              # pictures with their figures, about 100 kB each
WAIT_S = 9.0           # a chat gives up on a preview after about ten seconds: then a card of words stands in
MAX_DRAWING = 6        # machines being drawn or waiting for their turn; past it a card of words stands in
FALLBACK = "/og/machine.jpg"
_cards: "OrderedDict[str, tuple[bytes, dict]]" = OrderedDict()
_making: dict[str, asyncio.Task] = {}
_one = asyncio.Lock()


def _key(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


async def _make(key: str, spec: dict) -> tuple[bytes, dict]:
    build = await build_cache.built_stored(spec)
    async with _one:
        out = await asyncio.to_thread(share_card.render, build)
    _cards[key] = out
    while len(_cards) > KEEP:
        _cards.popitem(last=False)
    return out


def _done(key: str):
    def done(task: asyncio.Task) -> None:
        _making.pop(key, None)
        if not task.cancelled() and (e := task.exception()) is not None:
            log.info("A shared machine's preview was not drawn: %s", type(e).__name__)
    return done


def start(spec: dict) -> asyncio.Task | None:
    """The drawing of this machine, begun if it is not under way. None: too many are waiting already."""
    key = _key(spec)
    task = _making.get(key)
    if task is None:
        if len(_making) >= MAX_DRAWING:
            return None
        task = _making[key] = asyncio.create_task(_make(key, spec))
        task.add_done_callback(_done(key))
    return task


def _stored(s: dict) -> dict:
    """The figures kept beside a saved machine: the checks are counted, not named."""
    kept = s["summary"] or {}
    count = {k: 0 for k in ("pass", "warn", "fail", "unknown")}
    for status in (kept.get("checks") or {}).values():
        count[status if status in count else "unknown"] += 1
    return {"name": s["name"], "parts": kept.get("parts"), "size_mm": kept.get("size_mm"),
            "checks": count if sum(count.values()) else None, "warnings": [], "failing": []}


@router.get("/api/systems/share/{token}/about")
def about(token: str):
    """The figures for the title and text of the link preview. Read from what is stored: nothing is built for it."""
    s = _shared(token)
    key = _key(s["spec"])
    facts = _cards[key][1] if key in _cards else _stored(s)
    return Response(json.dumps(facts | {"name": s["name"], "v": int(s["updated_at"])}), media_type="application/json",
                    headers={"Cache-Control": "no-store"})


def _words(facts: dict) -> bytes:
    return share_card.jpeg(share_card.card(None, facts, share_card.SHARED_BY))


async def _stand_in(token: str) -> Response:
    """This machine's name and figures with no drawing: a picture of another machine would be a wrong one. Never cached."""
    facts = _stored(_shared(token))
    if not facts["checks"]:
        return RedirectResponse(FALLBACK, status_code=302, headers={"Cache-Control": "no-store"})
    return Response(await asyncio.to_thread(_words, facts), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.api_route("/api/systems/share/{token}/preview", methods=["GET", "HEAD"])
async def preview(token: str):
    """The picture. A machine that cannot be built or drawn in time gets its figures alone, and is drawn for the next one."""
    spec = _shared(token)["spec"]
    key = _key(spec)
    got = _cards.get(key)
    if got is None:
        task = start(spec)
        if task is None:
            return await _stand_in(token)
        try:
            got = await asyncio.wait_for(asyncio.shield(task), WAIT_S)     # past this it goes on for the next one who asks
        except Exception:  # noqa: BLE001
            return await _stand_in(token)
    else:
        _cards.move_to_end(key)
    _shared(token)      # a link ended meanwhile does not send the picture
    return Response(got[0], media_type="image/jpeg", headers={"Cache-Control": "public, max-age=300"})
