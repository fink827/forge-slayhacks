"""Machines FORGE's own model designed, built ahead and shipped with FORGE, so that opening one costs no build.

scripts/made_machines.py writes them from the model's recorded answers: each file here is what POST /api/systems/build, /asked
and /motion answer for that machine, with the request and the model's own text, as one gzipped JSON. Nothing in them was edited.

An answer must not outlive the code that made it. `code()` is a digest of that code, kept with the files. Where it differs from
the code that runs, the website builds each of them again behind every visitor's work (`catch_up`), and from then on the
new answer is given, whatever it says. tests/test_systems_made.py builds one again and compares it with its file."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent / "made_files"
FORGE = Path(__file__).parents[1]
# what only talks to the network, to a model or to the disk can't change a build
OUTSIDE = ("routes/", "bench/", "ownmodel/", "api.py", "ai.py", "db.py", "worker.py", "chat_gate.py", "llm_compat.py", "outbound.py", "design_agent.py",
           "static_site.py", "healthcheck.py", "everyday", "sketch", "systems/made.py", "systems/own", "systems/kind", "systems/store.py", "systems/build_cache.py",
           "systems/architect.py", "systems/table.py", "systems/picture3d.py", "systems/guide.py", "systems/sheets.py", "systems/package.py",
             "systems/solids.py", "systems/warn_fix.py", "systems/recolour.py", "systems/plain_edit.py", "systems/share_card.py", "systems/drive.py", "systems/explain.py")
log = logging.getLogger("forge.api")
_again: dict[str, bytes] = {}      # built again by the code that runs


@lru_cache(maxsize=1)
def code() -> str:
    h = hashlib.sha256()
    for p in sorted(FORGE.rglob("*.py")):
        name = p.relative_to(FORGE).as_posix()
        if not name.startswith(OUTSIDE):
            h.update(name.encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:16]


@lru_cache(maxsize=1)
def index() -> dict[str, Any]:
    """{"code": the digest they were built with, "ids": [...]}; empty when none are shipped."""
    f = HERE / "index.json"
    return json.loads(f.read_text()) if f.exists() else {"code": None, "ids": []}


def packed(mid: str) -> bytes | None:
    """One machine's file, still gzipped. Only a name of the index is ever looked for on the disk."""
    if mid not in index()["ids"]:
        return None
    return _again.get(mid) or (HERE / f"{mid}.json.gz").read_bytes()


def stale() -> list[str]:
    """The machines whose files another version of the code made."""
    return [] if index()["code"] == code() else [m for m in index()["ids"] if m not in _again]


def pack(machine: dict) -> bytes:
    return gzip.compress(json.dumps(machine, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0)


def machine(spec: Any, request: str) -> dict:
    """The worker's job: what the page asks for when it opens a machine, all from one build."""
    from . import motion, view

    build = view.build_view(spec, None, request)
    return {"asked": build.pop("asked", None), "build": build, "motion": motion.motion_view(spec)}


async def catch_up() -> None:
    """Build the stale ones again, one at a time, as build_cache.warm builds the examples: in a worker of their own at the lowest
    priority, which ends afterwards. Nothing to do when the files are of this code."""
    from ..worker import FEA_TIMEOUT_S, CadPool

    todo = stale()
    if not todo:
        return
    log.info("The machines of /made were built by another version: %d to build again", len(todo))
    pool = CadPool(1, queued=False)

    def again(mid: str) -> None:
        old = json.loads(gzip.decompress(packed(mid) or b""))
        pool.run_sync("low_priority")        # each time: a worker that was replaced starts at normal priority
        _again[mid] = pack(old | pool.run_sync("system_made", old["spec"], old["request"], timeout=FEA_TIMEOUT_S))

    try:
        for mid in todo:
            try:
                await asyncio.to_thread(again, mid)
            except Exception as e:  # noqa: BLE001  the kept answer stays
                log.warning("Not built again: %s of /made (%s)", mid, e)
    finally:
        await asyncio.to_thread(pool.shutdown)
