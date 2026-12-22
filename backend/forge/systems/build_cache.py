"""The finished answers for the examples the Systems page opens, kept in the API process's memory.

Opening an example builds a system everybody opens: 7 to 20 s on the 2-vCPU server. A build is a pure
function of the request and the code, and one API process serves the site, so each answer is kept as
the exact bytes a fresh build would send. Nothing is written to disk: a deploy or a restart starts
empty, so no answer can outlive the code that made it. Only the requests in `requests()` are ever
kept (about 5 MB in all), and the step-by-step guide of each; an edited, saved or shared system is built each time."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
import time
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from . import drive as driving
from ..worker import FEA_TIMEOUT_S, POOL, TIMEOUT_S, CadBusy, CadPool, CadTimeout

log = logging.getLogger("forge.api")
_bodies: dict[str, bytes] = {}   # by request, as `_key` writes it
KEEP_STORED = 6   # builds of saved systems kept besides the examples: about 1.7 MB each
_stored: "OrderedDict[str, bytes]" = OrderedDict()   # the most recently used; by the stored spec's exact text


def _key(spec: Any) -> str:
    """The request as text. Not compared as Python values: there True == 1 and 1 == 1.0."""
    return json.dumps(spec)


def _number(text: str) -> int | float:
    x = float(text)
    return int(x) if x.is_integer() else x


def as_sent(spec: dict) -> str:
    """The key of a spec after a page has read it and posted it back."""
    return _key(json.loads(json.dumps(spec), parse_float=_number))


@lru_cache(maxsize=1)
def requests() -> dict[str, dict]:
    """What the page sends for each example. It reads the spec from /api/systems/examples and posts it
    back, and JavaScript writes 40.0 as 40."""
    from . import examples

    specs = [json.loads(json.dumps(make()), parse_float=_number)
             for make in (examples.robot_chassis, examples.gear_reduction, examples.gripper)]
    return {_key(s): s for s in specs}


# One build of a spec at a time: whoever asks for a spec that is being built waits for that build instead
# of starting another. By the cache key. `best_effort`: a head start that gives up if the pool has no room;
# anyone waiting for it, when it fails, makes one attempt of their own (shared, under the pool's normal rules).
class _Flight:
    __slots__ = ("task", "best_effort", "waiters")

    def __init__(self, task: asyncio.Task, best_effort: bool) -> None:
        self.task, self.best_effort, self.waiters = task, best_effort, 0


_flights: "dict[str, _Flight]" = {}
# Keys whose head start failed with someone waiting: until a foreground build of the key has finished, no new
# head start is made for it, so the waiters make that one attempt and not a series of speculative ones.
_handed_off: "set[str]" = set()


def _finished(key: str, flight: _Flight):
    def done(task: asyncio.Task) -> None:
        if _flights.get(key) is flight:   # only its own entry: a foreground build may have taken its place already
            del _flights[key]
        failed = not task.cancelled() and task.exception() is not None   # (reads it: never "not retrieved")
        if flight.best_effort and (failed or task.cancelled()) and flight.waiters:
            _handed_off.add(key)
        elif not flight.best_effort:
            _handed_off.discard(key)
    return done


async def _once(key: str, build, *, best_effort: bool = False):
    """The result of `build()` (a coroutine function) for `key`, built once however many ask at the same time.
    A failure goes to everyone waiting for that build, except that of a best-effort one: those waiting for it
    then make one attempt of their own, shared like any other build."""
    while True:
        flight = _flights.get(key)
        if flight is None:
            flight = _Flight(asyncio.ensure_future(build()), best_effort)
            _flights[key] = flight
            flight.task.add_done_callback(_finished(key, flight))
        if not best_effort:
            flight.waiters += 1
        try:
            return await asyncio.shield(flight.task)
        except Exception:
            if flight.best_effort and not best_effort:
                if _flights.get(key) is flight:   # its own cleanup may not have run yet (it is queued): no waiting on it here
                    del _flights[key]
                continue   # the head start failed: this goes on to the foreground attempt, or joins the one already made
            raise
        except asyncio.CancelledError:
            # the last one waiting for a failed head start went away: nobody is left to make the foreground
            # attempt, so the key is open to a head start again (a later read would have cleared it, but a share is not a read)
            if not best_effort and flight.waiters == 1 and key not in _flights:
                _handed_off.discard(key)
            raise
        finally:
            if not best_effort:
                flight.waiters -= 1


def _keep(key: str, view: dict) -> bytes:
    body = _bodies[key] = JSONResponse(jsonable_encoder(view)).body   # what FastAPI does with a returned dict
    hold(view, body, _held_examples)
    return body


# The machines shown last, by their spec without colours (recolour.py): another colour on one of them is answered from here, with
# nothing built. In memory only; the examples' own are the bytes of `_bodies`.
KEEP_HELD = 8   # about 1.7 MB each
_held: "OrderedDict[str, tuple[bytes, list[list[str]]]]" = OrderedDict()
_held_examples: "dict[str, tuple[bytes, list[list[str]]]]" = {}


def _colourless_key(spec: dict) -> str:
    from .recolour import colourless

    return json.dumps(json.loads(json.dumps(colourless(spec)), parse_float=_number), sort_keys=True)


def hold(build: Any, body: bytes | None = None, into: dict | None = None) -> None:
    """Keep a finished build for `repainted`. Never a reason for a request to fail."""
    from .recolour import same_solids

    try:
        key = _colourless_key(build["spec"])
        known = _held_examples.get(key) or _held.get(key)
        if into is None and key in _held_examples:
            return
        groups = known[1] if known else same_solids(build)      # which parts are one solid is said best by the answer with no colours
        if groups is None:
            return
        keep = _held if into is None else into
        keep[key] = (body or JSONResponse(jsonable_encoder(build)).body, groups)
        if keep is _held:
            _held.move_to_end(key)
            while len(_held) > KEEP_HELD:
                _held.popitem(last=False)
    except Exception as e:  # noqa: BLE001
        log.warning("A build was not held: %s", type(e).__name__)


@lru_cache(maxsize=1)
def _made_keys() -> dict[str, str]:
    """The machines shipped with FORGE (made.py), by their spec without colours."""
    from . import made

    out = {}
    for mid in made.index()["ids"]:
        out[_colourless_key(json.loads(gzip.decompress(made.packed(mid) or b""))["build"]["spec"])] = mid
    return out


def _repainted(spec: Any) -> dict | None:
    from . import made
    from .recolour import recolour
    from .graph import resolve

    try:
        res = resolve(spec)
    except ValueError:
        return None      # the worker says what is wrong with it
    if not res.ok:
        return None
    full = json.loads(json.dumps(res.canonical()))
    key = _colourless_key(full)
    got = _held_examples.get(key) or _held.get(key)
    # one built by another version of the code is what the page shows until it is built again (made.catch_up): so is its recoloured answer
    if got is None and (mid := _made_keys().get(key)):
        hold(json.loads(gzip.decompress(made.packed(mid) or b""))["build"])
        got = _held.get(key)
    return recolour(json.loads(got[0]), full, got[1]) if got else None


async def repainted(spec: Any) -> dict | None:
    """The answer of `POOL.run("system_build", spec)` when a machine is held that differs from this one in its parts' colours at
    most; None when there is none, and then it has to be built."""
    return await asyncio.to_thread(_repainted, spec)


async def recoloured(spec: Any, edits: list[dict], previous: dict[str, str] | None) -> dict | None:
    """The answer of `POOL.run("system_change", ...)` to edits that choose colours and nothing else, with nothing built; None
    when it has to be worked out: another edit, a machine that is not held, one with a failing check, a refusal."""
    from .graph import apply_change
    from .view import clean_previous, purchased_from_bom

    if not edits or any("color" not in e for e in edits):
        return None

    def work() -> dict | None:
        try:
            ch = apply_change(spec, edits)
        except ValueError:
            return None
        build = _repainted(ch.spec) if ch.ok else None
        if build is None or any(c["status"] == "fail" and c.get("gate", True) for c in build["checks"]):
            return None
        bought = purchased_from_bom(build["bom"])
        was = clean_previous(previous, {p["id"] for p in build["parts"]})
        if was and was != bought:
            return None
        return {"ok": True, "spec": ch.spec, "changed": list(ch.changed), "errors": [], "build": build, "error_parts": []}
    return await asyncio.to_thread(work)


async def build(spec: dict) -> Any:
    """The answer of POST /api/systems/build."""
    key = _key(spec)
    if key in _tour_builds:
        return Response(_tour_builds[key], media_type="application/json")
    if key not in requests():
        out = await POOL.run("system_build", spec)
        hold(out)
        return out
    body = _bodies.get(key)
    if body is None:
        body = await _once(key, lambda: _fill(key, spec))
    return Response(body, media_type="application/json")


async def _fill(key: str, spec: dict, wait: float | None = None) -> bytes:
    return _keep(key, await POOL.run("system_build", spec, wait=wait))


async def built_stored(spec: dict) -> dict:
    """The build of a saved system's stored spec, the same answer as `POOL.run("system_build", spec)`.
    Kept by the spec's exact text and nothing else, so what it holds is a function of that text and the
    code: the same bytes for whoever asks, never anything about who saved it. The last `KEEP_STORED` are
    kept, in memory only; a restart starts empty. A failed build is not kept."""
    key = _key(spec)
    if key in requests():
        return await built(spec)
    body = _stored.get(key)
    if body is None:
        body = await _once(key, lambda: _fill_stored(key, spec))
    else:
        _stored.move_to_end(key)
    return json.loads(body)


def _store(key: str, body: bytes) -> None:
    _stored[key] = body
    _stored.move_to_end(key)
    while len(_stored) > KEEP_STORED:
        _stored.popitem(last=False)


def just_saved(build: dict) -> None:
    """The machine that has just been written, kept as `built_stored` will be asked for it: its link and the link's picture are
    wanted within seconds, and a chat keeps the first picture it gets. Never a reason for the write to fail."""
    try:
        body = JSONResponse(jsonable_encoder(build)).body
        key = _key(json.loads(body)["spec"])
        if key not in requests():
            _store(key, body)
    except Exception as e:  # noqa: BLE001
        log.warning("A saved build was not kept: %s", type(e).__name__)


async def _fill_stored(key: str, spec: dict, wait: float | None = None) -> bytes:
    body = JSONResponse(jsonable_encoder(await POOL.run("system_build", spec, wait=wait))).body
    _store(key, body)
    hold(json.loads(body), body)
    return body


async def warm_stored(spec: dict) -> None:
    """A head start for a build someone is about to ask for. Only when it costs nobody anything: not if the
    answer is kept or being built already, and not if every worker is taken or anyone is waiting for one
    (the pool says no at once), so a visitor's own request always has the pool's room."""
    key = _key(spec)
    if key in requests() or key in _stored or key in _flights or key in _handed_off:
        return
    try:
        await _once(key, lambda: _fill_stored(key, spec, wait=0), best_effort=True)
    except CadBusy:
        pass


KEEP_ASKED = 32   # comparisons of a request with its machine (POST /api/systems/asked): a few kB each
_asked: "OrderedDict[str, bytes]" = OrderedDict()


def _asked_key(spec: dict, request: str) -> str:
    """As `_motion_key`: a comparison made while the machine was built is found again when the page asks for it."""
    return "asked " + json.dumps(json.loads(json.dumps([spec, request]), parse_float=_number))


def keep_asked(specs: list[dict], request: str, out: dict) -> None:
    """A comparison made with the build itself. `specs`: the machine as it was written and as the build gives it back."""
    body = JSONResponse(jsonable_encoder(out)).body
    for spec in specs:
        _asked[_asked_key(spec, request)] = body
    while len(_asked) > KEEP_ASKED:
        _asked.popitem(last=False)


async def asked(spec: dict, request: str) -> bytes:
    """The answer of POST /api/systems/asked. It needs the solids, so a worker builds the system; everybody who opens a
    recorded run asks the same question, so the last `KEEP_ASKED` answers are kept like the builds above: in memory only,
    by the exact text of what was sent. One build however many ask at once."""
    key = _asked_key(spec, request)
    body = _asked.get(key)
    if body is None:
        return await _once(key, lambda: _fill_asked(key, spec, request))
    _asked.move_to_end(key)
    return body


async def _fill_asked(key: str, spec: dict, request: str) -> bytes:
    body = _asked[key] = JSONResponse(jsonable_encoder(await POOL.run("system_asked", spec, request))).body
    while len(_asked) > KEEP_ASKED:
        _asked.popitem(last=False)
    return body


KEEP_MOTION = 16   # motions stepped through (POST /api/systems/motion): a few kB each
_motion: "OrderedDict[str, bytes]" = OrderedDict()


def _motion_key(spec: Any) -> str:
    """The spec as a page would send it back (40.0 as 40): a machine FORGE ran itself, while it looked for a fix, is found
    again when the page asks for it. true stays true: only numbers are written another way."""
    return "motion " + json.dumps(json.loads(json.dumps(spec), parse_float=_number))


def _keep_motion(key: str, out: dict) -> bytes:
    body = JSONResponse(jsonable_encoder(out)).body
    if (out["check"] or {}).get("finished", True):   # one that ran out of time may get further on a quieter server
        _motion[key] = body
        while len(_motion) > KEEP_MOTION:
            _motion.popitem(last=False)
    return body


_motion_examples: dict[str, bytes] = {}   # the tour's, never pushed out
_tour_builds: dict[str, bytes] = {}
_fix_examples: dict[str, bytes] = {}
_drive_examples: dict[str, bytes] = {}
_kits: dict[str, dict] = {}   # for the programs kept that can be given a path: what drive.along writes it from


async def motion(spec: dict) -> bytes:
    """The answer of POST /api/systems/motion: a worker builds the system and steps its solids through the motion. Kept like
    the comparisons above, by the exact text of the spec. It may take as long as a strength run, so it has that time limit;
    the stepping stops itself long before (motion.BUDGET_S) and says how far it got."""
    key = _motion_key(spec)
    if key in _motion_examples:
        return _motion_examples[key]
    body = _motion.get(key)
    if body is None:
        return await _once(key, lambda: _fill_motion(key, spec))
    _motion.move_to_end(key)
    return body


async def _fill_motion(key: str, spec: dict) -> bytes:
    return _keep_motion(key, await POOL.run("system_motion", spec, timeout=FEA_TIMEOUT_S))


_fixes: "OrderedDict[str, bytes]" = OrderedDict()   # the last searches for a change (POST /api/systems/motion/fix)


async def motion_fix(spec: dict, request: str | None) -> bytes:
    """The answer of POST /api/systems/motion/fix. The motion itself comes first, from the answers kept above when it is
    there. The machines the search proved clear were run in full, so what they answered is kept too: the page that applies
    one and runs it again does not wait for the same steps a second time."""
    key = "fix " + json.dumps([_motion_key(spec), request])
    if key in _fix_examples:
        return _fix_examples[key]
    body = _fixes.get(key)
    if body is None:
        return await _once(key, lambda: _fill_fix(key, spec, request))
    _fixes.move_to_end(key)
    return body


_warn_fixes: "OrderedDict[str, bytes]" = OrderedDict()   # the last searches for a change that clears a warning (POST /api/systems/warnings/fix)
_warn_examples: dict[str, bytes] = {}                    # the examples' and the tour's, never pushed out


def _warn_key(spec: Any, check: str, request: str | None) -> str:
    return "warnfix " + json.dumps([_motion_key(spec), check, request or None])


async def warn_fix(spec: dict, check: str, request: str | None) -> bytes:
    """The answer of POST /api/systems/warnings/fix: one search in a worker, kept by the exact spec, the check and the request,
    like the fix for a collision above (the same pool, time limit and flights: someone asking again while it runs waits for it)."""
    key = _warn_key(spec, check, request)
    if key in _warn_examples:
        return _warn_examples[key]
    body = _warn_fixes.get(key)
    if body is None:
        return await _once(key, lambda: _fill_warn_fix(key, spec, check, request))
    _warn_fixes.move_to_end(key)
    return body


async def _fill_warn_fix(key: str, spec: dict, check: str, request: str | None) -> bytes:
    out = await POOL.run("system_warn_fix", spec, check, request, timeout=FEA_TIMEOUT_S)
    body = JSONResponse(jsonable_encoder(out)).body
    if out["finished"]:
        _warn_fixes[key] = body
        while len(_warn_fixes) > KEEP_MOTION:
            _warn_fixes.popitem(last=False)
    return body


async def _warm_warn_fixes(spec: dict, warns: list[str], quietly) -> None:
    """Ready answers for a machine of the examples or the tour: the warnings a rule can work on, each searched at the lowest priority."""
    from . import warn_fix as wf

    for cid in warns:
        key = _warn_key(spec, cid, None)
        if cid not in wf.RULES or cid == "retention" or key in _warn_examples or key in _flights:
            continue
        out = await asyncio.to_thread(quietly, spec, "system_warn_fix", cid, None)
        if out["finished"]:
            _warn_examples[key] = JSONResponse(jsonable_encoder(out)).body


KEEP_GUIDES = 16   # step-by-step guides (POST /api/systems/guide): about 10 kB each, besides the examples' own
_guides: "OrderedDict[str, bytes]" = OrderedDict()
_guide_examples: dict[str, bytes] = {}


def _guide_key(spec: Any) -> str:
    """The page posts the spec of the build it shows, which JavaScript has read and written: 40.0 comes back as 40."""
    return "guide " + json.dumps(json.loads(json.dumps(spec), parse_float=_number))


async def guide(spec: dict) -> bytes:
    """The answer of POST /api/systems/guide. Its way-finding needs the solids, so a worker builds the system; kept like the
    motions above."""
    key = _guide_key(spec)
    body = _guide_examples.get(key) or _guides.get(key)
    if body is None:
        return await _once(key, lambda: _fill_guide(key, spec))
    if key in _guides:
        _guides.move_to_end(key)
    return body


async def _fill_guide(key: str, spec: dict) -> bytes:
    body = _guides[key] = JSONResponse(jsonable_encoder(await POOL.run("system_guide", spec, timeout=FEA_TIMEOUT_S))).body
    while len(_guides) > KEEP_GUIDES:
        _guides.popitem(last=False)
    return body


_explained: "OrderedDict[str, bytes]" = OrderedDict()   # how the last machines work, and why their sizes (POST /api/systems/explain): about 20 kB each


async def explain(spec: dict, request: str | None) -> bytes:
    """The answer of POST /api/systems/explain. It is worked out from the machine's finished answer, which is held here when the
    machine was shown (`hold`, the machines of /made): then no worker is asked and it takes milliseconds. Otherwise it is built."""
    key = "explain " + json.dumps([_guide_key(spec), request])
    body = _explained.get(key)
    if body is None:
        return await _once(key, lambda: _fill_explained(key, spec, request))
    _explained.move_to_end(key)
    return body


async def _fill_explained(key: str, spec: dict, request: str | None) -> bytes:
    from .explain import explain as work

    out = await repainted(spec)
    if out is None:
        out = await POOL.run("system_build", spec)
        hold(out)
    body = _explained[key] = JSONResponse(await asyncio.to_thread(work, jsonable_encoder(out), request)).body
    while len(_explained) > KEEP_GUIDES:
        _explained.popitem(last=False)
    return body


KEEP_TABLES = 8   # machines as table files (table.py) besides the examples' own: about 4 MB each
KEEP_TABLE_BYTES = 64_000_000
_tables: "OrderedDict[str, dict]" = OrderedDict()
_table_examples: dict[str, dict] = {}
_table_lines: dict[str, list] = {}    # by visitor: [a lock, how many use it]


_drives: "OrderedDict[str, bytes]" = OrderedDict()   # the last programs written (POST /api/systems/drive), a few kB each


async def drive(spec: dict, path: list[dict] | None = None) -> bytes | None:
    """The answer of POST /api/systems/drive: a worker builds the system and writes the program for its motors. Kept like
    the guides above. With a path, the program is rewritten from what was kept: arithmetic, no worker. None: a path was
    given for a machine that does not drive on two sides."""
    key = "drive " + _guide_key(spec)
    body = _drive_examples.get(key) or _drives.get(key)
    if body is None:
        body = await _once(key, lambda: _fill_drive(key, spec))
    elif key in _drives:
        _drives.move_to_end(key)
    if path is None:
        return body
    kit = _kits.get(key)
    return None if kit is None else JSONResponse(jsonable_encoder(driving.along(kit, path))).body


def _drive_body(key: str, got: dict) -> bytes:
    """The answer as it is sent; what a path is written from stays here."""
    kit = got.pop("kit", None)
    if kit:
        _kits[key] = kit
    return JSONResponse(jsonable_encoder(got)).body


async def _fill_drive(key: str, spec: dict) -> bytes:
    body = _drives[key] = _drive_body(key, await POOL.run("system_drive", spec, timeout=FEA_TIMEOUT_S))
    while len(_drives) > KEEP_GUIDES:
        old = _drives.popitem(last=False)[0]
        if old not in _drive_examples:
            _kits.pop(old, None)
    return body


def table_id(spec: Any) -> str:
    """The name of a machine's table files: a digest of the spec as a page sends it, so whoever has the machine has the name."""
    return hashlib.sha256(_motion_key(spec).encode()).hexdigest()[:40]


