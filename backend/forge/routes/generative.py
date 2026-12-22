"""Generative design: topology optimisation of a part, streamed live, with mesh downloads.

`POST /api/generative/stream` answers with NDJSON: the phases, one `iter` per optimiser
iteration, a `shape` (small iso-surface mesh of the current design) every few iterations, then
`reconstruct`, `verify` and finally `result` — or `error`. Nothing here is AI: it is a
deterministic optimiser, a mesher and the validated FEA.

The finished mesh stays in this process's memory under a random job id (the last few jobs)
and is also saved beside the database (`generative/<job>.npz`, the last 64), so
`GET /api/generative/{job}/export.stl|3mf|step` still delivers it after a restart; the files are
re-read and checked before they leave, like every other FORGE export. The result is a triangle
mesh, not B-rep: STL and 3MF carry it as it is, and STEP is a faceted solid built from it (planar
faces approximating the generated surface, not smooth NURBS; `forge/topopt/to_step.py`).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import tempfile
import time
import re
import shutil
import threading
import uuid
from collections import OrderedDict
from typing import Any, Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ..engine import DesignError, is_watertight, mesh_signed_volume, read_stl
from ..worker import LONG_WORKERS, POOL, POOL_LONG
from .common import _slug, _validate_spec, client_id, ndjson
from .fea import FeaLoad

log = logging.getLogger("forge.api")
router = APIRouter()

TIMEOUT_S = float(os.environ.get("FORGE_GENERATIVE_TIMEOUT", "600"))
# The resolutions this server runs: a slow host leaves out the ones that can't finish within
# TIMEOUT_S (on the 2-vCPU website, high ran past 600 s; docs/evidence/host-timing.md).
RESOLUTIONS = tuple(r for r in os.environ.get("FORGE_GENERATIVE_RESOLUTIONS", "draft,fast,high").replace(" ", "").split(",")
                    if r in ("draft", "fast", "high")) or ("draft", "fast", "high")
STEP_TIMEOUT_S = float(os.environ.get("FORGE_GENERATIVE_STEP_TIMEOUT", "180"))  # simplify, build, write, re-read
MAX_GLOBAL = LONG_WORKERS  # one run per worker of the generative pool; builds and exports have their own
MAX_JOBS = 16
MAX_ITER = 105  # what every preset runs to (topopt.problem)
MAX_SAVED = 64  # results kept on disk beside the database, so download links survive a restart
MAX_SAVED_BYTES = int(float(os.environ.get("FORGE_GENERATIVE_MAX_MB", "1000")) * 1_000_000)  # with their STEP files
MCP_OWNER = "mcp:"  # owner prefix of runs started through the MCP tools (routes/mcp.py)

_running: dict[str, float] = {}  # workspace → start time of its run
_jobs: "OrderedDict[str, dict]" = OrderedDict()  # job id → finished mesh


class KeepOut(BaseModel):
    type: Literal["box", "cylinder"]
    min: list[float] | None = Field(default=None, min_length=3, max_length=3)
    max: list[float] | None = Field(default=None, min_length=3, max_length=3)
    p0: list[float] | None = Field(default=None, min_length=3, max_length=3)
    p1: list[float] | None = Field(default=None, min_length=3, max_length=3)
    radius: float | None = Field(default=None, gt=0, le=1e4)


class ExtraCase(BaseModel):
    """Another load the same part must also carry, on its own (not at the same time as the
    first): the optimiser minimises the sum of the cases' compliances, and each is verified."""
    force_n: float = Field(ge=-1e7, le=1e7)
    direction: list[float] | str = "normal"
    faces: list[int] | None = Field(default=None, max_length=64)  # default: the first load's faces


class GenerativeRequest(BaseModel):
    spec: dict[str, Any]
    component: str | None = Field(default=None, max_length=120)
    fixtures: list[int] = Field(max_length=64)
    loads: list[FeaLoad] = Field(max_length=8)
    # the mass to aim for: a fraction of the original part's mass, or grams
    target_fraction: float | None = Field(default=None, ge=0.05, le=0.95)  # topopt.problem.MAX_TARGET_PCT; the app's slider too
    target_mass_g: float | None = Field(default=None, gt=0, le=1e7)
    min_member_mm: float = Field(default=2.0, ge=0.8, le=100)
    resolution: Literal["draft", "fast", "high"] = "fast"
    domain: Literal["part", "bbox"] = "part"
    keep_outs: list[KeepOut] = Field(default_factory=list, max_length=16)
    verify_quality: Literal["coarse", "normal", "fine"] | None = None  # default: normal (coarse for a draft)
    # print direction: design it to print along this axis without supports (None = no such rule)
    overhang: Literal["+x", "-x", "+y", "-y", "+z", "-z"] | None = None
    # mirror symmetry about the part's x, y or z mid-plane: only half is optimised
    symmetry: Literal["x", "y", "z"] | None = None
    extra_cases: list[ExtraCase] = Field(default_factory=list, max_length=3)
    # limit stress: aim for this safety factor on the 99th-percentile von Mises stress (None = off)
    target_sf: float | None = Field(default=None, ge=1.0, le=50.0)
    # explicit overrides, mainly for quick previews and tests
    voxels: int | None = Field(default=None, ge=500, le=200_000)
    max_iter: int | None = Field(default=None, ge=5, le=300)


