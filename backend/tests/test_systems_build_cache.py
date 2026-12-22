"""The kept answers of the Systems examples (forge/systems/build_cache.py)."""
import asyncio
import json
import os
import threading
import time

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from forge import api, db, engine, worker
from forge.systems import build_cache, examples, store

client = TestClient(api.app)


@pytest.fixture(autouse=True)
def _empty(monkeypatch):
    monkeypatch.setattr(build_cache, "_bodies", {})
    monkeypatch.setattr(build_cache, "_motion", type(build_cache._motion)())
    monkeypatch.setattr(build_cache, "_guide_examples", {})
    monkeypatch.setattr(build_cache, "_table_examples", {})


@pytest.fixture
def builds(monkeypatch):
    """Stands in for the CAD pool; lists the specs it was asked to build."""
    calls = []

    async def run(kind, spec, **_):
        assert kind == "system_build"
        calls.append(spec)
        return {"n": len(calls)}

    monkeypatch.setattr(worker.POOL, "run", run)
    return calls


def post(spec):
    return client.post("/api/systems/build", json={"spec": spec})


def page_requests():
    """The specs as a browser posts them: JSON.parse, then JSON.stringify, which writes 40.0 as 40."""
    def number(text):
        return int(float(text)) if float(text) == int(float(text)) else float(text)
    r = client.get("/api/systems/examples")
    return [e["spec"] for e in json.loads(r.text, parse_float=number)["examples"]]


def test_each_example_is_built_once(builds):
    specs = page_requests()
    assert len(specs) == 3
    for _ in range(2):
        assert [post(s).json() for s in specs] == [{"n": 1}, {"n": 2}, {"n": 3}]
    assert builds == specs


def test_anything_else_is_built_every_time_and_not_kept(builds):
    spec = page_requests()[0]
    post(spec)
    flag = json.loads(json.dumps(spec))
    part = next(p for p in flag["parts"] if p.get("params"))
    k = next(k for k, v in part["params"].items() if isinstance(v, (int, float)))
    part["params"][k] = True   # True == 1 in Python: compared as values, a number and a flag could be mixed up
    for other in (spec | {"name": "My robot"}, flag, {"kind": "system"}):
        n = len(builds)
        assert post(other).json() != post(other).json() and len(builds) == n + 2
    assert len(build_cache._bodies) == 1


def test_a_failed_build_is_not_kept(monkeypatch, builds):
    good = worker.POOL.run

    async def refuse(*_, **__):
        raise engine.DesignError("Busy")

    spec = page_requests()[0]
    monkeypatch.setattr(worker.POOL, "run", refuse)
    assert post(spec).status_code == 422 and not build_cache._bodies
    monkeypatch.setattr(worker.POOL, "run", good)
    assert post(spec).json() == {"n": 1}


def test_the_kept_answer_is_a_fresh_builds_answer_byte_for_byte():
    """Real builds, in two worker processes: the kept answer against what the route sent before it kept any."""
    spec = page_requests()[0]
    first, usage = post(spec), db.usage()["bytes"]
    t0 = time.monotonic()
    second = post(spec)
    assert time.monotonic() - t0 < 1
    worker.POOL._reset()   # a new process for the fresh build
    fresh = worker.POOL.run_sync("system_build", examples.robot_chassis(), timeout=180)
    assert first.status_code == 200 and first.content == second.content == JSONResponse(jsonable_encoder(fresh)).body
    assert first.headers["content-type"] == second.headers["content-type"] == "application/json"
    assert db.usage()["bytes"] == usage