def table_kept(tid: str) -> dict | None:
    """The finished files by their name, or None: nothing is made for a name."""
    if tid in _tables:
        _tables.move_to_end(tid)
    return _table_examples.get(tid) or _tables.get(tid)


async def table(spec: dict, visitor: str) -> dict:
    """The table files of a machine (table.table_view's answer, with `id`), from memory or made in a worker. One visitor has
    one machine being made at a time: their next one waits here, not in the workers' line, so it keeps nobody else waiting."""
    tid = table_id(spec)
    if found := table_kept(tid):
        return found
    line = _table_lines.setdefault(visitor, [asyncio.Lock(), 0])
    line[1] += 1
    try:
        async with line[0]:
            return table_kept(tid) or await _once("table " + tid, lambda: _fill_table(tid, spec))
    finally:
        line[1] -= 1
        if not line[1]:
            _table_lines.pop(visitor, None)


async def _fill_table(tid: str, spec: dict) -> dict:
    try:
        check = json.loads(await motion(spec))["check"]      # the page's own check of the run: what it stops, stands still here
    except (CadTimeout, CadBusy):
        check = None
    out = _tables[tid] = await POOL.run("system_table", spec, check, timeout=FEA_TIMEOUT_S) | {"id": tid}
    while len(_tables) > 1 and (len(_tables) > KEEP_TABLES or sum(len(b) for t in _tables.values() for b in t["files"].values()) > KEEP_TABLE_BYTES):
        _tables.popitem(last=False)
    return out