def _workspace(owner: str, request: Request) -> str:
    """Who a run belongs to: the browser's workspace id, or the peer address without one."""
    if owner != "local":
        return owner
    return "ip:" + (request.client.host if request.client else "?")


def claim(key: str, now: float | None = None) -> str | None:
    """Reserve the one generative slot of a workspace. Returns a refusal message, or None."""
    now = time.monotonic() if now is None else now
    for k in [k for k, t in _running.items() if now - t > TIMEOUT_S + 30]:
        _running.pop(k, None)  # a run that never released (its stream was never read)
    if key in _running:
        return "A generative run is already in progress in this workspace — cancel it or wait for it to finish."
    if len(_running) >= MAX_GLOBAL:
        return "The server is busy with another generative run — try again in a minute."
    _running[key] = now
    return None


def release(key: str) -> None:
    _running.pop(key, None)


def _saved_dir() -> str:
    from .. import db
    return os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "generative")


def _save(job: str, rec: dict) -> None:
    """Keep the result on disk too; a failure here only costs the restart-proof copy."""
    try:
        d = _saved_dir()
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, f".{job}.tmp")
        with open(tmp, "wb") as fh:
            np.savez_compressed(fh, P=rec["P"], I=rec["I"],
                                meta=np.array(json.dumps({k: rec[k] for k in ("owner", "name", "volume_mm3", "result")
                                                          if k in rec}, default=float)))
        os.replace(tmp, os.path.join(d, f"{job}.npz"))
        _sweep(d)
    except OSError as e:
        log.warning("generative result %s not saved to disk: %s", job, e)


def _sweep(d: str) -> None:
    """Keep the newest MAX_SAVED results within MAX_SAVED_BYTES (the newest one always). Also goes: a
    STEP file whose mesh is gone, and a .tmp that a failed or killed write left over an hour ago."""
    size, when = {}, {}
    for f in os.listdir(d):
        try:
            st = os.stat(os.path.join(d, f))
        except OSError:
            continue
        size[f], when[f] = st.st_size, st.st_mtime
    keep, total = set(), 0
    for i, f in enumerate(sorted((f for f in size if f.endswith(".npz")), key=lambda f: when[f], reverse=True)):
        group = [f, f[:-4] + ".step", f[:-4] + ".step.json"]
        total += sum(size.get(g, 0) for g in group)
        if i and (i >= MAX_SAVED or total > MAX_SAVED_BYTES):
            break
        keep.update(group)
    for f in size:
        stale = f.endswith(".tmp") and time.time() - when[f] > 3600
        if stale or (f.endswith((".npz", ".step", ".step.json")) and f not in keep):
            try:
                os.remove(os.path.join(d, f))
            except OSError:
                pass


def _step_paths(job: str) -> tuple[str, str]:
    d = _saved_dir()
    return os.path.join(d, f"{job}.step"), os.path.join(d, f"{job}.step.json")


def _cached_step(job: str) -> tuple[bytes, dict] | None:
    """A STEP file already built (and checked) for this result: building one takes seconds to
    a minute of a CAD worker, so the next download of the same result is the same file."""
    if not re.fullmatch(r"[0-9a-f]{32}", job):
        return None
    step, meta = _step_paths(job)
    try:
        with open(meta) as fh:
            rec = json.load(fh)
        with open(step, "rb") as fh:
            data = fh.read()
    except (OSError, ValueError):
        return None
    if hashlib.sha256(data).hexdigest() != rec.get("sha256") or not rec.get("report", {}).get("ok"):
        return None  # torn or altered: build it again
    return data, {**rec["report"], "cached": True}


# Bytes promised to STEP files being written now. The budget check and the write are separate steps
# and exports run in threads, so each write reserves its bytes under the lock first: two exports at
# once can't both fit into the same room (Codex branch review, 2026-12-11).
_step_lock = threading.Lock()
_step_reserved = 0