def test_warming_uses_its_own_worker_and_skips_what_is_there(monkeypatch, builds):
    """One at a time, each after the worker's priority was lowered, the motions after all the builds, then the guides, the motor programs and last the files for a table; one that fails does
    not stop the rest, and what is there already is not made again."""
    jobs, specs = [], page_requests()
    full = {"name": "Gripper", "every": "value", "width": 40.0}      # a build's own spec: what the page sends when it runs the machine

    def run_sync(self, kind, *args, **_):
        assert self is not worker.POOL and self.workers == 1
        jobs.append((kind, *args))
        if args and args[0] == specs[1]:
            raise worker.CadTimeout("too slow")
        return {"motion": None, "check": None, "warm": True} if kind == "system_motion" else {"warm": True, "spec": full}

    monkeypatch.setattr(worker.CadPool, "run_sync", run_sync)

    async def tour(_quietly):                       # the tour's own jobs: tests/test_systems_tour.py
        jobs.append(("tour",))

    async def fixes(spec, warns, _quietly):         # what clears a warning: tests/test_systems_warn_fix.py
        jobs.append(("fixes", spec["name"], tuple(warns)))
    monkeypatch.setattr(build_cache, "warm_tour", tour)
    monkeypatch.setattr(build_cache, "_warm_warn_fixes", fixes)
    post(specs[0])
    asyncio.run(build_cache.warm())
    lowered = [j for job in [("system_build", specs[1]), ("system_build", specs[2]), ("system_motion", specs[0]), ("system_motion", specs[1]), ("system_motion", full),
                             ("system_guide", specs[0]), ("system_guide", specs[1]), ("system_guide", full),
                             ("system_drive", specs[0]), ("system_drive", specs[1]), ("system_drive", full)] for j in (("low_priority",), job)]
    tables = [j for job in [("system_table", specs[0], None), ("system_table", full, None)] for j in (("low_priority",), job)]   # one whose motion did not work out: no file that guesses
    assert jobs[:len(lowered)] == lowered and jobs[len(lowered)] == ("tour",) and jobs[-len(tables):] == tables       # the tour after the guides, the tables last
    assert [j[0] for j in jobs[len(lowered) + 1:-len(tables)]] == ["fixes", "fixes"]       # then the fixes of each machine that was built
    jobs.clear()
    assert [json.loads(asyncio.run(build_cache.motion(s)))["warm"] for s in (specs[0], full, full | {"width": 40})] == [True] * 3   # no worker asked
    asyncio.run(build_cache.warm())
    assert [j for j in jobs if j[0] not in ("tour", "fixes")] == [j for job in [("system_build", specs[1]), ("system_motion", specs[1]), ("system_guide", specs[1]), ("system_drive", specs[1])]
                                                                  for j in (("low_priority",), job)]
    assert [post(s).json() for s in specs] == [{"n": 1}, {"n": 2}, {"warm": True, "spec": full}]


@pytest.mark.skipif(not hasattr(os, "nice"), reason="no process priorities of this kind on Windows")
def test_the_low_priority_worker_is_one(monkeypatch):
    pool = worker.CadPool(1, queued=False)
    try:
        assert pool.run_sync("low_priority") is True
        pid = next(iter(pool._pool._processes))
        assert os.getpriority(os.PRIO_PROCESS, pid) > os.getpriority(os.PRIO_PROCESS, 0)
    finally:
        pool.shutdown()
    monkeypatch.delattr(os, "nice")
    assert worker._job("low_priority", ()) == ("ok", True)   # as on Windows


def test_the_server_starts_and_stops_while_it_warms(monkeypatch):
    """Start-up does not wait for the examples, health answers meanwhile, and stopping ends the build."""
    started, stopped = threading.Event(), threading.Event()

    def run_sync(self, kind, *args, **_):
        if kind == "system_build":
            started.set()
            stopped.wait(30)
            raise engine.DesignError("worker stopped")
        return True

    shutdown = worker.CadPool.shutdown

    def stop(self):
        if self not in (worker.POOL, worker.POOL_LONG):
            stopped.set()
        shutdown(self)

    monkeypatch.setenv("FORGE_WARM_EXAMPLES", "1")
    monkeypatch.setattr(worker.CadPool, "run_sync", run_sync)
    monkeypatch.setattr(worker.CadPool, "shutdown", stop)
    with TestClient(api.app) as c:
        assert started.wait(10) and not stopped.is_set()
        assert c.get("/api/health").json()["cad"] == "ok"
    assert stopped.is_set() and not build_cache._bodies