async def _fill_fix(key: str, spec: dict, request: str | None) -> bytes:
    known = json.loads(await motion(spec))
    out = await POOL.run("system_motion_fix", spec, request, known, timeout=FEA_TIMEOUT_S)
    for p in out.pop("_proven"):
        _keep_motion(_motion_key(p["spec"]), p["answer"])
    body = JSONResponse(jsonable_encoder(out)).body
    if out["finished"]:
        _fixes[key] = body
        while len(_fixes) > KEEP_MOTION:
            _fixes.popitem(last=False)
    return body


async def motion_advice(spec: dict, request: str | None = None, limit: float = 40.0) -> tuple[list[str], list[str]]:
    """(problems, advice) of a collision in motion for the model that proposed `spec` (motion_fix.advice), in a worker.
    `limit`: seconds for the stepping and the search; the build before it gets the pool's own allowance on top."""
    out = await POOL.run("system_motion_advice", spec, request, limit, timeout=min(FEA_TIMEOUT_S, limit + TIMEOUT_S))
    return out["problems"], out["advice"]


async def built(spec: dict) -> dict:
    """The same answer as `POOL.run("system_build", spec)`, as a dict: for an example's request, read back
    from the kept bytes (so saving or reopening an unedited example does not build it again); for any
    other spec, built. What the route returns from it is encoded to the same bytes either way."""
    key = _key(spec)
    if key not in requests():
        return await POOL.run("system_build", spec)
    body = _bodies.get(key)
    if body is None:
        body = await _once(key, lambda: _fill(key, spec))
    return json.loads(body)