def _room_for_step(d: str, nbytes: int) -> bool:
    """Whether a STEP file of `nbytes` fits: within MAX_SAVED_BYTES with everything already kept and
    every reservation, and above the disk space saves leave alone (db.MIN_FREE_BYTES). A STEP file that
    doesn't fit is still delivered, only not kept: the next download builds it again (Codex 2026-12-11).
    Called with _step_lock held."""
    from .. import db

    used = 0
    for f in os.listdir(d):
        try:
            used += os.stat(os.path.join(d, f)).st_size
        except OSError:
            continue
    pending = _step_reserved + nbytes
    return used + pending <= MAX_SAVED_BYTES and shutil.disk_usage(d).free - pending >= db.MIN_FREE_BYTES


def _keep_step(job: str, data: bytes, rep: dict) -> None:
    global _step_reserved
    step, meta = _step_paths(job)
    record = json.dumps({"sha256": hashlib.sha256(data).hexdigest(), "report": rep}, default=float).encode()
    need = len(data) + len(record)
    try:
        os.makedirs(os.path.dirname(step), exist_ok=True)
        with _step_lock:
            if not _room_for_step(os.path.dirname(step), need):
                log.info("generative STEP %s not kept on disk: no room in the generative budget", job)
                return
            _step_reserved += need
    except OSError as e:
        log.warning("generative STEP %s not kept on disk: %s", job, e)
        return
    try:
        for path, payload in ((step, data), (meta, record)):
            tmp = path + ".tmp"
            try:
                with open(tmp, "wb") as fh:
                    fh.write(payload)
                os.replace(tmp, path)
            except OSError:
                if os.path.exists(tmp):
                    os.remove(tmp)
                raise
    except OSError as e:
        log.warning("generative STEP %s not kept on disk: %s", job, e)
    finally:
        with _step_lock:   # written (now counted on disk) or failed: the reservation ends either way
            _step_reserved -= need


def _load(job: str) -> dict | None:
    if not re.fullmatch(r"[0-9a-f]{32}", job):  # only our own ids ever reach the file system
        return None
    path = os.path.join(_saved_dir(), f"{job}.npz")
    if not os.path.isfile(path):
        return None
    with np.load(path) as d:
        return {"P": d["P"], "I": d["I"], **json.loads(str(d["meta"]))}


def _store(data: dict, key: str, name: str, job: str | None = None) -> dict:
    """Keep a finished result under `job` (default: a new random id). The MCP tools pass the id
    they handed out when the run started."""
    job = job or uuid.uuid4().hex
    m = data["mesh"]
    _jobs[job] = {"P": np.frombuffer(base64.b64decode(m["positions"]), np.float32).reshape(-1, 3).astype(np.float64),
                  "I": np.frombuffer(base64.b64decode(m["indices"]), np.uint32).reshape(-1, 3).astype(np.int64),
                  "owner": key, "name": name, "volume_mm3": data["checks"]["volume_mm3"],
                  # the report without its mesh (that is P and I), so a reloaded page can show the result again
                  "result": {k: v for k, v in data.items() if k != "mesh"}}
    _save(job, _jobs[job])
    while len(_jobs) > MAX_JOBS:
        _jobs.popitem(last=False)
    return {"job": job, **data}


def _setup(req: GenerativeRequest) -> tuple[dict, dict]:
    if not req.fixtures:
        raise DesignError("Pick at least one fixed face — without supports the part would just fly away.")
    for ld in req.loads:
        if (ld.direction != "normal") if isinstance(ld.direction, str) else len(ld.direction) != 3:
            raise HTTPException(422, "Load direction must be 'normal' or a 3-vector.")
    live = [ld for ld in req.loads if ld.faces and ld.force_n != 0]
    if not live:
        raise DesignError("Add a load: pick the faces it acts on and a force in newtons.")
    if {f for ld in live for f in ld.faces} & set(req.fixtures):
        raise DesignError("A face can't be both fixed and loaded.")
    if req.target_fraction is not None and req.target_mass_g is not None:
        raise HTTPException(422, "Give the mass target as a fraction or in grams, not both.")
    for ko in req.keep_outs:
        if (ko.type == "box" and (ko.min is None or ko.max is None)) or \
                (ko.type == "cylinder" and (ko.p0 is None or ko.p1 is None or ko.radius is None)):
            raise HTTPException(422, "A keep-out box needs min and max; a cylinder needs p0, p1 and radius.")
    setup = {"component": req.component, "fixtures": req.fixtures, "loads": [ld.model_dump() for ld in live]}
    if req.extra_cases:
        main_faces = sorted({f for ld in live for f in ld.faces})
        cases = [{"loads": setup["loads"], "weight": 1.0}]
        for ec in req.extra_cases:
            if (ec.direction != "normal") if isinstance(ec.direction, str) else len(ec.direction) != 3:
                raise HTTPException(422, "Load direction must be 'normal' or a 3-vector.")
            faces = ec.faces or main_faces
            if ec.force_n == 0 or not faces:
                raise DesignError("Every extra load case needs a force.")
            if set(faces) & set(req.fixtures):
                raise DesignError("A face can't be both fixed and loaded.")
            cases.append({"loads": [{"faces": faces, "force_n": ec.force_n, "direction": ec.direction}], "weight": 1.0})
        setup["load_cases"] = cases
    target = {"mass_g": req.target_mass_g} if req.target_mass_g is not None else \
        {"mass_fraction": req.target_fraction if req.target_fraction is not None else 0.5}
    options = {"target": target, "min_member_mm": req.min_member_mm, "resolution": req.resolution,
               "domain": req.domain, "keep_outs": [ko.model_dump(exclude_none=True) for ko in req.keep_outs],
               "verify_quality": req.verify_quality}
    if req.overhang:
        options["overhang"] = req.overhang
    if req.symmetry:
        options["symmetry"] = req.symmetry
    if req.target_sf is not None:
        options["target_sf"] = req.target_sf
    if req.voxels:
        options["voxels"] = req.voxels
    if req.max_iter:
        options["max_iter"] = req.max_iter
    return setup, options