def test_saving_an_example_uses_the_kept_answer_and_anything_else_is_built(builds, monkeypatch):
    """Saving a system builds it first, so only one that builds is stored. For an unedited example that
    build is the one the page just asked for: the saved answer is the kept one, and the system is stored."""
    me = {"X-Forge-Client": "cache-save-test-client"}
    stored = []
    monkeypatch.setattr(store, "create", lambda owner, build, message="Saved": stored.append(build) or {"id": "x"})
    spec = page_requests()[0]
    first = post(spec).json()
    assert builds == [spec]
    for _ in range(2):
        r = client.post("/api/systems/saved", json={"spec": spec}, headers=me)
        assert r.status_code == 200 and r.json()["build"] == first == {"n": 1}
    assert builds == [spec] and stored == [first, first]   # saved twice, built once, the kept answer stored
    other = spec | {"name": "My robot"}
    client.post("/api/systems/saved", json={"spec": other}, headers=me)
    assert builds == [spec, other] and len(build_cache._bodies) == 1


# ---------------------------------------------------------------- saved systems: the shared link
@pytest.fixture
def stored(monkeypatch):
    """A saved system whose spec is not an example's (a saved spec is the built one, with its defaults filled in)."""
    monkeypatch.setattr(store, "summary", lambda b: {})
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    me = {"X-Forge-Client": "stored-spec-test-client"}

    def make(name):
        spec = {"kind": "system", "name": name, "spec_version": 1, "parts": []}
        sid = store.create("stored-spec-test-client", {"spec": spec})["id"]
        return spec, sid, client.post(f"/api/systems/saved/{sid}/share", headers=me).json()["token"]
    return make


def test_a_shared_link_is_built_once_for_the_same_stored_spec_and_not_mixed_up(builds, stored):
    a, _, ta = stored("Shared A")
    time.sleep(0.5)   # sharing starts the build the visitor would wait for
    n = len(builds)
    assert n == 1 and builds == [a]
    first = client.get(f"/api/systems/share/{ta}").json()
    second = client.get(f"/api/systems/share/{ta}").json()
    assert first == second == {"name": "Shared A", "build": {"n": 1}} and len(builds) == n   # nothing built for the visitors
    b, _, tb = stored("Shared B")
    time.sleep(0.5)
    assert client.get(f"/api/systems/share/{tb}").json()["build"] == {"n": 2}   # another spec: its own build
    assert client.get(f"/api/systems/share/{ta}").json()["build"] == {"n": 1}


def test_the_link_of_a_machine_just_saved_needs_no_second_build(stored, monkeypatch):
    """A chat keeps the first picture it gets of a link, and gives up after some ten seconds: the build the machine was saved with is
    the one its link and its picture are made from."""
    jobs = []

    async def run(name, spec, *a, **k):
        jobs.append(name)
        return {"spec": spec, "n": len(jobs)}
    monkeypatch.setattr(worker.POOL, "run", run)
    me = {"X-Forge-Client": "stored-spec-test-client"}
    spec = {"kind": "system", "name": "Saved, then shared", "spec_version": 1, "parts": []}
    saved = client.post("/api/systems/saved", json={"spec": spec}, headers=me).json()
    token = client.post(f"/api/systems/saved/{saved['system']['id']}/share", headers=me).json()["token"]
    time.sleep(0.3)
    assert client.get(f"/api/systems/share/{token}").json()["build"] == saved["build"]
    assert jobs == ["system_build"]


def test_only_the_latest_saved_builds_are_kept_and_a_failed_one_is_not(builds, stored, monkeypatch):
    for i in range(build_cache.KEEP_STORED + 2):
        spec = {"kind": "system", "name": f"S{i}", "parts": []}
        asyncio.run(build_cache.built_stored(spec))
    assert len(build_cache._stored) == build_cache.KEEP_STORED

    async def refuse(*_, **__):
        raise engine.DesignError("Busy")

    monkeypatch.setattr(worker.POOL, "run", refuse)
    before = len(build_cache._stored)
    with pytest.raises(engine.DesignError):
        asyncio.run(build_cache.built_stored({"kind": "system", "name": "never built", "parts": []}))
    assert len(build_cache._stored) == before


