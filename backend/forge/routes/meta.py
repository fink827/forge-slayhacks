"""Health, template catalogue and materials."""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter

from .. import ai, db
from ..materials import MATERIALS
from ..spec import default_spec
from ..templates import TEMPLATES
from ..worker import POOL, CadBusy, TIMEOUT_S as CAD_TIMEOUT_S

log = logging.getLogger("forge.api")
router = APIRouter()


def _fea_available() -> bool:
    from .. import fea
    return fea.available()


def _generative_available() -> bool:
    from ..topopt import pipeline
    return pipeline.available()


@router.get("/api/health")
async def health():
    import importlib.metadata as md

    import cadquery
    ocp_version = md.version("cadquery-ocp")

    cfg = ai.llm_config()
    try:
        await POOL.run("warm", timeout=20, wait=0)  # only if a worker is free right now
        cad = "ok"
    except CadBusy:
        # Every worker is running someone's job, so they are alive. A probe queued behind them
        # would run out of its 20 s and stop a worker with a job in it. Unless nothing has finished
        # for longer than any job may take: then the pool is broken.
        cad = "error: no CAD job has finished for too long" if POOL.stuck() else "ok"
    except Exception as e:  # pragma: no cover
        cad = f"error: {e}"
    # can designs be saved? (a read-only database serves every page and fails every save)
    store = await asyncio.to_thread(db.write_check)
    try:
        room = await asyncio.to_thread(db.usage)
    except (db.sqlite3.Error, OSError):  # `db` above says what is wrong
        room = {"bytes": None, "max_bytes": None, "full": False}
    return {"status": "ok" if cad == "ok" and store == "ok" and not room["full"] else "degraded", "cad": cad, "db": store,
            "storage": room,
            "kernel": f"OpenCascade via OCP {ocp_version}", "cadquery": cadquery.__version__,
            "llm": {"configured": cfg["configured"], "byok": cfg["byok"], "model": cfg["model"],
                    "mode": "llm" if cfg["configured"] else "byok" if cfg["byok"] else "rules",
                    # which providers this host accepts a visitor's key for (ids and labels only;
                    # a server owner's own endpoint is never revealed), and the server's own model
                    "providers": cfg["providers"] if cfg["byok"] else [],
                    "server_provider": cfg["server_provider"], "server_model": cfg["server_model"]},
            "templates": len(TEMPLATES), "fea": _fea_available(), "generative": _generative_available(),
            "host": _host()}


def _host() -> dict:
    """How long the heavy requests take on this server, for the app's hints: the defaults are the
    development Mac's; a slower host states its own, measured with backend/scripts/host_timing.py
    (docs/DEPLOY_VM.md step 7)."""
    import os

    from .generative import RESOLUTIONS

    times = {}
    for item in os.environ.get("FORGE_GENERATIVE_TIMES", "").split(","):
        k, _, v = item.partition("=")
        if k.strip() in ("draft", "fast", "high") and v.strip():
            times[k.strip()] = v.strip()
    out = {"cad_timeout_s": CAD_TIMEOUT_S, "generative_resolutions": list(RESOLUTIONS), "generative_times": times,
           "times_measured_on": os.environ.get("FORGE_TIMES_MEASURED_ON", "").strip() or None}
    minutes = os.environ.get("FORGE_DEMO_MINUTES", "").strip()
    out["demo_minutes"] = int(minutes) if minutes.isdigit() else None
    return out


@router.get("/api/templates")
def templates():
    return [t.to_json() | {"default_spec": default_spec(t.id)} for t in TEMPLATES.values()]


@router.get("/api/materials")
def materials():
    return [{"id": k, **v} for k, v in MATERIALS.items()]
