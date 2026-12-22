"""A timed-out CAD job must not take other people's jobs down with it (audit A4).

A `ProcessPoolExecutor` can't stop one task, so `CadPool` keeps one executor per worker process and a
timeout kills that one only. Generative runs take minutes, so they also have their own pool
(`worker.POOL_LONG`) and don't keep builds waiting."""
import asyncio
import json

import pytest

from forge import worker
from forge.spec import default_spec

from test_generative_api import beam


def generative_args():
    s, fix, tip = beam()
    setup = {"fixtures": fix, "loads": [{"faces": tip, "force_n": 30, "direction": [0, 0, -1]}]}
    options = {"target": {"mass_fraction": 0.5}, "voxels": 2500, "max_iter": 14, "verify_quality": "coarse"}
    return s, setup, options


async def run_while_another_job_times_out(pool_for_generative):
    events = []

    async def consume():
        async for ev in pool_for_generative.stream("generative", *generative_args(), timeout=300):
            events.append(ev)

    task = asyncio.create_task(consume())
    for _ in range(600):  # wait until the optimiser is iterating
        if any(e.get("type") == "iter" for e in events) or task.done():
            break
        await asyncio.sleep(0.1)
    assert any(e.get("type") == "iter" for e in events), events[-1:]
    with pytest.raises(worker.CadTimeout):  # someone else's build overruns its limit
        await worker.POOL.run("build", default_spec("gear_pair"), timeout=0.01)
    await task
    return events


def test_a_timeout_in_the_shared_pool_leaves_a_generative_run_going():
    events = asyncio.run(run_while_another_job_times_out(worker.POOL_LONG))
    assert events[-1]["type"] == "result", json.dumps(events[-1])[:300]


def test_a_timeout_leaves_its_neighbours_in_the_same_pool_running():
    """Until 2026-12-08 this test recorded the opposite: the neighbour was killed with "CAD worker
    crashed". The independent audit counted that as a fault, and it is fixed."""
    events = asyncio.run(run_while_another_job_times_out(worker.POOL))
    assert events[-1]["type"] == "result", json.dumps(events[-1])[:300]


def test_a_timeout_reaches_the_user_with_something_to_change(monkeypatch):
    """The 504 a user sees says what to do, not only that the build stopped."""
    from fastapi.testclient import TestClient

    from forge import api

    async def too_slow(*_a, **_k):
        raise worker.CadTimeout("CAD operation exceeded 45 s and was terminated.")

    with TestClient(api.app) as client:
        monkeypatch.setattr(worker.POOL, "run", too_slow)
        r = client.post("/api/build", json={"spec": default_spec("gear_pair")})
    assert r.status_code == 504
    body = r.json()
    assert body["error"].startswith("CAD operation exceeded 45 s") and "Make it smaller or simpler" in body["error"]


def test_jobs_wait_for_a_free_worker_outside_the_pool(monkeypatch):
    """A job is handed to the pool only when a worker is free, so its time limit never runs while it
    queues and a slow visitor cannot fill the pool (review and the 2-vCPU server, 2026-12-05).
    Waiting ordinary jobs go before waiting long ones; a full queue or a long wait is refused."""
    import threading

    pool = worker.CadPool(2)
    LONG = worker.TIMEOUT_S + 1
    state = {"now": 0, "peak": 0}
    order: list[str] = []
    lock = threading.Lock()
    gates: dict[str, threading.Event] = {}

    def fake_run_sync(kind, *args, timeout=worker.TIMEOUT_S):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
            order.append(kind)
        gates.setdefault(kind, threading.Event()).wait(5)
        with lock:
            state["now"] -= 1
        return kind

    monkeypatch.setattr(pool, "run_sync", fake_run_sync)
    monkeypatch.setattr(worker, "LONG_QUEUE", 2)
    for k in ("a", "b", "c", "d", "short"):
        gates[k] = threading.Event()

    async def go():
        running = [asyncio.create_task(pool.run(k, timeout=LONG)) for k in ("a", "b")]
        await asyncio.sleep(0.2)
        assert pool.busy() and state["now"] == 2
        waiting = [asyncio.create_task(pool.run(k, timeout=LONG)) for k in ("c", "d")]
        await asyncio.sleep(0.2)
        assert pool._long_waiting == 2 and order == ["a", "b"]  # c and d never reached the pool
        with pytest.raises(worker.CadBusy) as e:  # the long queue is full: refused at once
            await pool.run("e", timeout=LONG)
        assert "try it again" in str(e.value)
        short = asyncio.create_task(pool.run("short"))  # an ordinary job may still wait
        await asyncio.sleep(0.2)
        assert pool._waiting == 3
        gates["a"].set()  # one worker comes free: the ordinary job gets it, not c or d
        await asyncio.sleep(0.4)
        assert order == ["a", "b", "short"]
        for g in gates.values():
            g.set()
        return await asyncio.gather(*running, *waiting, short)

    assert asyncio.run(go()) == ["a", "b", "c", "d", "short"]
    assert state["peak"] == 2 and order[:3] == ["a", "b", "short"] and "e" not in order
    assert pool._running == 0 and pool._waiting == 0 and pool._long_waiting == 0 and not pool.busy()

    # a job that waits longer than its limit is refused, and gives back nothing it never had
    monkeypatch.setattr(worker, "WAIT_S", 0.3)
    monkeypatch.setattr(worker, "LONG_WAIT_S", 0.3)
    for g in gates.values():
        g.clear()

    async def wait_too_long():
        running = [asyncio.create_task(pool.run(k, timeout=LONG)) for k in ("a", "b")]
        await asyncio.sleep(0.1)
        for timeout in (worker.TIMEOUT_S, LONG):
            with pytest.raises(worker.CadBusy):
                await pool.run("late", timeout=timeout)
        for g in gates.values():
            g.set()
        return await asyncio.gather(*running)

    assert asyncio.run(wait_too_long()) == ["a", "b"] and "late" not in order
    assert pool._running == 0 and pool._waiting == 0 and pool._long_waiting == 0