# ---------------------------------------------------------------- one build per spec; a head start that costs nobody
class _Pool:
    """A pool of `room` workers in place of the real one: a job past the room waits unless `wait=0`
    (then CadBusy, as the real pool does); a job runs until `gate` is set."""

    def __init__(self, room=1):
        self.room, self.running, self.calls, self.peak = room, 0, [], 0
        self.gate = None

    async def run(self, kind, spec, wait=None, **_):
        if wait == 0 and self.running >= self.room:
            raise worker.CadBusy("busy")
        while self.running >= self.room:
            await asyncio.sleep(0.01)
        self.running += 1
        self.peak = max(self.peak, self.running)
        self.calls.append(spec["name"])
        try:
            await self.gate.wait()
            return {"built": spec["name"]}
        finally:
            self.running -= 1


def _spec(name):
    return {"kind": "system", "name": name, "spec_version": 1, "parts": []}


def test_the_same_spec_is_built_once_however_many_ask_at_once(monkeypatch):
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    pool = _Pool(room=2)
    monkeypatch.setattr(worker.POOL, "run", pool.run)

    async def go():
        pool.gate = asyncio.Event()
        spec = _spec("Spammed")
        tasks = [asyncio.ensure_future(build_cache.warm_stored(spec)) for _ in range(65)]       # Share, 65 times
        tasks += [asyncio.ensure_future(build_cache.built_stored(spec)) for _ in range(3)]        # visitors, meanwhile
        await asyncio.sleep(0.2)
        assert pool.calls == ["Spammed"]   # one build, however many asked
        pool.gate.set()
        await asyncio.gather(*tasks)
        again = await build_cache.built_stored(spec)
        return again

    assert asyncio.run(asyncio.wait_for(go(), 20)) == {"built": "Spammed"} and pool.calls == ["Spammed"] and pool.peak == 1


def test_sharing_over_and_over_leaves_the_pool_free_for_a_visitor(monkeypatch):
    """The head start takes a worker only if one is free and nobody waits; it never queues. Sharing many
    different systems while the only worker is taken queues nothing, and a visitor is served, not refused."""
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    pool = _Pool(room=1)
    monkeypatch.setattr(worker.POOL, "run", pool.run)

    async def go():
        pool.gate = asyncio.Event()
        first = asyncio.ensure_future(build_cache.warm_stored(_spec("S0")))   # takes the one worker
        await asyncio.sleep(0.05)
        await asyncio.gather(*(build_cache.warm_stored(_spec(f"S{i}")) for i in range(1, 65)))   # all skip, none wait
        assert pool.calls == ["S0"] and pool.running == 1
        visitor = asyncio.ensure_future(build_cache.built_stored(_spec("Visitor")))
        await asyncio.sleep(0.05)
        pool.gate.set()
        got = await visitor
        await first
        return got

    assert asyncio.run(asyncio.wait_for(go(), 20)) == {"built": "Visitor"} and pool.calls == ["S0", "Visitor"]


def test_a_visitor_waiting_on_a_head_start_that_found_no_worker_builds_it_himself(monkeypatch):
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    pool = _Pool(room=1)
    monkeypatch.setattr(worker.POOL, "run", pool.run)

    async def go():
        pool.gate = asyncio.Event()
        blocker = asyncio.ensure_future(build_cache.built_stored(_spec("Blocker")))
        await asyncio.sleep(0.05)
        spec = _spec("Late")
        head = asyncio.ensure_future(build_cache.warm_stored(spec))    # no worker: it gives up at once
        visitor = asyncio.ensure_future(build_cache.built_stored(spec))
        await asyncio.sleep(0.05)
        pool.gate.set()
        return await visitor, await head, await blocker

    assert asyncio.run(asyncio.wait_for(go(), 20))[0] == {"built": "Late"} and pool.calls == ["Blocker", "Late"]


# ---------------------------------------------------------------- a link ended while its answer was being made
def _shared_system(monkeypatch, name):
    monkeypatch.setattr(store, "summary", lambda b: {})
    owner = "revoke-test-" + name.lower().replace(" ", "-")
    me = {"X-Forge-Client": owner}
    sid = store.create(owner, {"spec": _spec(name)})["id"]
    token = store.share(sid, owner)
    return sid, owner, token, me