# The front page's one-minute tour (the site's components/tour/): a machine of /made, and the three things the tour says to it.
# The website's src/data/tour.json holds the same words (tests/test_systems_tour.py).
TOUR = {"made": "p06", "screw": "dev_arm_90", "wheels": "make the wheels 130 mm", "deck": "make the deck 40 mm wide"}
# the recorded design the tour (and the front page) opens to hit its own screw: the request and spec of the page's recording
# (frontend/src/components/systems/recorded/dev_arm_90.json), which the server's image does not carry
SCREW = Path(__file__).with_name("tour_screw.json")


async def warm_tour(quietly) -> None:
    """The tour's answers, built ahead like the examples' and by the same code a visitor's sentence goes through: the arm that
    hits its own screw with its motion and the fix, the wheels changed, the deck refused, and the guide, motion and motor
    program of the machine that leaves. `quietly(spec, kind)` runs a job."""
    from . import made, own_change, plain_edit

    def answer(out: Any) -> bytes:
        return JSONResponse(jsonable_encoder(out)).body

    screw = json.loads(SCREW.read_text())
    sent = json.loads(as_sent(screw["spec"]))
    built = _tour_builds[_key(sent)] = answer(await asyncio.to_thread(quietly, sent))
    spec = json.loads(built)["spec"]
    key = _motion_key(spec)
    if key not in _motion_examples:
        _motion_examples[key] = answer(await asyncio.to_thread(quietly, spec, "system_motion"))
    fix = await asyncio.to_thread(quietly, spec, "system_motion_fix", screw["request"], json.loads(_motion_examples[key]))
    for p in fix.pop("_proven"):
        _motion_examples[_motion_key(p["spec"])] = answer(p["answer"])
    if fix["finished"]:
        _fix_examples["fix " + json.dumps([key, screw["request"]])] = answer(fix)

    packed = made.packed(TOUR["made"])
    if packed is None:
        return

    async def build(spec: dict, _seconds: float):
        if out := await repainted(spec):
            return out
        out = await asyncio.to_thread(quietly, spec)
        hold(out, into=_held_examples)
        return out

    async def said(spec: dict, text: str) -> dict:
        reading = await asyncio.to_thread(plain_edit.read, spec, text)
        async for ev in own_change.by_code(spec, reading, build, None):
            if ev["type"] == "result":
                return ev["data"]
        return {}

    first = json.loads(gzip.decompress(packed))["build"]["spec"]
    wheels = (await said(first, TOUR["wheels"]))["build"]["spec"]
    await said(wheels, TOUR["deck"])
    await _warm_warn_fixes(wheels, [c["id"] for c in json.loads(gzip.decompress(packed))["build"]["checks"] if c["status"] == "warn"], quietly)
    key = _guide_key(wheels)
    if key not in _guide_examples:
        _guide_examples[key] = answer(await asyncio.to_thread(quietly, wheels, "system_guide"))
    for held, key, kind in ((_motion_examples, _motion_key(wheels), "system_motion"), (_drive_examples, "drive " + _guide_key(wheels), "system_drive")):
        if key not in held:
            got = await asyncio.to_thread(quietly, wheels, kind)
            held[key] = _drive_body(key, got) if kind == "system_drive" else JSONResponse(jsonable_encoder(got)).body