def test_long_jobs_leave_one_of_three_workers_to_builds(monkeypatch):
    """One visitor may have 8 requests in progress; 8 motion or strength runs used to take every worker."""
    import threading

    pool = worker.CadPool(3)
    LONG, gate, order = worker.TIMEOUT_S + 1, threading.Event(), []

    def fake_run_sync(kind, *args, timeout=worker.TIMEOUT_S):
        order.append(kind)
        if kind == "long":
            gate.wait(5)
        return kind
    monkeypatch.setattr(pool, "run_sync", fake_run_sync)

    async def go():
        slow = [asyncio.create_task(pool.run("long", timeout=LONG)) for _ in range(5)]
        await asyncio.sleep(0.2)
        assert order == ["long", "long"] and pool._long_waiting == 3 and not pool.busy()
        for _ in range(3):
            assert await asyncio.wait_for(pool.run("build"), 1) == "build"
        gate.set()
        await asyncio.gather(*slow)
    asyncio.run(go())
    assert order.count("long") == 5 and pool._running == pool._running_long == 0


def test_one_visitors_long_jobs_leave_a_worker_to_the_others(monkeypatch):
    """The public server has two workers. One visitor's motion runs took both and the line behind them, so another's build waited for
    one of them to end and their motion run for all of them (measured on 2026-12-20: 40 s and 133 s)."""
    import threading

    from forge.api import _RATE, InFlightCap

    pool = worker.CadPool(2)
    LONG, gate, order = worker.TIMEOUT_S + 1, threading.Event(), []

    def fake_run_sync(kind, *args, timeout=worker.TIMEOUT_S):
        order.append(kind)
        if kind == "greedy":
            gate.wait(5)
        return kind
    monkeypatch.setattr(pool, "run_sync", fake_run_sync)

    async def ask(who, kind, timeout):           # as a request from that address
        out = []

        async def route(scope, receive, send):
            out.append(await pool.run(kind, timeout=timeout))
        await InFlightCap(route)({"type": "http", "method": "POST", "path": "/api/systems/motion", "headers": [], "client": (who, 1)}, None, None)
        return out[0]
    monkeypatch.setitem(_RATE, "cad", 1000)

    async def go():
        slow = [asyncio.create_task(ask("10.0.0.1", "greedy", LONG)) for _ in range(6)]
        await asyncio.sleep(0.2)
        assert order == ["greedy"] and pool._long_waiting == 5
        assert await asyncio.wait_for(ask("10.0.0.2", "build", worker.TIMEOUT_S), 1) == "build"
        assert await asyncio.wait_for(ask("10.0.0.2", "motion", LONG), 1) == "motion"       # past the five that wait
        gate.set()
        await asyncio.gather(*slow)
    asyncio.run(go())
    assert order.count("greedy") == 6 and pool._running == pool._running_long == 0 and not pool._long_of


def test_the_pool_knows_whose_request_it_runs(monkeypatch):
    from fastapi.testclient import TestClient

    from forge import api

    seen = []

    async def run(*_a, **_k):
        seen.append(worker.VISITOR.get())
        raise worker.CadTimeout("stop here")
    monkeypatch.setattr(worker.POOL, "run", run)
    monkeypatch.setitem(api._RATE, "cad", 1000)
    with TestClient(api.app) as client:
        client.post("/api/build", json={"spec": default_spec("gear_pair")})
    assert seen and set(seen) == {"testclient"} and worker.VISITOR.get() is None


