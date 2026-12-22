"""FORGE Systems: several parts as one design. Stateless, like /api/build: a system spec in, the
built and measured system out. All CAD runs in the worker pool. See forge/systems/."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..engine import DesignError
from ..systems import build_cache, store
from ..worker import FEA_TIMEOUT_S, POOL
from .. import db, llm_compat
from .common import MAX_PROJECTS, _user_cred, check_spec_size, client_id, ndjson

log = logging.getLogger("forge.api")

router = APIRouter()


class SystemRequest(BaseModel):
    spec: dict[str, Any]


class AskedRequest(SystemRequest):
    request: str = Field(min_length=1, max_length=2000)


class FixRequest(SystemRequest):
    request: str | None = Field(default=None, max_length=2000)   # what the machine was asked to be: its sizes are not touched


class WarnFixRequest(FixRequest):
    check: str = Field(max_length=32)   # the id of the check that warns


class Edit(BaseModel):
    """One change: a value of a part (or of the "duty"), another purchased part, or with `mate` (its place in the spec's
    list) how far that mate holds its part off: `param` is then "offset", "dx" or "dy"."""
    part: str = Field(default="", max_length=32)
    mate: int | None = Field(default=None, ge=0, le=400)
    param: str | None = Field(default=None, max_length=48)
    value: float | int | bool | str | None = None
    hardware: str | None = Field(default=None, max_length=48)
    material: str | None = Field(default=None, max_length=24)   # a made part's material, a key of materials.py
    color: str | None = Field(default=None, max_length=24)   # a printed part's filament, a key of systems/paint.py; "default": the material's own


class ChangeRequest(BaseModel):
    spec: dict[str, Any]
    edits: list[Edit] = Field(min_length=1, max_length=20)
    system_id: str | None = Field(default=None, max_length=32)   # a saved system: an accepted change is stored
    base_version: int | None = None   # with system_id: the version this starts from; 409 when it is not the stored one
    op: str | None = Field(default=None, max_length=64)   # an id of the sender's for this write, given back with the version it made
    # the purchased parts of the build the edit starts from (id to designation), for the summary's swapped-parts rows
    previous: dict[Annotated[str, Field(max_length=64)], Annotated[str, Field(max_length=200)]] | None = Field(default=None, max_length=400)


class StrengthRequest(BaseModel):
    spec: dict[str, Any]
    part: str = Field(max_length=32)
    load_factor: float = Field(default=2.0, ge=0.1, le=20)
    target_sf: float = Field(default=2.0, ge=1, le=50)
    quality: str = Field(default="normal", pattern="^(coarse|normal|fine)$")
    up: str | None = Field(default=None, max_length=81)    # part.interface whose z points away from the ground
    field: bool = False                                     # also return the stress field on the part's surface


class PackageStrength(BaseModel):
    """Strength checks to put into the build package: every made part, or the ones named."""
    parts: list[str] | None = Field(default=None, max_length=64)   # part ids; None: every made part
    load_factor: float = Field(default=2.0, ge=0.1, le=20)
    target_sf: float = Field(default=2.0, ge=1, le=50)
    quality: str = Field(default="normal", pattern="^(coarse|normal|fine)$")


class ExportRequest(BaseModel):
    spec: dict[str, Any]
    strength: PackageStrength | bool | None = None   # the package only; off unless given (true: all, defaults)


class SaveRequest(BaseModel):
    spec: dict[str, Any]
    message: str = Field(default="Saved", max_length=200)


class PutRequest(SaveRequest):
    base_version: int | None = None   # the version this replaces; 409 when it is not the stored one
    op: str | None = Field(default=None, max_length=64)   # as in ChangeRequest


def _stored(fn, *args, missing: str = "Machine not found"):
    """A call to the store about one system, with what can be wrong as an answer in plain words."""
    try:
        out = fn(*args)
    except store.Stale as e:
        raise HTTPException(409, str(e))
    except store.Damaged as e:
        raise HTTPException(500, str(e))
    if out is None or out is False:
        raise HTTPException(404, missing)
    return out


@router.get("/api/systems/library")
def library():
    """The purchased hardware a system can use, each item with the document its dimensions come from."""
    from ..systems.library import LIBRARY

    return {"items": [i.to_json() for i in LIBRARY.values()]}


@router.get("/api/systems/examples")
def examples():
    from ..systems import examples as ex

    return {"examples": [{"id": "robot_chassis", "name": "Two-wheel robot base", "spec": ex.robot_chassis()},
                         {"id": "gear_reduction", "name": "Single-stage gear reduction", "spec": ex.gear_reduction()},
                         {"id": "gripper", "name": "Two-finger gripper", "spec": ex.gripper()}]}


@router.get("/api/systems/made/{mid}")
def made_machine(mid: str):
    """A machine of the page /made: the request, the answer FORGE's own model gave to it, and what FORGE built, compared and ran,
    made ahead (systems/made.py)."""
    from ..systems import made

    body = made.packed(mid)
    if body is None:
        raise HTTPException(404, "This machine is no longer among the ones FORGE's own AI made. Open another from that page.")
    return Response(body, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": "public, max-age=300"})


@router.post("/api/systems/build")
async def build(req: SystemRequest):
    return await build_cache.build(req.spec)


@router.post("/api/systems/asked")
async def asked(req: AskedRequest):
    """Every number of a request next to what FORGE measures on the system built from `spec`: "matches", "differs" or
    "not compared" with the reason. Ordinary code, no model; no design is changed or saved."""
    check_spec_size(req.spec)
    from ..systems import kind

    body = json.loads(await build_cache.asked(req.spec, req.request))
    return body | {"kind": await asyncio.to_thread(kind.compare, req.request, req.spec)}       # what kind of thing it is, beside the numbers


@router.post("/api/systems/motion")
async def motion(req: SystemRequest):
    """How the system moves (which solids turn, about which line, how fast against its motor), or why that cannot be worked
    out; and what the moving solids met when they were stepped through it. `row` is that result as a check of the machine, to
    stand with those of the build, which does not wait for it."""
    check_spec_size(req.spec)
    return Response(await build_cache.motion(req.spec), media_type="application/json")


@router.post("/api/systems/guide")
async def guide(req: SystemRequest):
    """How to build the system by hand, a step at a time: each part's way in, its screws, and whether a straight hex key
    reaches them, measured on the solids (forge/systems/guide.py). No check of the build reads it."""
    check_spec_size(req.spec)
    return Response(await build_cache.guide(req.spec), media_type="application/json")


class PointLeg(BaseModel):
    """Drive to a point: whole mm ahead of, and to the left of, where the program began."""
    model_config = ConfigDict(extra="forbid")
    ahead: StrictInt = Field(ge=-1000, le=1000)
    left: StrictInt = Field(ge=-1000, le=1000)


class MoveLeg(BaseModel):
    """Turn on the spot by whole degrees (positive: left), then drive whole mm forward."""
    model_config = ConfigDict(extra="forbid")
    turn: StrictInt = Field(ge=-180, le=180)
    forward: StrictInt = Field(ge=0, le=1000)


class DriveRequest(SystemRequest):
    path: list[PointLeg | MoveLeg] | None = Field(default=None, min_length=1, max_length=12)


@router.post("/api/systems/drive")
async def drive(req: DriveRequest):
    """The Arduino program that runs the system's motors, with its wiring and the numbers it uses, or why there is none
    (forge/systems/drive.py). With `path`, a base on wheels is written to drive it. Ordinary code, no model."""
    check_spec_size(req.spec)
    body = await build_cache.drive(req.spec, None if req.path is None else [leg.model_dump() for leg in req.path])
    if body is None:
        raise HTTPException(422, "This machine does not drive on two wheels' sides, so it can't be given a path.")
    return Response(body, media_type="application/json")


@router.post("/api/systems/explain")
async def explain(req: FixRequest):
    """How the machine works, in 3 to 7 steps in the order its movement travels, and why each size of each part is what it is
    (forge/systems/explain.py). With `request`, the sizes it states are said to be asked for. Ordinary code, no model."""
    check_spec_size(req.spec)
    return Response(await build_cache.explain(req.spec, (req.request or "").strip() or None), media_type="application/json")


@router.post("/api/systems/motion/fix")
async def motion_fix(req: FixRequest):
    """After a collision in motion: at most three changes of one value that clear it, each rebuilt, checked and run in full
    before it is offered, the smallest first; or that none was found, or that only a size the request states would do it. Each
    choice carries the edit for /api/systems/change. Ordinary code, no model; nothing is changed here."""
    check_spec_size(req.spec)
    return Response(await build_cache.motion_fix(req.spec, req.request), media_type="application/json")


@router.post("/api/systems/warnings/fix")
async def warn_fix(req: WarnFixRequest):
    """For one warning of the build: at most three changes, the smallest first, that clear it. Each was made through the same
    transaction as any edit, the machine rebuilt and every check run, and none is offered that makes another check worse or breaks
    a number of the request; or what it found instead (no change, or only a part FORGE does not have). Each choice carries its edits
    for /api/systems/change. Ordinary code, no model; nothing is changed here."""
    check_spec_size(req.spec)
    return Response(await build_cache.warn_fix(req.spec, req.check, req.request), media_type="application/json")


@router.post("/api/systems/change")
async def change(req: ChangeRequest, owner: str = Depends(client_id)):
    """Edits as one transaction: either everything downstream is updated and the system still
    passes its checks, or nothing changes and the reasons come back."""
    edits = [{"mate": e.mate, "param": e.param, "value": e.value} if e.mate is not None
             else {"part": e.part, "hardware": e.hardware} if e.hardware
             else {"part": e.part, "material": e.material} if e.material
             else {"part": e.part, "color": None if e.color == "default" else e.color} if e.color
             else {"part": e.part, "param": e.param, "value": e.value} for e in req.edits]
    if req.system_id:
        _stored(store.check_base, req.system_id, owner, req.base_version)
        check_spec_size(req.spec)
        db.require_room()
    out = await build_cache.recoloured(req.spec, edits, req.previous)
    if out is None:
        out = await POOL.run("system_change", req.spec, edits, req.previous)
        if out["ok"]:
            build_cache.hold(out["build"])
    if req.system_id and out["ok"]:
        what = ", ".join(f"{c['ref']} {c['before']} → {c['after']}" for c in out["changed"] if c["via"] is None)
        out["system"] = _stored(store.add_version, req.system_id, owner, out["build"], what or "Changed", req.base_version, req.op)
        build_cache.just_saved(out["build"])
    return out


@router.post("/api/systems/strength")
async def strength(req: StrengthRequest):
    """A finite-element strength check of one made part under the loads the system puts on it
    (forge/systems/strength.py). On request only: it takes seconds to minutes, so a build never
    runs it. A load that cannot be derived comes back as status "unknown" with the reason."""
    return await POOL.run("system_strength", req.spec, req.part,
                          {"load_factor": req.load_factor, "target_sf": req.target_sf, "quality": req.quality,
                           "up": req.up, "field": req.field}, timeout=FEA_TIMEOUT_S)


@router.post("/api/systems/strength-plan")
async def strength_plan(req: SystemRequest):
    """Before a strength run: for each made part, whether it will be analysed and, if not, the reason. No
    finite-element solve runs, so it answers in seconds."""
    return await POOL.run("system_strength_plan", req.spec, {})


@router.get("/api/systems/saved")
def saved(owner: str = Depends(client_id)):
    return {"systems": store.listing(owner)}


@router.post("/api/systems/saved")
async def save(req: SaveRequest, owner: str = Depends(client_id)):
    """Build the spec (so only a system that builds is stored) and keep it in this browser's workspace."""
    if store.count(owner) >= MAX_PROJECTS:
        raise HTTPException(429, f"Workspace limit of {MAX_PROJECTS} machines reached — delete some first.")
    check_spec_size(req.spec)
    db.require_room()
    build = await build_cache.built(req.spec)
    system = store.create(owner, build, req.message)
    build_cache.just_saved(build)
    return {"system": system, "build": build}