@router.post("/api/generative/stream")
async def generative_stream(req: GenerativeRequest, request: Request, owner: str = Depends(client_id)):
    spec = _validate_spec(req.spec)
    if req.resolution not in RESOLUTIONS:
        raise DesignError(f"The {req.resolution} resolution isn't offered on this server: it takes longer than its "
                          f"{TIMEOUT_S / 60:.0f}-minute limit here. Use {' or '.join(r.capitalize() for r in RESOLUTIONS)}, "
                          "or the desktop app, which runs every resolution on your own computer.")
    if "high" not in RESOLUTIONS:  # a host that leaves presets out has no time for the same work asked for by number
        from ..topopt.problem import BUDGETS

        most = max(BUDGETS[r] for r in RESOLUTIONS)
        if (req.voxels or 0) > most or (req.max_iter or 0) > MAX_ITER:
            raise DesignError(f"On this server a run has at most {most:,} voxels and {MAX_ITER} iterations.")
    setup, options = _setup(req)
    key = _workspace(owner, request)
    refused = claim(key)
    if refused:
        return JSONResponse(status_code=429, content={"error": refused, "errors": []})
    name = spec.get("name", "part")

    async def events():
        try:
            async for ev in POOL_LONG.stream("generative", spec, setup, options, timeout=TIMEOUT_S, cancellable=True):
                if ev.get("type") == "result":
                    ev = {"type": "result", "data": _store(ev["data"], key, name)}
                yield ev
        finally:
            release(key)

    return ndjson(events())


def _export(job: dict, fmt: str) -> tuple[bytes, dict]:
    """The mesh as STL or 3MF bytes, or a faceted STEP solid made from it, re-read and checked
    before delivery."""
    from ..topopt.reconstruct import read_threemf, stl_bytes, threemf_bytes

    P, I = job["P"], job["I"]
    if fmt == "step":  # seconds of geometry work: in a CAD worker process, like every other export
        return POOL.run_sync("generative_step", P, I, job["name"], float(job["volume_mm3"]), timeout=STEP_TIMEOUT_S)
    title = f"FORGE generative mesh (not B-rep): {job['name']}"
    if fmt == "stl":
        data = stl_bytes(P, I, title)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "g.stl")
            with open(path, "wb") as fh:
                fh.write(data)
            V, T = read_stl(path)
    else:
        data = threemf_bytes(P, I, title)
        V, T = read_threemf(data)
    vol = mesh_signed_volume(V, T) if len(T) else 0.0
    exp = float(job["volume_mm3"])
    rep = {"format": fmt, "kind": "triangle mesh (not B-rep)", "bytes": len(data), "triangles": int(len(T)),
           "watertight": is_watertight(T) if len(T) else False, "mesh_volume_mm3": vol,
           "expected_volume_mm3": exp, "volume_error_pct": abs(vol - exp) / exp * 100 if exp else None}
    rep["ok"] = bool(rep["watertight"] and len(T) == len(I) and exp and rep["volume_error_pct"] < 0.1)
    return data, rep