def test_streamed_jobs_use_the_same_queue(monkeypatch):
    """A streamed job (mesh convergence, sizing with progress) takes a turn too: when none is free in
    time it ends with one plain error event and never reaches the pool; the generative pool keeps
    its own count and is not queued here."""
    pool = worker.CadPool(1)
    assert pool.queued and not worker.POOL_LONG.queued
    monkeypatch.setattr(worker, "LONG_WAIT_S", 0.3)
    monkeypatch.setattr(pool, "_get", lambda: pytest.fail("a refused job must not reach the pool"))
    pool._running = 1  # another job holds the only worker

    async def go():
        return [ev async for ev in pool.stream("fea_convergence", {}, {}, timeout=worker.TIMEOUT_S + 1)]

    events = asyncio.run(go())
    assert len(events) == 1 and events[0]["type"] == "error" and "busy" in events[0]["message"]
    assert pool._running == 1 and pool._waiting == 0  # it gave back nothing it never had


def test_health_does_not_queue_a_probe_behind_busy_workers(monkeypatch):
    """With every worker busy, a health probe used to wait in the pool, run out of its 20 s and
    restart the pool with those jobs in it. Now health answers without touching the pool."""
    from fastapi.testclient import TestClient

    from forge.api import app

    with TestClient(app) as client:
        monkeypatch.setattr(worker.POOL, "_running", worker.POOL.workers)
        monkeypatch.setattr(worker.POOL, "run_sync", lambda *a, **k: pytest.fail("health must not use a busy pool"))
        h = client.get("/api/health").json()
        assert h["cad"] == "ok" and h["status"] == "ok"


def test_a_turn_is_held_until_the_worker_is_free_and_newcomers_do_not_jump_the_queue(monkeypatch):
    """Two things a second review found (2026-12-05). A request that is cancelled (the client went
    away) leaves its job running, so its turn must stay taken until the job ends. And a job that
    arrives while another of its kind waits must not take the worker that comes free."""
    import threading

    pool = worker.CadPool(1)
    order: list[str] = []
    gates = {k: threading.Event() for k in ("first", "waiter", "newcomer")}

    def fake_run_sync(kind, *args, timeout=worker.TIMEOUT_S):
        order.append(kind)
        gates[kind].wait(5)
        return kind

    monkeypatch.setattr(pool, "run_sync", fake_run_sync)

    async def go():
        first = asyncio.create_task(pool.run("first"))
        await asyncio.sleep(0.2)
        first.cancel()  # the client disconnects; the job goes on in its worker
        with pytest.raises(asyncio.CancelledError):
            await first
        assert pool._running == 1 and pool.busy()
        with pytest.raises(worker.CadBusy):
            await pool.run("newcomer", wait=0)  # "only if a worker is free now": none is
        waiter = asyncio.create_task(pool.run("waiter"))
        await asyncio.sleep(0.2)
        assert order == ["first"] and pool._waiting == 1
        gates["first"].set()  # the abandoned job ends: now its turn comes back
        newcomer = asyncio.create_task(pool.run("newcomer"))  # arrives as the worker comes free
        await asyncio.sleep(0.4)
        assert order == ["first", "waiter"]  # the one that was waiting went first
        gates["waiter"].set()
        gates["newcomer"].set()
        return [await waiter, await newcomer]

    assert asyncio.run(go()) == ["waiter", "newcomer"]
    assert order == ["first", "waiter", "newcomer"] and pool._running == 0 and pool._waiting == 0
    pool.shutdown()


def test_an_abandoned_streamed_job_still_has_its_time_limit(monkeypatch):
    """When the listener of a streamed job goes away, the relay that enforced its time limit stops.
    The limit must still hold, or a job that hangs would keep a worker and its turn for ever."""
    from concurrent.futures import Future

    pool = worker.CadPool(1)
    never = Future()
    resets = []

    class FakePool:
        def submit(self, *a, **k):
            return never

    fake = FakePool()
    monkeypatch.setattr(pool, "_get", lambda: fake)
    monkeypatch.setattr(pool, "_reset", lambda p=None, timed_out=False: (resets.append((p, timed_out)), never.cancel()))

    async def go():
        gen = pool.stream("fea_convergence", {}, {}, timeout=1.0)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(gen.__anext__(), 0.3)  # the listener gives up and leaves
        await gen.aclose()
        assert pool._running == 1 and resets == []       # still running: the turn is still taken
        await asyncio.sleep(1.2)

    asyncio.run(go())
    assert resets == [(fake, True)]                      # stopped at its limit
    assert pool._running == 0                            # and the turn came back
    pool.shutdown()