@router.get("/api/systems/saved/{sid}")
async def open_saved(sid: str, version: int | None = None, owner: str = Depends(client_id)):
    """`system.version` is the version of the design in `build`, so it is the right `base_version` for a
    write that starts from it; `current_version` is the newest stored one."""
    s, (number, spec) = _stored(store.get, sid, owner), _stored(store.spec, sid, owner, version)
    build = await build_cache.built_stored(spec)
    return {"system": s | {"version": number, "current_version": max(number, s["version"]), "summary": store.summary(build)},
            "build": build}


@router.put("/api/systems/saved/{sid}")
async def put_saved(sid: str, req: PutRequest, owner: str = Depends(client_id)):
    _stored(store.check_base, sid, owner, req.base_version)
    check_spec_size(req.spec)
    db.require_room()
    build = await POOL.run("system_build", req.spec)
    system = _stored(store.add_version, sid, owner, build, req.message, req.base_version, req.op)
    build_cache.just_saved(build)
    return {"system": system, "build": build}


@router.delete("/api/systems/saved/{sid}")
def delete_saved(sid: str, owner: str = Depends(client_id)):
    if not store.delete(sid, owner):
        raise HTTPException(404, "Machine not found")
    return {"deleted": sid}


_warming: set = set()   # the builds started by a share, held so that they are not dropped half way