def test_a_read_let_in_before_stop_sharing_does_not_send_the_design_after_it(monkeypatch):
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    sid, owner, token, _ = _shared_system(monkeypatch, "Revoked while building")

    async def run(kind, spec, **_):
        store.unshare(sid, owner)   # the owner presses Stop sharing while the build is on its way
        return {"built": spec["name"]}

    monkeypatch.setattr(worker.POOL, "run", run)
    r = client.get(f"/api/systems/share/{token}")
    assert r.status_code == 404 and "Revoked while building" not in r.text.replace("This link does not exist", "")
    assert client.get(f"/api/systems/share/{token}").status_code == 404   # and from then on, built or not


def test_the_package_of_a_link_ended_while_it_was_made_is_not_sent(monkeypatch):
    sid, owner, token, _ = _shared_system(monkeypatch, "Package revoked")

    async def run(kind, *a, **_):
        assert kind == "system_export"
        store.unshare(sid, owner)
        return b"PK-zip", {"ok": True}, "package.zip"

    monkeypatch.setattr(worker.POOL, "run", run)
    r = client.get(f"/api/systems/share/{token}/package.zip")
    assert r.status_code == 404 and b"PK-zip" not in r.content


def test_a_head_start_never_takes_a_free_worker_ahead_of_a_job_that_is_waiting():
    """The pool's "only if one is free now" must also refuse when any queue has a waiter (here a long job, such as
    a strength check, with a worker just freed), not only the ordinary one."""
    pool = worker.CadPool(1)
    try:
        pool._q_long.append(object())   # a long job is waiting its turn
        with pytest.raises(worker.CadBusy):
            asyncio.run(pool._turn(False, 0))
        assert pool._running == 0   # it took nothing
        pool._q_long.clear()
        pool._q.append(object())    # and the ordinary queue, as before
        with pytest.raises(worker.CadBusy):
            asyncio.run(pool._turn(False, 0))
        pool._q.clear()
        asyncio.run(pool._turn(False, 0))   # nobody waits: a free worker is taken
        assert pool._running == 1
    finally:
        pool._running = 0
        pool.shutdown()


def test_visitors_waiting_on_a_head_start_that_failed_get_one_shared_attempt_of_their_own(monkeypatch):
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    calls = []

    async def run(kind, spec, wait=None, **_):
        calls.append(wait)
        if wait == 0:
            await asyncio.sleep(0.1)
            raise engine.DesignError("the head start failed")   # not "busy": any failure of it
        await asyncio.sleep(0.05)
        return {"built": spec["name"]}

    monkeypatch.setattr(worker.POOL, "run", run)

    async def go():
        spec = _spec("Retried")
        head = asyncio.ensure_future(build_cache.warm_stored(spec))
        await asyncio.sleep(0.02)
        visitors = [asyncio.ensure_future(build_cache.built_stored(spec)) for _ in range(5)]
        got = await asyncio.gather(*visitors)
        with pytest.raises(engine.DesignError):
            await head   # the head start itself still ends with its own error
        return got

    assert asyncio.run(asyncio.wait_for(go(), 20)) == [{"built": "Retried"}] * 5
    assert calls == [0, None]   # the head start, then one attempt for all five, under the normal rules (no wait=0)


