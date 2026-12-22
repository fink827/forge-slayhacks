"""The machine on a real table, through a phone's camera: the files of forge/systems/table.py and the link a phone opens.

A machine on a page is a spec and nothing the server has. Its files are made when somebody asks, kept in memory for a while
under a digest of the spec, and served from there (`/api/systems/table/{id}/…`): that stores nothing. For another device to
open it there has to be a link. An example has one of its own; a saved machine has its share link; for anything else
`/api/systems/table/link` keeps a copy under the rules of the machines that assistants save (routes/mcp_systems.py): the
server's room, the number of them, how long a link lasts. The copy holds the machine and nothing about who made it, and
anyone who has the link can open it: the page says so before it asks for one."""
from __future__ import annotations

import json
import re

from fastapi import APIRouter, HTTPException, Request, Response

from .. import db, usdz
from ..engine import DesignError
from ..systems import build_cache, store, table
from .common import check_spec_size
from .mcp_systems import KEEP_DAYS, MAX_RECENT_SYSTEMS, MAX_SYSTEMS
from .systems import SystemRequest, _shared

router = APIRouter()
MIME = {"usdz": usdz.MIME, "glb": table.MIME_GLB, "webp": "image/webp"}
GONE = "These files are no longer kept. Open the machine's page again and they are made anew."


def _who(request: Request) -> str:
    from ..api import client_ip

    return client_ip(request)


def _info(made: dict, base: str) -> dict:
    """What a page says about the files, and where they are. A file that is not what was measured is not offered."""
    for r in made["reports"].values():
        if not r["ok"]:
            raise DesignError("The file for the table was read back and is not the same as the machine, so it is not given out.", [json.dumps(r["differs"])])
    name = re.sub(r"[^A-Za-z0-9]+", "-", made["info"]["name"]).strip("-")[:60] or "Machine"
    return made["info"] | {"days": KEEP_DAYS, "files": {k: f"{base}/{name}.{k}" for k in made["files"]}}


def _file(made: dict | None, kind: str) -> Response:
    if kind not in MIME:
        raise HTTPException(404, "Not found")
    if made is None:
        raise HTTPException(404, GONE)
    _info(made, "")
    # no Content-Disposition: Safari opens a USDZ in AR only when it is not told to save it
    head = {"X-Forge-Verification": json.dumps(made["reports"][kind])} if kind in made["reports"] else {}
    return Response(made["files"][kind], media_type=MIME[kind], headers=head | {"Cache-Control": "private, max-age=600"})


@router.post("/api/systems/table")
async def make(req: SystemRequest, request: Request):
    """The machine as files for a table: what moves in them and how fast, its size, and their addresses. Stores nothing."""
    check_spec_size(req.spec)
    made = await build_cache.table(req.spec, _who(request))
    return _info(made, f"/api/systems/table/{made['id']}")


@router.post("/api/systems/table/link")
async def link(req: SystemRequest, request: Request):
    """A link another device opens the machine with. Only a machine that builds is kept."""
    check_spec_size(req.spec)
    _room()
    made = await build_cache.table(req.spec, _who(request))
    _room()      # and as it is now
    return {"token": store.for_phone(made["spec"], made["summary"]), "days": KEEP_DAYS}


def _room() -> None:
    store.prune(store.PHONE, MAX_SYSTEMS, KEEP_DAYS)
    db.require_room()
    if store.count_prefix(store.PHONE) >= MAX_RECENT_SYSTEMS:
        raise HTTPException(503, "This server's space for machines opened on a phone is full, so no link was made. Save the machine and share it instead.")


def _example(which: str) -> dict:
    from .systems import examples

    spec = next((e["spec"] for e in examples()["examples"] if e["id"] == which), None)
    if spec is None:
        raise HTTPException(404, "There is no example with this name.")
    return spec


async def _of_example(which: str, request: Request) -> dict:
    # as the page has it: the spec that came back with the build, every value written out
    b = await build_cache.built(next(s for k, s in build_cache.requests().items() if k == build_cache.as_sent(_example(which))))
    return await build_cache.table(b["spec"], _who(request))


@router.get("/api/systems/table/example/{which}")
async def example(which: str, request: Request):
    return _info(await _of_example(which, request), f"/api/systems/table/example/{which}")


@router.api_route("/api/systems/table/example/{which}/{name}.{kind}", methods=["GET", "HEAD"])
async def example_file(which: str, name: str, kind: str, request: Request):
    return _file(await _of_example(which, request), kind)


@router.api_route("/api/systems/table/{tid}/{name}.{kind}", methods=["GET", "HEAD"])
async def kept_file(tid: str, name: str, kind: str):
    """A file that was made for the page that asks. `name` only names it for whoever opens it."""
    return _file(build_cache.table_kept(tid), kind)


@router.get("/api/systems/share/{token}/table")
async def shared(token: str, request: Request):
    """Public: the machine behind a share link, for a table."""
    made = await build_cache.table(_shared(token)["spec"], _who(request))
    _shared(token)      # a link ended meanwhile does not send the design
    return _info(made, f"/api/systems/share/{token}")


@router.api_route("/api/systems/share/{token}/{name}.{kind}", methods=["GET", "HEAD"])
async def shared_file(token: str, name: str, kind: str, request: Request):
    made = await build_cache.table(_shared(token)["spec"], _who(request))
    _shared(token)
    return _file(made, kind)