async def _warm_shared(spec: dict) -> None:
    from . import systems_card

    try:
        await build_cache.warm_stored(spec)
        systems_card.start(spec)      # and its link preview, so that it is there when the link is pasted
    except Exception as e:  # noqa: BLE001 — a head start; the first visitor's own build reports a real failure
        log.info("Shared system not built ahead: %s", e)


@router.post("/api/systems/saved/{sid}/share")
async def share(sid: str, owner: str = Depends(client_id)):
    token = store.share(sid, owner)
    if token is None:
        raise HTTPException(404, "Machine not found")
    # the link is opened by someone who would wait for this build: start it now, for the system as it is
    try:
        task = asyncio.create_task(_warm_shared(_stored(store.spec, sid, owner, None)[1]))
        _warming.add(task)
        task.add_done_callback(_warming.discard)
    except Exception:  # noqa: BLE001
        pass
    return {"token": token}


@router.delete("/api/systems/saved/{sid}/share")
def unshare(sid: str, owner: str = Depends(client_id)):
    if not store.unshare(sid, owner):
        raise HTTPException(404, "Machine not found")
    return {"shared": False}


def _shared(token: str) -> dict:
    return _stored(store.shared, token, missing="This link does not exist or was withdrawn.")


@router.get("/api/systems/share/{token}")
async def shared(token: str):
    """Public and read-only: the system behind a share link, built now."""
    s = _shared(token)
    build = await build_cache.built_stored(s["spec"])
    _shared(token)   # the build may have taken long: a link ended meanwhile does not send the design
    return {"name": s["name"], "build": build}