# ---------------------------------------------------------------- a failed head start, scheduled deterministically
def test_a_late_reader_does_not_split_one_failed_head_start_into_two_foreground_builds(monkeypatch):
    """Five visitors wait on a head start; it fails, and one more reader arrives in the same loop turn. The failed
    flight's cleanup must remove only its own entry: it used to remove the foreground flight that had taken its
    place, so the first five started a second build."""
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    calls = []

    async def run(kind, spec, wait=None, **_):
        calls.append(wait)
        n = len(calls)
        if wait == 0:
            await warm_fails.wait()
            raise RuntimeError("head start")
        await finish.wait()
        raise ValueError(f"foreground attempt {n - 1}")

    async def go():
        global warm_fails, finish
        warm_fails, finish = asyncio.Event(), asyncio.Event()
        spec = _spec("Split")
        head = asyncio.ensure_future(build_cache.warm_stored(spec))
        await asyncio.sleep(0.02)
        readers = [asyncio.ensure_future(build_cache.built_stored(spec)) for _ in range(5)]
        await asyncio.sleep(0)
        warm_fails.set()
        readers.append(asyncio.ensure_future(build_cache.built_stored(spec)))   # the late one
        await asyncio.sleep(0.05)
        finish.set()
        out = await asyncio.gather(head, *readers, return_exceptions=True)
        return out, len(build_cache._flights)

    monkeypatch.setattr(worker.POOL, "run", run)
    out, left = asyncio.run(asyncio.wait_for(go(), 10))
    assert calls == [0, None]   # one head start, one foreground build: not two
    assert isinstance(out[0], RuntimeError)   # the head start's own error stays with the head start
    assert [str(x) for x in out[1:]] == ["foreground attempt 1"] * 6   # each reader gets that one attempt's answer, once
    assert left == 0


def test_new_head_starts_do_not_pile_up_in_front_of_a_visitor_after_one_failed(monkeypatch):
    """Each failed head start is followed at once by a new request for one. After the first failure the key goes
    straight to one foreground attempt, and no further head start is made for it before that has finished."""
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    calls, arrivals = [], []

    async def run(kind, spec, wait=None, **_):
        calls.append(wait)
        if wait == 0:
            await release.wait()
            if len(arrivals) < 4:   # a new Share arrives as this one fails
                arrivals.append(1)
                asyncio.get_running_loop().call_soon(lambda: asyncio.ensure_future(build_cache.warm_stored(spec)))
            raise RuntimeError("head start failed")
        return {"built": spec["name"]}

    async def go():
        global release
        release = asyncio.Event()
        spec = _spec("Piled up")
        first = asyncio.ensure_future(build_cache.warm_stored(spec))
        await asyncio.sleep(0.02)
        visitor = asyncio.ensure_future(build_cache.built_stored(spec))
        await asyncio.sleep(0.02)
        release.set()
        got = await visitor
        await asyncio.sleep(0.05)
        await asyncio.gather(first, return_exceptions=True)
        return got

    monkeypatch.setattr(worker.POOL, "run", run)
    monkeypatch.setattr(build_cache, "_handed_off", set(), raising=False)
    assert asyncio.run(asyncio.wait_for(go(), 10)) == {"built": "Piled up"}
    assert calls == [0, None]   # one head start, then the visitor's one attempt: nothing speculative in between


def test_the_handoff_ends_when_the_last_reader_leaves_so_a_later_share_gets_its_head_start(monkeypatch):
    """A head start fails while one visitor waits, and the visitor goes away in the same loop turn. Nobody makes the
    foreground attempt, so the key must not stay closed to head starts."""
    monkeypatch.setattr(build_cache, "_stored", build_cache.OrderedDict())
    calls = []

    async def run(kind, spec, wait=None, **_):
        calls.append(wait)
        if wait == 0 and len(calls) == 1:
            await fail.wait()
            raise RuntimeError("head start failed")
        return {"built": spec["name"]}

    async def go():
        global fail
        fail = asyncio.Event()
        spec = _spec("Abandoned")
        head = asyncio.ensure_future(build_cache.warm_stored(spec))
        await asyncio.sleep(0.02)
        reader = asyncio.ensure_future(build_cache.built_stored(spec))
        await asyncio.sleep(0.02)
        fail.set()
        await asyncio.sleep(0)   # the head start fails and marks the key...
        reader.cancel()          # ...and the only reader leaves before it has made its attempt
        await asyncio.gather(head, reader, return_exceptions=True)
        await asyncio.sleep(0.05)
        left = (set(build_cache._handed_off), dict(build_cache._flights))
        await asyncio.wait_for(build_cache.warm_stored(spec), 5)   # a later Share
        return left

    monkeypatch.setattr(worker.POOL, "run", run)
    left = asyncio.run(asyncio.wait_for(go(), 10))
    assert left == (set(), {})
    assert calls == [0, 0]   # the later share made its own head start