def refusal(fmt: str, rep: dict) -> str:
    """Why an export is not delivered, in words the user can act on (the report goes along as
    the error's detail). A STEP file is refused when the faceted solid, simplified as far as
    `to_step.MAX_ATTEMPTS` allows, still cuts through itself or strays too far from the mesh:
    seen on results with paper-thin walls."""
    failed = rep.get("failed") or []
    if fmt != "step" or not failed:
        return "Export failed verification — refusing to deliver an invalid file."
    facets = f"{int(rep.get('triangles') or 0):,} facets"
    why = []
    if "self_intersections" in failed:
        n = int(rep.get("self_intersections") or 0)
        why.append(f"simplified to {facets}, its surface still cut through itself in {n} place{'s' if n != 1 else ''}")
    if "deviation" in failed:
        far = max(float(rep.get("deviation_max_mm") or 0), float(rep.get("deviation_back_max_mm") or 0))
        why.append(f"simplified to {facets}, it was up to {far:.2f} mm from the generated mesh "
                   f"(the limit is {float(rep.get('deviation_limit_mm') or 0):.2f} mm)")
    other = [f for f in failed if f not in ("self_intersections", "deviation")]
    if other:
        why.append("the solid built from it failed its checks (" + ", ".join(x.replace("_", " ") for x in other) + ")")
    thin = ("" if other and len(other) == len(failed) else " This happens on shapes with very thin walls: a finer "
            "resolution or a larger minimum member size usually gives one that converts.")
    return ("No STEP file for this result: " + "; ".join(why) + ". FORGE doesn't deliver a file that fails its checks. "
            "The STL and 3MF downloads are the full mesh and are not affected." + thin)


def _readable(job: dict | None, owner: str, request: Request) -> bool:
    """Who may read a result: its own workspace. A result started through the MCP tools
    (`forge/routes/mcp.py`, owner 'mcp:…') has no browser workspace: like a share link, its random
    128-bit id is what lets the assistant's user download it."""
    return job is not None and (job["owner"] == _workspace(owner, request) or str(job["owner"]).startswith(MCP_OWNER))


@router.get("/api/generative/{job_id}")
async def generative_result(job_id: str, request: Request, owner: str = Depends(client_id)):
    """A finished result again, as the stream delivered it (judge-pass log #58: a page reload
    lost it from the panel). Read from memory or from its copy on disk; only for its own
    workspace."""
    from ..topopt import reconstruct

    mesh_payload = reconstruct.mesh_payload
    job = _jobs.get(job_id) or await asyncio.to_thread(_load, job_id)
    if not _readable(job, owner, request) or not job.get("result"):
        raise HTTPException(404, "This generative result is no longer on the server — generate it again.")

    def encoded() -> bytes:  # megabytes of mesh: encoded in a thread, not on the event loop (Codex 2026-12-11)
        return json.dumps({"job": job_id, **job["result"], "mesh": mesh_payload(job["P"], job["I"])},
                          default=float, separators=(",", ":")).encode()

    return Response(await asyncio.to_thread(encoded), media_type="application/json")


@router.get("/api/generative/{job_id}/export.{fmt}")
async def generative_export(job_id: str, fmt: str, request: Request, owner: str = Depends(client_id)):
    fmt = {"stp": "step"}.get(fmt.lower(), fmt.lower())
    if fmt not in ("stl", "3mf", "step"):
        raise HTTPException(400, f"Unsupported export format '{fmt}'")
    job = _jobs.get(job_id) or await asyncio.to_thread(_load, job_id)  # memory, else the copy on disk
    if not _readable(job, owner, request):
        raise HTTPException(404, "This generative result is no longer on the server — generate it again.")
    _jobs[job_id] = job
    _jobs.move_to_end(job_id)
    while len(_jobs) > MAX_JOBS:
        _jobs.popitem(last=False)
    cached = await asyncio.to_thread(_cached_step, job_id) if fmt == "step" else None
    if cached:
        data, rep = cached
    else:
        if fmt == "step":  # through the queue, like every other job in the shared pool
            data, rep = await POOL.run("generative_step", job["P"], job["I"], job["name"],
                                       float(job["volume_mm3"]), timeout=STEP_TIMEOUT_S)
        else:
            data, rep = await asyncio.to_thread(_export, job, fmt)
        if fmt == "step" and rep["ok"]:
            await asyncio.to_thread(_keep_step, job_id, data, rep)
    if not rep["ok"]:
        raise DesignError(refusal(fmt, rep), [json.dumps(rep)])
    return Response(data, media_type={"stl": "model/stl", "3mf": "model/3mf", "step": "model/step"}[fmt], headers={
        "Content-Disposition": f'attachment; filename="{_slug(job["name"])}_generative.{fmt}"',
        "X-Forge-Verification": json.dumps(rep, default=float)})