async def warm() -> None:
    """Build the examples nobody has opened yet, one at a time, in a worker process of their own at the
    lowest priority: no visitor's job waits for it. When they are all built, their motion is stepped through in the same
    way, so the first "Run it" has its answer at once, then their guides ("Build it") are made, and last their table files. The process ends afterwards. If this fails, the first visitor's
    request fills the gap."""
    pool = CadPool(1, queued=False)

    def quietly(spec: dict, kind: str = "system_build", *more: Any) -> dict:
        pool.run_sync("low_priority")   # each time: a worker that was replaced starts at normal priority
        return pool.run_sync(kind, spec, *more, timeout=FEA_TIMEOUT_S)

    try:
        for key, spec in requests().items():
            if key in _bodies:
                continue
            t0 = time.monotonic()
            try:
                _keep(key, await asyncio.to_thread(quietly, spec))
                log.info("Example ready: %s (%.1f s)", spec["name"], time.monotonic() - t0)
            except Exception as e:  # noqa: BLE001 — a head start, never a reason to disturb the server
                log.warning("Example not built ahead: %s (%s)", spec["name"], e)
        for asked_key, spec in requests().items():
            if asked_key in _bodies:      # the page asks about the spec that came back with the build: every value written out
                spec = json.loads(_bodies[asked_key]).get("spec", spec)
            key = _motion_key(spec)
            if key in _motion or key in _flights:      # somebody asked first: theirs is kept
                continue
            t0 = time.monotonic()
            try:
                _keep_motion(key, await asyncio.to_thread(quietly, spec, "system_motion"))
                log.info("Motion ready: %s (%.1f s)", spec["name"], time.monotonic() - t0)
            except Exception as e:  # noqa: BLE001
                log.warning("Motion not run ahead: %s (%s)", spec["name"], e)
        for asked_key, spec in requests().items():      # then the steps to build each by hand
            if asked_key in _bodies:
                spec = json.loads(_bodies[asked_key]).get("spec", spec)
            key = _guide_key(spec)
            if key in _guide_examples or key in _flights:
                continue
            t0 = time.monotonic()
            try:
                _guide_examples[key] = JSONResponse(jsonable_encoder(await asyncio.to_thread(quietly, spec, "system_guide"))).body
                log.info("Guide ready: %s (%.1f s)", spec["name"], time.monotonic() - t0)
            except Exception as e:  # noqa: BLE001
                log.warning("Guide not made ahead: %s (%s)", spec["name"], e)
        for asked_key, spec in requests().items():      # and the motor program of each ("Drive it")
            if asked_key in _bodies:
                spec = json.loads(_bodies[asked_key]).get("spec", spec)
            key = "drive " + _guide_key(spec)
            if key in _drive_examples or key in _flights:
                continue
            t0 = time.monotonic()
            try:
                _drive_examples[key] = _drive_body(key, await asyncio.to_thread(quietly, spec, "system_drive"))
                log.info("Motor program ready: %s (%.1f s)", spec["name"], time.monotonic() - t0)
            except Exception as e:  # noqa: BLE001
                log.warning("Motor program not written ahead: %s (%s)", spec["name"], e)
        t0 = time.monotonic()
        try:
            await warm_tour(quietly)
            log.info("Tour ready (%.1f s)", time.monotonic() - t0)
        except Exception as e:  # noqa: BLE001
            log.warning("Tour not made ahead: %s", e)
        for asked_key, spec in requests().items():      # then what would clear their warnings
            if asked_key in _bodies:
                spec = json.loads(_bodies[asked_key]).get("spec", spec)
                warns = [c["id"] for c in json.loads(_bodies[asked_key]).get("checks", []) if c["status"] == "warn"]
                t0 = time.monotonic()
                try:
                    await _warm_warn_fixes(spec, warns, quietly)
                    log.info("Fixes for warnings ready: %s (%.1f s)", spec["name"], time.monotonic() - t0)
                except Exception as e:  # noqa: BLE001
                    log.warning("Fixes for warnings not made ahead: %s (%s)", spec["name"], e)
        for asked_key, spec in requests().items():      # and last the files that stand it on a table
            if asked_key in _bodies:
                spec = json.loads(_bodies[asked_key]).get("spec", spec)
            tid, known = table_id(spec), _motion.get(_motion_key(spec))
            if tid in _table_examples or known is None or "table " + tid in _flights:
                continue
            t0 = time.monotonic()
            try:
                _table_examples[tid] = await asyncio.to_thread(quietly, spec, "system_table", json.loads(known)["check"]) | {"id": tid}
                log.info("Table files ready: %s (%.1f s)", spec["name"], time.monotonic() - t0)
            except Exception as e:  # noqa: BLE001
                log.warning("Table files not made ahead: %s (%s)", spec["name"], e)
    finally:
        await asyncio.to_thread(pool.shutdown)   # it waits for the process to end