@router.get("/api/systems/share/{token}/package.zip")
async def shared_package(token: str):
    """Public and read-only: the build package of the system behind a share link, as a plain address an
    assistant can hand to the user (the MCP tool `save_system` returns it). Without strength checks."""
    s = _shared(token)
    out = await POOL.run("system_export", s["spec"], "package", "zip", None)
    _shared(token)   # as above: not sent once the link has been ended
    return _file(*out)


def _file(data: bytes, report: dict, name: str) -> Response:
    """A file that passed its read-back checks; one that did not is refused, not sent."""
    if not report.get("ok"):
        raise DesignError("Export failed verification — refusing to deliver an invalid file.", [json.dumps(report)])
    media = "model/step" if name.endswith(".step") else "application/zip" if name.endswith(".zip") else "model/stl"
    return Response(data, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Forge-Verification": json.dumps(report, default=float)})


@router.post("/api/systems/export/{what}/{fmt}")
async def export(what: str, fmt: str, req: ExportRequest, part: str | None = None):
    """`strength` (the package only) adds a finite-element check of each made part to VALIDATION.md.
    It is off by default because it takes seconds per analysed part; with it the job is given the
    time of an FEA job plus the package's own strength budget, and waits its turn as a long job."""
    if what not in ("assembly", "part", "package"):
        raise HTTPException(404, "Not found")
    st = None
    if req.strength and what == "package":
        o = PackageStrength() if req.strength is True else req.strength
        st = {"parts": o.parts or "all", "load_factor": o.load_factor, "target_sf": o.target_sf, "quality": o.quality}
    elif req.strength:
        raise HTTPException(422, "Strength checks go into the build package only.")
    if st is None:
        data, report, name = await POOL.run("system_export", req.spec, what, fmt.lower(), part)
    else:
        from ..systems.package import STRENGTH_BUDGET_S

        data, report, name = await POOL.run("system_package", req.spec, st, timeout=FEA_TIMEOUT_S + STRENGTH_BUDGET_S)
    return _file(data, report, name)


# ------------------------------------------------------------------------------- the architect
class ArchitectRequest(BaseModel):
    request: str = Field(min_length=8, max_length=2000)


_designing: set[str] = set()   # owners with a run in progress: from admission until its last model call or build has ended
MAX_ARCHITECTS = 2
START_S = 60.0   # an answer nobody has begun to read by then gives its place back


@router.post("/api/systems/architect")
async def architect(body: ArchitectRequest, x_anthropic_key: str | None = Header(default=None),
                    x_llm_provider: str | None = Header(default=None), x_llm_key: str | None = Header(default=None),
                    owner: str = Depends(client_id)):
    """A language model (the visitor's, through their own key) proposes a system; FORGE builds and
    checks each proposal and sends the failures back. NDJSON: `working` and `attempt` events, then
    `result` or `error`. Closing the connection stops the run; the key is used for this run only."""
    from ..systems import architect as arch

    provider, key = _user_cred(x_anthropic_key, x_llm_provider, x_llm_key)
    p = llm_compat.get(provider)
    if p is None:
        raise HTTPException(400, "This needs a Gemini, Groq or OpenRouter key (Settings on the Parts page). "
                                 "It does not work with a Claude key yet.")
    if not key and not p.key_optional:
        raise HTTPException(400, "This uses a language model and needs your own key (Settings on the Parts page).")
    if owner in _designing:
        raise HTTPException(409, "A model is still working for you. If you stopped that run, its last question to the model has to "
                                 "end first; that can take two minutes. Then try again.")
    if len(_designing) >= MAX_ARCHITECTS:
        raise HTTPException(503, "Other machines are being designed right now. Try again in a few minutes.")

    _designing.add(owner)
    begun = False

    async def events():
        nonlocal begun
        begun = True
        run = arch.run(p, key or "", body.request, lambda spec: POOL.run("system_build", spec), lambda: _designing.discard(owner))
        try:
            async for ev in run:
                if ev["type"] != "done":
                    yield ev
                    continue
                out = {k: ev[k] for k in ("ok", "build", "notes", "attempts", "tokens", "stopped_by")}
                out |= {"provider": p.label, "model": p.model}
                if ev["error"] and not ev["attempts"]:
                    yield {"type": "error", "message": ev["error"], "errors": []}
                else:
                    yield {"type": "result", "data": out | {"error": ev["error"]}}
        finally:
            await run.aclose()

    asyncio.get_running_loop().call_later(START_S, lambda: begun or _designing.discard(owner))
    return ndjson(events(), wait_for_reader=False)      # two places for everybody


# ------------------------------------------------------------------------------- FORGE's own model
class OwnRequest(BaseModel):
    request: str = Field(min_length=3, max_length=500)


OWN_START_S = 15.0   # as START_S: a place in this line keeps others waiting


@router.get("/api/systems/own")
async def own_status():
    """Whether FORGE's own model can be asked now. Off (no FORGE_OWN_MODEL_URL) and down look the same to the page."""
    from ..systems import own

    up = await own.available()
    return {"available": True, "model": own.label(), "min": own.MIN_REQUEST, "max": own.MAX_REQUEST} if up else {"available": False}


@router.post("/api/systems/own")
async def own_design(body: OwnRequest, request: Request, owner: str = Depends(client_id)):
    """FORGE's own small model proposes a system, with no key; FORGE builds and checks each of up to three proposals and
    sends the failures back. NDJSON: `queued` (how many are ahead), `working` and `attempt` events with `text`, `solids` and
    `check` between them (own.run), then `result` or `error`. Closing the connection stops the run or gives up the place in the line."""
    from ..api import client_ip
    from ..systems import kind, own

    if own.address() is None:
        raise HTTPException(404, "Not Found")
    text = own.clean(body.request)
    if len(text) < own.MIN_REQUEST:
        raise HTTPException(422, "Say in a few words what the machine should do.")
    if listed := kind.declined(text):      # on FORGE's list of what it can't make: no model is asked
        async def no():
            yield {"type": "result", "data": {"ok": False, "build": None, "notes": [], "attempts": [], "tokens": 0, "stopped_by": None, "declined": listed["why"],
                                              "listed": listed, "refusal": None, "kind": None, "nearest": False, "mended": [], "provider": own.PROVIDER,
                                              "model": own.label(), "error": None, "own": True, "cached": False, "seconds": 0.0}}
        return ndjson(no())
    if found := own.kept(text):
        async def again():
            yield {"type": "result", "data": found}
        return ndjson(again())
    try:
        place = own.LINE.join(owner, client_ip(request))
    except own.Refused as e:
        raise HTTPException(e.status, str(e), headers={"Retry-After": "60"}) from None
    begun = False

    async def build(spec: dict, seconds: float, say):
        out = await POOL.run("system_build", spec, None, text, timeout=own.build_seconds(), wait=seconds, on_event=say)
        if got := out.pop("asked", None):       # compared on the solids it was built from: `compare` and the page find it
            build_cache.keep_asked([spec, out["spec"]], text, got)
        build_cache.hold(out)
        return out

    async def compare(spec: dict, said: str) -> dict:
        return json.loads(await build_cache.asked(spec, said))

    async def events():
        nonlocal begun
        begun = True
        run = None
        try:
            async for ahead in own.LINE.turn(place):
                yield {"type": "queued", "ahead": ahead}
            if found := own.kept(text):      # someone ahead asked the same
                yield {"type": "result", "data": found}
                return
            run = own.run(text, build, compare)
            async for ev in run:
                yield ev
        finally:
            own.LINE.leave(place)
            if run is not None:
                await run.aclose()

    asyncio.get_running_loop().call_later(OWN_START_S, lambda: begun or own.LINE.leave(place))
    return ndjson(events(), wait_for_reader=False)      # one place for everybody: a listener who stops reading can't keep it
